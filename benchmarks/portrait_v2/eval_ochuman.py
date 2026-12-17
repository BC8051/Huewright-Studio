"""Multi-person pose, instance mask and chest-control localisation on OCHuman (crowded, occluded people).

OCHuman is not in the training mix of either engine's pose model. A fixed slice of the split is used
(images sorted by id; `--count`), so the numbers are reproducible. Split `val` is the development set and
`test` the held-out set: nothing in the engine was tuned on `test`.

Per ground-truth person (>= 6 labelled joints):
  OKS          COCO object keypoint similarity against the engine's best-matching skeleton
  found        OKS >= 0.5
  PCK@0.1      joints within 0.1 * max(box w, h)
  mask IoU     engine instance mask vs ground-truth mask
  mixing       matched skeleton joints that sit closer to ANOTHER person's same joint than to their own (> 0.05 * size)
  chest        control centre "plausible" when all hold, measured with GROUND-TRUTH joints and mask:
               inside the person's mask; 0.10 <= t <= 0.62 along shoulder-mid -> hip-mid; |lateral| <= 0.55 * torso
               length; and not on an arm (>= 0.07 * torso length from every labelled arm bone unless inside the
               shoulder-hip quad). It is a proxy for "the bust control is on the chest", not a measured bust position.
2.3.3 analyses one primary person per photo; its result is matched to the best ground-truth person and every
other person counts as not found. Chest error is also reported over the people each engine attempted.

  python -m benchmarks.portrait_v2.eval_ochuman OCHUMAN_DIR SPLIT OUT.json [--count N]
"""
import ast
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np
from pycocotools import mask as rle

from tone_relay.portrait_v2 import engine
from .common import legacy, oks, read_rgb


def load(root, split):
    data = json.loads((Path(root) / 'ochuman' / f'ochuman_coco_format_{split}_range_0.00_1.00.json').read_text())
    images = {int(i['id']): i for i in data['images']}
    people = {}
    for a in data['annotations']:
        kp = np.array(a['keypoints'] if not isinstance(a['keypoints'], str) else ast.literal_eval(a['keypoints']), np.float32).reshape(17, 3)
        if (kp[:, 2] > 0).sum() < 6:
            continue
        seg = a['segmentation'] if not isinstance(a['segmentation'], str) else ast.literal_eval(a['segmentation'])
        box = a['bbox'] if not isinstance(a['bbox'], str) else ast.literal_eval(a['bbox'])
        people.setdefault(int(a['image_id']), []).append({'id': int(a['id']), 'kp': kp, 'seg': seg, 'box': np.array(box, np.float32),
                                                         'area': float(a['area'])})
    return images, people


def decode(seg, h, w):
    if isinstance(seg, dict) and 'counts' in seg:
        counts = seg['counts']
        return rle.decode({'size': seg['size'], 'counts': counts.encode() if isinstance(counts, str) else counts}).astype(bool)
    if isinstance(seg, list) and seg:
        return rle.decode(rle.merge(rle.frPyObjects(seg, h, w))).astype(bool)
    return None


def point_segment(p, a, b):
    d = b - a
    t = np.clip((p - a) @ d / max(1e-6, d @ d), 0, 1)
    return float(np.linalg.norm(p - (a + t * d)))


