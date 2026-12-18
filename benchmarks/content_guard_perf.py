"""Full-size render cost of the content guard on real RAW decodes (one process per case).

    PYTHONPATH=. python benchmarks/content_guard_perf.py FIXTURES OUT.json [--workers 2]

Decodes each pinned RAW (scripts/fetch_raw_qa.py) at full size with Legacy, fits a Scene 2.2
match against a fixed reference, then times render_color without and with the default guard
(segmentation, refinement and the guarded render) in separate processes and records peak RSS.
"""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import platform
import resource
import subprocess
import sys
import time

RAWS = ('70D-full.CR2', 'X-T5.RAF', 'a7RV-lossless-large.ARW')


def child(raw, reference, mode, workers):
    import numpy as np
    from tone_relay import content_guard as C
    from tone_relay.color import build_cube, fit_match
    from tone_relay.imaging import load_photo, render_color
    from tone_relay.raw_engine import LEGACY
    t = time.perf_counter()
    image = load_photo(raw, raw_options=LEGACY).image
    decode = time.perf_counter() - t
    ref = load_photo(reference, 1560).image
    match = fit_match(load_photo(raw, 1560, raw_options=LEGACY).image, ref, 'scene')
    cube = build_cube(match, .65, .85, .4)
    result = dict(raw=Path(raw).name, mode=mode, megapixels=round(image.shape[0] * image.shape[1] / 1e6, 1),
                  decode_s=round(decode, 2))
    t = time.perf_counter()
    guard = None
    if mode == 'guard':
        base = build_cube(None, .65, .85, .4, size=len(cube))
        guard = C.plan(image, C.ContentGuard(), base)
        result['plan_s'] = round(time.perf_counter() - t, 2)
    out = render_color(image, cube, use_gpu=False, workers=workers, guard=guard)
    result['render_total_s'] = round(time.perf_counter() - t, 2)
    result['peak_rss_gib'] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20, 2)
    result['output_dtype'] = str(out.dtype)
    print(json.dumps(result))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('fixtures', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--workers', type=int, default=2)
    parser.add_argument('--child', nargs=3)
    args = parser.parse_args()
    if args.child:
        child(*args.child[:2], args.child[2], args.workers)
        return
    reference = Path(__file__).resolve().parents[1] / 'tone_relay/assets/demo_reference.jpg'
    rows = []
    for raw in RAWS:
        for mode in ('plain', 'guard'):
            out = subprocess.run([sys.executable, __file__, str(args.fixtures), str(args.output), '--workers',
                                  str(args.workers), '--child', str(args.fixtures / raw), str(reference), mode],
                                 capture_output=True, text=True, env=dict(os.environ))
            if out.returncode:
                rows.append(dict(raw=raw, mode=mode, error=out.stderr[-400:]))
            else:
                rows.append(json.loads(out.stdout.strip().splitlines()[-1]))
            print(rows[-1], flush=True)
    report = dict(machine=platform.machine(), system=platform.system(), python=platform.python_version(),
                  cpus=os.cpu_count(), workers=args.workers, gpu='not used', rows=rows)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=1) + '\n')


if __name__ == '__main__':
    main()
