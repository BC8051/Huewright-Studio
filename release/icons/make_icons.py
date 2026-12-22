"""Render the committed icon files from the two SVG drawings. Needs CairoSVG and Pillow (not runtime dependencies).

    python release/icons/make_icons.py

huewright.svg is the icon; huewright-small.svg is redrawn for 16-32 px. macOS files keep the margin of Apple's icon
grid; Windows and in-app files are cropped to the tile, as those places add their own space.
"""
from io import BytesIO
from pathlib import Path
import struct

import cairosvg
from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def render(size, *, crop):
    drawing = (HERE / ('huewright-small.svg' if size <= 32 else 'huewright.svg')).read_text(encoding='utf-8')
    if crop:
        drawing = drawing.replace('viewBox="0 0 1024 1024"', 'viewBox="84 84 856 856"')
    large = cairosvg.svg2png(bytestring=drawing.encode(), output_width=size * 4, output_height=size * 4)
    image = Image.open(BytesIO(large)).convert('RGBA').resize((size, size), Image.Resampling.LANCZOS)
    stream = BytesIO()
    image.save(stream, 'PNG', optimize=True)
    return stream.getvalue()


def icns(path):
    kinds = (('icp4', 16), ('icp5', 32), ('ic11', 32), ('ic12', 64), ('ic07', 128), ('ic13', 256), ('ic08', 256),
             ('ic14', 512), ('ic09', 512), ('ic10', 1024))
    data = b''
    for kind, size in kinds:
        image = render(size, crop=False)
        data += kind.encode() + struct.pack('>I', len(image) + 8) + image
    path.write_bytes(b'icns' + struct.pack('>I', len(data) + 8) + data)


def ico(path):
    sizes = (16, 20, 24, 32, 40, 48, 64, 128, 256)
    images = [render(size, crop=True) for size in sizes]
    offset = 6 + 16 * len(sizes)
    table = struct.pack('<3H', 0, 1, len(sizes))
    for size, image in zip(sizes, images):
        table += struct.pack('<4B2H2I', size % 256, size % 256, 0, 0, 1, 32, len(image), offset)
        offset += len(image)
    path.write_bytes(table + b''.join(images))


if __name__ == '__main__':
    icns(HERE / 'Huewright.icns')
    ico(HERE / 'Huewright.ico')
    for size in (16, 24, 32, 512):
        (ROOT / f'tone_relay/assets/huewright-{size}.png').write_bytes(render(size, crop=True))
