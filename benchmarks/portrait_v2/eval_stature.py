"""Leg length / height (row stretch) on real photos: how often it is offered, why not, and what it does when applied.

    python -m benchmarks.portrait_v2.eval_stature <image dir> out.json [--images 100]

Per foreground person: offered or the reason it is refused; at leg_length = +1: share scaled back for lack of room above
the head, how far the hips move, the smallest area ratio (fold-over would be <= 0), time to resample the photo, and
whether another foreground person stands in the stretched rows (they are stretched too - a stated limitation).
There is no ground truth for "correct" leg length; this measures behaviour, not beauty.
"""
import glob
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np

from tone_relay.portrait_v2 import body_reshape, engine, warp


def main(root, out, count=100):
    rows, reasons = [], {}
    for fn in sorted(glob.glob(str(Path(root) / '*.jpg')))[:count]:
        rgb = cv2.imread(fn)[..., ::-1].copy()
        photo = engine.analyze(rgb, quality='balanced')
        people = [p for p in photo.people if not p.background]
        for person in people:
            state = body_reshape.availability(person)['leg_length']
            if not state['editable']:
                reasons[state['reasons'][0]] = reasons.get(state['reasons'][0], 0) + 1
                rows.append({'file': Path(fn).name, 'person': person.id, 'offered': False, 'reason': state['reasons'][0]})
                continue
            field, report = body_reshape.stature_field(person, {'leg_length': 1.})
            entry = report['leg_length']
            start = time.perf_counter()
            result = warp.apply(rgb, field, photo.scale)
            seconds = time.perf_counter() - start
            lo, hi = entry['rows'][0], entry['rows'][3]
            shared = sum(1 for q in people if q is not person and q.box[1] < hi and q.box[3] > lo)
            rows.append({'file': Path(fn).name, 'person': person.id, 'offered': True, 'applied': bool(entry['applied']),
                         'limited': entry['limited'], 'shift_px': entry['shift'], 'min_area_ratio': field.min_jacobian,
                         'feet_out_of_frame': entry['feet_out_of_frame'], 'others_in_rows': shared, 'seconds': seconds,
                         'same_size': result.shape == rgb.shape})
        print(len(rows), flush=True)
    offered = [r for r in rows if r['offered']]
    summary = {'people': len(rows), 'offered': len(offered), 'refused': reasons,
               'applied': sum(r['applied'] for r in offered), 'scaled_back': sum(r['limited'] < 1 for r in offered),
               'feet_out_of_frame': sum(r['feet_out_of_frame'] for r in offered),
               'with_another_person_in_the_rows': sum(r['others_in_rows'] > 0 for r in offered),
               'min_area_ratio': min((r['min_area_ratio'] for r in offered), default=None),
               'seconds_median': float(np.median([r['seconds'] for r in offered])) if offered else None,
               'frame_kept': all(r['same_size'] for r in offered)}
    Path(out).write_text(json.dumps({'summary': summary, 'rows': rows}, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], int(sys.argv[sys.argv.index('--images') + 1]) if '--images' in sys.argv else 100)
