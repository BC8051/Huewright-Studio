"""Portrait V2 in Studio 2.4: sliders only, no skeleton or detection points (owner requirement 2026-12-17).

The research engine (research/portrait-engine-v2 @ 0e2954c, Portrait Lab 1.1.0) analyses every person once per
source frame; the sliders are geometry and pixel operations on that analysis. Edits apply to the main person
(largest non-background person, as the Lab selects) or to everyone. The person moves as a layer over an
unmoved background, uncovered background repaired with the bundled LaMa when the preview settles (Lab defaults).
There is no manual-correction entry: a control the analysis cannot support is disabled with its reason.

The analysis is computed on the settled preview frame and reused for the live drag preview with the scale
adjusted; a full-resolution export analyses the full frame again (Lab: the analysis frame is bounded anyway).
"""
from __future__ import annotations

from copy import copy
from dataclasses import dataclass, replace
import logging
import os
import threading

import numpy as np

_LOG = logging.getLogger(__name__)
SCHEMA = 'tonerelay.studio.portrait_v2/1'

SKIN = (('smooth', '磨皮'), ('even', '均勻膚色'), ('unify', '膚色統一度'), ('flyaway', '去雜毛'))
BODY = (('upper_arms', '手臂'), ('forearms', '前臂'), ('chest', '胸部'), ('waist', '腰部'), ('hips', '臀部'),
        ('torso', '軀幹寬度'), ('thighs', '大腿'), ('calves', '小腿'), ('head_size', '頭部大小'), ('shoulders', '肩寬'),
        ('neck', '頸部'), ('leg_length', '腿長'), ('height', '身高'))


_FLAG = {'file': None, 'on': False}


def research_enabled():
    """Portrait V2 uses research models whose terms are unresolved for a public release (owner decision
    2026-12-18). Off in the public release: no tab, no model download, no processing. The owner can switch it on
    with the hidden shortcut Ctrl+Alt+Shift+P (Cmd+Option+Shift+P on Mac), which keeps a flag file in the app
    data folder, or with TONERELAY_PORTRAIT_V2_RESEARCH=1. Anyone who switches it on is responsible for the
    models' terms; the source is public, so this is not a secret, only a switch kept out of the interface."""
    return os.environ.get('TONERELAY_PORTRAIT_V2_RESEARCH') == '1' or _FLAG['on']


def set_research_flag(on):
    """Persist the hidden switch in `portrait_v2_research.on` inside the app data folder. Returns the new state."""
    path = _FLAG['file']
    if path is not None:
        try:
            if on:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('Portrait V2 (research) switched on by the owner.\n', encoding='utf-8')
            else:
                path.unlink(missing_ok=True)
        except OSError as error:
            _LOG.warning('Portrait V2 switch not saved: %s', error)
    _FLAG['on'] = bool(on)
    return research_enabled()


def face_controls():
    from .face_reshape import CONTROLS
    return tuple((name, title) for name, (title, _) in CONTROLS.items())


@dataclass(frozen=True)
class PortraitV2:
    """Stored inside Retouch.v2. `values`: sorted (control, value) pairs; skin 0..1, shape -1..1."""
    enabled: bool = False
    values: tuple = ()
    scope: str = 'main'          # 'main' or 'all'
    # 3.2: ((place, values), ...): persons with values of their own, whatever the scope (one_person.py). Not written into a
    # record while it is empty.
    people: tuple = ()

    @property
    def active(self):
        return bool(research_enabled() and self.enabled and any(v for values in (self.values, *(own for _, own in self.people))
                                                                for _, v in values))

    def seen(self, place, main):
        """The edit as it is for the person at a place. `main`: he is the main person."""
        own = dict(self.people).get(place, self.values if main or self.scope == 'all' else ())
        return replace(self, values=own)

    def kept(self, place, shown, main):
        """This edit with the values of `shown` as those of the person at a place."""
        people = {**dict(self.people), place: shown.values}
        if shown.values == (self.values if main or self.scope == 'all' else ()):
            del people[place]
        return replace(self, enabled=shown.enabled, people=tuple(sorted(people.items())))

    def get(self, name, default=0.):
        return dict(self.values).get(name, default)

    def with_value(self, name, value):
        values = dict(self.values)
        if value:
            values[name] = float(value)
        else:
            values.pop(name, None)
        return replace(self, values=tuple(sorted(values.items())))


