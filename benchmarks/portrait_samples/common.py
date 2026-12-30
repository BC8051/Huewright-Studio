"""What both samples need: read and write photos, find faces with the program's own models, lay out labelled sheets."""
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tone_relay.color import as_float, linear_to_lab, srgb_to_linear, to_u16     # noqa: E402
from tone_relay.imaging import load_photo, resize_photo                          # noqa: E402
from tone_relay.portrait_v2 import facemesh                                      # noqa: E402
from tone_relay.retouch import detect_faces                                      # noqa: E402

PHOTOS = {'.jpg', '.jpeg', '.png', '.tif', '.tiff', '.heic', '.raf', '.cr2', '.cr3', '.arw', '.nef', '.rw2', '.dng', '.orf'}
FINDING = 1560          # px of the long side on which faces are looked for: the editor's working frame
FONTS = ('/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc', '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
         '/System/Library/Fonts/PingFang.ttc', 'C:/Windows/Fonts/msjh.ttc')


def read(path):
    """A photo as uint16 sRGB, with its orientation, the way the program reads it."""
    photo = load_photo(Path(path))
    image = getattr(photo, 'image', photo)
    return np.ascontiguousarray(image if image.dtype == np.uint16 else to_u16(image))


def save(path, image, quality=92):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    pixels = image if image.dtype == np.uint8 else np.uint8(np.clip(as_float(image) * 255 + .5, 0, 255))
    Image.fromarray(pixels).save(path, quality=quality, subsampling=0)


def meshes(image, least=0.):
    """The faces of a photo with their 478 points (`facemesh.Face`, in pixels of `image`), the largest first."""
    h, w = image.shape[:2]
    small = resize_photo(image, FINDING)
    out = []
    for row in detect_faces(small):
        row = row.copy()
        row[:14] *= np.tile((w, h), 7).astype(np.float32)
        if min(row[2:4]) < max(least, 16):
            continue
        # The mesh model sees 256 px: a crop of about that size, taken from a frame reduced beforehand, has no aliasing.
        scale = min(1., 400 / max(row[2:4]))
        x0, y0 = np.maximum(0, np.floor(row[:2] - row[2:4])).astype(int)
        x1, y1 = np.minimum((w, h), np.ceil(row[:2] + 2 * row[2:4])).astype(int)
        part = image[y0:y1, x0:x1]
        size = max(1, round((x1 - x0) * scale)), max(1, round((y1 - y0) * scale))
        part = np.uint8(cv2.resize(part, size, interpolation=cv2.INTER_AREA) >> 8)
        sx, sy = size[0] / (x1 - x0), size[1] / (y1 - y0)
        moved = row.copy()
        moved[:14] = (row[:14] - np.tile((x0, y0), 7) * np.array([1, 1, 0, 0] + [1] * 10)) * np.tile((sx, sy), 7)
        face = facemesh.from_detector(part, moved)
        if face is None or face.score < .5:             # (a profile: the line through its two "eyes" is not its roll)
            middle = np.array((moved[0] + .5 * moved[2], moved[1] + .47 * moved[3]), np.float32)
            face = max((facemesh.fit(part, middle, roll, 1.5 * max(moved[2:4])) for roll in (0., -25., 25.)),
                       key=lambda one: -1 if one is None else one.score)
        if face is None or face.score < .5:
            continue
        face.mesh[:, :2] = face.mesh[:, :2] / (sx, sy) + (x0, y0)
        face.mesh[:, 2] /= sx
        face.box = np.concatenate((face.mesh[:, :2].min(0), face.mesh[:, :2].max(0)))
        out.append(face)
    out.sort(key=lambda face: -face.size)
    kept = []
    for face in out:                                                    # (two readings of one head)
        middle = face.box[:2] + face.box[2:]
        if all(np.linalg.norm(middle - o.box[:2] - o.box[2:]) > .6 * o.size for o in kept):
            kept.append(face)
    return kept


