"""Feasibility probe: do surface normals from Sapiens-normal-0.3B (CC BY-NC 4.0, personal use only) say which way a
turned body faces and where the chest is most prominent? (Not part of the engine. The weights are never committed.)

    python -m benchmarks.portrait_v2.probe_normals prepare <dir containing ochuman/> <split> <cache dir>
                                                   [--images 60] [--people 60] [--labels facing_hand_labels.json]
    python -m benchmarks.portrait_v2.probe_normals infer <cache dir> <sapiens normal .onnx> out.json

Each person is cropped (their box, padded, 3:4) from the analysis frame and run at 1024 x 768. On the trunk (inside the
person's mask, between the shoulder and hip lines, away from the arms):
  x sign     which sign of the normal's x means "faces image right": calibrated on front views, where the right half of
             the trunk must face more to the right than the left half
  facing     turned bodies: sign of the mean x normal over the trunk, against V2's nose/feet rule and the hand labels
  apex       along the trunk axis the vertical normal goes from "tilted up" (upper chest) to "tilted down" (under the
             bust or pectoral); the crossing is the most prominent level. Reported as t = fraction from shoulders to
             hips, with the size of the swing. ANSUR II chest-point level for comparison: 0.277 men, 0.334 women.
OCHuman has no orientation or chest labels; apart from the 12 hand labels this measures agreement and plausibility.
"""
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np
import onnxruntime as ort

from tone_relay.portrait_v2 import engine

from .common import read_rgb
from .eval_ochuman import load

MEAN = np.array((123.675, 116.28, 103.53), np.float32)
STD = np.array((58.395, 57.12, 57.375), np.float32)


def crop(rgb, box, padding=1.15):
    """(1024 x 768 uint8 crop of the person, affine from analysis px to crop px)."""
    width, height = 768, 1024
    x0, y0, x1, y1 = map(float, box)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    w, h = (x1 - x0) * padding, (y1 - y0) * padding
    if w > h * width / height:
        h = w * height / width
    else:
        w = h * width / height
    to_model = np.array(((width / w, 0, width / 2 - cx * width / w), (0, height / h, height / 2 - cy * height / h)), np.float32)
    return cv2.warpAffine(rgb, to_model, (width, height), flags=cv2.INTER_LINEAR), to_model


def infer(session, roi):
    x = ((roi.astype(np.float32) - MEAN) / STD).transpose(2, 0, 1)[None]
    out = session.run(None, {session.get_inputs()[0].name: x})[0][0].transpose(1, 2, 0)
    return out / np.maximum(np.linalg.norm(out, axis=2, keepdims=True), 1e-6)


def prepare(root, split, cache, count=60, limit=60, labels=None):
    """Stage 1 (its own process: the analysis models and the 1.4 GB normal model do not fit in memory together)."""
    images, people = load(root, split)
    wanted = {}
    if labels:
        wanted = {(r['image'], r['person']): r['label'] for r in json.loads(Path(labels).read_text())['labels']}
    Path(cache).mkdir(parents=True, exist_ok=True)
    kept = 0
    for image_id in sorted(people)[:count]:
        name = images[image_id]['file_name']
        rgb = read_rgb(Path(root) / 'ochuman' / 'images' / name)
        photo = engine.analyze(rgb, quality='balanced')
        work, _ = engine.working_image(rgb, engine.QUALITY['balanced']['work'])
        for person in photo.people:
            info = person.orientation
            labelled = (name, person.id) in wanted
            if person.keypoints is None or 'axis' not in info or not info.get('hips') or person.mask is None:
                continue
            if not labelled and (kept >= limit or info['length'] < 60):
                continue
            roi, to_model = crop(work, person.box)
            gh, gw = 512, 384
            ys, xs = np.mgrid[:gh, :gw].astype(np.float32)
            px = (xs * 2 + .5 - to_model[0, 2]) / to_model[0, 0]
            py = (ys * 2 + .5 - to_model[1, 2]) / to_model[1, 1]
            wx0, wy0, wx1, wy1 = person.window
            inside = cv2.remap(person.mask.astype(np.float32), px - wx0, py - wy0, cv2.INTER_LINEAR, borderValue=0) > .5
            if person.others is not None:
                inside &= cv2.remap(person.others.astype(np.float32), px - wx0, py - wy0, cv2.INTER_LINEAR, borderValue=0) < .5
            rel = np.stack((px, py), -1) - info['shoulder']
            t = rel @ info['axis'] / info['length']
            s = rel @ info['normal']
            secs = [c for c in info.get('torso_sections', []) if c.visible and c.left is not None and c.right is not None]
            if len(secs) < 4:
                continue
            ts = np.array([c.t for c in secs])
            lo = np.array([(c.left - info['shoulder']) @ info['normal'] for c in secs])
            hi = np.array([(c.right - info['shoulder']) @ info['normal'] for c in secs])
            order = np.argsort(ts)
            lo_t, hi_t = np.interp(t, ts[order], lo[order]), np.interp(t, ts[order], hi[order])
            u = (s - lo_t) / np.maximum(hi_t - lo_t, 1e-3)          # 0 = left outline, 1 = right outline
            trunk = inside & (t > .05) & (t < .95) & (u > .15) & (u < .85)
            if trunk.sum() < 400:
                continue
            meta = {'image': name, 'person': person.id, 'view': info['view'], 'frontness': float(info['frontness']),
                    'facing': float(info.get('facing', 0.)), 'back': bool(info['back']), 'length': float(info['length']),
                    'trunk_px': int(trunk.sum())}
            if labelled:
                meta['label'] = wanted[(name, person.id)]
            np.savez_compressed(Path(cache) / f'{Path(name).stem}_{person.id}.npz', roi=roi, t=t.astype(np.float32), u=u.astype(np.float32),
                                trunk=trunk, meta=json.dumps(meta))
            kept += not labelled
        print('prepared', name, kept, flush=True)