def known_controls():
    return {name for name, _ in SKIN} | {name for name, _ in BODY} | {name for name, _ in face_controls()}


def encode(edit):
    return {'schema': SCHEMA, 'enabled': bool(edit.enabled), 'scope': edit.scope,
            'values': [[k, float(v)] for k, v in edit.values],
            **({'people': [[list(place), [[k, float(v)] for k, v in own]] for place, own in edit.people]} if edit.people else {})}


def decode(data):
    if not data:
        return PortraitV2()
    try:
        if data.get('schema', SCHEMA) != SCHEMA:
            raise ValueError('unsupported portrait v2 schema')
        names, skin = known_controls(), {n for n, _ in SKIN}
        values = {}
        for name, value in data.get('values', ()):
            if name in names:
                v = float(value)
                if v == v:
                    values[name] = min(max(v, 0. if name in skin else -1.), 1.)
        scope = data.get('scope') if data.get('scope') in ('main', 'all') else 'main'
        from ..one_person import stored
        people = tuple((place, tuple((name, max(v, 0.) if name in skin else v) for name, v in own))
                       for place, own in stored(data.get('people'), names, -1.))
        return PortraitV2(bool(data.get('enabled', False)), tuple(sorted(values.items())), scope, people)
    except (ValueError, TypeError, AttributeError) as error:
        _LOG.warning('Portrait V2 record ignored: %s', error)
        return PortraitV2()


# ---------------------------------------------------------------------------------------------- models
REQUIRED = ('person_ins_s', 'wholebody_m', 'parsing_b2', 'matte_birefnet')     # with the SegFormer parser


def required():
    """Research downloads the chosen human parser needs. The MediaPipe parser uses the bundled Apache-2.0
    portrait.onnx, so SegFormer-B2 (non-commercial terms) is neither required nor offered for download."""
    from .parsing import backend
    return REQUIRED if backend() == 'segformer' else tuple(k for k in REQUIRED if k != 'parsing_b2')


def configure_models(data_dir):
    """Keep the research weights in the user's data folder (never inside the app bundle)."""
    import os
    from pathlib import Path
    _FLAG['file'] = Path(data_dir) / 'portrait_v2_research.on'
    _FLAG['on'] = _FLAG['file'].is_file()
    if not os.environ.get('TONERELAY_PORTRAIT_V2_MODELS'):
        os.environ['TONERELAY_PORTRAIT_V2_MODELS'] = str(Path(data_dir) / 'models' / 'portrait_v2')


def missing():
    from . import models
    return [k for k in required() if not models.available(k)]


def download_size(keys):
    from . import models
    return sum(models.REGISTRY[k].size for k in keys)


def licences():
    from . import models
    return [(models.REGISTRY[k].file, models.REGISTRY[k].license) for k in required()]


