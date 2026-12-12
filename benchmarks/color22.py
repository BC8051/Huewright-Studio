"""Compare cross-scene fit versions with local RAW fixtures and known edits."""
import argparse
from hashlib import file_digest
import importlib.util
import json
from pathlib import Path
import platform
from statistics import median
import sys
from time import perf_counter

import cv2
import numpy as np
import rawpy
from PIL import Image

from tone_relay.color import (Match, apply_cube, as_float, build_cube, linear_to_srgb,
                              srgb_to_linear, to_u16, transform_channels)
from tone_relay.imaging import load_photo
from tone_relay import scene_match


def hash_file(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def load_baseline(path):
    # A trusted v2.1 source module is used with the same color math/runtime.
    name = 'tone_relay._benchmark_baseline_scene_match'
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def grade(image, gain):
    linear = srgb_to_linear(as_float(image))
    cones = transform_channels(linear, scene_match.TO_CONES)
    changed = transform_channels(cones * np.asarray(gain, np.float32), scene_match.FROM_CONES)
    luma = transform_channels(linear, scene_match.XYZ[1:2])
    changed_luma = transform_channels(changed, scene_match.XYZ[1:2])
    changed *= luma / np.maximum(changed_luma, 1.e-7)
    return to_u16(linear_to_srgb(changed))


def fit(implementation, image, references, reps):
    timings = []
    for _ in range(reps):
        before = perf_counter()
        samples = tuple(implementation.sample_scene(ref) for ref in references)
        reference = implementation.combine_scenes(samples, (1.,) * len(references))
        style = implementation.match_scene(image, reference)
        timings.append((perf_counter() - before) * 1000.)
    palette = build_cube(Match(scene=style), tone=1., chroma=1., protect=0., size=33)
    return apply_cube(image, palette), style, timings


def delta_e76(a, b):
    l_a = cv2.cvtColor(as_float(a), cv2.COLOR_RGB2LAB)
    l_b = cv2.cvtColor(as_float(b), cv2.COLOR_RGB2LAB)
    distance = np.linalg.norm(l_a - l_b, axis=-1)
    return {'median_delta_e76': float(np.median(distance)), 'p95_delta_e76': float(np.quantile(distance, .95))}


def extrema_fraction(image):
    rgb = as_float(image)
    return np.mean(np.any((rgb < .0001) | (rgb > .9999), axis=-1)).item()


def measure(implementations, image, references, target, reps):
    measures, renders = {}, []
    for label, implementation in implementations:
        render, style, timings = fit(implementation, image, references, reps)
        metric = {'fit_ms': timings, 'median_fit_ms': median(timings),
                  'confidence': style.confidence, 'pixels_at_rgb_extrema_fraction': extrema_fraction(render),
                  'change_from_input': delta_e76(image, render)}
        if target is not None:
            metric['error_to_known_edit'] = delta_e76(target, render)
        measures[label] = metric
        renders.append(render)
    return measures, renders


def contact_row(images):
    row = Image.new('RGB', (850, 212), (31, 31, 31))
    for index, image in enumerate(images):
        preview = Image.fromarray(np.rint(as_float(image) * 255).astype(np.uint8))
        preview.thumbnail((206, 206), Image.Resampling.LANCZOS)
        row.paste(preview, (index * 212 + (212 - preview.width) // 2, (212 - preview.height) // 2))
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-scene', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--contact-sheet', type=Path)
    parser.add_argument('--repeats', type=int, default=5)
    parser.add_argument('raw', type=Path, nargs=3, help='Three local RAW paths, one from each camera')
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error('--repeats must be positive')
    cv2.setNumThreads(1)
    implementations = [('2.1', load_baseline(args.baseline_scene)), ('2.2', scene_match)]
    inputs = [hash_file(path) for path in args.raw]
    originals = [load_photo(path, 960).image for path in args.raw]
    warm, opposing = [1.073, .993, .928], [.84, 1.07, 1.18]
    report = {
        'os': platform.system(), 'architecture': platform.machine(), 'python': platform.python_version(),
        'numpy': np.__version__, 'opencv': cv2.__version__, 'rawpy': rawpy.__version__,
        'baseline_scene_file_sha256': hash_file(args.baseline_scene),
        'baseline_commit': '27e3073d276f197d27872d58af31ea7785e6a54b',
        'repeats': args.repeats, 'decoded_long_edge': 960, 'raw_engine': 'Legacy',
        'known_bradford_gain': warm, 'opposing_bradford_gain': opposing, 'controlled': [],
        'cube_size': 33, 'tone': 1., 'chroma': 1., 'skin_protect': 0.,
    }
    rows = []
    for path, digest, image in zip(args.raw, inputs, originals):
        target = grade(image, warm)
        w = image.shape[1]
        alternative = grade(image, opposing)
        references = (target[:, :3 * w // 4], target[:, w // 4:], alternative)
        metrics, renders = measure(implementations, image, references, target, args.repeats)
        report['controlled'].append({'input': path.name, 'input_sha256': digest, 'input_shape': image.shape,
                                     'error_before': delta_e76(target, image), 'fits': metrics})
        rows.append(contact_row([image, *renders, target]))
    metrics, renders = measure(implementations, originals[0], tuple(originals[1:]), None, args.repeats)
    report['cross_camera_no_target'] = {'input': args.raw[0].name,
                                        'references': [p.name for p in args.raw[1:]], 'fits': metrics}
    rows.append(contact_row([originals[0], *renders, originals[1]]))
    report['original_sha256_unchanged'] = all(hash_file(path) == h for path, h in zip(args.raw, inputs))
    if not report['original_sha256_unchanged']:
        raise RuntimeError('A RAW input hash changed')
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    if args.contact_sheet:
        canvas = Image.new('RGB', (850, 212 * len(rows)))
        for index, row in enumerate(rows):
            canvas.paste(row, (0, 212 * index))
        canvas.save(args.contact_sheet)


if __name__ == '__main__':
    main()
