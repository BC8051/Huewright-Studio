"""Portrait V2 unified analysis: every person in the photo, with face, body, surface and clothing matched per person.

The networks run once per photo (or once per person on local re-detection). Manual corrections and slider
changes only call `recompute`, which is pure geometry.
"""
from dataclasses import replace
from hashlib import sha256
import time

import cv2
import numpy as np

from . import detect, facemesh, face_topology as T, models, parsing, surface, wholebody
from .schema import Person, Photo, body_key, face_key

QUALITY = {
    'fast': dict(tiles=False, pose='wholebody_m', parse_side=384, refine=False, work=1600),
    'balanced': dict(tiles=True, pose='wholebody_m', parse_side=512, refine=True, work=2560),
    'high': dict(tiles=True, pose='wholebody_l', parse_side=640, refine=True, work=3840),
}


class Cancelled(Exception):
    pass


def to_rgb8(image):
    if image.dtype == np.uint16:
        return (image >> 8).astype(np.uint8)
    if image.dtype == np.uint8:
        return image
    return np.clip(np.asarray(image, np.float32) * 255 + .5, 0, 255).astype(np.uint8)


def working_image(rgb, limit):
    """Analysis frame: the photo reduced so its long side is at most `limit`. Returns (image, oriented px per analysis px)."""
    h, w = rgb.shape[:2]
    if max(h, w) <= limit:
        return rgb, 1.
    k = limit / max(h, w)
    work = cv2.resize(rgb, (max(1, round(w * k)), max(1, round(h * k))), interpolation=cv2.INTER_AREA)
    return work, w / work.shape[1]


def _face_to_analysis(face, scale):
    """Meshes are fitted on full-resolution pixels (small faces need them) and stored in analysis pixels."""
    if face is None or scale == 1.:
        return face
    face.mesh /= scale
    face.box = face.box / scale
    if face.sparse is not None:
        face.sparse = face.sparse / scale
    return face


def _window(box, shape, pad=.08):
    h, w = shape
    x0, y0, x1, y1 = box
    px, py = pad * (x1 - x0), pad * (y1 - y0)
    return (max(0, int(x0 - px)), max(0, int(y0 - py)), min(w, int(np.ceil(x1 + px))), min(h, int(np.ceil(y1 + py))))


def _paste(inst, window):
    """Instance mask -> float mask on `window`."""
    x0, y0, x1, y1 = window
    ox, oy = inst.origin
    m = np.array(((1, 0, ox - x0), (0, 1, oy - y0)), np.float32)
    return cv2.warpAffine(inst.mask, m, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR)


def _yunet(bgr):
    detector = cv2.FaceDetectorYN.create(str(models.verify('yunet')), '', (640, 640), .75, .3, 200)
    faces = []
    h, w = bgr.shape[:2]
    for side in (1280, 640):
        s = min(1., side / max(h, w))
        small = cv2.resize(bgr, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA) if s < 1 else bgr
        detector.setInputSize(small.shape[1::-1])
        _, found = detector.detect(small)
        if found is not None:
            found = found.copy()
            found[:, :14] /= s
            faces.extend(found)
        if s == 1.:
            break
    kept = []
    for row in sorted(faces, key=lambda r: -r[14]):
        c = row[:2] + row[2:4] / 2
        if all(np.linalg.norm(c - (k[:2] + k[2:4] / 2)) > .5 * max(k[2], k[3]) for k in kept):
            kept.append(row)
    return kept


def _build_person(work, inst, cfg, detail=True):
    h, w = work.shape[:2]
    box = inst.box
    pts, scores = wholebody.keypoints(work, box, key=cfg['pose'])
    # The pose model extrapolates joints of a cropped body onto or past the frame edge; those are not observations.
    outside = (pts[:, 0] < 2) | (pts[:, 1] < 2) | (pts[:, 0] > w - 3) | (pts[:, 1] > h - 3)
    scores = np.where(outside, np.minimum(scores, .1), scores).astype(np.float32)
    window = _window(box, (h, w))
    prob = _paste(inst, window)
    if not detail:
        return Person(0, box.astype(np.float32), inst.score, window, prob, pts, scores, background=True,
                      notes=['background person: pose only; select and re-detect for clothing and face detail'])
    labels, conf, origin = parsing.parse(work, box, side=cfg['parse_side'], keypoints=pts, scores=scores)
    assert origin == window[:2] and labels.shape == prob.shape, (origin, window, labels.shape, prob.shape)
    return Person(0, box.astype(np.float32), inst.score, window, prob, pts, scores, parsing=labels, parsing_confidence=conf)


