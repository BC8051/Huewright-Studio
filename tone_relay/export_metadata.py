"""Carry selected capture and authorship fields into flattened photo exports."""
from datetime import datetime
from io import BytesIO
from struct import error as StructError
from xml.etree import ElementTree as ET

from PIL import Image, IptcImagePlugin
from PIL.TiffImagePlugin import IFDRational
from rawpy import LibRawError, ThumbFormat
import tifffile

from .adobe import _packet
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


_EXIF_NAMES = {**{name: tag for tag, name in _CAPTURE.items()}, 'ExposureBiasValue': 37380}


def raw_tags(path):
    """(root, EXIF) values by tag number of a RAW file built like a TIFF that Pillow does not open (Sony's lossless
    ARW). Its embedded JPEG comes without the date and the lens."""
    with tifffile.TiffFile(path) as file:
        tags = file.pages[0].tags
        root = {tag: tags[tag].value for tag in (*_ROOT, 306) if tag in tags}
        values = tags[34665].value if 34665 in tags else {}
    ratio = lambda value: IFDRational(*value) if isinstance(value, tuple) and len(value) == 2 else value
    return root, {tag: ratio(values[name]) for name, tag in _EXIF_NAMES.items() if name in values}


def _read_raw(path):
    root, capture = raw_tags(path)
    root = {tag: item for tag in _ROOT if (item := _text(root.get(tag), 256))}
    capture = {tag: item for tag in _CAPTURE if (item := _capture_value(tag, capture.get(tag)))}
    return root, capture, {key: (root[tag],) for key, tag in (('creator', 315), ('rights', 33432)) if tag in root}


def read_metadata(path):
    """Read only exportable fields, using the RAW's embedded JPEG when needed."""
    try:
        with heif_header(path) if path.suffix.lower() in HEIF_EXTS else Image.open(path) as picture:
            values = _read(picture)
        if any(values):
            return values
    except (OSError, SyntaxError, OverflowError, ValueError, StructError, Image.DecompressionBombError):
        pass
    if path.suffix.lower() in RAW_EXTS:
        try:
            values = _read_raw(path)
            if values[1]:
                return values
        except (OSError, ValueError, TypeError, KeyError, IndexError, StructError, ZeroDivisionError):
            pass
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


def _capture_text(tag, value):
    if tag in (36867, 36868):
        try:
            return datetime.strptime(value, '%Y:%m:%d %H:%M:%S').isoformat()
        except ValueError:
            return ''
    if isinstance(value, IFDRational):
        return f'{value.numerator}/{value.denominator}'
    return str(value)


def embed_export_metadata(packet, metadata, image_shape):
    root, capture, descriptions = metadata
    if not any(metadata):
        return packet, None, ()
    exif = Image.Exif()
    exif.update(root)
    exif[274] = 1
    height, width = image_shape[:2]
    exif[34665] = {**capture, 40961: 1, 40962: width, 40963: height}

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
            namespace = _EXIF_EXTENDED if tag in (42035, 42036) else _EXIF
            desc.set(ns(namespace, _CAPTURE[tag]), value)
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
