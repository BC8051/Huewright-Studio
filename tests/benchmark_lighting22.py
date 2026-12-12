"""Benchmark the lighting kernels and verified depth inference on one JPEG."""
import argparse
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import platform
from statistics import median
import sys
from time import perf_counter
from types import SimpleNamespace

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image

from tone_relay.ai_masks import resolve_ai_mattes
from tone_relay.color import linear_to_srgb, srgb_to_linear, to_u16
from tone_relay.depth import depth_map
from tone_relay.model_store import configure_store
from tone_relay.relight import (LightShafts, StudioLight, apply_light, apply_studio_light,
                                light_field, studio_fields)


def _elapsed(work):
    start = perf_counter()
    result = work()
    return result, (perf_counter() - start) * 1000.


def _peak_ram():
    try:
        import resource
    except ImportError:
        return None
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(peak / (2**20 if sys.platform == 'darwin' else 1024), 2)


def _legacy_rgb(rgb, depth):
    o = SimpleNamespace(relight=.55, relight_x=.44, relight_y=.18, relight_radius=.5, relight_distance=.31,
                        relight_warmth=-.22, relight_shadows=.15)
    h, w = rgb.shape[:2]
    field = cv2.resize(light_field(depth, o), (w, h), interpolation=cv2.INTER_LINEAR)
    return apply_light(rgb, field, o)


def _studio_rgb(rgb, planes, shafts):
    h, w = rgb.shape[:2]
    maps = tuple(cv2.resize(plane, (w, h), interpolation=cv2.INTER_LINEAR) for plane in planes)
    return apply_studio_light(rgb, maps, shafts)


def benchmark(photo, model_dir, runs):
    manager = configure_store(model_dir)
    model = manager.active('depth')
    subject_model = manager.active('subject')
    if model is None or subject_model is None:
        raise ValueError('Provide verified depth and subject models for the lighting benchmark')
    with Image.open(photo) as source:
        image = source.convert('RGB')
        image.thumbnail((960, 960))
        pixels = np.asarray(image)
    cv2.setNumThreads(1)
    (depth, provider), cold = _elapsed(lambda: depth_map(pixels, gpu=False))
    depths = [_elapsed(lambda: depth_map(pixels, gpu=False))[1] for _ in range(runs)]
    mattes, subject_cold = _elapsed(lambda: resolve_ai_mattes(pixels, (SimpleNamespace(kind='subject'),), gpu=False))
    subject = mattes['subject']
    linear = srgb_to_linear(pixels.astype(np.float32) / 255.)
    lights = (StudioLight(kind='softbox', x=.36, y=.48, strength=.64, temperature=4850),
              StudioLight(kind='spot', x=.74, y=.20, tilt=27., azimuth=124., strength=.37, temperature=8200))
    shafts = LightShafts(amount=.35, x=.64, y=.14, azimuth=112., spread=.58, temperature=4850)
    settings = SimpleNamespace(studio_lights=lights, light_shafts=shafts)
    legacy = []
    prepare = []
    compose = []
    for _ in range(runs):
        before, legacy_ms = _elapsed(lambda: _legacy_rgb(linear, depth))
        planes, prepare_ms = _elapsed(lambda: studio_fields(depth, settings, subject=subject))
        after, compose_ms = _elapsed(lambda: _studio_rgb(linear, planes, shafts))
        legacy.append(legacy_ms)
        prepare.append(prepare_ms)
        compose.append(compose_ms)
    off = SimpleNamespace(studio_lights=(), light_shafts=LightShafts())
    inactive = _studio_rgb(before, studio_fields(depth, off), off.light_shafts)
    np.testing.assert_array_equal(before, inactive)
    assert np.isfinite(after).all() and after.min() >= 0. and after.max() <= 1.
    assert np.count_nonzero(after != linear)
    depth_only = SimpleNamespace(studio_lights=lights, light_shafts=replace(shafts, scope='all'))
    depth_only_planes = studio_fields(depth, depth_only)
    matte = cv2.resize(subject, depth.shape[::-1], interpolation=cv2.INTER_LINEAR)
    foreground = matte >= .99
    assert foreground.any()
    old_u16 = to_u16(linear_to_srgb(before))
    new_u16 = to_u16(linear_to_srgb(after))
    times = {'depth_warm_ms': depths, 'v21_point_ms': legacy,
             'studio_fields_ms': prepare, 'studio_composite_ms': compose}
    report = {
        'photo': photo.name, 'photo_sha256': sha256(photo.read_bytes()).hexdigest(),
        'os': platform.platform(), 'architecture': platform.machine(),
        'python': platform.python_version(), 'opencv': cv2.__version__, 'numpy': np.__version__,
        'onnxruntime': ort.__version__, 'depth_provider': provider,
        'model': model.version, 'model_sha256': [f.sha256 for f in model.files],
        'subject_model': subject_model.version, 'subject_sha256': [f.sha256 for f in subject_model.files],
        'subject_cold_ms': round(subject_cold, 3),
        'rgb_shape': pixels.shape, 'depth_shape': depth.shape,
        'depth_cold_ms': round(cold, 3), 'runs': runs,
        'opencv_threads': cv2.getNumThreads(), 'peak_process_rss_mib': _peak_ram(),
        'timing_samples': {key: [round(n, 3) for n in value] for key, value in times.items()},
        'medians_and_p95_ms': {key: [round(median(value), 3), round(float(np.percentile(value, 95)), 3)]
                               for key, value in times.items()},
        'legacy_u16_rgb_sha256': sha256(old_u16.astype('<u2').tobytes()).hexdigest(),
        'studio_u16_rgb_sha256': sha256(new_u16.astype('<u2').tobytes()).hexdigest(),
        'studio_disabled_matches_legacy_exactly': True,
        'finite_output': True,
        'foreground_sample_count': int(np.count_nonzero(foreground)),
        'foreground_shaft_alpha_mean': {
            'depth_only': round(float(depth_only_planes[3][foreground].mean()), 7),
            'depth_and_subject': round(float(planes[3][foreground].mean()), 7),
        },
        'studio_parameters': {'lights': [vars(light) for light in lights], 'shafts': vars(shafts)},
    }
    return report, (pixels, old_u16, new_u16)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('photo', type=Path)
    parser.add_argument('model_store', type=Path)
    parser.add_argument('--runs', default=5, type=int)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--proof', type=Path, help='Optional PNG strip showing input, legacy, and studio')
    args = parser.parse_args()
    if args.runs < 1:
        parser.error('--runs must be at least one')
    report, pixels = benchmark(args.photo, args.model_store, args.runs)
    content = json.dumps(report, indent=2)
    print(content)
    if args.output:
        args.output.write_text(content + '\n', encoding='utf-8')
    if args.proof:
        original, legacy, studio = pixels
        result = np.concatenate((original, (legacy / 257.).astype(np.uint8),
                                 (studio / 257.).astype(np.uint8)), axis=1)
        Image.fromarray(result).save(args.proof)


if __name__ == '__main__':
    main()