def _refine_masks(people):
    """Sharpen each instance mask with parsing and settle pixels claimed by two people."""
    for person in people:
        if person.parsing is None:
            continue
        coarse = person.mask
        fine = person.parsing != 0
        k = max(3, int(.02 * max(coarse.shape)) | 1)
        near = cv2.dilate((coarse >= .5).astype(np.uint8), np.ones((k, k), np.uint8)) > 0
        keep = (fine & near) | (coarse >= .85)
        refined = np.where(keep, np.maximum(coarse, .75), np.minimum(coarse, .25)).astype(np.float32)
        person.mask = refined
    for person in people:
        x0, y0, x1, y1 = person.window
        others = np.zeros(person.mask.shape, bool)
        for other in people:
            if other is person:
                continue
            a0, b0, a1, b1 = other.window
            ix0, iy0, ix1, iy1 = max(x0, a0), max(y0, b0), min(x1, a1), min(y1, b1)
            if ix0 >= ix1 or iy0 >= iy1:
                continue
            theirs = other.mask[iy0 - b0:iy1 - b0, ix0 - a0:ix1 - a0]
            mine = person.mask[iy0 - y0:iy1 - y0, ix0 - x0:ix1 - x0]
            # The earlier (coarse, unrefined) instance probability decides contested pixels.
            lost = (theirs >= .5) & (theirs > mine + .02)
            others[iy0 - y0:iy1 - y0, ix0 - x0:ix1 - x0] |= (theirs >= .5) & ~(mine > theirs)
            mine[lost] = np.minimum(mine[lost], .2)
        person.others = others


def _attach_objects(people, things):
    """Mark, on each person's window, the pixels a detected object covers. Where the object and the person both claim
    a pixel the more certain one wins, as between two people."""
    for person in people:
        x0, y0, x1, y1 = person.window
        covered = np.zeros(person.mask.shape, bool)
        names = set()
        for thing in things:
            a0, b0 = thing.origin
            a1, b1 = a0 + thing.mask.shape[1], b0 + thing.mask.shape[0]
            ix0, iy0, ix1, iy1 = max(x0, a0), max(y0, b0), min(x1, a1), min(y1, b1)
            if ix0 >= ix1 or iy0 >= iy1:
                continue
            theirs = thing.mask[iy0 - b0:iy1 - b0, ix0 - a0:ix1 - a0]
            mine = person.mask[iy0 - y0:iy1 - y0, ix0 - x0:ix1 - x0]
            won = (theirs >= .5) & ~(mine > theirs)
            # A "thing" that lies mostly on the person is far more often part of them (a costume, a fur collar, a
            # printed bag strap) than something separate; holding it still would freeze the body under it.
            on_person = float(((theirs >= .5) & (mine >= .5)).sum()) / max(1., float((thing.mask >= .5).sum()))
            if detect.COCO[thing.label] in detect.NOT_OBJECTS or on_person > .40:
                continue
            if won.sum() >= 24:
                covered[iy0 - y0:iy1 - y0, ix0 - x0:ix1 - x0] |= won
                names.add(detect.COCO[thing.label])
        person.objects = covered if covered.any() else None
        person.object_names = sorted(names)


def recompute(person, *, keep_face_pose=False):
    """Rebuild all derived geometry of one person from its current (possibly corrected) points. No inference."""
    if person.face is not None and person.face.source == 'mesh':
        roll, yaw, pitch = facemesh.head_pose(person.face.mesh)
        person.face = replace(person.face, roll=roll, yaw=yaw, pitch=pitch, visibility=facemesh._visibility(yaw),
                              box=np.concatenate((person.face.mesh[:, :2].min(0), person.face.mesh[:, :2].max(0))).astype(np.float32))
    if person.keypoints is None or person.mask is None:
        return person
    parts, info, regions = surface.analyze(person.keypoints, person.keypoint_scores, person.mask >= .5, person.parsing,
                                           person.window[:2], person.others)
    person.parts, person.orientation, person.regions = parts, info, regions
    person.legs = surface.leg_state(person.keypoints, person.keypoint_scores)
    if person.frame is not None and info.get('hips'):
        k, sc = person.keypoints, person.keypoint_scores
        knees = sc[13] >= surface.MIN_SCORE or sc[14] >= surface.MIN_SCORE
        if not knees and max(k[11, 1], k[12, 1]) > person.frame[1] - .08 * person.frame[1]:
            for name in ('waist', 'hips'):
                region = person.regions.get(name)
                if region is not None and region.center is not None:
                    region.confidence *= .4
                    region.editable = False
                    region.reasons += ('body is cut by the frame near the hips: their position is a guess',)
    for name, region in list(person.regions.items()):
        fix = person.corrections.get(f'region/{name}')
        if fix is not None:
            region.center = np.asarray(fix['xy'], np.float32)
            region.editable = True
            region.confidence = 1.
            region.reasons = ()
            region.evidence = dict(region.evidence, center='manual')
            if not region.half_width:
                region.half_width = float(fix.get('half_width', .1 * (person.box[3] - person.box[1])))
    return person


