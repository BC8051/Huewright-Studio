"""Body reshape on real crowded photos (OCHuman): what moves, what must not, and which sliders do nothing.

    python -m benchmarks.portrait_v2.eval_body <dir containing ochuman/> <split> out.json [--images 120]

For every annotated person both engines found, each control is set to -0.6 and +0.6.
Ground-truth instance masks (not either engine's own masks) decide where displacement is allowed:
  target_move  largest displacement inside the edited person's mask (px) - 0 means the slider did nothing
  other_leak   p99 displacement inside OTHER people's masks, as a fraction of target_move
V2-only numbers come from its own report: how the requested width change was reached, what was held, fold-overs, time.
"""
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np

from tone_relay import reshape as legacy_reshape
from tone_relay.portrait_segments import segment_portrait
from tone_relay.portrait_v2 import body_reshape, engine, warp

from .common import legacy, oks, read_rgb
from .eval_ochuman import decode, load

VALUE = .6
# V2 control -> the 2.3.3 slider that claims the same job
LEGACY_NAME = {'upper_arms': 'arms', 'forearms': 'arms', 'chest': 'bust_width', 'waist': 'waist', 'hips': 'hips', 'torso': 'body',
               'thighs': 'thighs', 'calves': 'calves'}
DEAD = .75      # px at photo resolution: below this nothing visible happened


