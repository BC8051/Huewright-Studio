"""Adobe edit metadata for RAW sidecars and editable DNG copies."""
from base64 import b64decode, b64encode
from dataclasses import replace
from errno import EEXIST
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from xml.etree import ElementTree as ET
import zlib

from PIL import Image
import tifffile

from .color import Color, build_cube
from .curves import IDENTITY
from . import frame_change
from .edit_state import EditSettings, decode_state, encode_state, made_by
from .imaging import FULL_NAME_XMP, RAW_EXTS
from .lr_profile import CRS, RDF, _crs, make_look, ns, photo_xmp

STATE_NS = 'https://tonerelay.photo/ns/edits/1.0/'
# 3.1: our settings in a file whose Camera Raw settings belong to another program (Lightroom has edited the photo
# too): the two stand side by side, and neither is read as a change of the other. Earlier versions do not know the
# name and see what they always saw there, the other program's settings.
EDITS = f'{{{STATE_NS}}}Edits'
ET.register_namespace('tr', STATE_NS)
MAX_XMP = 16 * 1024 * 1024
SLIDERS = (
    ('exposure', 'Exposure2012', 1., -5., 5.),
    ('contrast', 'Contrast2012', 100., -1., 1.),
    ('highlights', 'Highlights2012', 100., -1., 1.),
    ('shadows', 'Shadows2012', 100., -1., 1.),
    ('whites', 'Whites2012', 100., -1., 1.),
    ('blacks', 'Blacks2012', 100., -1., 1.),
    ('saturation', 'Saturation', 100., -1., 1.),
    ('vibrance', 'Vibrance', 100., -1., 1.),
)
CURVES = (
    ('rgb', 'ToneCurvePV2012'), ('red', 'ToneCurvePV2012Red'),
    ('green', 'ToneCurvePV2012Green'), ('blue', 'ToneCurvePV2012Blue'),
)


def adobe_look(state, title):
    grade = state.grade
    residual = replace(grade, **{key: 0. for key, *_ in SLIDERS},
                       curves=replace(grade.curves, **{key: IDENTITY for key, _ in CURVES}))
    cube = build_cube(state.match, state.tone / 100., state.chroma / 100., state.skin / 100.,
                      residual, film=state.film)
    return make_look(cube, title)


def _description(root):
    rdf = root if root.tag == ns(RDF, 'RDF') else root.find(ns(RDF, 'RDF'))
    if rdf is None:
        raise ValueError('XMP 找不到 RDF 資料。')
    for desc in rdf.findall(ns(RDF, 'Description')):
        if desc.get(ns(RDF, 'about'), '') == '':
            return desc
    return ET.SubElement(rdf, ns(RDF, 'Description'), {ns(RDF, 'about'): ''})


def _gathered(root):
    """One description with everything the packet says. Adobe writes one, with the plain values as attributes; other
    programs (ExifTool, as soon as it changes a keyword) write one for every namespace, with the values as elements:
    our settings were in such a file and were not found. For reading only."""
    rdf = root if root.tag == ns(RDF, 'RDF') else root.find(ns(RDF, 'RDF'))
    if rdf is None:
        raise ValueError('XMP 找不到 RDF 資料。')
    every = rdf.findall(ns(RDF, 'Description'))
    desc = ET.Element(ns(RDF, 'Description'))
    for one in sorted(every, key=lambda one: one.get(ns(RDF, 'about'), '') != ''):
        for name, value in one.attrib.items():
            desc.attrib.setdefault(name, value)
        for child in one:
            if len(child) or child.attrib:
                desc.append(child)
            else:
                desc.attrib.setdefault(child.tag, (child.text or '').strip())
    return desc


def _curve_points(points):
    """A curve in the steps of Camera Raw: two points within one step are one."""
    return sorted({round(x * 255): round(y * 255) for x, y in points}.items())


def _curve_tag(desc, name, points):
    seq = ET.SubElement(ET.SubElement(desc, _crs(name)), ns(RDF, 'Seq'))
    for x, y in _curve_points(points):
        ET.SubElement(seq, ns(RDF, 'li')).text = f'{x}, {y}'


