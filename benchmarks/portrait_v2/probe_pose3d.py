"""Feasibility probe: does a 3D whole-body pose model (RTMW3D) give the torso direction that V2 now infers from
2D ratios? (Not part of the engine.)

    python -m benchmarks.portrait_v2.probe_pose3d <dir containing ochuman/> <split> <rtmw3d .onnx> out.json [--images 60]

Per person: depth (z) of the 17 body joints from RTMW3D on the same box V2 used. Reported:
  sign       which z direction is "towards the camera", calibrated on faces: the nose is in front of the ears
  facing     turned bodies whose facing V2 knows from nose/feet: does the 3D shoulder line give the same side?
  constancy  shoulder length in 3D (sqrt(dx^2 + (k dz)^2)) relative to torso length should not depend on the view;
             k is the z unit that makes it most constant
OCHuman has no orientation labels, so this measures agreement and consistency, not accuracy.
"""
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np
import onnxruntime as ort

from tone_relay.portrait_v2 import engine
from tone_relay.portrait_v2.wholebody import MEAN, STD

from .common import read_rgb
from .eval_ochuman import load


def pose3d(session, rgb, box, padding=1.25):
    """(133 x 3 points: x, y in image px, z in model bins scaled to image px; 133 scores)."""
    width, height = 288, 384
    x0, y0, x1, y1 = map(float, box)
    center = np.array(((x0 + x1) / 2, (y0 + y1) / 2), np.float32)
    w, h = (x1 - x0) * padding, (y1 - y0) * padding
    if w > h * width / height:
        h = w * height / width
    else:
        w = h * width / height
    to_model = np.array(((width / w, 0, width / 2 - center[0] * width / w), (0, height / h, height / 2 - center[1] * height / h)), np.float32)
    roi = cv2.warpAffine(rgb, to_model, (width, height), flags=cv2.INTER_LINEAR)
    tensor = ((roi.astype(np.float32) - MEAN) / STD).transpose(2, 0, 1)[None]
    sx, sy, sz = session.run(None, {session.get_inputs()[0].name: np.ascontiguousarray(tensor)})
    px, py, pz = sx[0].argmax(1) / 2., sy[0].argmax(1) / 2., sz[0].argmax(1) / 2.
    score = np.minimum(sx[0].max(1), sy[0].max(1))
    k = w / width
    pts = np.stack((px * k + center[0] - w / 2, py * k + center[1] - h / 2, pz * k), 1)
    return pts.astype(np.float32), np.clip(score, 0, 1).astype(np.float32)


def main(root, split, model, out, count=60):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(model, options, providers=['CPUExecutionProvider'])
    images, people = load(root, split)
    rows, times = [], []
    for image_id in sorted(people)[:count]:
        rgb = read_rgb(Path(root) / 'ochuman' / 'images' / images[image_id]['file_name'])
        photo = engine.analyze(rgb, quality='balanced')
        work, _ = engine.working_image(rgb, engine.QUALITY['balanced']['work'])
        for person in photo.people:
            info = person.orientation
            if person.keypoints is None or 'axis' not in info:
                continue
            t0 = time.perf_counter()
            p, s = pose3d(session, work, person.box)
            times.append(time.perf_counter() - t0)
            row = {'image': images[image_id]['file_name'], 'person': person.id, 'view': info['view'], 'frontness': float(info['frontness']),
                   'facing': float(info.get('facing', 0.)), 'back': bool(info['back']), 'hips': bool(info.get('hips')),
                   'xy_diff_px': float(np.median(np.linalg.norm(p[5:13, :2] - person.keypoints[5:13], axis=1))),
                   'length': float(info['length'])}
            if min(s[0], s[3], s[4]) > .5 and info['frontness'] > .62 and not info['back']:
                row['nose_minus_ears_z'] = float(p[0, 2] - (p[3, 2] + p[4, 2]) / 2)
            if s[5] > .3 and s[6] > .3:
                d = p[5] - p[6]                      # left shoulder - right shoulder
                n = info['normal']
                row['dx'] = float(d[:2] @ n)
                row['dz'] = float(d[2])
            rows.append(row)
        print(len(rows), images[image_id]['file_name'], flush=True)
    face = np.array([r['nose_minus_ears_z'] for r in rows if 'nose_minus_ears_z' in r])
    toward = -1. if np.median(face) < 0 else 1.          # sign of z that means "nearer the camera"
    have = [r for r in rows if 'dx' in r and r['hips']]
    # Chest direction in the image: rotate the left-minus-right shoulder vector by 90 degrees about the vertical.
    # With x right and "near" positive, a person facing the camera has dx > 0, dz = 0 and the chest points near.
    for r in have:
        near = toward * r['dz']
        r['yaw_deg'] = float(np.degrees(np.arctan2(-near, r['dx'])))     # 0 front, +90 chest to image right? sign checked below
    turned = [r for r in have if r['frontness'] < .62 and r['facing'] and not r['back']]
    same = np.array([np.sign(r['yaw_deg']) == np.sign(r['facing']) for r in turned])
    flip = 1. if same.mean() >= .5 else -1.
    ks = np.linspace(.3, 3., 28)
    spread = [float(np.std([np.hypot(r['dx'], k * r['dz']) / r['length'] for r in have])
                    / np.mean([np.hypot(r['dx'], k * r['dz']) / r['length'] for r in have])) for k in ks]
    k = float(ks[int(np.argmin(spread))])
    ratio2d = [abs(r['dx']) / r['length'] for r in have]
    summary = {
        'photos': count, 'people': len(rows), 'seconds_per_person_p50': float(np.median(times)), 'seconds_per_person_p95': float(np.percentile(times, 95)),
        'xy_differs_from_rtmw_m_px_median': float(np.median([r['xy_diff_px'] for r in rows])),
        'faces_for_sign': int(len(face)), 'faces_agreeing_on_sign': int(np.sum(np.sign(face) == np.sign(np.median(face)))),
        'turned_with_known_facing': len(turned), 'pose3d_agrees_with_known_facing': int(max(same.sum(), len(same) - same.sum())),
        'turned_unknown_facing': sum(1 for r in have if r['frontness'] < .62 and not r['facing']),
        'z_unit_k': k, 'shoulder_over_torso_cv_2d': float(np.std(ratio2d) / np.mean(ratio2d)), 'shoulder_over_torso_cv_3d': float(min(spread)),
        'v2_back_views': sum(r['back'] for r in have),
        'pose3d_back_views_abs_yaw_over_110': sum(abs(np.degrees(np.arctan2(-toward * k * r['dz'], r['dx']))) > 110 for r in have),
        'both_back': sum(r['back'] and abs(np.degrees(np.arctan2(-toward * k * r['dz'], r['dx']))) > 110 for r in have),
        'toward_sign': toward, 'yaw_sign_flip': flip,
    }
    Path(out).write_text(json.dumps({'summary': summary, 'records': rows}, indent=1, default=lambda o: o.item()))
    print(json.dumps(summary, indent=1, default=lambda o: o.item()))


if __name__ == '__main__':
    count = int(sys.argv[sys.argv.index('--images') + 1]) if '--images' in sys.argv else 60
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], count)
