"""Adobe Camera Raw color-table serialization and XMP integration."""
from dataclasses import dataclass
from hashlib import md5
import struct
from xml.etree import ElementTree as ET
import zlib

import numpy as np

CRS = 'http://ns.adobe.com/camera-raw-settings/1.0/'
RDF = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'
XMP = 'adobe:ns:meta/'
XML = 'http://www.w3.org/XML/1998/namespace'
ALPHABET = ('0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ'
            '.-:+=^!/*?' + chr(96) + "'|()[]{}@%$#")
for prefix, uri in [('x', XMP), ('rdf', RDF), ('crs', CRS), ('dc', 'http://purl.org/dc/elements/1.1/'),
                    ('xmp', 'http://ns.adobe.com/xap/1.0/'), ('tiff', 'http://ns.adobe.com/tiff/1.0/')]:
    ET.register_namespace(prefix, uri)

def ns(uri, key):
    return f'{{{uri}}}{key}'

def _crs(key):
    return ns(CRS, key)

def _adobe85(data):
    characters = []
    for offset in range(0, len(data), 4):
        block = data[offset:offset + 4]
        value = int.from_bytes(block, 'little')
        for _ in range(len(block) + 1):
            value, digit = divmod(value, 85)
            characters.append(ALPHABET[digit])
    return ''.join(characters)

def _cube_blob(cube):
    n = cube.shape[0]
    if cube.shape != (n, n, n, 3) or not 2 <= n <= 64 or not np.isfinite(cube).all():
        raise ValueError('Adobe 描述檔需要每邊 2 到 64 個取樣點的 RGB 色表。')
    ramp = ((np.arange(n) * 65535 + (n - 1) // 2) // (n - 1)).astype(np.int32)
    identity = np.stack(np.meshgrid(ramp, ramp, ramp, indexing='ij'), axis=-1)
    samples = np.rint(cube.clip(0, 1) * 65535).astype(np.int32)
    deltas = ((samples - identity) & 0xffff).astype('<u2')
    # RGB-table type, payload version, dimensionality, number of grid divisions.
    header = struct.pack('<4I', 1, 1, 3, n)
    # sRGB primaries/transfer function, extend gamut, profile amount range.
    footer = struct.pack('<3I2d', 0, 1, 1, 0.0, 2.0)
    return header + deltas.tobytes(order='C') + footer

@dataclass(frozen=True)
class Look:
    title: str
    uuid: str
    fingerprint: str
    data: str

def make_look(cube, title):
    binary = _cube_blob(cube)
    title = f'ToneRelay · {title}'
    return Look(title, md5(title.encode() + binary, usedforsecurity=False).hexdigest().upper(),
                md5(binary, usedforsecurity=False).hexdigest().upper(),
                _adobe85(struct.pack('<I', len(binary)) + zlib.compress(binary, 8)))

def _new_tree():
    root = ET.Element(ns(XMP, 'xmpmeta'))
    return root, ET.SubElement(root, ns(RDF, 'RDF'))

def _set(element, **values):
    for key, value in values.items():
        element.set(_crs(key), str(value))

def _localized(node, key, text):
    alt = ET.SubElement(ET.SubElement(node, _crs(key)), ns(RDF, 'Alt'))
    ET.SubElement(alt, ns(RDF, 'li'), {ns(XML, 'lang'): 'x-default'}).text = text

def _identity_curve(node):
    seq = ET.SubElement(ET.SubElement(node, _crs('ToneCurvePV2012')), ns(RDF, 'Seq'))
    for point in ('0, 0', '255, 255'):
        ET.SubElement(seq, ns(RDF, 'li')).text = point

def creative_profile(look):
    root, rdf = _new_tree()
    desc = ET.SubElement(rdf, ns(RDF, 'Description'), {ns(RDF, 'about'): ''})
    _set(desc, PresetType='Look', UUID=look.uuid, Cluster='', SupportsAmount='True',
         SupportsColor='True', SupportsMonochrome='False', SupportsHighDynamicRange='False',
         SupportsNormalDynamicRange='True', SupportsSceneReferred='True', SupportsOutputReferred='False',
         CameraModelRestriction='', ShowInPresets='False', Version='15.0', ProcessVersion='11.0',
         ConvertToGrayscale='False', CameraProfile='Adobe Standard', RGBTable=look.fingerprint,
         HasSettings='True')
    desc.set(_crs(f'Table_{look.fingerprint}'), look.data)
    _localized(desc, 'Name', look.title)
    _localized(desc, 'ShortName', look.title)
    _localized(desc, 'SortName', look.title)
    _localized(desc, 'Group', 'ToneRelay')
    _identity_curve(desc)
    return ET.tostring(root, encoding='utf-8', xml_declaration=True)

def _photo_xmp_tree(old):
    if old:
        try:
            root = ET.fromstring(old.strip(b'\x00 \n\r\t'))
        except ET.ParseError as exc:
            raise ValueError('來源 DNG 的 XMP 無法解析。請由原軟體另存一份乾淨的 DNG。') from exc
        rdf = root if root.tag == ns(RDF, 'RDF') else root.find(ns(RDF, 'RDF'))
        if rdf is None:
            raise ValueError('來源 DNG 的 XMP 沒有 RDF 資料。')
        if rdf is root:
            root = ET.Element(ns(XMP, 'xmpmeta'))
            root.append(rdf)
    else:
        root, rdf = _new_tree()
    descriptions = rdf.findall(ns(RDF, 'Description'))
    for desc in descriptions:
        for key in list(desc.attrib):
            if key.startswith('{' + CRS + '}'):
                del desc.attrib[key]
        for child in list(desc):
            if child.tag.startswith('{' + CRS + '}'):
                desc.remove(child)
    desc = next((e for e in descriptions if e.get(ns(RDF, 'about'), '') == ''), None)
    if desc is None:
        desc = ET.SubElement(rdf, ns(RDF, 'Description'), {ns(RDF, 'about'): ''})
    return root, desc

def photo_xmp(look, old=None):
    root, desc = _photo_xmp_tree(old)
    _set(desc, Version='15.0', ProcessVersion='11.0', HasSettings='True', AlreadyApplied='False',
         CameraProfile='Adobe Standard', WhiteBalance='As Shot', ConvertToGrayscale='False')
    desc.set(_crs(f'Table_{look.fingerprint}'), look.data)
    node = ET.SubElement(ET.SubElement(desc, _crs('Look')), ns(RDF, 'Description'))
    _set(node, Name=look.title, Amount='1', UUID=look.uuid, SupportsAmount='true',
         SupportsMonochrome='false', SupportsOutputReferred='false')
    _localized(node, 'Group', 'ToneRelay')
    params = ET.SubElement(ET.SubElement(node, _crs('Parameters')), ns(RDF, 'Description'))
    _set(params, Version='15.0', ProcessVersion='11.0', ConvertToGrayscale='False',
         CameraProfile='Adobe Standard', RGBTable=look.fingerprint)
    _identity_curve(params)
    xml = ET.tostring(root, encoding='utf-8')
    return b'<?xpacket begin="\xef\xbb\xbf" id="W5M0MpCehiHzreSzNTczkc9d"?>\n' + xml + b'\n<?xpacket end="w"?>'
