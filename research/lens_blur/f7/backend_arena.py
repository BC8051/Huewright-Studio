"""F7 Convolution Backend Arena: end-to-end Lens Blur renders per backend.

Gates are fixed in GATES.md (committed before these runs).

    prepare RAF WORK MODELS      decode the frozen X-T5 input, analyse once (DA V2 FP32 + U2-Net-P)
    run WORK OUT --side S --backend B [--threads T] [--live] [--renderer r2|hybrid] [--repeat N]

Each `run` is meant to be its own process so the peak RSS belongs to one
configuration. The first backend run at a size (opencv) writes the reference
RGB16; later runs are compared to it pixel by pixel.
"""
import argparse
from dataclasses import replace
import json
import os
from pathlib import Path
import platform
import resource
from time import perf_counter

import cv2
import numpy as np

from tone_relay import lens_convolve
from tone_relay.lens_analysis import LensMaps, analyze, prepare_lab
from tone_relay.lens_blur import LensBlur
from tone_relay.model_store import DEPTH_FP32, SUBJECT, configure_store

FOCUS = (.45609375, .54390625)   # F6 X-T5 manual focus interval
FROZEN = 'f66653cd336c69ea75cef23fbf839d405f3c5564b3e4f532b0f594bbc34a137e'


def settings(**kw):
    base = dict(enabled=True, amount=.65, mode='manual', low=FOCUS[0], high=FOCUS[1], boost=0.,
                depth_model=DEPTH_FP32.version, subject_model=SUBJECT.version, renderer=2, layers=False)
    base.update(kw)
    return LensBlur(**base)


def prepare(raw, work, models):
    from tone_relay.imaging import load_photo
    from ..baseline import digest
    configure_store(models)
    im = load_photo(raw).image
    if digest(im) != FROZEN:
        raise ValueError('Not the frozen X-T5 input')
    work.mkdir(parents=True, exist_ok=True)
    np.save(work / 'xt5.npy', im)
    t = perf_counter()
    maps = analyze(im, settings(), cache={}, gpu=False)
    np.savez_compressed(work / 'xt5-planes.npz', depth=maps.depth, subject=maps.subject)
    print(json.dumps(dict(shape=im.shape, analysis_s=round(perf_counter() - t, 2))))


def image_for(work, side):
    full = np.load(work / 'xt5.npy')
    h, w = full.shape[:2]
    if side == 61:   # 61 MP stress frame: 9504 x 6336 Lanczos upscale of the 40 MP input
        return cv2.resize(full, (9504, 6336), interpolation=cv2.INTER_LANCZOS4)
    if side and side < max(h, w):
        f = side / max(h, w)
        return cv2.resize(full, (round(w * f), round(h * f)), interpolation=cv2.INTER_AREA)
    return full


def run(work, out, side, backend, threads, live, repeat, amounts):
    cv2.setNumThreads(max(1, threads))
    lens_convolve.set_backend(backend, threads)
    im = image_for(work, side)
    planes = np.load(work / 'xt5-planes.npz')
    s = settings()
    maps = prepare_lab(im, LensMaps(planes['depth'], planes['subject'], None, (), ()), s)
    sweep = [float(a) for a in np.linspace(.3, .9, 9)] if amounts else [.65]
    maps.render(im, replace(s, amount=sweep[0]), live=live)          # warm caches, kernels, FFT plans
    times, result = [], None
    for _ in range(repeat):
        for a in sweep:
            t = perf_counter()
            result = maps.render(im, replace(s, amount=a), live=live)
            times.append(perf_counter() - t)
    peak = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)   # before any comparison
    tag = f'{side}-{"live" if live else "still"}'
    ref_path = out / f'ref-{tag}.npy'
    compare = None
    if backend == 'opencv' and threads <= 1 and not ref_path.exists():
        out.mkdir(parents=True, exist_ok=True)
        np.save(ref_path, result)
    elif ref_path.exists():
        ref = np.load(ref_path, mmap_mode='r')
        worst, total, within, n = 0, 0., 0, 0
        for y in range(0, result.shape[0], 256):            # row bands keep the check out of the RSS figure
            diff = np.abs(result[y:y + 256].astype(np.int32) - np.asarray(ref[y:y + 256], np.int32))
            worst, total = max(worst, int(diff.max())), total + float(diff.sum())
            within, n = within + int((diff <= 1).sum()), n + diff.size
        compare = dict(max_code=worst, mean_code=round(total / n, 5), within_1=round(within / n, 7))
    rec = dict(side=side, shape=list(im.shape), live=live, backend=backend, threads=threads,
               amounts=sweep, runs=len(times), p50_s=round(float(np.percentile(times, 50)), 4),
               p95_s=round(float(np.percentile(times, 95)), 4), min_s=round(min(times), 4),
               peak_rss_mib=peak,
               vs_opencv=compare, status=lens_convolve.status(),
               machine=dict(system=platform.system(), machine=platform.machine(), cpus=os.cpu_count(),
                            python=platform.python_version(), opencv=cv2.__version__, numpy=np.__version__))
    rec['status']['native'] = Path(rec['status']['native']).name if rec['status']['native'] else None
    out.mkdir(parents=True, exist_ok=True)
    with open(out / 'arena.jsonl', 'a') as f:
        f.write(json.dumps(rec) + '\n')
    print(json.dumps({k: rec[k] for k in ('side', 'live', 'backend', 'threads', 'p50_s', 'p95_s', 'peak_rss_mib', 'vs_opencv')}), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('prepare')
    a.add_argument('raw', type=Path)
    a.add_argument('work', type=Path)
    a.add_argument('models', type=Path)
    b = sub.add_parser('run')
    b.add_argument('work', type=Path)
    b.add_argument('out', type=Path)
    b.add_argument('--side', type=int, default=0, help='long edge; 0 = full 40 MP; 61 = 61 MP upscale')
    b.add_argument('--backend', default='opencv', choices=lens_convolve.BACKENDS)
    b.add_argument('--threads', type=int, default=1)
    b.add_argument('--live', action='store_true')
    b.add_argument('--repeat', type=int, default=1)
    b.add_argument('--amounts', action='store_true', help='sweep 9 Amount values (UI sizes)')
    args = p.parse_args()
    if args.cmd == 'prepare':
        prepare(args.raw, args.work, args.models)
    else:
        run(args.work, args.out, args.side, args.backend, args.threads, args.live, args.repeat, args.amounts)
