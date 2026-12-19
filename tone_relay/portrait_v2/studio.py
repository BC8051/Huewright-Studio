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

    @property
    def active(self):
        return bool(research_enabled() and self.enabled and any(v for _, v in self.values))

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
            'values': [[k, float(v)] for k, v in edit.values]}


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
        return PortraitV2(bool(data.get('enabled', False)), tuple(sorted(values.items())), scope)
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

    def targets(self, scope):
        people = self.photo.people
        main = [p for p in people if not p.background] or list(people)
        return main if scope == 'all' else main[:1]

    def availability(self, scope='main'):
        """control -> reason it is disabled ('' = usable) for the people the sliders act on."""
        from . import body_reshape
        people = self.targets(scope)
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


def analysis_for(source, *, compute=True, progress=None, cancelled=lambda: False):
    with _LOCK:
        for frame, result in _ANALYSES:
            if frame is source:
                return result
    if not compute:
        return None
    result = analyze(source, progress=progress, cancelled=cancelled)
    with _LOCK:
        _ANALYSES.insert(0, (source, result))
        del _ANALYSES[3:]
    return result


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
    targets = {id(p) for p in analysis.targets(edit.scope)}
    people = []
    face_names = {n for n, _ in face_controls()}
    for p in analysis.photo.people:
        q = copy(p)
        q.reshape, q.body, q.retouch = {}, {}, {}
        q.corrections, q.protect = dict(p.corrections), dict(p.protect)
        if id(p) in targets:
            values = dict(edit.values)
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


def _fields(photo, ctx, rgb):
    from . import body_dense, body_reshape, face_reshape
    out = []
    faces = [p for p in photo.people if p.face is not None and p.face.source == 'mesh']
    for person in faces:
        if person.reshape:
            protect = face_reshape.protection(person, glasses=person.protect.get('glasses'), hand=person.protect.get('hand', True))
            field = face_reshape.build_field(person.face, person.reshape, others=[q.face for q in faces if q is not person],
                                             protect=protect)
            if field is not None:
                out.append((person, field))
    for person in photo.people:
        if person.body and person.regions:
            face = person.face.mesh[:, :2] if person.face is not None and person.face.source == 'mesh' else None
            if face is not None:
                import cv2
                hull = cv2.convexHull(face.astype(np.float32)).reshape(-1, 2)
                face = np.concatenate((hull, face[::9]))
            field, _ = body_reshape.build_field(person, person.body, face_points=face, lines=None, hold_objects=False)
            if field is not None:
                out.append((person, field))
    for person in photo.people:
        if any(person.body.get(name) for name in body_dense.CONTROLS):
            field, _ = body_dense.field(person, person.body, hold_objects=False)
            if field is not None:
                out.append((person, field))
    for person in photo.people:
        if any(person.body.get(name) for name in body_reshape.STATURE):
            field, _ = body_reshape.stature_field(person, person.body)
            if field is not None:
                out.append((person, field))
    return out


def apply(image, edit, analysis, *, live=False):
    """`image` (H×W×3, uint8/uint16) with the edit applied; the input is never modified."""
    if not edit.active or analysis is None:
        return image
    from . import engine, flyaway, layer, matting, skin, warp
    k = analysis.photo.scale * image.shape[1] / analysis.width
    photo = _people(analysis, edit, k)
    ctx = _context(analysis, image, live)
    rgb = engine.to_rgb8(image)
    result = image
    for person in photo.people:
        if person.retouch and (person.retouch.get('smooth') or person.retouch.get('even') or person.retouch.get('unify')):
            patch = skin.smooth(result, photo, person, analysis.work, person.retouch.get('smooth', 0.),
                                person.retouch.get('even', 0.), person.retouch.get('unify', 0.))
            if patch is not None:
                x0, y0, pixels = patch
                if result is image:
                    result = image.copy()
                result[y0:y0 + pixels.shape[0], x0:x0 + pixels.shape[1]] = pixels
    if not live:      # stray hair takes seconds on a large frame: settled preview and export only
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
        fine = None
        if not live and matting.available():
            key = tuple(sorted(p.id for p in moving))
            if ctx.mattes.get('key') != key:
                ctx.mattes = {'key': key, 'matte': matting.build(moving, rgb, analysis.work.shape[1::-1], k)}
                ctx.plates = {}
            fine = ctx.mattes['matte']
        repair = None if live else layer.lama_repair
        steps.append(lambda picture: layer.composite(picture, [f for _, f in local], moving, analysis.work, k,
                                                     repair=repair, cache=ctx.plates, info={}, fine=fine))
    if rows:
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
