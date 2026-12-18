"""Lens Blur CPU optimisation (2.4.1): baseline outputs, then compare and time (docs/studio/LENS-CPU-241.md).

    python benchmarks/lens_cpu_opt.py baseline WORK OUT_DIR      save reference renders + timings
    python benchmarks/lens_cpu_opt.py compare  WORK OUT_DIR RESULT.json

WORK holds image.npy / planes.npz per photo from `lens_backend_probe.py prepare` (xt5, a7rv sub-folders).
Each timing runs in a fresh process so peak RSS belongs to that render.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

CASES = [('xt5', 520, True), ('xt5', 1560, False), ('xt5', 0, False), ('a7rv', 0, False)]
MATRIX = [dict(), dict(shape='five', boost=.8), dict(cat_eye=.6), dict(shape='bubble'), dict(boost=0.)]


def settings(**kw):
    from tone_relay.lens_blur import LensBlur
    base = dict(enabled=True, amount=.65, mode='subject', boost=.2)
    base.update(kw)
    return LensBlur(**base)


def load(work, name, side):
    image = np.load(work / name / 'image.npy', mmap_mode='r')
    h, w = image.shape[:2]
    if side and side < max(h, w):
        f = side / max(h, w)
        image = cv2.resize(np.ascontiguousarray(image), (round(w * f), round(h * f)), interpolation=cv2.INTER_AREA)
    planes = np.load(work / name / 'planes.npz')
    from tone_relay.lens_analysis import LensMaps
    return np.ascontiguousarray(image), LensMaps(planes['depth'], planes['subject'], None, (), ())


def child(work, out, name, side, live, repeat, save):
    from tone_relay.device_report import process_memory
    image, maps = load(work, name, side)
    s = settings()
    maps.render(image, s, live=live)
    times, result = [], None
    for _ in range(repeat):
        for amount in ((.3, .45, .6, .75, .9) if live else (.65,)):
            t = perf_counter()
            result = maps.render(image, settings(amount=amount), live=live)
            times.append(perf_counter() - t)
    if save:
        np.save(out / f'{name}-{side}.npy', result)
    print('RESULT ' + json.dumps(dict(name=name, side=side, live=live, p50_s=round(float(np.median(times)), 4),
                                      min_s=round(min(times), 4), runs=len(times),
                                      peak_rss_mib=round(process_memory()['peak_rss_bytes'] / 2**20, 1))), flush=True)


def timed(work, out, save):
    rows = []
    for name, side, live in CASES:
        repeat = 3 if side else 2
        p = subprocess.run([sys.executable, __file__, 'child', str(work), str(out), name, str(side), str(int(live)),
                            str(repeat), str(int(save))], capture_output=True, text=True,
                           env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1])))
        line = [x for x in p.stdout.splitlines() if x.startswith('RESULT ')]
        rows.append(json.loads(line[0][7:]) if line else dict(name=name, side=side, error=p.stderr[-1500:]))
        print(rows[-1], flush=True)
    return rows


def matrix(work, out, save):
    image, maps = load(work, 'xt5', 1560)
    rows = []
    for kw in MATRIX:
        for amount in (.3, .65, .9):
            s = settings(amount=amount, **kw)
            key = f"m-{'-'.join(f'{k}{v}' for k, v in sorted(kw.items())) or 'default'}-{amount}"
            result = maps.render(image, s)
            if save:
                np.save(out / f'{key}.npy', result)
            rows.append((key, result))
    return rows


def gate(a, b):
    d = np.abs(a.astype(np.int32) - b.astype(np.int32))
    return dict(max_code=int(d.max()), mean_code=round(float(d.mean()), 6), within_1=round(float((d <= 1).mean()), 7),
                identical=bool(not d.any()))


if __name__ == '__main__':
    cmd = sys.argv[1]
    if cmd == 'child':
        work, out, name, side, live, repeat, save = sys.argv[2:9]
        child(Path(work), Path(out), name, int(side), live == '1', int(repeat), save == '1')
    elif cmd == 'baseline':
        work, out = Path(sys.argv[2]), Path(sys.argv[3])
        out.mkdir(parents=True, exist_ok=True)
        matrix(work, out, True)
        (out / 'baseline.json').write_text(json.dumps(timed(work, out, True), indent=1))
    else:
        work, ref, dest = Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
        new = ref.parent / (ref.name + '-new')
        new.mkdir(exist_ok=True)
        rows = timed(work, new, True)
        base = {(r['name'], r['side']): r for r in json.loads((ref / 'baseline.json').read_text())}
        for r in rows:
            b = base[(r['name'], r['side'])]
            r['baseline_p50_s'], r['ratio'] = b['p50_s'], round(r['p50_s'] / b['p50_s'], 3)
            r['baseline_peak_rss_mib'] = b['peak_rss_mib']
            r['c1'] = gate(np.load(new / f"{r['name']}-{r['side']}.npy"), np.load(ref / f"{r['name']}-{r['side']}.npy"))
        mat = [dict(case=k, **gate(v, np.load(ref / f'{k}.npy'))) for k, v in matrix(work, new, False)]
        c1 = all(r['c1']['max_code'] <= 2 and r['c1']['mean_code'] <= .02 and r['c1']['within_1'] >= .9999
                 for r in rows + [dict(c1=m) for m in mat])
        by = {(r['name'], r['side']): r for r in rows}
        c2 = (by[('xt5', 0)]['ratio'] <= .77 and by[('a7rv', 0)]['ratio'] <= .77
              and by[('xt5', 1560)]['ratio'] <= 1.0 and by[('xt5', 520)]['ratio'] <= 1.0)
        c3 = all(r['peak_rss_mib'] <= 1.1 * r['baseline_peak_rss_mib'] for r in rows if r['side'] == 0)
        dest.write_text(json.dumps(dict(renders=rows, matrix=mat, verdict=dict(C1=c1, C2=c2, C3=c3)), indent=1) + '\n')
        print(json.dumps(dict(C1=c1, C2=c2, C3=c3)))