# ---------------------------------------------------------------------------------------------- analysis
class Analysis:
    """One engine.analyze result for one source frame (immutable from the outside)."""

    def __init__(self, photo, work, width):
        self.photo = photo
        self.work = work               # uint8 analysis frame
        self.width = width             # width of the frame `photo.scale` refers to
        # Per photo, for every frame size (2.5). The preview and the full-size frame of one photo used to keep
        # their own: the matting network and the background repair ran once for each (measured 94 s for the first
        # face edit on a Retina-sized window, 2 cores; see docs/studio/PORTRAIT-V2-SPEED-2.5.md).
        self.lock = threading.Lock()   # one matte is built at a time
        self.probabilities = {}        # person id -> the matting network's output for that person
        self.mattes = {}               # (people, matte px per analysis px) -> (matte, that scale); the last two
        self.opacity = {}              # people -> their opacity on the analysis frame (what the plates are keyed by)
        self.plates = {}               # people -> {background plate, repaired windows} on the analysis frame

    def targets(self, scope):
        people = self.photo.people
        main = [p for p in people if not p.background] or list(people)
        return main if scope == 'all' else main[:1]

    def standing(self, places):
        """{place: the person who stands there}, for places in fractions of the frame: the nearest face, else the body the
        place lies on. Each person answers to one place."""
        height, width = self.work.shape[:2]
        pairs = []
        for place in places:
            x, y = place[0] * width, place[1] * height
            for person in self.photo.people:
                away = None
                if person.face is not None:
                    low, high = person.face.mesh[:, :2].min(axis=0), person.face.mesh[:, :2].max(axis=0)
                    middle, size = (low + high) / 2, np.maximum(high - low, 1)
                    away = float(np.hypot((x - middle[0]) / size[0], (y - middle[1]) / size[1]))
                if (away is None or away >= .6) and person.mask is not None:
                    x0, y0, x1, y1 = person.window
                    on = x0 <= x < x1 and y0 <= y < y1 and person.mask[int(y - y0), int(x - x0)] >= .5
                    away = .59 if on else None
                if away is not None and away < .6:
                    pairs.append((away, place, person))
        found = {}
        for _, place, person in sorted(pairs, key=lambda pair: pair[0]):
            if place not in found and not any(person is other for other in found.values()):
                found[place] = person
        return found

    def availability(self, scope='main', place=None):
        """control -> reason it is disabled ('' = usable) for the people the sliders act on; `place`: for the person there."""
        from . import body_reshape
        people = self.targets(scope) if place is None else list(self.standing((place,)).values())
        out = {}
        if not people:
            return {name: '沒有偵測到人物' for name in known_controls()}
        has_mesh = any(p.face is not None and p.face.source == 'mesh' for p in people)
        has_skin = any(p.parsing is not None for p in people)
        for name, _ in face_controls():
            out[name] = '' if has_mesh else '沒有臉部網格（臉被遮住或太小）'
        for name, _ in SKIN:
            out[name] = '' if has_skin else '沒有皮膚分割'
        for name, _ in BODY:
            reasons = []
            ok = False
            for p in people:
                state = body_reshape.availability(p).get(name)
                if state is None:
                    continue
                if state.get('editable'):
                    ok = True
                    break
                reasons += state.get('reasons', [])
            out[name] = '' if ok else (reasons[0] if reasons else '量不到這個部位')
        return out


def analyze(image, *, progress=None, cancelled=lambda: False):
    from . import engine
    photo = engine.analyze(image, quality='balanced', progress=progress, cancelled=cancelled,
                           image_sha256=engine.image_digest(image), lazy_background=True)
    rgb = engine.to_rgb8(image)
    work, _ = engine.working_image(rgb, engine.QUALITY['balanced']['work'])
    return Analysis(photo, work, image.shape[1])


_LOCK = threading.Lock()
_ANALYSES = []          # [(source frame, Analysis)] most recent first; strong refs so ids are never reused


_COMPUTE = threading.Lock()       # one analysis at a time: `prepare` and a settled render may ask for the same photo
REPAIRS = [0]                     # bumped when background windows are repaired: renders made before are out of date


def analysis_for(source, *, compute=True, progress=None, cancelled=lambda: False):
    def known():
        with _LOCK:
            for frame, result in _ANALYSES:
                if frame is source:
                    return result
        return None
    found = known()
    if found is not None or not compute:
        return found
    with _COMPUTE:
        found = known()                     # made while this caller waited
        if found is not None:
            return found
        result = analyze(source, progress=progress, cancelled=cancelled)
        with _LOCK:
            _ANALYSES.insert(0, (source, result))
            del _ANALYSES[3:]
        return result


def prepared(source, scope='main'):
    """Whether `prepare` has nothing left to do for this frame."""
    from . import matting
    found = analysis_for(source, compute=False)
    if found is None:
        return False
    return not matting.available() or all(p.id in found.probabilities for p in found.targets(scope) if p.mask is not None)


def cached_for(frame, source):
    """The settled analysis of `source` (the editor frame this live frame was resized from), or None.

    2.4.1: matched by identity of the source frame only. 2.4.0 matched any recent analysis with the same aspect
    ratio, so a drag on a new photo from the same camera could warp it with the previous photo's people."""
    if source is None:
        return None
    found = analysis_for(source, compute=False)
    if found is None:
        return None
    h, w = frame.shape[:2]
    sh, sw = source.shape[:2]
    return found if abs(sw / sh - w / h) < 2e-3 else None


