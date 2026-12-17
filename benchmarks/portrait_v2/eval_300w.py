"""Face landmark accuracy on the 300W test set (600 in-the-wild faces, 68-point ground truth).

Both engines get the full photo. A face counts only if the engine itself found it.
NME = mean point error / inter-ocular distance (outer eye corners, the 300W convention), over the 13 points
that have an unambiguous mesh vertex: eye corners, nose tip and base, mouth corners, lip top/bottom, chin,
inner brow ends. It is NOT the 68-point 300W NME, because the mesh has no jaw/brow definition identical to iBUG.
`five` is the error of the 5 points the 2.3.3 warp really consumes (eye centres, nose tip, mouth corners).

  python -m benchmarks.portrait_v2.eval_300w DIR_WITH_01_Indoor_02_Outdoor OUT.json [--limit N]
"""
import json
from pathlib import Path
import sys
import time

import numpy as np

from tone_relay.portrait_v2 import engine
from .common import legacy, legacy_face_mesh, read_rgb

PAIRS = ((36, 33), (39, 133), (42, 362), (45, 263), (30, 4), (33, 2), (48, 61), (54, 291), (51, 0), (57, 17),
         (8, 152), (21, 107), (22, 336))
G = [g for g, _ in PAIRS]
M = [m for _, m in PAIRS]


def read_pts(path):
    lines = path.read_text().strip().splitlines()
    return np.array([l.split() for l in lines[3:71]], np.float32) - 1     # .pts files are 1-based


def five_truth(t):
    return np.array((t[36:42].mean(0), t[42:48].mean(0), t[30], t[48], t[54]))


def main(root, out, limit=None):
    files = sorted(Path(root).glob('*/*.pts'))[:limit]
    records = []
    started = time.time()
    for path in files:
        truth = read_pts(path)
        rgb = read_rgb(path.with_suffix('.png'))
        inter = float(np.linalg.norm(truth[36] - truth[45]))
        center = truth.mean(0)
        axis = (truth[45] - truth[36]) / inter
        ratio = float(np.clip(2 * ((truth[30] - truth[0]) @ axis) / max(1., (truth[16] - truth[0]) @ axis) - 1, -1, 1))
        record = {'file': f'{path.parent.name}/{path.stem}', 'interocular': inter, 'turn': abs(ratio), 'size': list(rgb.shape[:2])}
        old = legacy(rgb, pose=False)
        if len(old['faces']):
            faces = old['faces']
            centers = faces[:, :2] + faces[:, 2:4] / 2
            pick = int(np.argmin(np.linalg.norm(centers - center, axis=1)))
            if np.linalg.norm(centers[pick] - center) < inter:
                face = faces[pick]
                five = face[4:14].reshape(5, 2)
                record['legacy_five'] = float(np.linalg.norm(five - five_truth(truth), axis=1).mean() / inter)
                mesh = legacy_face_mesh(rgb, face)
                if mesh is not None:
                    record['legacy_mesh'] = float(np.linalg.norm(mesh[M] - truth[G], axis=1).mean() / inter)
        photo = engine.analyze(rgb, quality='balanced')
        candidates = [p for p in photo.people if p.face is not None]
        if candidates:
            middle = lambda p: photo.to_oriented((p.face.box[:2] + p.face.box[2:]) / 2)
            person = min(candidates, key=lambda p: np.linalg.norm(middle(p) - center))
            if np.linalg.norm(middle(person) - center) < inter:
                mesh = photo.to_oriented(person.face.mesh[:, :2])
                record['v2_mesh'] = float(np.linalg.norm(mesh[M] - truth[G], axis=1).mean() / inter)
                record['v2_five'] = float(np.linalg.norm(mesh[[468, 473, 4, 61, 291]] - five_truth(truth), axis=1).mean() / inter)
                record['v2_confidence'] = person.face.confidence
                record['v2_yaw'] = person.face.yaw
                record['v2_source'] = person.source
        record['v2_people'] = len(photo.people)
        records.append(record)

    def summary(key, subset):
        values = np.array([r[key] for r in subset if key in r])
        missing = len(subset) - len(values)
        if not len(values):
            return {'n': len(subset), 'missing': missing, 'failure_rate': 1.}
        return {'n': len(subset), 'missing': missing, 'nme_mean': float(values.mean()), 'nme_median': float(np.median(values)),
                'over_5pct': int((values > .05).sum()), 'over_10pct': int((values > .10).sum()),
                'failure_rate': float(((values > .10).sum() + missing) / len(subset))}

    subsets = {'all': records, 'frontal(turn<0.25)': [r for r in records if r['turn'] < .25],
               'turned(0.25-0.5)': [r for r in records if .25 <= r['turn'] < .5],
               'profile(turn>=0.5)': [r for r in records if r['turn'] >= .5],
               'small(interocular<60px)': [r for r in records if r['interocular'] < 60],
               'indoor': [r for r in records if r['file'].startswith('01')], 'outdoor': [r for r in records if r['file'].startswith('02')]}
    result = {'dataset': '300W test (Indoor+Outdoor)', 'faces': len(records), 'seconds': time.time() - started, 'pairs': PAIRS,
              'definition': __doc__, 'failure': 'NME > 10% of inter-ocular distance, or face not found',
              'summary': {name: {key: summary(key, subset) for key in ('legacy_five', 'legacy_mesh', 'v2_five', 'v2_mesh')}
                          for name, subset in subsets.items()}, 'records': records}
    Path(out).write_text(json.dumps(result, indent=1))
    for name, table in result['summary'].items():
        print(name, {k: (round(v.get('nme_mean', -1), 4), round(v['failure_rate'], 3), v['n']) for k, v in table.items()})


if __name__ == '__main__':
    limit = int(sys.argv[sys.argv.index('--limit') + 1]) if '--limit' in sys.argv else None
    main(sys.argv[1], sys.argv[2], limit)
