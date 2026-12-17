"""Face landmark NME on the WFLW test crops (PFLD packaging, 2,500 faces, 112 px).

Each crop is enlarged 4x and reflect-padded so both engines see the same 896 px image with context.
NME = mean point error / inter-ocular distance (outer eye corners), over points with an unambiguous
mesh correspondence. This is not the standard 98-point WFLW NME: the mesh has no 98-point definition.

  python -m benchmarks.portrait_v2.eval_wflw DATA_DIR OUT.json [--limit N]
"""
import csv
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np

from tone_relay import portrait_landmarks as legacy_mesh
from tone_relay.portrait_v2 import facemesh
from tone_relay.retouch import _model_bytes

# WFLW index -> mesh vertex. Eye corners, nose tip/base, mouth corners, lip midpoints, chin, pupils, inner brows.
PAIRS = ((60, 33), (64, 133), (68, 362), (72, 263), (54, 4), (57, 2), (76, 61), (82, 291), (79, 0), (85, 17),
         (16, 152), (96, 468), (97, 473), (37, 107), (42, 336))
FIVE = (96, 97, 54, 76, 82)          # what the 2.3.3 warp actually consumes: eyes, nose, mouth corners
ATTRIBUTES = ('pose', 'expression', 'illumination', 'makeup', 'occlusion', 'blur')


def prepare(path):
    crop = cv2.imread(str(path))
    big = cv2.resize(crop, (448, 448), interpolation=cv2.INTER_CUBIC)
    return cv2.copyMakeBorder(big, 224, 224, 224, 224, cv2.BORDER_REFLECT_101)


def main(root, out, limit=None):
    root = Path(root)
    rows = list(csv.reader((root / 'labels.csv').open()))[:limit]
    detector = cv2.FaceDetectorYN.create('onnx', _model_bytes('face.onnx'), np.empty(0, np.uint8), (896, 896), .77, .3, 80)
    net = legacy_mesh._landmarker()
    records = []
    started = time.time()
    for row in rows:
        truth = np.array(row[:196], np.float32).reshape(98, 2) * 448 + 224
        attributes = [int(v) for v in row[196:202]]
        bgr = prepare(root / 'imgs' / Path(row[-1]).name)
        rgb = np.ascontiguousarray(bgr[..., ::-1])
        inter = float(np.linalg.norm(truth[60] - truth[72]))
        record = {'file': Path(row[-1]).name, 'attributes': attributes, 'interocular': inter}
        _, found = detector.detect(bgr)
        target = truth[[p for p, _ in PAIRS]]
        if found is not None and len(found):
            center = truth.mean(0)
            face = found[np.argmin(np.linalg.norm(found[:, :2] + found[:, 2:4] / 2 - center, axis=1))]
            if np.linalg.norm(face[:2] + face[2:4] / 2 - center) < .6 * inter * 2:
                # Legacy: one mesh pass on the detector ROI, as tone_relay/portrait_landmarks.py does.
                x, y, w, h = face[:4]
                eyes = face[6:8] - face[4:6]
                eyes = eyes if eyes[0] >= 0 else -eyes
                angle = float(np.degrees(np.arctan2(eyes[1], eyes[0])))
                decoded, score = legacy_mesh._predict_mesh((rgb.astype(np.uint16) * 257), net,
                                                           np.array((x + .5 * w, y + .47 * h), np.float32), angle, 1.5 * max(w, h))
                if score >= .85:
                    record['legacy_mesh'] = float(np.linalg.norm(decoded[[m for _, m in PAIRS]] - target, axis=1).mean() / inter)
                five = np.array((face[4:6], face[6:8], face[8:10], face[10:12], face[12:14]))
                record['legacy_five'] = float(np.linalg.norm(five - truth[list(FIVE)], axis=1).mean() / inter)
                fitted = facemesh.from_detector(rgb, face)
                if fitted is not None and fitted.score >= .5:
                    mesh = fitted.mesh[:, :2]
                    record['v2_mesh'] = float(np.linalg.norm(mesh[[m for _, m in PAIRS]] - target, axis=1).mean() / inter)
                    record['v2_five'] = float(np.linalg.norm(mesh[[468, 473, 4, 61, 291]] - truth[list(FIVE)], axis=1).mean() / inter)
                    record['v2_confidence'] = fitted.confidence
                    record['v2_yaw'] = fitted.yaw
        records.append(record)

    def summary(key, subset):
        values = [r[key] for r in subset if key in r]
        missing = len(subset) - len(values)
        if not values:
            return {'n': len(subset), 'missing': missing}
        values = np.array(values)
        return {'n': len(subset), 'missing': missing, 'nme_mean': float(values.mean()), 'nme_median': float(np.median(values)),
                'fail_gt_10pct': int((values > .10).sum()),
                'failure_rate': float(((values > .10).sum() + missing) / len(subset))}

    subsets = {'all': records, 'normal': [r for r in records if not any(r['attributes'])]}
    for i, name in enumerate(ATTRIBUTES):
        subsets[name] = [r for r in records if r['attributes'][i]]
    result = {'dataset': 'WFLW test (PFLD crops)', 'faces': len(records), 'seconds': time.time() - started,
              'pairs': PAIRS, 'definition': __doc__,
              'summary': {name: {key: summary(key, subset) for key in ('legacy_five', 'legacy_mesh', 'v2_five', 'v2_mesh')}
                          for name, subset in subsets.items()}, 'records': records}
    Path(out).write_text(json.dumps(result, indent=1))
    for name, table in result['summary'].items():
        print(name, {k: (round(v.get('nme_mean', -1), 4), round(v.get('failure_rate', 1), 3), v['n']) for k, v in table.items()})


if __name__ == '__main__':
    limit = int(sys.argv[sys.argv.index('--limit') + 1]) if '--limit' in sys.argv else None
    main(sys.argv[1], sys.argv[2], limit)
