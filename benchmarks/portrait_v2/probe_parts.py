"""Feasibility probe: Sapiens-seg-0.3B body parts (28 classes, CC BY-NC 4.0, personal use only) against what V2
already has. (Not part of the engine. The weights are never committed.)

    python -m benchmarks.portrait_v2.probe_parts prepare <dir containing ochuman/> <split> <cache dir> [--images 60] [--people 40]
    python -m benchmarks.portrait_v2.probe_parts infer <cache dir> <sapiens seg .onnx> out.json

Two processes because the analysis models and the 1.4 GB model do not fit in 8 GB together. Per person (their box,
padded, 3:4, 1024 x 768), inside V2's own mask of that person:
  covered     share of the person's mask Sapiens labels as some body part or clothing
  side        limb pixels (upper/lower arm, upper/lower leg): is Sapiens' left/right the side of the nearest V2 bone?
  split       arm pixels on the right side: is "upper arm" nearer the shoulder-elbow bone and "lower arm" nearer the
              elbow-wrist bone? (the split V2 itself only gets from the skeleton)
  bare_arm    IoU of Sapiens' bare arm and hand with V2 parsing's arm class (skin on the arms)
OCHuman has no part labels: this measures agreement between two models, not accuracy. The class order is the one in
the Sapiens repository (GOLIATH, 28 classes) as recalled, checked by eye on rendered examples.
"""
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np
import onnxruntime as ort

from .probe_normals import MEAN, STD, crop

CLASSES = ('background', 'apparel', 'face_neck', 'hair', 'left_foot', 'left_hand', 'left_lower_arm', 'left_lower_leg', 'left_shoe',
           'left_sock', 'left_upper_arm', 'left_upper_leg', 'lower_clothing', 'right_foot', 'right_hand', 'right_lower_arm',
           'right_lower_leg', 'right_shoe', 'right_sock', 'right_upper_arm', 'right_upper_leg', 'torso', 'upper_clothing',
           'lower_lip', 'upper_lip', 'lower_teeth', 'upper_teeth', 'tongue')
C = {n: i for i, n in enumerate(CLASSES)}
# limb -> (joint a, joint b) in COCO order, per side
BONES = {'upper_arm': {'left': (5, 7), 'right': (6, 8)}, 'lower_arm': {'left': (7, 9), 'right': (8, 10)},
         'upper_leg': {'left': (11, 13), 'right': (12, 14)}, 'lower_leg': {'left': (13, 15), 'right': (14, 16)}}


def prepare(root, split, cache, count=60, limit=40):
    from tone_relay.portrait_v2 import engine
    from tone_relay.portrait_v2.parsing import INDEX
    from .common import read_rgb
    from .eval_ochuman import load
    images, people = load(root, split)
    Path(cache).mkdir(parents=True, exist_ok=True)
    kept = 0
    for image_id in sorted(people)[:count]:
        name = images[image_id]['file_name']
        rgb = read_rgb(Path(root) / 'ochuman' / 'images' / name)
        photo = engine.analyze(rgb, quality='balanced')
        work, _ = engine.working_image(rgb, engine.QUALITY['balanced']['work'])
        for person in photo.people:
            if kept >= limit or person.keypoints is None or person.mask is None or person.parsing is None:
                continue
            if person.orientation.get('length', 0) < 100:
                continue
            roi, to_model = crop(work, person.box)
            gh, gw = 512, 384
            ys, xs = np.mgrid[:gh, :gw].astype(np.float32)
            px = (xs * 2 + .5 - to_model[0, 2]) / to_model[0, 0]
            py = (ys * 2 + .5 - to_model[1, 2]) / to_model[1, 1]
            wx0, wy0, _, _ = person.window
            inside = cv2.remap(person.mask.astype(np.float32), px - wx0, py - wy0, cv2.INTER_LINEAR, borderValue=0) > .5
            arms = np.isin(person.parsing, (INDEX['left_arm'], INDEX['right_arm'])).astype(np.float32)
            arms = cv2.remap(arms, px - wx0, py - wy0, cv2.INTER_LINEAR, borderValue=0) > .5
            pts = (person.keypoints[:17] * (to_model[0, 0], to_model[1, 1]) + (to_model[0, 2], to_model[1, 2]) - .5) / 2
            np.savez_compressed(Path(cache) / f'{Path(name).stem}_{person.id}.npz', roi=roi, inside=inside, arms=arms & inside,
                                points=pts.astype(np.float32), scores=person.keypoint_scores[:17].astype(np.float32),
                                meta=json.dumps({'image': name, 'person': int(person.id), 'length': float(person.orientation['length'])}))
            kept += 1
        print('prepared', name, kept, flush=True)


def _distance(xx, yy, a, b):
    d = b - a
    k = np.clip(((xx - a[0]) * d[0] + (yy - a[1]) * d[1]) / max(float(d @ d), 1e-6), 0, 1)
    return np.hypot(xx - (a[0] + k * d[0]), yy - (a[1] + k * d[1]))