def _attach_face(rgb, person, cfg, scale=1.):
    block = wholebody.FACE
    face = facemesh.from_sparse(rgb, person.keypoints[block] * scale, person.keypoint_scores[block], refine=cfg['refine'])
    if face is not None and face.score < .35:
        person.notes.append('face mesh rejected: model not confident; using 68 whole-body face points only')
        face = None
    person.face = _face_to_analysis(face, scale)


def analyze(image, *, quality='balanced', progress=None, cancelled=lambda: False, image_sha256='', lazy_background=False):
    """Analyse an oriented RGB photo (uint8/uint16). Returns schema.Photo.

    lazy_background: people much smaller than the main subject get pose and mask only (interactive use);
    `redetect_person` completes one on demand. Off by default, so batch results describe every person fully.
    """
    cfg = QUALITY[quality]
    rgb = to_rgb8(image)
    h, w = rgb.shape[:2]
    timings = {}

    def step(name, fraction):
        if cancelled():
            raise Cancelled()
        if progress:
            progress(name, fraction)

    t0 = time.perf_counter()
    work, scale = working_image(rgb, cfg['work'])
    wh, ww = work.shape[:2]
    step('people', .05)
    things = []
    instances = detect.detect_people(np.ascontiguousarray(work[..., ::-1]), tiles=cfg['tiles'], cancelled=cancelled, objects=things)
    # Distant low-confidence detections (spectators, posters) are noise for retouching; keep confident ones.
    floor = .07 * wh
    instances = [i for i in instances if i.score >= .45 or (i.box[3] - i.box[1]) >= floor]
    timings['detect'] = time.perf_counter() - t0
    people = []
    largest = max((i.area for i in instances), default=1.)
    t1 = time.perf_counter()
    for i, inst in enumerate(instances):
        step('pose', .15 + .5 * i / max(1, len(instances)))
        height = inst.box[3] - inst.box[1]
        minor = lazy_background and inst.area < .04 * largest and height < .25 * wh
        people.append(_build_person(work, inst, cfg, detail=not minor))
    timings['pose_parsing'] = time.perf_counter() - t1
    _refine_masks(people)
    _attach_objects(people, things)
    t2 = time.perf_counter()
    for i, person in enumerate(people):
        step('face', .7 + .2 * i / max(1, len(people)))
        if not person.background:
            _attach_face(rgb, person, cfg, scale)
    # Faces the body detector missed (tight head shots, faces behind others) still become editable people.
    step('faces', .9)
    for row in _yunet(np.ascontiguousarray(work[..., ::-1])):
        center = row[:2] + row[2:4] / 2
        size = max(row[2], row[3])
        owner = None
        for person in people:
            if person.face is not None:
                fc = (person.face.box[:2] + person.face.box[2:]) / 2
                if np.linalg.norm(fc - center) < .5 * max(size, person.face.size):
                    owner = person
                    break
        if owner is not None:
            continue
        # A person with no accepted face whose own head keypoints sit on this detection gets it.
        for person in people:
            if person.face is None and not person.background and person.keypoint_scores[0] >= .3 \
                    and np.linalg.norm(person.keypoints[0] - center) < .6 * size:
                owner = person
                break
        full = row.copy()
        full[:14] *= scale
        face = facemesh.from_detector(rgb, full)
        if face is None or face.score < .5:
            continue
        face = _face_to_analysis(face, scale)
        if owner is not None:
            owner.face = face
        else:
            people.append(Person(0, face.box.copy(), float(row[14]), _window(face.box, (wh, ww), .2), None, None, None,
                                 face=face, source='face_only', notes=['no body found for this face']))
    timings['face'] = time.perf_counter() - t2
    t3 = time.perf_counter()
    for person in people:
        person.frame = (ww, wh)
        recompute(person)
    timings['surface'] = time.perf_counter() - t3
    people.sort(key=lambda p: -(p.box[2] - p.box[0]) * (p.box[3] - p.box[1]))
    for i, person in enumerate(people, 1):
        person.id = i
    timings['total'] = time.perf_counter() - t0
    used = {key: models.REGISTRY[key].sha256 for key in ('person_ins_s', cfg['pose'])}
    if parsing.backend() == 'segformer':
        used['parsing_b2'] = models.REGISTRY['parsing_b2'].sha256
    else:
        from ..builtin_models import FILES
        used['parsing_mediapipe'] = FILES['portrait.onnx']['sha256']
    step('done', 1.)
    return Photo((w, h), people, quality, used, timings, models.backend('person_ins_s'), image_sha256,
                 scale=float(scale), work_size=(ww, wh),
                 objects=[{'name': detect.COCO[t.label], 'score': round(t.score, 3), 'box': [round(float(v), 1) for v in t.box]} for t in things
                          if detect.COCO[t.label] not in detect.NOT_OBJECTS])


