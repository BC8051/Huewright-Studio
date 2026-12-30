"""Carry selected capture and authorship fields into flattened photo exports."""
from datetime import datetime
from io import BytesIO
from struct import error as StructError, unpack
from xml.etree import ElementTree as ET

from PIL import Image, IptcImagePlugin
from PIL.TiffImagePlugin import IFDRational
from rawpy import LibRawError, ThumbFormat

from . import capture_info
from .adobe import _packet
from .colour_spaces import SPACES
from .imaging import HEIF_EXTS, RAW_EXTS, open_raw
from .lr_profile import RDF, XML, ns

_DC = 'http://purl.org/dc/elements/1.1/'
_TIFF = 'http://ns.adobe.com/tiff/1.0/'
_EXIF = 'http://ns.adobe.com/exif/1.0/'
_EXIF_EXTENDED = 'http://cipa.jp/exif/1.0/'
ET.register_namespace('exif', _EXIF)
ET.register_namespace('exifEX', _EXIF_EXTENDED)
_ROOT = {271: 'Make', 272: 'Model', 315: 'Artist', 33432: 'Copyright'}
_CAPTURE = {
    33434: 'ExposureTime', 33437: 'FNumber', 34855: 'ISOSpeedRatings', 36867: 'DateTimeOriginal',
    36868: 'DateTimeDigitized', 37380: 'ExposureBiasValue', 37386: 'FocalLength',
    42035: 'LensMake', 42036: 'LensModel',
}
# The ISO tag is two bytes wide and says 65535 for everything above; these two go with it then, and only then.
_ABOVE = {34864: 'SensitivityType', 34865: 'StandardOutputSensitivity', 34866: 'RecommendedExposureIndex',
          34867: 'ISOSpeed'}
_IPTC = {'title': (5, 'Alt'), 'subject': (25, 'Bag'), 'creator': (80, 'Seq'),
         'rights': (116, 'Alt'), 'description': (120, 'Alt')}


def _text(value, limit=1024):
    if isinstance(value, bytes):
        try:
            value = value.decode('utf-8')
        except UnicodeDecodeError:
            value = value.decode('latin-1')
    if not isinstance(value, str):
        return ''
    return ''.join(c for c in value[:limit] if c in '\t\n\r'
                   or ' ' <= c <= '\ud7ff' or '\ue000' <= c <= '\ufffd' or c >= '\U00010000').strip()


def _capture_value(tag, value):
    if tag in (36867, 36868, 42035, 42036):
        return _text(value, 256)
    if tag == 34855:
        return value if isinstance(value, int) and 0 < value <= 65535 else None
    if isinstance(value, IFDRational):
        minimum = -(2**31) if tag == 37380 else 0
        if 0 < value.denominator < 2**31 and minimum <= value.numerator < 2**31:
            return value
    return None


def _descriptions(picture):
    try:
        iim = IptcImagePlugin.getiptcinfo(picture) or {}
    except (OSError, SyntaxError, ValueError, IndexError):
        iim = {}
    xmp = picture.info.get('xmp') or picture.info.get('XML:com.adobe.xmp')
    if xmp is None and picture.format == 'TIFF':
        xmp = picture.tag_v2.get(700)
    if isinstance(xmp, str):
        xmp = xmp.encode('utf-8')
    tree = None
    if isinstance(xmp, bytes) and len(xmp) <= 256 * 1024 and b'<!DOCTYPE' not in xmp.upper() and b'\x00' not in xmp:
        try:
            tree = ET.fromstring(xmp)
        except ET.ParseError:
            pass
    result = {}
    for key, (record, container) in _IPTC.items():
        values = iim.get((2, record), ())
        if not isinstance(values, (tuple, list)):
            values = (values,)
        if tree is not None:
            node = next(tree.iter(ns(_DC, key)), None)
            xml_values = (tuple(item.text for item in node.iter(ns(RDF, 'li'))) or (node.text,)
                          if node is not None else ())
            values = xml_values or values
        count, limit = {'Alt': (1, 1024), 'Bag': (32, 64), 'Seq': (8, 128)}[container]
        safe = tuple(filter(None, (_text(value, limit) for value in values[:count])))
        if safe:
            result[key] = safe
    return result


def _read(picture):
    exif = picture.getexif()
    capture_ifd = exif.get_ifd(34665)
    root = {tag: item for tag in _ROOT if (item := _text(exif.get(tag), 256))}
    capture = {tag: item for tag in _CAPTURE if (item := _capture_value(tag, capture_ifd.get(tag)))}
    desc = _descriptions(picture)
    if 315 in root:
        desc.setdefault('creator', (root[315],))
    if 33432 in root:
        desc.setdefault('rights', (root[33432],))
    return root, capture, desc


def heif_header(path):
    """A HEIF photo's EXIF and XMP on an empty picture (Pillow does not open HEIF; nothing is decoded)."""
    import pillow_heif
    with open(path, 'rb') as file:
        info = pillow_heif.open_heif(file).info
        picture = Image.new('RGB', (1, 1))
        picture.info.update((key, bytes(info[key])) for key in ('exif', 'xmp') if info.get(key))
    return picture


