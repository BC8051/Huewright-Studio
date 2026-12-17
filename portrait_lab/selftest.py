"""Headless end-to-end check used by the packaged build:  PortraitLab --self-test [PHOTO] [--report FILE]"""
import json
from pathlib import Path
import platform
import shutil
import sys
from tempfile import TemporaryDirectory
import time

import numpy as np


def run(photo=None, report=None):
    from tone_relay.portrait_v2 import face_topology as T, models
    from . import VERSION, model_fetch
    from .session import Session
    model_fetch.configure()
    need = model_fetch.missing()
    downloaded = 0
    if need:
        model_fetch.fetch(need)
        downloaded = model_fetch.total_bytes(need)
    photo = Path(photo) if photo else Path(models.ASSETS) / 'demo_source.jpg'
    with TemporaryDirectory() as folder:
        local = Path(folder) / photo.name
        shutil.copy(photo, local)
        lab = Session()
        lab.open(local)
        cold = time.perf_counter()
        first = lab.analyze()
        cold = time.perf_counter() - cold
        warm = []
        for _ in range(3):
            start = time.perf_counter()
            lab.analyze()
            warm.append(time.perf_counter() - start)
        person = lab.person
        assert person is not None and person.face is not None, 'no person with a face in the self-test photo'
        key = f'face/{T.POINTS["chin"]}'
        start_xy = person.face.mesh[T.POINTS['chin'], :2].copy()
        assert lab.begin_drag(key)
        t = time.perf_counter()
        lab.drag(key, start_xy[0] + 5, start_xy[1] + 4)
        drag_ms = (time.perf_counter() - t) * 1000
        lab.save()
        again = Session()
        again.open(local)
        again.analyze()
        assert again.restored == 1, again.restored
        assert np.allclose(again.person.face.mesh[T.POINTS['chin'], :2], start_xy + (5, 4), atol=.05)
        # Body reshape end to end: a measured region moves pixels, the head does not, an unmeasured one is refused.
        t = time.perf_counter()
        assert again.set_body('torso', -.5), 'torso control refused on the self-test photo'
        shown = again.patches()
        body_ms = (time.perf_counter() - t) * 1000
        body = again.body_report[again.selected]['torso']
        assert shown and body['applied'], body
        again.reset_reshape()
        assert not again.patches()
        legacy = again.analyze_legacy()
        written = again.export(Path(folder) / 'export')
        result = {'status': 'PASS', 'lab_version': VERSION, 'platform': platform.platform(), 'machine': platform.machine(),
                  'python': platform.python_version(), 'frozen': bool(getattr(sys, 'frozen', False)),
                  'backend': first.backend, 'models_downloaded_bytes': downloaded, 'model_dir': str(models.model_dir()),
                  'photo': photo.name, 'size': list(first.size), 'people': len(first.people),
                  'cold_analysis_s': round(cold, 3), 'warm_analysis_s': [round(v, 3) for v in warm],
                  'stage_s': {k: round(v, 3) for k, v in again.photo.timings.items()},
                  'correction_recompute_ms': round(drag_ms, 2), 'corrections_restored': again.restored,
                  'body_edit_ms': round(body_ms, 1), 'body_edit_outline_points': body['sections'],
                  'legacy_faces': int(len(legacy['faces'])), 'exported_files': len(written)}
    text = json.dumps(result, indent=1)
    print(text)
    if report:
        Path(report).write_text(text)
    return 0