def chest_plausible(center, truth, mask):
    """See module docstring. Returns (verdict or None when not judgeable, reason)."""
    kp = truth['kp']
    if not (kp[[5, 6, 11, 12], 2] > 0).all():
        return None, 'torso joints not labelled'
    if center is None:
        return False, 'no chest region'
    shoulder, hip = kp[[5, 6], :2].mean(0), kp[[11, 12], :2].mean(0)
    axis = hip - shoulder
    length = float(np.linalg.norm(axis))
    if length < 20:
        return None, 'torso too small'
    unit = axis / length
    t = float((center - shoulder) @ unit) / length
    lateral = abs(float((center - shoulder) @ np.array((-unit[1], unit[0]))))
    x, y = int(round(center[0])), int(round(center[1]))
    if mask is not None and not (0 <= y < mask.shape[0] and 0 <= x < mask.shape[1] and mask[y, x]):
        return False, 'outside the person'
    if not .10 <= t <= .62:
        return False, 'wrong level'
    if lateral > .55 * length:
        return False, 'too far sideways'
    quad = cv2.convexHull(kp[[5, 6, 12, 11], :2].astype(np.float32))
    if cv2.pointPolygonTest(quad, (float(center[0]), float(center[1])), False) < 0:
        for a, b in ((5, 7), (7, 9), (6, 8), (8, 10)):
            if kp[a, 2] > 0 and kp[b, 2] > 0 and point_segment(center, kp[a, :2], kp[b, :2]) < .07 * length:
                return False, 'on an arm'
    return True, ''


def view_of(kp):
    if not (kp[[5, 6, 11, 12], 2] > 0).all():
        return 'unknown'
    shoulder, hip = kp[[5, 6], :2].mean(0), kp[[11, 12], :2].mean(0)
    length = np.linalg.norm(hip - shoulder)
    unit = (hip - shoulder) / max(length, 1e-6)
    span = abs((kp[5, :2] - kp[6, :2]) @ np.array((-unit[1], unit[0])))
    return 'side' if span / max(length, 1e-6) < .30 else 'front_or_back'


def score(pred_kp, pred_mask, chest, truth, others, mask, size):
    out = {}
    kp = truth['kp']
    out['oks'] = oks(pred_kp, kp, truth['area'])
    labelled = kp[:, 2] > 0
    scale = max(truth['box'][2], truth['box'][3])
    dist = np.linalg.norm(pred_kp - kp[:, :2], axis=1)
    out['pck'] = float((dist[labelled] < .1 * scale).mean())
    mixed = 0
    for j in np.flatnonzero(labelled):
        for other in others:
            if other['kp'][j, 2] > 0 and np.linalg.norm(pred_kp[j] - other['kp'][j, :2]) + .05 * scale < dist[j]:
                mixed += 1
                break
    out['mixing'] = mixed / int(labelled.sum())
    if mask is not None and pred_mask is not None:
        inter = (pred_mask & mask).sum()
        out['iou'] = float(inter / max(1, (pred_mask | mask).sum()))
    verdict, why = chest_plausible(chest, truth, mask)
    if verdict is not None:
        out['chest_ok'], out['chest_why'] = bool(verdict), why
    return out


