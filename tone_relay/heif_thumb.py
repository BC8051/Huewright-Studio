"""Studio 2.4 beta.3: fast thumbnails for camera HEIF/HIF files without decoding the full HEVC frame.

Camera HIF files (Sony, FUJIFILM, Canon) usually carry small previews next to the main picture: a JPEG
thumbnail item referenced with `thmb`, and/or a JPEG thumbnail inside the EXIF block (IFD1). The libheif
build shipped with Studio cannot decode JPEG items, and some cameras' HEVC thumbnails are rejected for a
size mismatch, so the grid used to fall back to a full 12-40 MP HEVC decode for every HIF. This module
reads just those embedded JPEG bytes by walking the HEIF boxes (ISO/IEC 23008-12 / 14496-12).

Read-only, bounded: only the `meta` box and the selected byte ranges are read. Anything unexpected returns
no candidates and the caller uses the verified decoder.
"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
import struct

from PIL import Image

MAX_META = 4 << 20          # a camera meta box is a few kB; refuse anything absurd
MAX_JPEG = 8 << 20


def _boxes(data, start=0, end=None):
    end = len(data) if end is None else end
    pos = start
    while pos + 8 <= end:
        size, kind = struct.unpack_from('>I4s', data, pos)
        header = 8
        if size == 1:
            if pos + 16 > end:
                return
            size = struct.unpack_from('>Q', data, pos + 8)[0]
            header = 16
        elif size == 0:
            size = end - pos
        if size < header or pos + size > end:
            return
        yield kind.decode('latin-1'), pos + header, pos + size
        pos += size


def _uint(data, pos, size):
    if size == 0:
        return 0, pos
    if size == 1:
        return data[pos], pos + 1
    if size == 2:
        return struct.unpack_from('>H', data, pos)[0], pos + 2
    if size == 4:
        return struct.unpack_from('>I', data, pos)[0], pos + 4
    if size == 8:
        return struct.unpack_from('>Q', data, pos)[0], pos + 8
    raise ValueError(size)


def _read_meta(file):
    file.seek(0, 2)
    length = file.tell()
    pos = 0
    while pos + 8 <= length:
        file.seek(pos)
        header = file.read(16)
        if len(header) < 8:
            return None
        size, kind = struct.unpack_from('>I4s', header)
        start = 8
        if size == 1:
            size = struct.unpack_from('>Q', header, 8)[0]
            start = 16
        elif size == 0:
            size = length - pos
        if size < start:
            return None
        if kind == b'meta':
            if size > MAX_META:
                return None
            file.seek(pos)
            return file.read(size), start
        pos += size
    return None


def parse(path):
    """The HEIF item table: primary id, item types, thumbnail refs, locations and transforms."""
    with Path(path).open('rb') as file:
        found = _read_meta(file)
    if found is None:
        return None
    meta, header = found
    body = header + 4                       # FullBox version/flags
    info = {'primary': None, 'types': {}, 'thmb': {}, 'cdsc': {}, 'iloc': {}, 'idat': None,
            'props': [], 'assoc': {}}
    for kind, start, end in _boxes(meta, body):
        version = meta[start] if start < end else 0
        flags = int.from_bytes(meta[start + 1:start + 4], 'big') if start + 4 <= end else 0
        p = start + 4
        if kind == 'pitm':
            info['primary'] = _uint(meta, p, 2 if version == 0 else 4)[0]
        elif kind == 'iinf':
            p = p + (2 if version == 0 else 4)
            for child, cs, ce in _boxes(meta, p, end):
                if child != 'infe' or meta[cs] < 2:
                    continue
                q = cs + 4
                item, q = _uint(meta, q, 2 if meta[cs] == 2 else 4)
                q += 2                                    # protection index
                info['types'][item] = meta[q:q + 4].decode('latin-1')
        elif kind == 'iref':
            size = 2 if version == 0 else 4
            for child, cs, ce in _boxes(meta, p, end):
                source, q = _uint(meta, cs, size)
                count, q = _uint(meta, q, 2)
                targets = []
                for _ in range(count):
                    target, q = _uint(meta, q, size)
                    targets.append(target)
                if child in ('thmb', 'cdsc'):
                    info[child][source] = targets
        elif kind == 'iloc':
            offset_size, length_size = meta[p] >> 4, meta[p] & 15
            base_size = meta[p + 1] >> 4
            index_size = meta[p + 1] & 15 if version in (1, 2) else 0
            p += 2
            count, p = _uint(meta, p, 2 if version < 2 else 4)
            for _ in range(count):
                item, p = _uint(meta, p, 2 if version < 2 else 4)
                method = 0
                if version in (1, 2):
                    method = _uint(meta, p, 2)[0] & 15
                    p += 2
                p += 2                                    # data reference index
                base, p = _uint(meta, p, base_size)
                extents_n, p = _uint(meta, p, 2)
                extents = []
                for _ in range(extents_n):
                    if index_size:
                        p += index_size
                    off, p = _uint(meta, p, offset_size)
                    ln, p = _uint(meta, p, length_size)
                    extents.append((base + off, ln))
                info['iloc'][item] = (method, extents)
        elif kind == 'idat':
            info['idat'] = meta[start:end]
        elif kind == 'iprp':
            for child, cs, ce in _boxes(meta, start, end):
                if child == 'ipco':
                    info['props'] = [(k, meta[s:e]) for k, s, e in _boxes(meta, cs, ce)]
                elif child == 'ipma':
                    v = meta[cs]
                    f = int.from_bytes(meta[cs + 1:cs + 4], 'big')
                    q = cs + 4
                    entries, q = _uint(meta, q, 4)
                    for _ in range(entries):
                        item, q = _uint(meta, q, 2 if v < 1 else 4)
                        n = meta[q]
                        q += 1
                        indices = []
                        for _ in range(n):
                            if f & 1:
                                value, q = _uint(meta, q, 2)
                                indices.append(value & 0x7FFF)
                            else:
                                indices.append(meta[q] & 0x7F)
                                q += 1
                        info['assoc'][item] = indices
        del flags
    return info


def _item_bytes(path, info, item, limit=MAX_JPEG):
    method, extents = info['iloc'].get(item, (None, ()))
    total = sum(length for _, length in extents)
    if not extents or total <= 0 or total > limit:
        return None
    if method == 1:
        idat = info['idat'] or b''
        return b''.join(idat[o:o + n] for o, n in extents)
    if method != 0:
        return None
    parts = []
    with Path(path).open('rb') as file:
        for offset, length in extents:
            file.seek(offset)
            parts.append(file.read(length))
    data = b''.join(parts)
    return data if len(data) == total else None


def transforms(info, item):
    """The item's transformative properties in order: ('irot', anticlockwise quarter turns) / ('imir', axis)."""
    ops = []
    for index in info['assoc'].get(item, ()):
        if 1 <= index <= len(info['props']):
            kind, payload = info['props'][index - 1]
            if kind == 'irot' and payload:
                ops.append(('irot', payload[0] & 3))
            elif kind == 'imir' and payload:
                ops.append(('imir', payload[0] & 1))
    return ops


