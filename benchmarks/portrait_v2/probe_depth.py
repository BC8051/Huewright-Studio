"""Feasibility probe: what would monocular depth add to the body analysis? (Not part of the engine.)

    python -m benchmarks.portrait_v2.probe_depth <dir containing ochuman/> <split> <depth model .onnx> out.json [--images 60]

Model: Depth Anything V2 Small (Apache-2.0), ONNX export `onnx-community/depth-anything-v2-small`.
Measured per photo: inference time, memory. Per person:
  facing   for turned bodies whose facing V2 already knows from the nose or feet: does "the chest points from the
           nearer shoulder towards the farther one" give the same sign? (decides whether depth can fill unknown cases)
  apex     for front views: after removing the lean of the torso, where along shoulder->hip is the nearest point,
           and how far does it stand out? (V2 currently uses the fixed prior t = 0.34)
There is no ground truth for either in OCHuman; this reports agreement and distributions, not accuracy.
"""
import json
from pathlib import Path
import resource
import sys
import time

import cv2
import numpy as np
import onnxruntime as ort

from tone_relay.portrait_v2 import engine

from .common import read_rgb
from .eval_ochuman import load

MEAN, STD = np.array((.485, .456, .406), np.float32), np.array((.229, .224, .225), np.float32)


def depth_map(session, rgb, side=518):
    h, w = rgb.shape[:2]
    k = side / max(h, w)
    nh, nw = max(14, round(h * k / 14) * 14), max(14, round(w * k / 14) * 14)
    x = (cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_AREA).astype(np.float32) / 255 - MEAN) / STD
    out = session.run(None, {session.get_inputs()[0].name: x.transpose(2, 0, 1)[None]})[0][0]
    return cv2.resize(out.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)      # larger = nearer


def main(root, split, model, out, count=60):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(model, options, providers=['CPUExecutionProvider'])
    images, people = load(root, split)
    rows, times = [], []
    base = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    for image_id in sorted(people)[:count]:
        rgb = read_rgb(Path(root) / 'ochuman' / 'images' / images[image_id]['file_name'])
        photo = engine.analyze(rgb, quality='balanced')
        t0 = time.perf_counter()
        depth = depth_map(session, rgb)
        times.append(time.perf_counter() - t0)
        blur = cv2.GaussianBlur(depth, (0, 0), max(2., .004 * max(rgb.shape[:2])))
        h, w = depth.shape

        def at(p):
            x, y = photo.to_oriented(np.asarray(p, np.float32)[None])[0]
            return float(blur[int(np.clip(round(y), 0, h - 1)), int(np.clip(round(x), 0, w - 1))])

        for person in photo.people:
            info = person.orientation
            if person.keypoints is None or 'axis' not in info:
                continue
            row = {'image': images[image_id]['file_name'], 'person': person.id, 'view': info['view'], 'frontness': float(info['frontness']),
                   'facing': float(info.get('facing', 0.)), 'facing_source': info.get('facing_source', '')}
            scores = person.keypoint_scores
            if scores[5] >= .3 and scores[6] >= .3:
                left, right = person.keypoints[5], person.keypoints[6]
                near, far = (left, right) if at(left) > at(right) else (right, left)
                spread = float(np.std([at(p) for p in (left, right)]) / (np.std(blur) + 1e-6))
                row['depth_facing'] = float(np.sign(far[0] - near[0]))
                row['shoulder_depth_gap'] = spread
            chest = person.regions.get('chest')
            if chest is not None and chest.editable and info['frontness'] >= .62 and info.get('hips'):
                ts = np.linspace(.08, .75, 40)
                line = info['shoulder'][None] + ts[:, None] * (info['axis'] * info['length'])[None]
                values = np.array([at(p) for p in line])
                trend = np.polyval(np.polyfit(ts, values, 1), ts)
                resid = values - trend
                k = int(np.argmax(resid))
                row['apex_t'] = float(ts[k])
                row['apex_prominence'] = float(resid[k] / (np.std(blur) + 1e-6))
                row['prior_t'] = float(chest.evidence.get('level_t', .34))
            rows.append(row)
        print(len(rows), images[image_id]['file_name'], flush=True)
    turned = [r for r in rows if r['frontness'] < .62 and r['facing'] and 'depth_facing' in r]
    agree = [r['depth_facing'] == np.sign(r['facing']) for r in turned]
    clear = [r for r in turned if r['shoulder_depth_gap'] > .15]
    unknown = [r for r in rows if r['frontness'] < .62 and not r['facing']]
    apex = [r for r in rows if 'apex_t' in r]
    summary = {
        'photos': len(times), 'people': len(rows), 'model': Path(model).name,
        'depth_seconds_p50': float(np.median(times)), 'depth_seconds_p95': float(np.percentile(times, 95)),
        'peak_rss_mib_whole_process': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 'rss_before_first_photo_mib': base / 1024,
        'turned_with_known_facing': len(turned), 'depth_agrees_with_known_facing': int(np.sum(agree)),
        'turned_with_clear_shoulder_gap': len(clear),
        'agree_when_gap_clear': int(np.sum([r['depth_facing'] == np.sign(r['facing']) for r in clear])),
        'turned_with_unknown_facing': len(unknown), 'unknown_that_depth_could_fill': sum('depth_facing' in r for r in unknown),
        'front_chests': len(apex),
        'apex_t_quartiles': [float(v) for v in np.percentile([r['apex_t'] for r in apex], (25, 50, 75))] if apex else None,
        'apex_within_0.24_0.46': int(np.sum([.24 <= r['apex_t'] <= .46 for r in apex])),
        'apex_at_end_of_range': int(np.sum([r['apex_t'] < .1 or r['apex_t'] > .72 for r in apex])),
        'apex_prominence_median': float(np.median([r['apex_prominence'] for r in apex])) if apex else None,
    }
    Path(out).write_text(json.dumps({'summary': summary, 'records': rows}, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == '__main__':
    count = int(sys.argv[sys.argv.index('--images') + 1]) if '--images' in sys.argv else 60
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], count)