def main(cache, model, out):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.enable_cpu_mem_arena = False                 # the arena keeps every run's peak: 8 GB is not enough for two runs
    options.enable_mem_pattern = False
    session = ort.InferenceSession(model, options, providers=['CPUExecutionProvider'])
    rows = json.loads(Path(out).read_text())['rows'] if Path(out).is_file() else []      # resume
    done = {(r['image'], r['person']) for r in rows}
    times = []
    for fn in sorted(Path(cache).glob('*.npz')):
        data = np.load(fn)
        meta = json.loads(str(data['meta']))
        if (meta['image'], meta['person']) in done:
            continue
        t, u, trunk = data['t'], data['u'], data['trunk']
        t0 = time.perf_counter()
        n = infer(session, data['roi'])
        times.append(time.perf_counter() - t0)
        row = dict(json.loads(str(data['meta'])),
                   nx_mean=float(n[..., 0][trunk].mean()), nz_mean=float(n[..., 2][trunk].mean()),
                   nx_right_minus_left=float(n[..., 0][trunk & (u > .5)].mean() - n[..., 0][trunk & (u <= .5)].mean()),
                   ny_lower_minus_upper=float(n[..., 1][trunk & (t > .5)].mean() - n[..., 1][trunk & (t <= .5)].mean()))
        # Vertical-normal profile down the trunk (central strip), 24 levels.
        edges = np.linspace(.05, .95, 25)
        strip = trunk & (u > .3) & (u < .7)
        row['ny_profile'] = [float(n[..., 1][strip & (t >= a) & (t < b)].mean()) if (strip & (t >= a) & (t < b)).sum() >= 12 else None
                             for a, b in zip(edges[:-1], edges[1:])]
        rows.append(row)
        print(len(rows), fn.name, round(float(np.mean(times)), 1), flush=True)
        Path(out).write_text(json.dumps({'rows': rows}, indent=1))
    front = [r for r in rows if r['frontness'] > .8 and not r['back']]
    xsign = float(np.sign(np.median([r['nx_right_minus_left'] for r in front]))) if front else 1.
    ysign = float(np.sign(np.median([r['ny_lower_minus_upper'] for r in front]))) if front else 1.    # +: larger ny = facing down
    turned = [r for r in rows if r['frontness'] < .62 and r['facing'] and not r['back']]
    agree = [np.sign(xsign * r['nx_mean']) == np.sign(r['facing']) for r in turned]
    hand = [r for r in rows if 'label' in r]
    for r in rows:
        prof = np.array([np.nan if v is None else ysign * v for v in r['ny_profile']], np.float32)
        centres = np.linspace(.05, .95, 25)[:-1] + .0375 / 2
        r['apex_t'], r['apex_swing'] = None, None
        ok = ~np.isnan(prof)
        best = None
        for i in range(2, 15):                                   # t from about 0.14 to 0.60
            if ok[i - 2:i + 3].all() and prof[i] <= 0 < prof[i + 1]:
                swing = float(prof[i + 1:i + 4][ok[i + 1:i + 4]].max() - prof[max(0, i - 3):i + 1][ok[max(0, i - 3):i + 1]].min())
                if best is None or swing > best[1]:
                    a, b = prof[i], prof[i + 1]
                    best = (float(centres[i] + (centres[i + 1] - centres[i]) * (-a) / max(b - a, 1e-6)), swing)
        if best:
            r['apex_t'], r['apex_swing'] = best
    usable = [r for r in rows if not r['back']]
    clear = [r for r in usable if r['apex_t'] is not None and r['apex_swing'] >= .25]
    summary = {'people': len(rows), 'seconds_per_person': float(np.mean(times)) if times else 28.6,      # 28.6 s measured on the full run (2 vCPU); a resumed run times nothing
               'front_views_for_calibration': len(front), 'x_sign': xsign, 'y_sign': ysign,
               'front_views_consistent_with_x_sign': sum(np.sign(r['nx_right_minus_left']) == xsign for r in front),
               'turned_with_known_facing': len(turned), 'normals_agree_with_v2_rule': int(np.sum(agree)),
               'hand_labelled': len(hand),
               'hand_normals_right': sum(np.sign(xsign * r['nx_mean']) == r['label'] for r in hand),
               'hand_v2_rule_right': sum(np.sign(r['facing']) == r['label'] for r in hand),
               'not_back_views': len(usable), 'with_clear_apex': len(clear),
               'apex_t_quartiles': [float(v) for v in np.percentile([r['apex_t'] for r in clear], (25, 50, 75))] if clear else None,
               'apex_by_view': {v: [len([r for r in clear if r['view'] == v]), len([r for r in usable if r['view'] == v])]
                                for v in sorted({r['view'] for r in usable})}}
    plain = lambda o: o.item()
    Path(out).write_text(json.dumps({'summary': summary, 'rows': rows}, indent=1, default=plain))
    print(json.dumps(summary, indent=1, default=plain))


if __name__ == '__main__':
    arg = lambda flag, default: sys.argv[sys.argv.index(flag) + 1] if flag in sys.argv else default
    if sys.argv[1] == 'prepare':
        prepare(sys.argv[2], sys.argv[3], sys.argv[4], int(arg('--images', 60)), int(arg('--people', 60)), arg('--labels', None))
    else:
        main(sys.argv[2], sys.argv[3], sys.argv[4])