def polygon(shape, points, origin=(0, 0), scale=1.):
    """An antialiased 0..1 mask of a polygon given in photo pixels."""
    mask = np.zeros(shape, np.uint8)
    points = (np.asarray(points, np.float64) - origin) * scale
    cv2.fillPoly(mask, [np.round(points * 16).astype(np.int32)], 255, cv2.LINE_AA, 4)
    return mask.astype(np.float32) / 255


def lab(image):
    return linear_to_lab(srgb_to_linear(as_float(image)))


# --- sheets -----------------------------------------------------------------------------------------------------------

def font(size):
    for path in FONTS:
        if Path(path).exists():
            face = ImageFont.truetype(path, size, index=3 if 'NotoSansCJK' in path else 0)      # (3: Traditional Chinese)
            return face
    return ImageFont.load_default(size)


def cut(image, box, size):
    """A window (x0, y0, x1, y1), which may leave the photo, as 8-bit RGB of `size` (width, height)."""
    x0, y0, x1, y1 = box
    sx, sy = size[0] / (x1 - x0), size[1] / (y1 - y0)
    a, b = max(0, int(np.floor(x0))), max(0, int(np.floor(y0)))
    c, d = min(image.shape[1], int(np.ceil(x1))), min(image.shape[0], int(np.ceil(y1)))
    part = as_float(image[b:d, a:c]) if image.dtype != np.uint8 else image[b:d, a:c].astype(np.float32) / 255
    if sx < 1:                              # reduce first: warpAffine alone would alias
        reduced = max(1, round((c - a) * sx)), max(1, round((d - b) * sy))
        part = cv2.resize(part, reduced, interpolation=cv2.INTER_AREA)
        fx, fy = reduced[0] / (c - a), reduced[1] / (d - b)
        move = np.float32(((sx / fx, 0, (a - x0) * sx), (0, sy / fy, (b - y0) * sy)))
    else:
        move = np.float32(((sx, 0, (a - x0 + .5) * sx - .5), (0, sy, (b - y0 + .5) * sy - .5)))
    out = cv2.warpAffine(part, move, size, flags=cv2.INTER_LINEAR if sx < 1 else cv2.INTER_CUBIC,
                         borderMode=cv2.BORDER_CONSTANT, borderValue=(.12, .12, .12))
    return np.uint8(np.clip(out * 255 + .5, 0, 255))


def sheet(rows, title='', notes=(), width=2000, gap=10, back=(24, 24, 26)):
    """`rows`: lists of (8-bit picture, caption). Pictures of one row get one height; captions stand under them."""
    label, small = font(max(20, width // 72)), font(max(17, width // 92))
    head = font(max(26, width // 52))
    pieces, height = [], gap
    if title:
        pieces.append(('title', height))
        height += head.size + 2 * gap
    for row in rows:
        ratio = sum(p.shape[1] / p.shape[0] for p, _ in row)
        tall = (width - gap * (len(row) + 1)) / ratio
        pieces.append((row, height, tall))
        height += round(tall) + label.size + 3 * gap
    text_top = height
    height += sum(small.size + 8 for _ in notes) + (gap if notes else 0)
    out = Image.new('RGB', (width, height), back)
    draw = ImageDraw.Draw(out)
    for piece in pieces:
        if piece[0] == 'title':
            draw.text((gap, piece[1]), title, font=head, fill=(240, 240, 240))
            continue
        row, top, tall = piece
        x = gap
        for picture, caption in row:
            size = max(1, round(tall * picture.shape[1] / picture.shape[0])), round(tall)
            out.paste(Image.fromarray(picture).resize(size, Image.Resampling.LANCZOS), (round(x), top))
            draw.text((round(x) + 2, top + size[1] + 4), caption, font=label, fill=(235, 220, 170))
            x += size[0] + gap
    for i, line in enumerate(notes):
        draw.text((gap, text_top + i * (small.size + 8)), line, font=small, fill=(205, 205, 210))
    return np.asarray(out)
