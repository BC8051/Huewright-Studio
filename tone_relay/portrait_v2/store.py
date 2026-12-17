"""Sidecar persistence of Portrait V2 analysis and manual corrections (JSON, no pixels, no model output images)."""
import json
from pathlib import Path

import numpy as np

from . import ENGINE_VERSION, SCHEMA_VERSION, engine

SUFFIX = '.tonerelay-portrait.json'


def sidecar(photo_path):
    return Path(str(photo_path) + SUFFIX)


def _region(region):
    return {'center': None if region.center is None else [round(float(v), 2) for v in region.center],
            'half_width': round(region.half_width, 2), 'half_length': round(region.half_length, 2),
            'visibility': round(region.visibility, 3), 'confidence': round(region.confidence, 3),
            'editable': region.editable, 'reasons': list(region.reasons),
            'evidence': {k: (round(v, 4) if isinstance(v, float) else v) for k, v in region.evidence.items()}}


def export(photo):
    """Plain-data description of an analysis: what the Lab saves and what other features consume."""
    people = []
    for p in photo.people:
        item = {'id': p.id, 'source': p.source, 'box': [round(float(v), 2) for v in p.box], 'score': round(p.score, 4),
                'confidence': round(p.confidence, 4), 'notes': list(p.notes),
                'corrections': p.corrections, 'detected': p.detected, 'summary': p.summary(),
                'legs': {k: v for k, v in p.legs.items()},
                'orientation': {k: (float(v) if isinstance(v, (float, np.floating)) else v) for k, v in p.orientation.items()
                                if k in ('view', 'frontness', 'facing', 'facing_source', 'back', 'hips')},
                'regions': {name: _region(r) for name, r in p.regions.items()}}
        if p.keypoints is not None:
            item['keypoints'] = np.round(p.keypoints, 2).tolist()
            item['keypoint_scores'] = np.round(p.keypoint_scores, 3).tolist()
        if p.face is not None:
            f = p.face
            item['face'] = {'mesh': np.round(f.mesh, 2).tolist(), 'score': round(f.score, 4), 'confidence': round(f.confidence, 4),
                            'roll': round(f.roll, 2), 'yaw': round(f.yaw, 2), 'pitch': round(f.pitch, 2),
                            'visibility': f.visibility, 'agreement': f.agreement, 'reasons': list(f.reasons), 'source': f.source}
        people.append(item)
    return {'schema': SCHEMA_VERSION, 'engine': ENGINE_VERSION, 'quality': photo.quality, 'size': list(photo.size),
            'image_sha256': photo.image_sha256, 'models': photo.models, 'backend': photo.backend,
            'timings': {k: round(v, 4) for k, v in photo.timings.items()}, 'people': people}


def save(photo, photo_path):
    path = sidecar(photo_path)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(export(photo), ensure_ascii=False), encoding='utf-8')
    temp.replace(path)
    return path


def _iou(a, b):
    x0, y0, x1, y1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x1 - x0) * max(0, y1 - y0)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.


def apply_saved(photo, photo_path):
    """Re-apply saved manual corrections to a fresh analysis of the same image. Returns the number applied.

    People are matched by box overlap, never by list position, so a changed detection order cannot move a
    correction onto someone else. A sidecar for different pixels is refused.
    """
    path = sidecar(photo_path)
    if not path.is_file():
        return 0
    saved = json.loads(path.read_text(encoding='utf-8'))
    if saved.get('schema') != SCHEMA_VERSION:
        raise ValueError(f'Unsupported portrait sidecar schema {saved.get("schema")}')
    if saved.get('image_sha256') and photo.image_sha256 and saved['image_sha256'] != photo.image_sha256:
        raise ValueError('Portrait sidecar belongs to different image content')
    applied = 0
    free = list(photo.people)
    for old in saved['people']:
        if not old.get('corrections') or not free:
            continue
        match = max(free, key=lambda p: _iou(p.box, old['box']))
        if _iou(match.box, old['box']) < .5:
            continue
        free.remove(match)
        for key, fix in old['corrections'].items():
            kind = key.split('/')[0]
            if (kind == 'body' and match.keypoints is None) or (kind == 'face' and match.face is None):
                continue
            engine.set_point(match, key, fix['xy'], locked=fix.get('locked', False), update=False)
            applied += 1
        engine.recompute(match)
    return applied