def clear():
    with _LOCK:
        _ANALYSES.clear()


# ---------------------------------------------------------------------------------------------- rendering
class _Context:
    """Per (analysis, target frame) caches: straight lines, stray-hair strands, background plates, mattes."""

    def __init__(self, analysis, image):
        self.analysis = analysis
        self.shape = image.shape
        self.live = False
        self.lines, self.strands, self.plates, self.mattes = {}, {}, {}, {}
        self.opacity = {}              # live: the coarse instance matte of the people being moved
        self.fields = {}               # live: fields of the controls that are not the one being dragged
        self.skin = None               # live: (frame, settings, patches) while a geometry slider is dragged


_CONTEXTS = []


def _context(analysis, image, live=False):
    # Live (drag) and settled renders keep separate caches. They used to share one when the drag frame had the
    # settled frame's size (photos up to 520 px): the drag's coarse matte changed the plate key, which cleared the
    # repaired background windows, so every newly touched slider re-ran LaMa on release (about 10 s on 2 cores).
    for ctx in _CONTEXTS:
        if ctx.analysis is analysis and ctx.shape == image.shape and ctx.live == live:
            return ctx
    ctx = _Context(analysis, image)
    ctx.live = live
    _CONTEXTS.insert(0, ctx)
    del _CONTEXTS[4:]
    return ctx


def _people(analysis, edit, scale):
    """A private copy of the analysed photo, at this frame's scale, with the edit on the target people."""
    from . import body_reshape, face_reshape
    photo = replace(analysis.photo, scale=scale)
    targets = {id(p): edit.values for p in analysis.targets(edit.scope)}
    own = dict(edit.people)
    targets.update((id(p), own[place]) for place, p in analysis.standing(own).items())
    people = []
    face_names = {n for n, _ in face_controls()}
    for p in analysis.photo.people:
        q = copy(p)
        q.reshape, q.body, q.retouch = {}, {}, {}
        q.corrections, q.protect = dict(p.corrections), dict(p.protect)
        if id(p) in targets:
            values = dict(targets[id(p)])
            if q.face is not None and q.face.source == 'mesh':
                params = face_reshape.default_params()
                for name in face_names & values.keys():
                    params[name] = [values[name], values[name]] if isinstance(params[name], list) else values[name]
                q.reshape = {k: v for k, v in params.items() if np.any(v)}
            if q.regions:
                params = body_reshape.default_params()
                states = body_reshape.availability(q)
                for name, _ in BODY:
                    value = values.get(name, 0.)
                    state = states.get(name, {})
                    if not value or not state.get('editable'):
                        continue
                    if isinstance(params[name], list):
                        params[name] = [value if state.get(s, {}).get('editable', True) else 0. for s in ('left', 'right')]
                    else:
                        params[name] = value
                q.body = {k: v for k, v in params.items() if np.any(v)}
            if q.parsing is not None:
                q.retouch = {k: float(values[k]) for k, _ in SKIN if values.get(k)}
        people.append(q)
    photo.people = people
    return photo


def _frozen(params):
    return tuple(sorted((k, tuple(np.ravel(v).tolist())) for k, v in params.items()))