def editable_packet(state, look, old=None, *, linear=False, path=None):
    """`path`: the photo it lies beside (`edit_state.encode_state`)."""
    root = ET.fromstring(photo_xmp(look, old))
    desc = _description(root)
    if linear:
        for node in desc.iter():
            node.attrib.pop(_crs('CameraProfile'), None)
        desc.attrib.pop(_crs('WhiteBalance'), None)
    for prop, tag, scale, _, _ in SLIDERS:
        desc.set(_crs(tag), f'{getattr(state.grade, prop) * scale:.5g}')
    optics = state.film.apply_optics(state.optics)
    if optics.grain:
        desc.set(_crs('GrainAmount'), str(round(optics.grain * 100)))
        desc.set(_crs('GrainSize'), str(round(optics.grain_size * 100)))
    if optics.vignette:
        desc.set(_crs('PostCropVignetteAmount'), str(-round(optics.vignette * 100)))
    desc.set(_crs('ToneCurveName2012'), 'Custom')
    for field, tag in CURVES:
        _curve_tag(desc, tag, getattr(state.grade.curves, field))
    desc.set(ns(STATE_NS, 'State'), b64encode(encode_state(state, path=path)).decode('ascii'))
    desc.set(ns(STATE_NS, 'Kind'), 'editable')
    return _packet(root)


def rendered_packet(state=None):
    root = ET.Element('{adobe:ns:meta/}xmpmeta')
    rdf = ET.SubElement(root, ns(RDF, 'RDF'))
    desc = ET.SubElement(rdf, ns(RDF, 'Description'), {ns(RDF, 'about'): ''})
    desc.set(_crs('AlreadyApplied'), 'True')
    desc.set(_crs('HasSettings'), 'False')
    desc.set(ns(STATE_NS, 'Kind'), 'rendered')
    if state is not None:
        desc.set(ns(STATE_NS, 'State'), b64encode(encode_state(state)).decode('ascii'))
    return _packet(root)


_NO_XML = re.compile('[^\t\n\r -\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]')


def xml_text(text):
    """`text` without the characters XML has no place for (a vertical tab in a label that was pasted from Word, half a
    character in a file name): one of them, and no program can read the file any more."""
    return _NO_XML.sub('', text)


def _packet(root):
    xml = ET.tostring(root, encoding='utf-8')
    if len(xml) > MAX_XMP:
        raise ValueError('照片設定超出可封裝的 XMP 大小。')
    ET.fromstring(xml)                      # (what cannot be read again must not take the place of a file that can)
    return b'<?xpacket begin="\xef\xbb\xbf" id="W5M0MpCehiHzreSzNTczkc9d"?>\n' + xml + b'\n<?xpacket end="w"?>'


def _native_grade(desc, grade):
    values = {}
    for prop, tag, scale, low, high in SLIDERS:
        value = desc.get(_crs(tag))
        # (Our own value, rounded as editable_packet writes it, is that value: it is no change made elsewhere.)
        if value is not None and value != f'{getattr(grade, prop) * scale:.5g}':
            try:
                number = float(value) / scale
                # (3.1: nor is the same value in whole steps, as Lightroom writes a file it has read again)
                if low <= number <= high and abs(number - getattr(grade, prop)) > .00501:
                    values[prop] = number
            except ValueError:
                continue
    curves = {}
    for field, tag in CURVES:
        seq = desc.find(f'{_crs(tag)}/{ns(RDF, "Seq")}')
        if seq is None:
            continue
        try:
            knots = tuple(tuple(int(v.strip()) / 255. for v in point.text.split(','))
                          for point in seq.findall(ns(RDF, 'li')))
            valid = (2 <= len(knots) <= 24 and all(len(p) == 2 and all(0 <= v <= 1 for v in p) for p in knots)
                     and all(q[0] > p[0] for p, q in zip(knots, knots[1:])))
            if valid:
                original = tuple((x / 255., y / 255.) for x, y in _curve_points(getattr(grade.curves, field)))
                if knots != original:
                    curves[field] = knots
        except (AttributeError, ValueError):
            continue
    return replace(grade, **values, curves=replace(grade.curves, **curves))