def main(root, split, out, count=300):
    images, people = load(root, split)
    ids = sorted(people)[:count]
    records = []
    timing = {'legacy': [], 'v2': []}
    for image_id in ids:
        info = images[image_id]
        rgb = read_rgb(Path(root) / 'ochuman' / 'images' / info['file_name'])
        h, w = rgb.shape[:2]
        truths = people[image_id]
        masks = [decode(t['seg'], h, w) for t in truths]
        t0 = time.perf_counter()
        old = legacy(rgb)
        timing['legacy'].append(time.perf_counter() - t0)
        t0 = time.perf_counter()
        photo = engine.analyze(rgb, quality='balanced')
        timing['v2'].append(time.perf_counter() - t0)
        bodies = [p for p in photo.people if p.keypoints is not None]
        legacy_target = None
        if 'coco' in old:
            scores = [oks(old['coco'], t['kp'], t['area']) for t in truths]
            legacy_target = int(np.argmax(scores))
        # Greedy one-to-one matching of V2 people to ground truth by OKS.
        joints = [photo.to_oriented(p.keypoints[:17]) for p in bodies]
        table = np.array([[oks(j, t['kp'], t['area']) for j in joints] for t in truths]).reshape(len(truths), len(bodies))
        assignment = {}
        work = table.copy()
        while work.size and work.max() > 0:
            ti, pi = np.unravel_index(int(work.argmax()), work.shape)
            assignment[ti] = pi
            work[ti, :] = -1
            work[:, pi] = -1
        for ti, truth in enumerate(truths):
            others = [t for k, t in enumerate(truths) if k != ti]
            record = {'image': info['file_name'], 'person': truth['id'], 'people_in_photo': len(truths), 'view': view_of(truth['kp']),
                      'height_px': float(truth['box'][3])}
            if legacy_target == ti:
                record['legacy'] = score(old['coco'], old['mask'] > .5, old.get('chest'), truth, others, masks[ti], (w, h))
            if ti in assignment:
                p = bodies[assignment[ti]]
                chest = p.regions.get('chest')
                center = photo.to_oriented(chest.center) if chest is not None and chest.editable else None
                found = p.full_mask(photo.work_size[::-1]) >= .5
                if found.shape != (h, w):
                    found = cv2.resize(found.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST) > 0
                record['v2'] = score(joints[assignment[ti]], found, center, truth, others, masks[ti], (w, h))
                if chest is not None and not chest.editable:
                    record['v2']['chest_declined'] = list(chest.reasons)
            records.append(record)

    def table_for(subset):
        row = {}
        for name in ('legacy', 'v2'):
            got = [r[name] for r in subset if name in r]
            n = len(subset)
            oks_all = np.array([r[name]['oks'] if name in r else 0. for r in subset])
            judged = [g for g in got if 'chest_ok' in g]
            declined = [g for g in judged if g.get('chest_declined')]
            placed = [g for g in judged if not g.get('chest_declined')]
            eligible = [r for r in subset if (r.get('legacy') or r.get('v2') or {}).get('chest_ok') is not None]
            row[name] = {
                'gt_people': n, 'attempted': len(got), 'found_oks50': int((oks_all >= .5).sum()),
                'recall_oks50': float((oks_all >= .5).mean()) if n else None,
                'mean_oks_all_people': float(oks_all.mean()) if n else None,
                'mean_oks_attempted': float(np.mean([g['oks'] for g in got])) if got else None,
                'pck01_attempted': float(np.mean([g['pck'] for g in got])) if got else None,
                'mixing_attempted': float(np.mean([g['mixing'] for g in got])) if got else None,
                'mask_iou_attempted': float(np.mean([g['iou'] for g in got if 'iou' in g])) if any('iou' in g for g in got) else None,
                'chest_judged': len(judged), 'chest_placed': len(placed), 'chest_declined': len(declined),
                'chest_wrong_when_placed': int(sum(not g['chest_ok'] for g in placed)),
                'chest_error_rate_placed': float(np.mean([not g['chest_ok'] for g in placed])) if placed else None,
                'chest_reasons': {why: int(sum(g['chest_why'] == why for g in placed)) for why in sorted({g['chest_why'] for g in placed if g['chest_why']})},
            }
        return row

    subsets = {'all': records, 'side_view': [r for r in records if r['view'] == 'side'],
               'front_or_back': [r for r in records if r['view'] == 'front_or_back'],
               'small(<250px tall)': [r for r in records if r['height_px'] < 250],
               'photos_with_3plus_people': [r for r in records if r['people_in_photo'] >= 3]}
    result = {'dataset': f'OCHuman {split}', 'images': len(ids), 'people': len(records), 'definition': __doc__,
              'seconds_per_image': {k: float(np.median(v)) for k, v in timing.items()},
              'summary': {name: table_for(subset) for name, subset in subsets.items()}, 'records': records}
    Path(out).write_text(json.dumps(result, indent=1))
    for name, row in result['summary'].items():
        for engine_name, v in row.items():
            print(name, engine_name, {k: (round(x, 3) if isinstance(x, float) else x) for k, x in v.items() if k != 'chest_reasons'})


if __name__ == '__main__':
    count = int(sys.argv[sys.argv.index('--count') + 1]) if '--count' in sys.argv else 300
    main(sys.argv[1], sys.argv[2], sys.argv[3], count)
