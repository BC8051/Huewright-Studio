"""What a RAW file itself says about its exposure.

A camera does not always expose the sensor for the picture it shows: Fujifilm's dynamic-range modes (DR200, DR400)
expose one and two stops less and lift the tones afterwards, and every model keeps some headroom of its own. A
RAF says by how much in its own directory (tag 0x9650, 'raw exposure bias': -0.72 EV at DR100 on the X-T5, -1.72
at DR200). The 'scene' look of `raw_develop` lifts the frame by that before its curve, so that the same scene
comes out at the same brightness whatever the camera's JPEG settings were."""
import struct

_RAF = b'FUJIFILMCCD-RAW'
_BIAS = 0x9650
LIMIT = 4.          # stops: a larger bias than any camera writes is taken as unreadable


def raf_directory(path):
    """The entries of a RAF's own directory as {tag: bytes}; empty for any other or a damaged file."""
    try:
        with open(path, 'rb') as file:
            head = file.read(100)
            if len(head) < 100 or head[:len(_RAF)] != _RAF:
                return {}
            offset, length = struct.unpack('>2I', head[92:100])
            if not 100 <= offset or not 4 <= length <= 1 << 20:
                return {}
            file.seek(offset)
            data = file.read(length)
    except OSError:
        return {}
    if len(data) < 4:
        return {}
    entries, at, count = {}, 4, struct.unpack('>I', data[:4])[0]
    for _ in range(min(count, 4096)):
        if at + 4 > len(data):
            break
        tag, size = struct.unpack('>2H', data[at:at + 4])
        entries.setdefault(tag, data[at + 4:at + 4 + size])
        at += 4 + size
    return entries


def lift(path):
    """Stops by which the file's data lie below the camera's intended rendering (0.72 for an X-T5 at DR100), or
    None when the file does not say."""
    value = raf_directory(path).get(_BIAS) if path is not None else None
    if value is None or len(value) != 4:
        return None
    above, below = struct.unpack('>2h', value)
    if below <= 0:
        return None
    stops = -above / below
    return stops if abs(stops) <= LIMIT else None
