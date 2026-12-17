"""Feature-reshape engine on real faces (300W): accuracy of the requested move, leakage onto neighbouring
features, fold-over, and cost, for three interpolators and against the 2.3.3 oval warp.

For every face and every control at +1 and -1 (both sides):
  residual    max |achieved - requested| vertex move / inter-ocular (achieved = forward map of the field)
  leak        mean move of the vertices of OTHER features / mean move of the edited feature's own vertices
  outside     largest move at points 1.7x the mesh hull from the face centre / inter-ocular (must be 0)
  min_det     smallest Jacobian determinant of the backward map (<= 0 is a fold)
  limited     share of edits the engine had to scale back to keep min_det >= 0.30
Legacy comparison uses the three controls both engines have (eye size, nose width, mouth size).

  python -m benchmarks.portrait_v2.eval_reshape DIR/300W OUT.json [--faces N]
"""
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np

from tone_relay.portrait_v2 import engine, face_reshape as FR, face_topology as T, warp
from tone_relay.reshape import Reshape, portrait_warp
from .common import legacy, read_rgb
from .eval_300w import read_pts

FEATURES = {'eyes': sorted(FR.EYE['left'] | FR.EYE['right']), 'brows': sorted(FR.BROW['left'] | FR.BROW['right']),
            'nose': sorted(FR.NOSE), 'mouth': sorted(FR.LIPS), 'face_shape': sorted(FR.OVAL)}
PAIRED = (('eyes', 'eye_size', 'eyes'), ('nose', 'nose_width', 'nose'), ('mouth', 'mouth_size', 'mouth'))


def leak_of(move, group):
    own = np.linalg.norm(move[FEATURES[group]], axis=1).mean()
    rest = [i for name, idx in FEATURES.items() if name != group and name != 'face_shape' for i in idx if i not in FEATURES[group]]
    return float(np.linalg.norm(move[rest], axis=1).mean() / max(own, 1e-6)), float(own)


def leak_table(paired):
    """Compare only faces the 2.3.3 warp actually edited (it edits one primary face per photo)."""
    table = {'photos': len({p['face'] for p in paired})}
    for group in ('eyes', 'nose', 'mouth'):
        rows = [p for p in paired if p['feature'] == group and p['legacy_own'] > .004]
        table[group] = {'faces_legacy_edited': len(rows),
                        'legacy_mean': float(np.mean([p['legacy_leak'] for p in rows])), 'legacy_median': float(np.median([p['legacy_leak'] for p in rows])),
                        'v2_mean': float(np.mean([p['v2_leak'] for p in rows])), 'v2_median': float(np.median([p['v2_leak'] for p in rows])),
                        'v2_lower_on': int(sum(p['v2_leak'] < p['legacy_leak'] for p in rows))} if rows else None
    return table


