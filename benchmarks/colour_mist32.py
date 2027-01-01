"""藍柔, 橘柔 and 綠柔 (tone_relay/colour_mist.py): the numbers of docs/studio/COLOUR-MIST-3.2.md that need no photo.

    python benchmarks/colour_mist32.py scenes           # dark parts of made pictures, light beyond white, ring
    python benchmarks/colour_mist32.py halo             # the halo of a lamp by distance
    python benchmarks/colour_mist32.py sizes            # the preview against the file, and parts of a frame
    python benchmarks/colour_mist32.py speed            # against 黑柔擴散 of the same strength

The pictures are those of tests/test_colour_mist32.py. The maker's pictures are not in the repository, nor anything made from them."""
from pathlib import Path
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

import cv2
import numpy as np

import test_colour_mist32 as made
from test_colour_mist32 import FILTERS, IDENTITY, LUMA, NO_LAMPS, SIDE, draw, lamp, lamp_light, light, ring, ringed, veil
from tone_relay import colour_mist, glow2
from tone_relay.imaging import Optics, resize_photo


def scenes():
    print('5th percentile of the light x 1000: without | ' + ' | '.join(FILTERS) + '   lamps beyond white (by area), ring')
    pictures = {**NO_LAMPS, 'lamp': lamp(), 'street': made.street(), 'sunset': made.sunset(), 'landscape': made.landscape()}
    for name, image in pictures.items():
        drawn = image, *(draw(image, optics) for optics in FILTERS.values())
        low = [np.percentile(light(each) @ LUMA, 5) * 1000 for each in drawn]
        print(f'{name:22s}', ' | '.join(f'{value:6.1f}' for value in low), f'   {lamp_light(image)[0]:.4f}  {ring(image):.2f}')


def halo():
    image = lamp(y=366)
    for name, optics in FILTERS.items():
        row = veil(image, optics)[366]
        print(f'{name:7s} light added before the curve x 1000, by the distance in % of the longer side:',
              '  '.join(f'{part}: {np.round(row[400 + round(part * SIDE / 100)] * 1000).astype(int)}' for part in (2, 3.5, 5.5, 7, 11, 18.5, 27.5)))


def sizes():
    full = made.OnePicture.scene(4000)
    small = resize_photo(full, 1560)
    for name, optics in FILTERS.items():
        for with_ring in (optics, ringed(optics)):
            file = draw(full, with_ring)
            part = draw(full, with_ring, region=(903, 411, 2777, 1999))
            reduced = cv2.resize(file.astype(np.float32), small.shape[1::-1], interpolation=cv2.INTER_AREA)
            off = np.abs(reduced - draw(small, with_ring)) / 257
            print(f'{name:7s} ring {with_ring.diffusion_ring:.0f}  preview against file, of 255: mean {off.mean():.3f}, '
                  f'99 % {np.percentile(off, 99):.2f}; values of a part that differ: {int((part != file[411:1999, 903:2777]).sum())}')


def speed():
    for width in (1560, 4243, 6000):
        image = cv2.resize(made.bright_room(), (width, width * 2 // 3), interpolation=cv2.INTER_LINEAR)
        mist = Optics(diffusion_amount=.5, glow_model=2)
        print(f'{width} x {width * 2 // 3}, ms:', end='')
        for name, optics in {'black mist': mist, **FILTERS, 'blue with ring': ringed(FILTERS['blue'])}.items():
            taken = []
            for _ in range(4):
                began = perf_counter()
                draw(image, optics)
                taken.append((perf_counter() - began) * 1000)
            print(f'  {name} {min(taken[1:]):.0f}', end='', flush=True)
        for name, maps in (('black mist', lambda: glow2.fields(image, IDENTITY, mist)),
                           ('blue', lambda: colour_mist.field(image, IDENTITY, ringed(FILTERS['blue'])))):
            began = perf_counter()
            maps()
            print(f'  maps of {name} {(perf_counter() - began) * 1000:.0f}', end='')
        print()


if __name__ == '__main__':
    commands = dict(scenes=scenes, halo=halo, sizes=sizes, speed=speed)
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit(__doc__)
    commands[sys.argv[1]]()
