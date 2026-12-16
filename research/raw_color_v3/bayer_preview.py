"""Synthetic Bayer preview/full parity probe for the FP32 RAW route.

A known linear RGB scene is mosaicked for all four Bayer phases, developed at
native size and at a preview side, and the preview is compared with the native
result reduced by the same INTER_AREA resize the app uses.  Metrics use the
16-bit display mapping (display_rgb) like benchmarks/raw22.py, plus scene-linear
RMSE.  The scene is built only from images bundled with scikit-image, so no
fixture download is needed.  This isolates preview geometry; it says nothing
about camera colour accuracy.
"""
from argparse import ArgumentParser
from pathlib import Path
from time import perf_counter
import platform
import subprocess
from types import SimpleNamespace
from unittest import mock
import json

import cv2
import numpy as np

from tone_relay.raw_engine import RawOptions, Sensor, _fp32_scene, display_rgb

PHASES = {'RGGB': [[0, 1], [1, 2]], 'BGGR': [[2, 1], [1, 0]],
          'GRBG': [[1, 0], [2, 1]], 'GBRG': [[1, 2], [0, 1]]}
BLACK, WHITE = 512., 16383.


def scene(width, height, seed=7):
    """Tile bundled natural photographs at native scale plus hard synthetic edges."""
    from skimage import data

    tiles = [data.astronaut(), data.coffee(), data.chelsea(), data.rocket(),
             data.immunohistochemistry(), data.colorwheel(), data.retina()[400:912, 400:912]]
    canvas = np.zeros((height, width, 3), np.float32)
    rng = np.random.default_rng(seed)
    y = 0
    index = 0
    while y < height:
        x, row = 0, 0
        while x < width:
            tile = tiles[index % len(tiles)].astype(np.float32) / 255.
            index += 1
            h, w = min(tile.shape[0], height - y), min(tile.shape[1], width - x)
            canvas[y:y + h, x:x + w] = tile[:h, :w]
            x += w
            row = max(row, h)
        y += row
    linear = canvas**2.2
    # Thin coloured lines and a slanted edge at one-pixel scale stress phase registration.
    for k in range(0, width, 97):
        color = rng.uniform(.05, .9, 3).astype(np.float32)
        cv2.line(linear, (k, 0), (k + height // 3, height - 1), color.tolist(), 1, cv2.LINE_AA)
    return np.clip(linear * .8, 0, 1)


def mosaic(linear, layout, gains):
    classes = np.asarray(layout)[np.arange(linear.shape[0])[:, None] % 2, np.arange(linear.shape[1])[None, :] % 2]
    counts = np.take_along_axis(linear, classes[..., None], -1)[..., 0] / np.asarray(gains, np.float32)[classes]
    return np.rint(BLACK + counts * (WHITE - BLACK)).clip(0, WHITE).astype(np.uint16)


def metrics(preview, full):
    wanted = cv2.resize(full, preview.shape[:2][::-1], interpolation=cv2.INTER_AREA)
    lin = float(np.sqrt(np.mean((preview - wanted)**2)))
    a, b = display_rgb(SimpleNamespace(rgb=preview)), display_rgb(SimpleNamespace(rgb=wanted))
    delta = a.astype(np.float32) - b.astype(np.float32)
    rmse = float(np.sqrt(np.mean(delta**2)) / 65535)
    return {'PSNR_display_dB': round(-20 * np.log10(rmse), 3) if rmse else None,
            'P95_abs_u16': round(float(np.quantile(np.abs(delta), .95)), 2),
            'RMSE_linear': round(lin, 6)}


def run(width, height, side, method):
    linear = scene(width, height)
    gains = (2.1, 1., 1.6)
    options = RawOptions('fp32', method, .85, .1, 0.)
    rows = []
    for name, layout in PHASES.items():
        data = mosaic(linear, layout, gains)
        original = data.copy()
        raw = SimpleNamespace(raw_image_visible=data, sizes=SimpleNamespace(pixel_aspect=1.))
        sensor = Sensor('DNG', 'Bayer', (width, height), np.asarray(layout, np.intp), 'RGBG',
                        (BLACK,) * 4, (WHITE,) * 4, (*gains, 1.), (True,) * 4, 100., 0)
        with mock.patch('tone_relay.raw_engine.camera_matrix', return_value=np.eye(3, dtype=np.float32)):
            start = perf_counter()
            full = _fp32_scene(raw, sensor, options, None, None).rgb
            full_s = perf_counter() - start
            start = perf_counter()
            preview = _fp32_scene(raw, sensor, options, side, None).rgb
            preview_s = perf_counter() - start
        assert np.array_equal(data, original), 'mosaic changed'
        row = {'phase': name, 'preview_shape': list(preview.shape), 'preview_s': round(preview_s, 3),
               'full_s': round(full_s, 3), **metrics(preview, full)}
        rows.append(row)
        print(json.dumps(row), flush=True)
    return rows


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--width', type=int, default=2400)
    parser.add_argument('--height', type=int, default=1600)
    parser.add_argument('--side', type=int, default=330)
    parser.add_argument('--method', default='edge', choices=('edge', 'linear'))
    parser.add_argument('--report', type=Path, help='New JSON file for the records')
    args = parser.parse_args()
    if args.report and args.report.exists():
        parser.error('--report must be a new file')
    rows = run(args.width, args.height, args.side, args.method)
    if args.report:
        engine = subprocess.run(['git', 'hash-object', 'tone_relay/raw_engine.py'], capture_output=True, text=True).stdout.strip()
        head = subprocess.run(['git', 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
        data = {'head': head, 'raw_engine_blob': engine, 'platform': platform.platform(), 'opencv': cv2.__version__,
                'numpy': np.__version__, 'size': [args.width, args.height], 'side': args.side,
                'method': args.method, 'records': rows}
        args.report.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