def main(cache, model, out):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.enable_cpu_mem_arena = False
    options.enable_mem_pattern = False
    session = ort.InferenceSession(model, options, providers=['CPUExecutionProvider'])
    rows = json.loads(Path(out).read_text())['rows'] if Path(out).is_file() else []      # resume
    done = {(r['image'], r['person']) for r in rows}
    for fn in sorted(Path(cache).glob('*.npz')):
        data = np.load(fn)
        meta = json.loads(str(data['meta']))
        if (meta['image'], meta['person']) in done:
            continue
        x = ((data['roi'].astype(np.float32) - MEAN) / STD).transpose(2, 0, 1)[None]
        t0 = time.perf_counter()
        labels = session.run(None, {session.get_inputs()[0].name: x})[0][0].argmax(0).astype(np.uint8)
        seconds = time.perf_counter() - t0
        np.save(Path(cache) / (fn.stem + '_labels.npy'), labels)
        inside, pts, ok = data['inside'], data['points'], data['scores'] >= .3
        yy, xx = np.mgrid[:labels.shape[0], :labels.shape[1]].astype(np.float32)
        row = dict(meta, seconds=seconds, mask_px=int(inside.sum()), covered=float((labels[inside] != 0).mean()) if inside.any() else None)
        side = {'same': 0, 'other': 0}
        split = {'right': 0, 'wrong': 0}
        for limb, pair in BONES.items():
            if not all(ok[list(pair['left'])]) or not all(ok[list(pair['right'])]):
                continue
            d = {s: _distance(xx, yy, pts[pair[s][0]], pts[pair[s][1]]) for s in ('left', 'right')}
            for s, o in (('left', 'right'), ('right', 'left')):
                px = inside & (labels == C[f'{s}_{limb}'])
                side['same'] += int((d[s][px] < d[o][px]).sum())
                side['other'] += int((d[s][px] > d[o][px]).sum())
        for s in ('left', 'right'):
            a, b, c = BONES['upper_arm'][s][0], BONES['upper_arm'][s][1], BONES['lower_arm'][s][1]
            if not (ok[a] and ok[b] and ok[c]):
                continue
            up, low = _distance(xx, yy, pts[a], pts[b]), _distance(xx, yy, pts[b], pts[c])
            near = np.minimum(up, low) < .25 * meta['length'] / 2            # on this arm, not the other one
            for name, mine, theirs in (('upper_arm', up, low), ('lower_arm', low, up)):
                px = inside & near & (labels == C[f'{s}_{name}'])
                split['right'] += int((mine[px] < theirs[px]).sum())
                split['wrong'] += int((mine[px] > theirs[px]).sum())
        bare = inside & np.isin(labels, [C[n] for n in ('left_upper_arm', 'left_lower_arm', 'left_hand', 'right_upper_arm', 'right_lower_arm', 'right_hand')])
        union = int((bare | data['arms']).sum())
        row.update(side=side, split=split, bare_arm_iou=float((bare & data['arms']).sum() / union) if union >= 200 else None,
                   classes={CLASSES[i]: int(n) for i, n in enumerate(np.bincount(labels[inside], minlength=28)) if n})
        rows.append(row)
        print(len(rows), fn.name, round(seconds, 1), flush=True)
        Path(out).write_text(json.dumps({'rows': rows}, indent=1))
    total = lambda key, field: sum(r[key][field] for r in rows)
    ious = [r['bare_arm_iou'] for r in rows if r['bare_arm_iou'] is not None]
    summary = {'people': len(rows), 'seconds_per_person': float(np.median([r['seconds'] for r in rows])),
               'covered_median': float(np.median([r['covered'] for r in rows if r['covered'] is not None])),
               'limb_px_same_side_as_v2_skeleton': total('side', 'same') / max(1, total('side', 'same') + total('side', 'other')),
               'people_mostly_other_side': sum(r['side']['other'] > r['side']['same'] for r in rows if r['side']['same'] + r['side']['other'] >= 200),
               'people_with_limb_px': sum(r['side']['same'] + r['side']['other'] >= 200 for r in rows),
               'arm_px_on_the_right_side_of_the_elbow': total('split', 'right') / max(1, total('split', 'right') + total('split', 'wrong')),
               'bare_arm_iou_with_v2_parsing_median': float(np.median(ious)) if ious else None, 'people_with_bare_arms': len(ious)}
    Path(out).write_text(json.dumps({'summary': summary, 'rows': rows}, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == '__main__':
    arg = lambda flag, default: sys.argv[sys.argv.index(flag) + 1] if flag in sys.argv else default
    if sys.argv[1] == 'prepare':
        prepare(sys.argv[2], sys.argv[3], sys.argv[4], int(arg('--images', 60)), int(arg('--people', 40)))
    else:
        main(sys.argv[2], sys.argv[3], sys.argv[4])