def _fields(photo, ctx, rgb):
    from . import body_dense, body_reshape, face_reshape
    out = []
    faces = [p for p in photo.people if p.face is not None and p.face.source == 'mesh']
    kept = ctx.fields if ctx.live else None          # a drag changes one control: the other groups' fields stand
    used = {}

    def made(kind, person, params, build):
        if kept is None:
            return build()
        key = kind, person.id, _frozen(params), _frozen(person.protect), photo.scale
        used[key] = kept[key] if key in kept else build()
        return used[key]

    for person in faces:
        if person.reshape:
            def face_field(person=person):
                protect = face_reshape.protection(person, glasses=person.protect.get('glasses'), hand=person.protect.get('hand', True))
                return face_reshape.build_field(person.face, person.reshape, others=[q.face for q in faces if q is not person],
                                                protect=protect)
            # (the neighbours' faces are anchors: they are part of the analysis, not of the edit)
            field = made('face', person, person.reshape, face_field)
            if field is not None:
                out.append((person, field))
    for person in photo.people:
        if person.body and person.regions:
            face = person.face.mesh[:, :2] if person.face is not None and person.face.source == 'mesh' else None
            if face is not None:
                import cv2
                hull = cv2.convexHull(face.astype(np.float32)).reshape(-1, 2)
                face = np.concatenate((hull, face[::9]))
            field = made('body', person, person.body, lambda person=person, face=face: body_reshape.build_field(
                person, person.body, face_points=face, lines=None, hold_objects=False)[0])
            if field is not None:
                out.append((person, field))
    for person in photo.people:
        if any(person.body.get(name) for name in body_dense.CONTROLS):
            field = made('dense', person, person.body, lambda person=person: body_dense.field(
                person, person.body, hold_objects=False)[0])
            if field is not None:
                out.append((person, field))
    for person in photo.people:
        if any(person.body.get(name) for name in body_reshape.STATURE):
            field = made('stature', person, person.body, lambda person=person: body_reshape.stature_field(
                person, person.body)[0])
            if field is not None:
                out.append((person, field))
    if kept is not None:
        ctx.fields = used
    return out


def _matte(analysis, moving, rgb, k, *, build=True):
    """((matte, matte px per analysis px) | None, opacity on the analysis frame | None) for these people.

    The network runs once per person per photo (`analysis.probabilities`); a matte is refined per frame size and the
    last two sizes are kept. The first matte made for a set of people also fixes their analysis-frame opacity, which
    keys the background plate, so a finer matte for the full-size frame does not throw the repaired windows away.
    `build` False (a drag): only what is already there."""
    from . import matting
    key = tuple(sorted(p.id for p in moving))
    if not matting.available():
        return None, None
    ww, wh = analysis.work.shape[1::-1]
    ms = float(min(k, max(1., matting.LIMIT / max(ww, wh))))
    name = key, round(ms, 3)
    with analysis.lock:
        fine = analysis.mattes.get(name)
        if fine is None and not build:
            near = [v for (people, _), v in analysis.mattes.items() if people == key]
            return (near[-1] if near else None), analysis.opacity.get(key)
        if fine is None:
            fine = matting.build(moving, rgb, (ww, wh), k, probabilities=analysis.probabilities)
            if fine is None:
                return None, None
            analysis.mattes[name] = fine
            for old in list(analysis.mattes)[:-2]:
                del analysis.mattes[old]
        if key not in analysis.opacity:
            import cv2
            analysis.opacity[key] = cv2.resize(fine[0], (ww, wh), interpolation=cv2.INTER_AREA)
        return fine, analysis.opacity[key]


def prepare(source, scope='main', *, progress=None, cancelled=lambda: False):
    """Everything a first edit of this photo needs that does not depend on the sliders: the analysis and the
    matting network's output for the people the sliders act on. Run on a worker when the tool is opened, so the
    first drag has people to move and the first release does not wait for either. Returns the Analysis."""
    from . import engine
    found = analysis_for(source, progress=progress, cancelled=cancelled)
    people = [p for p in found.targets(scope) if p.mask is not None]
    if people and not cancelled():
        k = found.photo.scale * source.shape[1] / found.width
        _matte(found, people, engine.to_rgb8(source), k)
    return found


def repair_background(analysis, edit, *, cancelled=lambda: False):
    """Repair (LaMa) the background this edit brings into view, into the photo's cache. The interactive preview
    renders with `defer=True`, shows the edit over the smooth estimate at once, and calls this on a worker; the
    next render finds the windows. Returns the number of windows that are still missing afterwards."""
    info = {}
    apply(analysis.work, edit, analysis, info=info, _plate_only=True)
    if info.get('windows_repaired'):
        REPAIRS[0] += 1
    return int(info.get('windows_failed', 0))


# ---------------------------------------------------------------------------------------------- what was found
MASKS = (('body', '人物'), ('hair', '頭髮'), ('skin', '皮膚'), ('clothes', '衣物'), ('pose', '骨架與塑形定位'),
         ('flyaway', '待去雜毛'))
