"""Head size, shoulder width and neck width (body_dense) on real photos: offered or not and why, and what moves.

    python -m benchmarks.portrait_v2.eval_dense <image dir> out.json [--images 100]

Per foreground person and control, at +1 and -1: applied, scaled back to avoid folding, smallest area ratio, and how
far the field moves (analysis px, median of the forward motion) the pixels that should move and those that should not:
  head_size   head pixels should move; the trunk below the chest and the hands should not
  shoulders   the shoulder joints should move by the requested shift; head centre, hips and wrists should not
  neck        the neck outline should move; head centre and shoulder joints should not
  everyone    pixels of other detected people (should not move), 95th percentile
There is no ground truth for the "right" head or shoulder size: this measures whether the control does what it says.
"""
import glob
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np

from tone_relay.portrait_v2 import body_dense, engine
from tone_relay.portrait_v2.surface import PART


def motion(field, points):
    points = np.asarray(points, np.float32).reshape(-1, 2)
    return np.linalg.norm(field.forward(points) - points, axis=1) if len(points) else np.zeros(0)


def pixels(person, mask, limit=400):
    ys, xs = np.nonzero(mask)
    if not len(ys):
        return np.zeros((0, 2), np.float32)
    pick = np.linspace(0, len(ys) - 1, min(limit, len(ys))).astype(int)
    return np.stack((xs[pick] + person.window[0], ys[pick] + person.window[1]), 1).astype(np.float32)


def main(root, out, count=100):
    rows, refused = [], {}
    for fn in sorted(glob.glob(str(Path(root) / '*.jpg')))[:count]:
        rgb = cv2.imread(fn)[..., ::-1].copy()
        photo = engine.analyze(rgb, quality='balanced')
        for person in [p for p in photo.people if not p.background]:
            state = body_dense.state(person)
            for name in body_dense.CONTROLS:
                if not state[name]['editable']:
                    key = f'{name}: {state[name]["reasons"][0]}'
                    refused[key] = refused.get(key, 0) + 1
                    rows.append({'file': Path(fn).name, 'person': person.id, 'control': name, 'offered': False})
                    continue
                for value in (1., -1.):
                    start = time.perf_counter()
                    field, report = body_dense.field(person, {name: value})
                    ms = (time.perf_counter() - start) * 1000
                    entry = report[name]
                    row = {'file': Path(fn).name, 'person': person.id, 'control': name, 'value': value, 'offered': True,
                           'applied': bool(entry['applied']), 'limited': entry['limited'], 'ms': ms}
                    if field is not None:
                        own, parts, pts, ok = person.mask >= .5, person.parts, person.keypoints, person.keypoint_scores >= .3
                        med = lambda p: float(np.median(motion(field, p))) if len(p) else None
                        row['min_area_ratio'] = field.min_jacobian
                        others = pixels(person, person.others) if person.others is not None else np.zeros((0, 2))
                        row['others_p95'] = float(np.percentile(motion(field, others), 95)) if len(others) else None
                        hips = pts[[11, 12]][ok[[11, 12]]]
                        wrists = pts[[9, 10]][ok[[9, 10]]]
                        if name == 'head_size':
                            row['target'] = med(pixels(person, own & (parts == PART['head'])))
                            row['still'] = [med(hips), med(wrists)]
                        elif name == 'shoulders':
                            row['target'] = med(pts[[5, 6]])
                            row['requested'] = abs(entry['shift']) * entry['limited']
                            row['still'] = [med(hips), med(wrists), med(person.face.mesh[:, :2].mean(0)[None]) if person.face is not None and person.face.source == 'mesh' else None]
                        else:
                            neck = own & (parts == PART['neck'])
                            rim = neck & ~cv2.erode(neck.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
                            row['target'] = med(pixels(person, rim))
                            row['still'] = [med(pts[[5, 6]]), med(person.face.mesh[:, :2].mean(0)[None]) if person.face is not None and person.face.source == 'mesh' else None]
                    rows.append(row)
        print(len(rows), flush=True)
    summary = {'refused': refused}
    for name in body_dense.CONTROLS:
        mine = [r for r in rows if r['control'] == name]
        done = [r for r in mine if r['offered'] and r.get('min_area_ratio') is not None]
        still = [v for r in done for v in r['still'] if v is not None]
        summary[name] = {'people': len({(r['file'], r['person']) for r in mine}), 'people_offered': len({(r['file'], r['person']) for r in mine if r['offered']}),
                         'edits': len([r for r in mine if r['offered']]), 'applied': sum(r['applied'] for r in mine if r['offered']),
                         'scaled_back': sum(r['limited'] < 1 for r in done), 'scaled_below_half': sum(r['limited'] < .5 for r in done),
                         'min_area_ratio': min((r['min_area_ratio'] for r in done), default=None),
                         'target_motion_px_median': float(np.median([r['target'] for r in done if r['target'] is not None])) if done else None,
                         'still_motion_px_median': float(np.median(still)) if still else None,
                         'still_motion_px_p95': float(np.percentile(still, 95)) if still else None,
                         'others_p95_px_median': float(np.median([r['others_p95'] for r in done if r['others_p95'] is not None])) if any(r['others_p95'] is not None for r in done) else None,
                         'others_p95_px_worst': max((r['others_p95'] for r in done if r['others_p95'] is not None), default=None),
                         'ms_median': float(np.median([r['ms'] for r in done])) if done else None}
    Path(out).write_text(json.dumps({'summary': summary, 'rows': rows}, indent=1, default=lambda o: o.item()))
    print(json.dumps(summary, indent=1, default=lambda o: o.item()))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], int(sys.argv[sys.argv.index('--images') + 1]) if '--images' in sys.argv else 100)
