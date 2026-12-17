"""Timing and memory of Portrait V2 analysis and of the no-inference paths used while editing.

  python -m benchmarks.portrait_v2.perf OUT.json PHOTO [PHOTO ...]
Each photo is also upscaled to ~24, 40 and 61 MP to exercise full-resolution inputs (upscaled pixels carry no
extra detail: this measures cost, not accuracy). Run alone on an idle machine.
"""
import json
from pathlib import Path
import platform
import resource
import sys
import time

import cv2
import numpy as np

from portrait_lab.session import load_image
from tone_relay.portrait_v2 import engine, face_topology as T, overlay


def peak_mib():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 if sys.platform != 'darwin' else 1024 * 1024)


def percentiles(values):
    return {'p50_ms': float(np.percentile(values, 50) * 1000), 'p95_ms': float(np.percentile(values, 95) * 1000), 'n': len(values)}


def main(out, photos):
    rows = []
    for photo in photos:
        base = engine.to_rgb8(load_image(photo))
        for megapixels in (None, 24, 40, 61):
            if megapixels is None:
                rgb = base
            else:
                scale = (megapixels * 1e6 / (base.shape[0] * base.shape[1])) ** .5
                rgb = cv2.resize(base, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            for quality in ('fast', 'balanced'):
                if megapixels is not None and quality == 'fast':
                    continue
                runs = []
                for _ in range(3):
                    start = time.perf_counter()
                    analysis = engine.analyze(rgb, quality=quality, lazy_background=True)
                    runs.append(time.perf_counter() - start)
                row = {'photo': Path(photo).name, 'megapixels': round(rgb.shape[0] * rgb.shape[1] / 1e6, 1), 'quality': quality,
                       'people': len(analysis.people), 'detailed_people': sum(not p.background for p in analysis.people),
                       'first_s': round(runs[0], 3), 'repeat_s': [round(v, 3) for v in runs[1:]],
                       'stages_s': {k: round(v, 3) for k, v in analysis.timings.items()}, 'peak_rss_mib': round(peak_mib())}
                person = next((p for p in analysis.people if p.face is not None and p.keypoints is not None), None)
                if person is not None and megapixels is None and quality == 'balanced':
                    # What a slider or a dragged point costs after analysis: geometry only, no inference.
                    key = f'face/{T.POINTS["chin"]}'
                    xy = person.face.mesh[T.POINTS['chin'], :2].copy()
                    face, body, redraw = [], [], []
                    for i in range(40):
                        start = time.perf_counter()
                        engine.set_point(person, key, xy + (i % 5, i % 3), update=False)
                        face.append(time.perf_counter() - start)
                        start = time.perf_counter()
                        engine.set_point(person, 'body/5', person.keypoints[5] + (1, 0))
                        body.append(time.perf_counter() - start)
                    small = cv2.resize(rgb, None, fx=min(1., 1920 / max(rgb.shape[:2])), fy=min(1., 1920 / max(rgb.shape[:2])))
                    for _ in range(10):
                        start = time.perf_counter()
                        overlay.draw(rgb, analysis, ('silhouette', 'parts', 'clothing'))
                        redraw.append(time.perf_counter() - start)
                    row['edit'] = {'face_point_drag': percentiles(face), 'body_joint_drag_with_surface_rebuild': percentiles(body),
                                   'mask_layers_redraw_full_res': percentiles(redraw), 'window_px': list(person.mask.shape[::-1])}
                rows.append(row)
                print(row['photo'], row['megapixels'], quality, row['first_s'], row['repeat_s'], row['peak_rss_mib'], row.get('edit', ''), flush=True)
    result = {'platform': platform.platform(), 'machine': platform.machine(), 'processor': platform.processor(),
              'cpu_count': __import__('os').cpu_count(), 'python': platform.python_version(),
              'backend': 'CPUExecutionProvider (ONNX Runtime)', 'note': 'peak RSS is cumulative for the process', 'rows': rows}
    Path(out).write_text(json.dumps(result, indent=1))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2:])