def redetect_person(photo, image, person, box=None):
    """Re-run pose, parsing and face for one person inside `box` (analysis px); other people are untouched."""
    cfg = QUALITY[photo.quality]
    rgb = to_rgb8(image)
    work, scale = working_image(rgb, cfg['work'])
    h, w = work.shape[:2]
    box = np.asarray(person.box if box is None else box, np.float32)
    pts, scores = wholebody.keypoints(work, box, key=cfg['pose'])
    outside = (pts[:, 0] < 2) | (pts[:, 1] < 2) | (pts[:, 0] > w - 3) | (pts[:, 1] > h - 3)
    scores = np.where(outside, np.minimum(scores, .1), scores).astype(np.float32)
    window = _window(box, (h, w))
    labels, conf, _ = parsing.parse(work, box, side=cfg['parse_side'], keypoints=pts, scores=scores)
    old = person.full_mask((h, w)) if person.mask is not None else np.zeros((h, w), np.float32)
    x0, y0, x1, y1 = window
    prior = old[y0:y1, x0:x1]
    fine = (labels != 0)
    mask = np.where(fine, np.maximum(prior, .75), np.minimum(prior, .25)).astype(np.float32) if prior.any() else fine.astype(np.float32) * .75
    locked = {k: v for k, v in person.corrections.items() if v.get('locked')}
    person.box, person.window, person.mask = box, window, mask
    person.keypoints, person.keypoint_scores = pts, scores
    person.parsing, person.parsing_confidence = labels, conf
    person.corrections, person.detected = {}, {}
    person.source = 'body'
    person.background = False
    person.frame = (w, h)
    person.notes = [n for n in person.notes if not n.startswith('background person')]
    _attach_face(rgb, person, cfg, scale)
    _refine_masks(photo.people)
    for key, fix in locked.items():
        set_point(person, key, fix['xy'], locked=True, update=False)
    recompute(person)
    return person


def redetect_face(photo, image, person, roi=None):
    """Re-fit the face mesh, optionally inside a user box (x0, y0, x1, y1) in analysis px."""
    rgb = to_rgb8(image)
    scale = photo.scale
    if roi is None and person.keypoints is not None:
        face = facemesh.from_sparse(rgb, person.keypoints[wholebody.FACE] * scale, person.keypoint_scores[wholebody.FACE])
    else:
        x0, y0, x1, y1 = [v * scale for v in (roi if roi is not None else person.face.box)]
        angle = person.face.roll if person.face is not None else 0.
        face = facemesh.fit(rgb, np.array(((x0 + x1) / 2, (y0 + y1) / 2), np.float32), angle, 1.5 * max(x1 - x0, y1 - y0))
    if face is not None:
        person.face = _face_to_analysis(face, scale)
        for key in [k for k in person.corrections if k.startswith('face/') and not person.corrections[k].get('locked')]:
            person.corrections.pop(key)
            person.detected.pop(key, None)
    return face


# ---- manual corrections ---------------------------------------------------------------------------------
def _mirror_delta(face, delta):
    """Reflect a displacement across the face midline (for linked left/right edits)."""
    mid = face.mesh[152, :2] - face.mesh[10, :2]
    mid = mid / max(1e-5, np.linalg.norm(mid))
    return 2 * (delta @ mid) * mid - delta