def main(root, out, faces=100):
    files = sorted(Path(root).glob('*/*.pts'))
    files = files[::max(1, len(files) // faces)][:faces]        # spread over Indoor and Outdoor
    rows, paired, timing = [], [], {m: [] for m in ('piecewise', 'tps', 'mls')}
    apply_ms = []
    for n, path in enumerate(files):
        truth = read_pts(path)
        rgb = read_rgb(path.with_suffix('.png'))
        photo = engine.analyze(rgb, quality='balanced', lazy_background=True)
        center = photo.to_analysis(truth.mean(0))
        people = [p for p in photo.people if p.face is not None]
        if not people:
            continue
        person = min(people, key=lambda p: np.linalg.norm((p.face.box[:2] + p.face.box[2:]) / 2 - center))
        face = person.face
        inter = face.interocular
        if np.linalg.norm((face.box[:2] + face.box[2:]) / 2 - center) > 2 * inter:
            continue
        mesh = face.mesh[:, :2]
        c = mesh[list(T.OVAL)].mean(0)
        hull = cv2.convexHull(mesh.astype(np.float32))[:, 0]          # the profile nose lies outside the face oval
        far = c + (hull - c) * 1.7
        methods = ('piecewise', 'tps', 'mls') if n % 5 == 0 else ('piecewise',)
        for name, (_, sided) in FR.CONTROLS.items():
            for value in (1., -1.):
                params = FR.default_params()
                params[name] = [value, value] if sided else value
                want = FR.vertex_displacement(face, params)
                if not np.any(want):
                    continue                                     # hidden side: nothing requested
                for method in methods:
                    start = time.perf_counter()
                    field = FR.build_field(face, params, method=method)
                    timing[method].append(time.perf_counter() - start)
                    move = field.forward(mesh) - mesh
                    leak, own = leak_of(move, FR.GROUP_OF[name])
                    rows.append({'face': path.stem, 'control': name, 'value': value, 'method': method, 'yaw': face.yaw,
                                 'residual': float(np.linalg.norm(move - want * field.limited, axis=1).max() / inter),
                                 'leak': leak, 'own': own / inter, 'outside': float(np.abs(field.sample(far)).max() / inter),
                                 'min_det': field.min_jacobian, 'limited': field.limited})
        # Full-resolution resample cost for one typical edit.
        params = FR.default_params()
        params['eye_size'] = [1., 1.]
        field = FR.build_field(face, params)
        if field is not None:
            start = time.perf_counter()
            warp.apply(rgb, field, photo.scale)
            apply_ms.append((time.perf_counter() - start) * 1000)
        # 2.3.3: same photo, its own face row, the three shared controls at half strength.
        old = legacy(rgb, pose=False)['analysis']
        if len(old.faces):
            h, w = rgb.shape[:2]
            full_mesh = photo.to_oriented(mesh).astype(np.float32)
            for legacy_name, v2_name, group in PAIRED:
                result = portrait_warp((h, w), Reshape(**{legacy_name: .5}), old.faces, None)
                if result is None:
                    continue
                field = warp.Field((0., 0., w - 1., h - 1.), (result.offsets * (w - 1, h - 1)).astype(np.float32), 0., 1., 'legacy')
                move = field.forward(full_mesh) - full_mesh
                leak, own = leak_of(move, group)
                params = FR.default_params()
                params[v2_name] = [1., 1.] if FR.CONTROLS[v2_name][1] else 1.
                new = FR.build_field(face, params)
                if new is None:
                    continue
                move2 = new.forward(mesh) - mesh
                leak2, own2 = leak_of(move2, group)
                paired.append({'face': path.stem, 'feature': group, 'legacy_leak': leak, 'v2_leak': leak2,
                               'legacy_own': own / (inter * photo.scale), 'v2_own': own2 / inter})
        print(n, path.stem, len(rows), flush=True)

    def stats(sel):
        if not sel:
            return None
        return {'edits': len(sel), 'residual_mean': float(np.mean([r['residual'] for r in sel])),
                'residual_p95': float(np.percentile([r['residual'] for r in sel], 95)),
                'leak_mean': float(np.mean([r['leak'] for r in sel])), 'outside_max': float(max(r['outside'] for r in sel)),
                'min_det_min': float(min(r['min_det'] for r in sel)), 'folds': int(sum(r['min_det'] <= 0 for r in sel)),
                'limited_share': float(np.mean([r['limited'] < 1 for r in sel]))}

    summary = {'faces': len({r['face'] for r in rows}),
               'by_method': {m: dict(stats([r for r in rows if r['method'] == m]) or {}, build_ms_p50=float(np.percentile(timing[m], 50) * 1000) if timing[m] else None,
                                     build_ms_p95=float(np.percentile(timing[m], 95) * 1000) if timing[m] else None) for m in timing},
               'piecewise_by_group': {g: stats([r for r in rows if r['method'] == 'piecewise' and FR.GROUP_OF[r['control']] == g]) for g in FEATURES},
               'piecewise_by_control': {c: stats([r for r in rows if r['method'] == 'piecewise' and r['control'] == c]) for c in FR.CONTROLS},
               'full_resolution_apply_ms': {'p50': float(np.percentile(apply_ms, 50)), 'p95': float(np.percentile(apply_ms, 95)), 'n': len(apply_ms)},
               'legacy_vs_v2_leak': leak_table(paired)}
    Path(out).write_text(json.dumps({'definition': __doc__, 'summary': summary, 'rows': rows, 'paired': paired}, indent=1))
    print(json.dumps({k: v for k, v in summary.items() if k != 'piecewise_by_control'}, indent=1))


if __name__ == '__main__':
    faces = int(sys.argv[sys.argv.index('--faces') + 1]) if '--faces' in sys.argv else 100
    main(sys.argv[1], sys.argv[2], faces)