def dense(field, shape, scale):
    """Displacement magnitude of a V2 field for every pixel of the photo (oriented px)."""
    h, w = shape
    out = np.zeros((h, w), np.float32)
    x0, y0 = max(0, int(field.roi[0] * scale)), max(0, int(field.roi[1] * scale))
    x1, y1 = min(w, int(np.ceil(field.roi[2] * scale)) + 1), min(h, int(np.ceil(field.roi[3] * scale)) + 1)
    if x1 <= x0 or y1 <= y0:
        return out
    xs = (np.arange(x0, x1, dtype=np.float32) + .5) / scale - .5
    ys = (np.arange(y0, y1, dtype=np.float32) + .5) / scale - .5
    gh, gw = field.offsets.shape[:2]
    gx = np.broadcast_to(((xs - field.roi[0]) / (field.roi[2] - field.roi[0]) * (gw - 1))[None], (len(ys), len(xs))).astype(np.float32)
    gy = np.broadcast_to(((ys - field.roi[1]) / (field.roi[3] - field.roi[1]) * (gh - 1))[:, None], (len(ys), len(xs))).astype(np.float32)
    off = cv2.remap(field.offsets, gx, gy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    out[y0:y1, x0:x1] = np.hypot(off[..., 0], off[..., 1]) * scale
    return out


def legacy_dense(warped, shape):
    h, w = shape
    off = cv2.resize(warped.offsets, (w, h), interpolation=cv2.INTER_LINEAR)
    return np.hypot(off[..., 0] * (w - 1), off[..., 1] * (h - 1))


def measure(move, own, rest):
    # A forearm is well under 1 % of a person's pixels, so "did anything move" uses the maximum, not a percentile.
    target = float(move[own].max()) if own.any() else 0.
    leak = float(np.percentile(move[rest], 99)) if rest.any() else 0.
    return {'target_move': target, 'other_px': leak, 'other_leak': leak / target if target > DEAD else None, 'dead': target <= DEAD}


def main(root, split, out, count=120):
    images, people = load(root, split)
    records, skipped = [], 0
    for image_id in sorted(people)[:count]:
        info = images[image_id]
        rgb = read_rgb(Path(root) / 'ochuman' / 'images' / info['file_name'])
        h, w = rgb.shape[:2]
        truths = people[image_id]
        masks = [decode(t['seg'], h, w) for t in truths]
        old = legacy(rgb)
        photo = engine.analyze(rgb, quality='balanced')
        bodies = [p for p in photo.people if p.keypoints is not None and p.regions]
        joints = [photo.to_oriented(p.keypoints[:17]) for p in bodies]
        table = np.array([[oks(j, t['kp'], t['area']) for j in joints] for t in truths]).reshape(len(truths), len(bodies))
        legacy_target = int(np.argmax([oks(old['coco'], t['kp'], t['area']) for t in truths])) if 'coco' in old else None
        segments = None
        for ti, truth in enumerate(truths):
            if masks[ti] is None or not table.shape[1] or table[ti].max() < .5:
                skipped += 1
                continue
            person = bodies[int(table[ti].argmax())]
            own = masks[ti]
            rest = np.zeros((h, w), bool)
            for k, m in enumerate(masks):
                if k != ti and m is not None:
                    rest |= m
            rest &= ~cv2.dilate(own.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
            state = body_reshape.availability(person)
            lines = body_reshape.straight_lines(rgb, person, photo.scale)
            for control, (pair, _) in body_reshape.CONTROLS.items():
                for sign in (-1, 1):
                    value = sign * VALUE
                    row = {'image': info['file_name'], 'person': truth['id'], 'control': control, 'value': value,
                           'people_in_photo': len(truths), 'offered': bool(state[control]['editable']), 'has_neighbour': bool(rest.any())}
                    if row['offered']:
                        t0 = time.perf_counter()
                        field, report = body_reshape.build_field(person, {control: [value, value] if pair else value}, lines=lines)
                        row['build_ms'] = 1e3 * (time.perf_counter() - t0)
                        entry = report.get(control, {})
                        row.update(applied=bool(entry.get('applied')), sections=entry.get('sections', 0), held=entry.get('held', {}),
                                   carried=entry.get('carried', 0), reasons=entry.get('reasons', []))
                        if field is not None:
                            p = body_reshape.plan(person, {control: [value, value] if pair else value}, lines)
                            reached = field.forward(p.points) - p.points
                            wanted = np.linalg.norm(p.displacement, axis=1)
                            big = wanted > .5
                            row.update(min_det=field.min_jacobian, limited=field.limited, grid=list(field.offsets.shape[:2]),
                                       residual=float(np.mean(np.linalg.norm(reached - p.displacement, axis=1)[big] / wanted[big])) if big.any() else None,
                                       requested_px=float(wanted.max() * photo.scale))
                            t0 = time.perf_counter()
                            warp.apply_roi(rgb, field, photo.scale)
                            row['apply_ms'] = 1e3 * (time.perf_counter() - t0)
                            row['v2'] = measure(dense(field, (h, w), photo.scale), own, rest)
                        else:
                            row['v2'] = {'target_move': 0., 'other_px': 0., 'other_leak': None, 'dead': True}
                    if legacy_target == ti and old['analysis'].pose is not None and control in LEGACY_NAME:
                        if segments is None:
                            segments = segment_portrait(rgb.astype(np.uint16) * 257, old['analysis'].faces)
                        cfg = legacy_reshape.Reshape(**{LEGACY_NAME[control]: value})
                        warped = legacy_reshape.portrait_warp((w, h), cfg, old['analysis'].faces, old['analysis'].pose, segments=segments)
                        row['legacy'] = (measure(legacy_dense(warped, (h, w)), own, rest) if warped is not None
                                         else {'target_move': 0., 'other_px': 0., 'other_leak': None, 'dead': True})
                    records.append(row)
        print(len(records), info['file_name'], flush=True)

    def table_for(rows):
        offered = [r for r in rows if r['offered']]
        applied = [r for r in offered if r.get('applied')]
        both = [r for r in rows if 'legacy' in r and r['offered']]
        mean = lambda xs: float(np.mean(xs)) if len(xs) else None
        pct = lambda xs, q: float(np.percentile(xs, q)) if len(xs) else None
        leak = lambda rs, key: [r[key]['other_leak'] for r in rs if r['has_neighbour'] and r[key]['other_leak'] is not None]
        paired = [r for r in both if r['has_neighbour'] and r['v2']['other_leak'] is not None and r['legacy']['other_leak'] is not None]
        return {
            'edits': len(rows), 'offered': len(offered), 'declined_with_reason': len(rows) - len(offered),
            'applied': len(applied), 'offered_but_not_applied': len(offered) - len(applied),
            'v2_dead_while_reported_applied': sum(r['v2']['dead'] for r in applied),
            'v2_residual_mean': mean([r['residual'] for r in applied if r.get('residual') is not None]),
            'v2_limited': sum(r.get('limited', 1) < 1 for r in applied), 'v2_folds': sum(r.get('min_det', 1) <= 0 for r in applied),
            'v2_min_det_worst': min((r['min_det'] for r in applied if 'min_det' in r), default=None),
            'v2_other_leak_mean': mean(leak(applied, 'v2')), 'v2_other_leak_p95': pct(leak(applied, 'v2'), 95),
            'v2_other_px_p95': pct([r['v2']['other_px'] for r in applied if r['has_neighbour']], 95),
            'v2_other_under_1px': mean([r['v2']['other_px'] < 1 for r in applied if r['has_neighbour']]),
            'v2_other_over_5px': mean([r['v2']['other_px'] > 5 for r in applied if r['has_neighbour']]),
            'legacy_other_under_1px': mean([r['legacy']['other_px'] < 1 for r in both if r['has_neighbour'] and not r['legacy']['dead']]),
            'legacy_other_over_5px': mean([r['legacy']['other_px'] > 5 for r in both if r['has_neighbour'] and not r['legacy']['dead']]),
            'build_ms_p50': pct([r['build_ms'] for r in applied], 50), 'build_ms_p95': pct([r['build_ms'] for r in applied], 95),
            'apply_ms_p50': pct([r['apply_ms'] for r in applied if 'apply_ms' in r], 50),
            'apply_ms_p95': pct([r['apply_ms'] for r in applied if 'apply_ms' in r], 95),
            'same_person_pairs': len(both), 'legacy_dead': sum(r['legacy']['dead'] for r in both),
            'v2_dead_or_not_applied_same_pairs': sum(r['v2']['dead'] for r in both),
            'paired_leak_n': len(paired), 'legacy_other_leak_mean': mean([r['legacy']['other_leak'] for r in paired]),
            'v2_other_leak_mean_same_pairs': mean([r['v2']['other_leak'] for r in paired]),
            'v2_lower_leak': sum(r['v2']['other_leak'] < r['legacy']['other_leak'] for r in paired),
        }

    held = {}
    for r in records:
        for k, n in r.get('held', {}).items():
            held[k] = held.get(k, 0) + n
    summary = {'images': min(count, len(people)), 'people': len({(r['image'], r['person']) for r in records}), 'people_skipped_not_found': skipped,
               'value': VALUE, 'all': table_for(records),
               'by_control': {c: table_for([r for r in records if r['control'] == c]) for c in body_reshape.CONTROLS},
               'held_edges': dict(sorted(held.items(), key=lambda kv: -kv[1]))}
    Path(out).write_text(json.dumps({'summary': summary, 'records': records}, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == '__main__':
    count = int(sys.argv[sys.argv.index('--images') + 1]) if '--images' in sys.argv else 120
    main(sys.argv[1], sys.argv[2], sys.argv[3], count)