_REGION_NAMES = {'chest': '胸部', 'waist': '腰部', 'hips': '臀部'}


def mask_layer(analysis, kind, shape, scope='main', frame=None):
    """What the editor draws over the photo so the user sees what V2 found (as the first-generation tool does).

    ('mask', float32 0..1 of `shape` = (height, width)) for body / hair / skin / clothes / flyaway, or
    ('guides', lines, markers) for pose: lines of two points and (label, point) markers, all 0..1 of the frame.
    None when there is nothing of that kind (flyaway: until a settled render has looked for strands in `frame`)."""
    import cv2
    from . import facemesh, surface, wholebody
    people = [p for p in analysis.photo.people if not p.background] or list(analysis.photo.people)
    wh, ww = analysis.work.shape[:2]
    h, w = shape
    if kind == 'pose':
        size = np.array((ww - 1, wh - 1), np.float32)
        lines, markers = [], []
        for person in people:
            if person.keypoints is not None:
                ok = person.keypoint_scores >= surface.MIN_SCORE
                lines += [(person.keypoints[a] / size, person.keypoints[b] / size)
                          for a, b in wholebody.SKELETON if ok[a] and ok[b]]
            if person.face is not None and person.face.source == 'mesh':
                for name in ('face_oval', 'left_eye', 'right_eye', 'left_brow', 'right_brow', 'lips_outer', 'nose'):
                    region = facemesh.regions(person.face).get(name)
                    if region is None:
                        continue
                    points = np.asarray(region['points'], np.float32)[:, :2] / size
                    ring = np.concatenate((points, points[:1])) if region['kind'] == 'polygon' else points
                    lines += [(ring[i], ring[i + 1]) for i in range(len(ring) - 1)]
            for name, label in _REGION_NAMES.items():
                region = person.regions.get(name) if person.regions else None
                if region is not None and region.center is not None and region.editable:
                    markers.append((label, np.asarray(region.center, np.float32) / size))
        return ('guides', tuple(lines), tuple(markers)) if lines or markers else None
    out = np.zeros((wh, ww), np.float32)
    if kind == 'flyaway':
        if frame is None:
            return None
        found = False
        full = np.zeros(frame.shape[:2], np.float32)
        k = analysis.photo.scale * frame.shape[1] / analysis.width
        for ctx in _CONTEXTS:
            if ctx.analysis is analysis and not ctx.live and ctx.shape == frame.shape:
                for strands in ctx.strands.values():
                    if strands is None:
                        continue
                    x0, y0, mask = strands.full_mask(replace(analysis.photo, scale=k))
                    part = full[y0:y0 + mask.shape[0], x0:x0 + mask.shape[1]]
                    np.maximum(part, mask[:part.shape[0], :part.shape[1]] / 255., out=part)
                    found = True
        return ('mask', cv2.resize(full, (w, h), interpolation=cv2.INTER_AREA)) if found else None
    targets = tuple(sorted(p.id for p in analysis.targets(scope) if p.mask is not None))
    if kind == 'body' and targets in analysis.opacity:
        out = analysis.opacity[targets].copy()          # the layer's own outline, where one has been made
        people = [p for p in people if p.id not in targets]
    for person in people:
        layer = {'body': None if person.mask is None else person.mask >= .5, 'hair': person.hair, 'skin': person.skin,
                 'clothes': person.clothing}.get(kind)
        if layer is None:
            continue
        x0, y0, x1, y1 = person.window
        np.maximum(out[y0:y1, x0:x1], layer.astype(np.float32), out=out[y0:y1, x0:x1])
    if not out.any():
        return None
    return 'mask', cv2.resize(out, (w, h), interpolation=cv2.INTER_LINEAR)