def _raf_jpeg(path):
    """The camera's JPEG in a Fujifilm RAF, which has the photo's metadata, as a file; None for another file."""
    with open(path, 'rb') as file:
        head = file.read(92)
        if len(head) < 92 or not head.startswith(b'FUJIFILMCCD-RAW'):
            return None
        start, length = unpack('>2I', head[84:92])
        file.seek(start)
        return BytesIO(file.read(min(length, 64 << 20)))


def _embedded(path, known):
    """What `_read` finds in the photo, or in the JPEG inside a RAW. `known`: whether the file has said itself how it
    was taken; LibRaw, which reads all of the file, is asked only where it has not."""
    suffix = path.suffix.lower()
    try:
        source = _raf_jpeg(path) if suffix == '.raf' else path
        with heif_header(path) if suffix in HEIF_EXTS else Image.open(source or path) as picture:
            values = _read(picture)
        if any(values):
            return values
    except (OSError, SyntaxError, OverflowError, ValueError, StructError, Image.DecompressionBombError):
        pass
    if suffix in RAW_EXTS and not known:
        try:
            with open_raw(path) as raw:
                preview = raw.extract_thumb()
                if preview.format == ThumbFormat.JPEG:
                    with Image.open(BytesIO(preview.data)) as picture:
                        return _read(picture)
        except (LibRawError, OSError, SyntaxError, OverflowError, ValueError, StructError,
                Image.DecompressionBombError):
            pass
    return {}, {}, {}


def read_metadata(path):
    """The fields an export carries on: (camera and author, capture, descriptions). How the photo was taken comes from
    `capture_info`, the same reading the window shows. What the photo's own EXIF block says word for word is taken as it
    stands there, so a file that was read whole before 3.2 keeps every byte; `capture_info` adds what it lacks (a CR3's
    all, the ISO of an RW2, a lens that is named in the maker's note only)."""
    own_root, own = capture_info.tags(path)
    root, capture, descriptions = _embedded(path, bool(own))
    root = {tag: item for tag in _ROOT if (item := root.get(tag) or _text(own_root.get(tag), 256))}
    ratio = lambda value: IFDRational(*value) if isinstance(value, tuple) else value
    capture = {tag: item for tag in _CAPTURE if (item := capture.get(tag) or _capture_value(tag, ratio(own.get(tag))))}
    if capture.get(34855) == 65535:
        capture.update((tag, own[tag]) for tag in _ABOVE if tag in own)
    for key, tag in (('creator', 315), ('rights', 33432)):
        if tag in root:
            descriptions.setdefault(key, (root[tag],))
    return root, capture, descriptions


def _capture_text(tag, value):
    if tag in (36867, 36868):
        try:
            return datetime.strptime(value, '%Y:%m:%d %H:%M:%S').isoformat()
        except ValueError:
            return ''
    if isinstance(value, IFDRational):
        return f'{value.numerator}/{value.denominator}'
    return str(value)


def embed_export_metadata(packet, metadata, image_shape, space='srgb'):
    root, capture, descriptions = metadata
    if not any(metadata):
        return packet, None, ()
    exif = Image.Exif()
    exif.update(root)
    exif[274] = 1
    height, width = image_shape[:2]
    exif[34665] = {**capture, 40961: SPACES[space].exif, 40962: width, 40963: height}
    if SPACES[space].interop:                       # (what a reader that knows no profiles goes by)
        exif[34665][40965] = {1: SPACES[space].interop, 2: b'0100'}

    # Retain the Huewright rendered-state marker, then add only selected metadata fields.
    tree = ET.fromstring(packet)
    desc = next(tree.iter(ns(RDF, 'Description')))
    for tag, item in root.items():
        desc.set(ns(_TIFF, _ROOT[tag]), item)
    for tag, item in capture.items():
        value = _capture_text(tag, item)
        if tag == 34855:
            field = ET.SubElement(desc, ns(_EXIF, _CAPTURE[tag]))
            ET.SubElement(ET.SubElement(field, ns(RDF, 'Seq')), ns(RDF, 'li')).text = value
        elif value:
            namespace = _EXIF if tag in _CAPTURE and tag not in (42035, 42036) else _EXIF_EXTENDED
            desc.set(ns(namespace, _CAPTURE.get(tag) or _ABOVE[tag]), value)
    for key, values in descriptions.items():
        container = _IPTC[key][1]
        field = ET.SubElement(desc, ns(_DC, key))
        rdf = ET.SubElement(field, ns(RDF, container))
        if container == 'Alt':
            ET.SubElement(rdf, ns(RDF, 'li'), {ns(XML, 'lang'): 'x-default'}).text = values[0]
        else:
            for value in values:
                ET.SubElement(rdf, ns(RDF, 'li')).text = value
    tags = tuple((tag, 's', 0, item.encode('ascii', errors='replace').decode('ascii'), True)
                 for tag, item in root.items())
    return _packet(tree), exif.tobytes(), tags