def read_packet(packet, notes=None, own=False, source=None):
    """`notes`, when given, collects what a newer version put into these settings (edit_state.FEATURES). `own`: only
    settings that Huewright itself stored in the packet (None for a packet that has Adobe's values alone).
    `source`: the photo they are for (edit_state.decode_state)."""
    if not packet or len(packet) > MAX_XMP:
        return None
    raw = packet.encode('utf-8') if isinstance(packet, str) else bytes(packet)
    return read_description(_gathered(ET.fromstring(raw.strip(b'\x00 \t\r\n'))), notes, own, source)


def read_description(desc, notes=None, own=False, source=None):
    """As read_packet, of a packet that was gathered into one description."""
    saved = desc.get(ns(STATE_NS, 'State'))
    if not saved and desc.get(EDITS):
        return decode_state(b64decode(desc.get(EDITS), validate=True), notes, source)
    if desc.get(ns(STATE_NS, 'Kind')) == 'rendered' or desc.get(_crs('AlreadyApplied'), '').lower() == 'true':
        return None
    if own and not saved:
        return None
    record = b64decode(saved, validate=True) if saved else None
    original = decode_state(record, notes, source) if saved else EditSettings()
    updated = _native_grade(desc, original.grade)
    if not saved and updated == Color():
        return None
    state = replace(original, grade=updated)
    if saved and source is not None and updated != original.grade and (made := made_by(record)) < frame_change.VERSION:
        # (Our record of an unedited photo, and another program's changes beside it: together they are edits of that version.
        # Settings of Adobe's programs alone are none of ours, and their pictures have the lens corrected.)
        state = frame_change.keep_lens(state, source, made)
    return state


def _sidecar_path(source):
    lower = source.with_suffix('.xmp')
    upper = source.with_suffix('.XMP')
    return upper if not lower.exists() and upper.is_file() else lower


# What reading an XMP that is damaged, or of a form nobody foresaw, can raise.
UNREADABLE = (AttributeError, KeyError, OSError, OverflowError, RecursionError, TypeError, ValueError, ET.ParseError, zlib.error)


def sidecar_path(source):
    """The .xmp beside a RAW file (the one that is there, .xmp or .XMP)."""
    return _sidecar_path(Path(source))


def packet_settings(packet, source=None):
    """The settings in an XMP packet, or None when it has none that can be read (for a kept earlier version of the
    file beside the photo `source`)."""
    try:
        return read_packet(packet, source=source)
    except (AttributeError, KeyError, OverflowError, TypeError, ValueError, ET.ParseError, zlib.error):
        return None


def later_sidecar_settings(source, stored_at):
    """Huewright's own settings in the .xmp beside a RAW file, when that file was written after `stored_at` (ns since
    the epoch: when the catalog's settings for the photo were stored); else None. 3.0 (owner, 2026-12-26): settings
    saved on another computer are said, as Lightroom marks metadata that was changed outside; the catalog's were
    shown without a word."""
    source = Path(source)
    try:
        if stored_at is None or not is_camera_raw(source):
            return None
        sidecar = _sidecar_path(source)
        if sidecar.stat().st_mtime_ns <= stored_at + 2_000_000_000:        # (two seconds: the clocks of file systems)
            return None
        return read_packet(sidecar.read_bytes(), own=True, source=source)
    except (AttributeError, KeyError, OSError, OverflowError, TypeError, ValueError, ET.ParseError, zlib.error):
        return None


def read_photo_settings(source, notes=None, beside=True):
    """The settings a photo brings along: the .xmp beside a RAW file, the XMP inside a DNG, TIFF or JPEG. `notes` as
    for read_packet: such settings are how the edits of a newer version arrive (each version has its own catalog),
    and until 3.0 they were opened without a word, the unknown parts dropped and written over by the next save.
    `beside`: False leaves out what Huewright itself has stored in a file beside the photo."""
    from .sidecar import find
    source = Path(source)
    try:
        there = find(source)                    # (3.1: beside any photo; until then beside a camera RAW)
        if there is not None and there.contents.state is not None:
            if beside:
                if notes is not None:
                    notes.update(there.contents.newer)
                return there.contents.state
        elif is_camera_raw(source):
            return None if there is None else read_packet(there.packet, notes, source=source)
    except UNREADABLE:
        if is_camera_raw(source):
            return None
    return embedded_settings(source, notes)


