"""Lens Blur backend diagnosis (2.4.1 GPU round, step 1): which backend runs each stage, and where the time goes.

    python benchmarks/lens_backend_probe.py prepare RAW WORK MODELS     decode once, analyse with gpu=True
    python benchmarks/lens_backend_probe.py profile WORK OUT.json [--sides 520,1560,0]

`prepare` records the execution provider that ONNX Runtime actually used for the depth and subject
models (the same `analyze()` call that preview and export make). `profile` renders the same planes at
the drag (520 px, live), still (1560 px) and full sizes and splits the wall time into aperture
correlation, resampling inside `_filter_layer`, the three native node passes, and everything else.
Timings are for this machine only.
"""
import argparse
from contextlib import contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
import platform
import sys
from time import perf_counter

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tone_relay import bokeh_renderer, lens_native  # noqa: E402
from tone_relay.lens_analysis import LensMaps, analyze  # noqa: E402
from tone_relay.lens_blur import LensBlur  # noqa: E402
from tone_relay.model_store import DEPTH_FP32, SUBJECT, configure_store  # noqa: E402


def settings(**kw):
    base = dict(enabled=True, amount=.65, mode='subject', boost=.2, depth_model=DEPTH_FP32.version,
                subject_model=SUBJECT.version)
    base.update(kw)
    return LensBlur(**base)


def providers():
    try:
        import onnxruntime as ort
        return dict(version=ort.__version__, available=ort.get_available_providers())
    except Exception as error:  # noqa: BLE001
        return dict(error=str(error))


def adapters():
    try:
        import wgpu
        return [dict(backend=a.info['backend_type'], type=a.info['adapter_type'], device=a.info['device'])
                for a in wgpu.gpu.enumerate_adapters_sync()]
    except Exception as error:  # noqa: BLE001
        return [dict(error=str(error))]


def prepare(raw, work, models):
    from tone_relay.imaging import load_photo
    configure_store(models)
    image = load_photo(raw).image
    work.mkdir(parents=True, exist_ok=True)
    np.save(work / 'image.npy', image)
    t = perf_counter()
    maps = analyze(image, settings(), cache={}, gpu=True)
    np.savez_compressed(work / 'planes.npz', depth=maps.depth, subject=maps.subject)
    rec = dict(shape=list(image.shape), analysis_s=round(perf_counter() - t, 2), backends=list(maps.backends),
               onnxruntime=providers(), wgpu_adapters=adapters())
    (work / 'prepare.json').write_text(json.dumps(rec, indent=1))
    print(json.dumps(rec))


class Clock:
    def __init__(self):
        self.t = {}

    @contextmanager
    def __call__(self, key):
        t = perf_counter()
        try:
            yield
        finally:
            self.t[key] = self.t.get(key, 0.) + perf_counter() - t

    def wrap(self, owner, name, key):
        real = getattr(owner, name)

        def timed(*a, **k):
            with self(key):
                return real(*a, **k)
        setattr(owner, name, timed)
        return real


def image_for(work, side):
    full = np.load(work / 'image.npy')
    h, w = full.shape[:2]
    if side == 61:
        return cv2.resize(full, (9504, 6336), interpolation=cv2.INTER_LANCZOS4)
    if side and side < max(h, w):
        f = side / max(h, w)
        return cv2.resize(full, (round(w * f), round(h * f)), interpolation=cv2.INTER_AREA)
    return full


def profile(work, out, sides, repeat):
    planes = np.load(work / 'planes.npz')
    maps = LensMaps(planes['depth'], planes['subject'], None, (), ())
    s = settings()
    rows = []
    for side in sides:
        live = side == 520
        image = image_for(work, side)
        maps.render(image, s, live=live)                       # warm kernels and library
        clock = Clock()
        saved = [(lens_native, n, clock.wrap(lens_native, n, n)) for n in
                 ('correlate', 'node_prepare', 'node_resolve', 'node_blend')]
        saved.append((bokeh_renderer, '_filter_layer', clock.wrap(bokeh_renderer, '_filter_layer', 'filter_layer')))
        times = []
        try:
            for _ in range(repeat):
                t = perf_counter()
                maps.render(image, replace(s, amount=s.amount), live=live)
                times.append(perf_counter() - t)
        finally:
            for owner, name, real in saved:
                setattr(owner, name, real)
        total = sum(times)
        conv = clock.t.get('correlate', 0.)
        nodes = sum(clock.t.get(k, 0.) for k in ('node_prepare', 'node_resolve', 'node_blend'))
        resample = clock.t.get('filter_layer', 0.) - conv
        row = dict(side=side, shape=list(image.shape), live=live, runs=repeat,
                   p50_s=round(float(np.median(times)), 4), min_s=round(min(times), 4),
                   share=dict(correlate=round(conv / total, 3), resample=round(resample / total, 3),
                              native_nodes=round(nodes / total, 3),
                              other=round(1 - (conv + resample + nodes) / total, 3)),
                   lens_native=lens_native.status())
        rows.append(row)
        print(json.dumps({k: row[k] for k in ('side', 'p50_s', 'share')}), flush=True)
    rec = dict(machine=dict(system=platform.system(), machine=platform.machine(), cpus=os.cpu_count(),
                            python=platform.python_version(), opencv=cv2.__version__, numpy=np.__version__),
               prepare=json.loads((work / 'prepare.json').read_text()), rows=rows)
    out.write_text(json.dumps(rec, indent=1) + '\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('prepare')
    a.add_argument('raw', type=Path)
    a.add_argument('work', type=Path)
    a.add_argument('models', type=Path)
    b = sub.add_parser('profile')
    b.add_argument('work', type=Path)
    b.add_argument('out', type=Path)
    b.add_argument('--sides', default='520,1560')
    b.add_argument('--repeat', type=int, default=3)
    args = p.parse_args()
    if args.cmd == 'prepare':
        prepare(args.raw, args.work, args.models)
    else:
        profile(args.work, args.out, [int(x) for x in args.sides.split(',')], args.repeat)