def apply_transforms(image, ops):
    for kind, value in ops:
        if kind == 'irot' and value:
            image = image.rotate(90 * value, expand=True)          # PIL: positive angle is anticlockwise
        elif kind == 'imir':
            # axis 0: mirror about a vertical axis (left-right); axis 1: about a horizontal axis.
            image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT if value == 0 else Image.Transpose.FLIP_TOP_BOTTOM)
    return image


def _exif_thumbnail(data):
    if len(data) < 12:
        return None
    skip = struct.unpack_from('>I', data, 0)[0]
    tiff = data[4 + skip:]
    if tiff[:2] not in (b'II', b'MM'):
        start = tiff.find(b'II*\x00')
        start = start if start >= 0 else tiff.find(b'MM\x00*')
        if start < 0:
            return None
        tiff = tiff[start:]
    order = '<' if tiff[:2] == b'II' else '>'
    try:
        ifd0 = struct.unpack_from(order + 'I', tiff, 4)[0]
        count = struct.unpack_from(order + 'H', tiff, ifd0)[0]
        ifd1 = struct.unpack_from(order + 'I', tiff, ifd0 + 2 + 12 * count)[0]
        if not ifd1:
            return None
        count = struct.unpack_from(order + 'H', tiff, ifd1)[0]
        offset = length = None
        for i in range(count):
            tag, _, _, value = struct.unpack_from(order + 'HHII', tiff, ifd1 + 2 + 12 * i)
            if tag == 0x0201:
                offset = value
            elif tag == 0x0202:
                length = value
        if offset and length and offset + length <= len(tiff) and length <= MAX_JPEG:
            return tiff[offset:offset + length]
    except struct.error:
        return None
    return None


def jpeg_thumbnail(path, primary_size):
    """The largest embedded JPEG preview, oriented like the primary picture, as a PIL RGB image, or None.

    `primary_size` is the primary picture's displayed (transformed) size, used to reject a preview whose
    orientation or aspect does not match."""
    info = parse(path)
    if info is None or info['primary'] is None:
        return None
    primary = info['primary']
    candidates = []
    for source, targets in info['thmb'].items():
        if primary in targets and info['types'].get(source) == 'jpeg':
            data = _item_bytes(path, info, source)
            if data:
                candidates.append((data, transforms(info, source)))
    for source, targets in info['cdsc'].items():
        if primary in targets and info['types'].get(source) == 'Exif':
            data = _item_bytes(path, info, source, 1 << 20)
            jpeg = _exif_thumbnail(data) if data else None
            if jpeg:
                candidates.append((jpeg, None))
    best = None
    pw, ph = primary_size
    for data, own in candidates:
        try:
            image = Image.open(BytesIO(data))
            image.load()
        except (OSError, ValueError, SyntaxError):
            continue
        image = apply_transforms(image.convert('RGB'), own if own else transforms(info, primary))
        w, h = image.size
        # Same orientation and close aspect (thumbnails may be letterboxed by a few percent).
        if (w >= h) != (pw >= ph) or abs(w / h - pw / ph) > 0.12 * (pw / ph):
            continue
        # Remove letterbox bars (e.g. a 3:2 picture inside a 160x120 thumbnail) by cropping to the primary's aspect.
        aspect = pw / ph
        if w / h > aspect * 1.01:
            keep = round(h * aspect)
            image = image.crop(((w - keep) // 2, 0, (w - keep) // 2 + keep, h))
        elif w / h < aspect / 1.01:
            keep = round(w / aspect)
            image = image.crop((0, (h - keep) // 2, w, (h - keep) // 2 + keep))
        if best is None or image.size[0] * image.size[1] > best.size[0] * best.size[1]:
            best = image
    return best