def apply(image, edit, analysis, *, live=False, defer=False, info=None, _plate_only=False):
    """`image` (H×W×3, uint8/uint16) with the edit applied; the input is never modified.

    `defer` (interactive preview): background repair windows that are not in the photo's cache yet are left to
    `repair_background`; `info['windows_waiting']` says how many. Export and batch leave it False and wait."""
    if not edit.active or analysis is None:
        return image
    import cv2
    from . import engine, flyaway, layer, matting, skin, warp
    k = analysis.photo.scale * image.shape[1] / analysis.width
    photo = _people(analysis, edit, k)
    ctx = _context(analysis, image, live)
    rgb = engine.to_rgb8(image)
    result = image
    wanted = [(person, tuple(person.retouch.get(name, 0.) for name in ('smooth', 'even', 'unify')))
              for person in (() if _plate_only else photo.people) if person.retouch]
    wanted = [(person, amounts) for person, amounts in wanted if any(amounts)]
    if wanted:
        # A drag of a shape slider leaves the skin as it is: with one person, the last frame's patch is reused
        # while the frame object and the skin settings are the same. (Several people are worked out in turn, each
        # on the result of the one before, as always.)
        settings = tuple((person.id, amounts) for person, amounts in wanted)
        single = live and len(wanted) == 1
        held = ctx.skin if single else None
        if held is not None and held[0] is image and held[1] == settings:
            patches = held[2]
        else:
            patches = None
        made = []
        for index, (person, amounts) in enumerate(wanted):
            patch = patches[index] if patches is not None else skin.smooth(result, photo, person, analysis.work, *amounts)
            made.append(patch)
            if patch is None:
                continue
            x0, y0, pixels = patch
            if result is image:
                result = image.copy()
            result[y0:y0 + pixels.shape[0], x0:x0 + pixels.shape[1]] = pixels
        if single:
            ctx.skin = (image, settings, made)
    if not live and not _plate_only:      # stray hair takes seconds on a large frame: settled preview and export only
        for person in photo.people:
            amount = person.retouch.get('flyaway', 0.)
            if not amount:
                continue
            key = (person.id, round(amount, 3))
            if key not in ctx.strands:
                from . import body_reshape
                if person.id not in ctx.lines:
                    ctx.lines[person.id] = body_reshape.straight_lines(rgb, person, k)
                ctx.strands[key] = flyaway.detect(person, photo, rgb, amount, lines=ctx.lines[person.id])
            found = ctx.strands[key]
            patch = flyaway.remove(result, photo, found, soft=True) if found is not None else None
            if patch is not None:
                x0, y0, pixels = patch
                if result is image:
                    result = image.copy()
                result[y0:y0 + pixels.shape[0], x0:x0 + pixels.shape[1]] = pixels
    pairs = _fields(photo, ctx, rgb)
    rows = [f for _, f in pairs if f.method == 'rows']
    local = [(p, f) for p, f in pairs if f.method != 'rows']
    steps = []
    if local:
        moving = list({id(p): p for p, _ in local}.values())
        people = tuple(sorted(p.id for p in moving))
        # A drag builds nothing: it uses the photo's matte, plate and repaired windows when a settled render or
        # `prepare` has made them (the drag frame then has the settled frame's outline and background), and the
        # coarse instance matte with the smooth estimate until then.
        fine, opacity = _matte(analysis, moving, rgb, k, build=not live and not (_plate_only and people in analysis.opacity))
        if opacity is None and live:
            if people not in ctx.opacity:
                ctx.opacity = {people: layer.matte(moving, analysis.work.shape[1::-1])}
            opacity = ctx.opacity[people]
        shared = opacity is not None and (not live or fine is not None)
        plates = analysis.plates.setdefault(people, {}) if shared else ctx.plates
        repair = layer.lama_repair if shared or not live else None
        steps.append(lambda picture: layer.composite(picture, [f for _, f in local], moving, analysis.work, k,
                                                     repair=repair, cache=plates, info=info, fine=fine,
                                                     opacity=opacity, defer=defer, only_plate=_plate_only,
                                                     cached_only=live, **({'interpolation': cv2.INTER_LINEAR} if live else {})))
    if rows and not _plate_only:
        steps.append(lambda picture: warp.apply_chain(picture, rows, k))
    h, w = image.shape[:2]
    for step in steps:
        done = step(result)
        if done is None:
            continue
        x0, y0, pixels = done
        if result is image:
            result = image.copy()
        result[y0:y0 + pixels.shape[0], x0:x0 + pixels.shape[1]] = pixels[:h - y0, :w - x0]
    return result