def is_camera_raw(source):
    """A RAW file whose settings Adobe's programs keep in the .xmp beside it, NAME.xmp (in a DNG they are inside; an .ORI
    they do not open, and NAME.xmp is that of the .ORF)."""
    return Path(source).suffix.lower() in RAW_EXTS - FULL_NAME_XMP


def embedded_settings(source, notes=None):
    """The settings in the XMP inside a DNG, TIFF, JPEG or another picture that is no camera RAW; else None."""
    source = Path(source)
    try:
        if source.suffix.lower() in RAW_EXTS - {'.dng'}:
            return None
        if source.suffix.lower() in ('.dng', '.tif', '.tiff'):
            with tifffile.TiffFile(source) as tf:
                tag = tf.pages[0].tags.get(700)
                packet = tag.value if tag is not None and tag.count <= MAX_XMP else None
        else:
            with Image.open(source) as photo:
                packet = photo.info.get('xmp') or photo.info.get('XML:com.adobe.xmp')
        return read_packet(packet, notes, source=source)
    except UNREADABLE:
        return None


def move_new(stage, target):
    """Move a finished file to its place in one step, never over a file that is there (FileExistsError).

    Until 2.8 an empty file was made at the place first and then replaced: a program that ended in between left
    empty files under the names of the export (seen with kill -9), which also refused the next export."""
    try:
        if os.name == 'nt':
            os.rename(stage, target)        # (Windows does not rename over a file)
            return
        os.link(stage, target)
    except FileExistsError as error:        # (Windows words it in its own language: the window looks for this text)
        raise FileExistsError(EEXIST, 'File exists', str(target)) from error
    except OSError:
        if os.name == 'nt':
            raise
        # no hard links there (exFAT, some network drives): as before
        with target.open('xb'):
            pass
        try:
            os.replace(stage, target)
        except OSError:
            target.unlink(missing_ok=True)
            raise
    else:
        os.unlink(stage)


def save_raw_sidecar(source, state, history=None, mark=None):
    """The settings of a RAW file as those of Camera Raw in the .xmp beside it, in place of the ones that are there:
    the command of the user. (What is saved on its own, sidecar.write, leaves another program's settings.) `mark`:
    the photo's rating, label and flag; None leaves what the file says of them.

    `history` (xmp_history.XmpHistory) keeps the .xmp that is replaced, and takes in the .bak files earlier
    versions left beside it. Without one, or when it cannot keep the file, a .bak is written as before: an .xmp is
    never replaced without a copy of what it was."""
    from . import sidecar
    source = Path(source)
    if not is_camera_raw(source):
        raise ValueError('外部 XMP 適用於相機 RAW。DNG 或一般照片可匯出可續編 DNG。')
    there = sidecar.find(source)
    target, old = (sidecar.new_place(source), None) if there is None else (there.file, there.packet)
    if there is not None and there.contents.damaged:
        raise ValueError(f'「{target.name}」已損壞，無法合併，所以沒有覆寫。請把它移走或刪除，再儲存一次。')
    packet = sidecar.packet_for(source, state, mark, old)
    if old == packet:
        return target
    if old is not None:
        if target.read_bytes() != old:
            raise ValueError('XMP 在儲存時已被其他程式更新。請重新讀取後再試。')
        kept = False
        if history is not None:
            try:
                history.add(target, old, target.stat().st_mtime_ns)
                kept = True
                history.take_in(target)
            except (OSError, sqlite3.Error):
                pass
        if not kept:
            with tempfile.NamedTemporaryFile(prefix=target.name + '.', suffix='.bak', dir=target.parent,
                                             delete=False) as backup:
                backup.write(old)
    sidecar.put(target, packet, old, like=source)
    return target