def set_point(person, key, xy, *, locked=None, linked=False, update=True):
    """Move one control point. The real geometry changes, not only the marker; derived regions are rebuilt."""
    xy = np.asarray(xy, np.float32)
    kind, _, name = key.partition('/')
    previous = person.corrections.get(key, {})
    entry = {'xy': [float(xy[0]), float(xy[1])], 'locked': previous.get('locked', False) if locked is None else bool(locked)}
    if kind == 'body':
        index = int(name)
        person.detected.setdefault(key, {'xy': person.keypoints[index].tolist(), 'score': float(person.keypoint_scores[index])})
        person.keypoints[index] = xy
        person.keypoint_scores[index] = 1.
    elif kind == 'face':
        index = int(name)
        face = person.face
        person.detected.setdefault(key, {'xy': face.mesh[index, :2].tolist()})
        delta = xy - face.mesh[index, :2]
        _drag_mesh(person, index, delta)
        if linked:
            label = next((n for n, i in T.POINTS.items() if i == index), None)
            twin = T.POINTS.get(T.mirror(label)) if label else None
            if twin is not None:
                tkey = face_key(twin)
                person.detected.setdefault(tkey, {'xy': face.mesh[twin, :2].tolist()})
                _drag_mesh(person, twin, _mirror_delta(face, delta))
                person.corrections[tkey] = {'xy': face.mesh[twin, :2].tolist(), 'locked': False}
    elif kind == 'region':
        pass
    else:
        raise KeyError(key)
    person.corrections[key] = entry
    if update:
        recompute(person)
    return person


def _drag_mesh(person, index, delta):
    """Move a mesh vertex and carry its unlocked neighbourhood smoothly, so contours stay contours."""
    mesh = person.face.mesh
    radius = .16 * person.face.size
    d = np.linalg.norm(mesh[:, :2] - mesh[index, :2], axis=1)
    weight = np.exp(-.5 * (d / max(1., radius * .5)) ** 2)
    weight[d > radius] = 0
    for key, fix in person.corrections.items():
        if key.startswith('face/'):
            weight[int(key[5:])] = 0          # points the user already placed stay where they were put
    weight[index] = 1
    mesh[:, :2] += weight[:, None] * delta


def set_lock(person, key, locked):
    if key not in person.corrections:
        kind, _, name = key.partition('/')
        xy = person.keypoints[int(name)] if kind == 'body' else person.face.mesh[int(name), :2] if kind == 'face' else person.regions[name].center
        set_point(person, key, xy, locked=locked, update=False)
    person.corrections[key]['locked'] = bool(locked)


def reset_point(person, key):
    fix = person.corrections.pop(key, None)
    original = person.detected.pop(key, None)
    if fix is None:
        return
    kind, _, name = key.partition('/')
    if kind == 'body' and original:
        person.keypoints[int(name)] = original['xy']
        person.keypoint_scores[int(name)] = original['score']
    elif kind == 'face' and original:
        delta = np.asarray(original['xy'], np.float32) - person.face.mesh[int(name), :2]
        _drag_mesh(person, int(name), delta)
    recompute(person)


def snapshot(person):
    """State needed for undo/redo of corrections."""
    return {'keypoints': None if person.keypoints is None else person.keypoints.copy(),
            'scores': None if person.keypoint_scores is None else person.keypoint_scores.copy(),
            'mesh': None if person.face is None else person.face.mesh.copy(),
            'corrections': {k: dict(v) for k, v in person.corrections.items()},
            'detected': {k: dict(v) for k, v in person.detected.items()},
            'reshape': {k: (list(v) if isinstance(v, list) else v) for k, v in person.reshape.items()},
            'body': {k: (list(v) if isinstance(v, list) else v) for k, v in person.body.items()},
            'protect': dict(person.protect), 'retouch': dict(person.retouch)}


def restore(person, state):
    if state['keypoints'] is not None:
        person.keypoints, person.keypoint_scores = state['keypoints'].copy(), state['scores'].copy()
    if state['mesh'] is not None and person.face is not None:
        person.face.mesh[:] = state['mesh']
    person.corrections = {k: dict(v) for k, v in state['corrections'].items()}
    person.detected = {k: dict(v) for k, v in state['detected'].items()}
    person.reshape = {k: (list(v) if isinstance(v, list) else v) for k, v in state.get('reshape', {}).items()}
    person.body = {k: (list(v) if isinstance(v, list) else v) for k, v in state.get('body', {}).items()}
    person.protect = dict(state.get('protect', {}))
    person.retouch = dict(state.get('retouch', {}))
    recompute(person)


def image_digest(image):
    return sha256(np.ascontiguousarray(image).tobytes()).hexdigest()
