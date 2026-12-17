"""Everything the Lab does, without a GUI: load, analyse, pick, drag, undo/redo, persist, export."""
import json
from pathlib import Path

import cv2
import numpy as np

from tone_relay.portrait_v2 import body_dense, layer, matting, body_reshape, flyaway, skin, engine, face_reshape, face_topology as T, facemesh, overlay, store, surface, warp, wholebody

RAW = {'.raf', '.arw', '.cr2', '.cr3', '.nef', '.dng', '.orf', '.rw2', '.pef'}
BODY_HANDLES = tuple(range(0, 23))
REGION_HANDLES = ('chest', 'waist', 'hips')
TOOLS = {            # tool -> (face group or None, body joints shown, region handles shown)
    'skin': (None, (), ()),
    'stray_hair': (None, (), ()),
    'all': (None, BODY_HANDLES, REGION_HANDLES),
    'face_shape': ('face_shape', (), ()), 'brows': ('brows', (), ()), 'eyes': ('eyes', (), ()),
    'nose': ('nose', (), ()), 'mouth': ('mouth', (), ()),
    'shoulders': (None, (5, 6), ()), 'arms': (None, (5, 6, 7, 8, 9, 10), ()),
    'chest': (None, (5, 6, 11, 12), ('chest',)), 'waist': (None, (5, 6, 11, 12), ('waist',)),
    'hips': (None, (11, 12), ('hips',)), 'thighs': (None, (11, 12, 13, 14), ()),
    'calves': (None, (13, 14, 15, 16), ()), 'legs': (None, (11, 12, 13, 14, 15, 16, 17, 19, 20, 22), ()),
}
REGIONS_FOR_TOOL = {'arms': ('left_upper_arm', 'right_upper_arm', 'left_forearm', 'right_forearm'),
                    'thighs': ('left_thigh', 'right_thigh'), 'calves': ('left_calf', 'right_calf'),
                    'legs': ('left_thigh', 'right_thigh', 'left_calf', 'right_calf'), 'shoulders': ('shoulders',)}


def load_image(path):
    """Return an upright RGB uint8/uint16 array. EXIF orientation is applied; RAW gets a plain camera-WB render."""
    path = Path(path)
    if path.suffix.lower() in RAW:
        import rawpy
        with rawpy.imread(str(path)) as raw:
            return raw.postprocess(use_camera_wb=True, output_bps=16)
    if path.suffix.lower() in ('.tif', '.tiff'):
        import tifffile
        image = tifffile.imread(str(path))
        if image.ndim == 2:
            image = np.stack((image,) * 3, -1)
        return np.ascontiguousarray(image[..., :3])
    if path.suffix.lower() in ('.hif', '.heif', '.heic'):
        import pillow_heif
        heif = pillow_heif.open_heif(str(path), convert_hdr_to_8bit=False)      # 10-bit files come back as 16-bit; orientation applied
        image = np.asarray(heif)
        if image.ndim == 2:
            image = np.stack((image,) * 3, -1)
        return np.ascontiguousarray(image[..., :3])
    from PIL import Image, ImageOps
    with Image.open(path) as im:
        return np.ascontiguousarray(np.asarray(ImageOps.exif_transpose(im).convert('RGB')))


class Session:
    def __init__(self):
        self.path = None
        self.image = None           # as loaded (uint8/uint16)
        self.rgb = None             # uint8, full resolution: display and face fitting
        self.layer_mode = True      # reshape the person as a layer over an unmoved background (portrait_v2/layer.py)
        self.ai_fill = True         # rebuild the background that comes into view with LaMa (slower the first time)
        self._plates = {}           # repaired background windows; valid for one analysis
        self.use_fine_matte = True  # outline the person layer with the matting model when it is installed
        self._mattes = {}
        self.soft_hair = True       # stray hair: also draw wisps back to the blurred background (flyaway.remove soft=True)
        self.live = False           # True while a slider is being dragged: AI repair waits until it settles
        self.work = None            # uint8 analysis frame (long side bounded); Person geometry is in its pixels
        self.photo = None
        self.legacy = None
        self.selected = None        # person id
        self.tool = 'all'
        self.linked = False
        self.undo_stack, self.redo_stack = [], []
        self.restored = 0

    # ---- loading and analysis -----------------------------------------------------------------------
    def open(self, path):
        self.path = Path(path)
        self.image = load_image(path)
        self.rgb = engine.to_rgb8(self.image)
        self.photo = self.legacy = self.selected = self.work = None
        self._lines = {}
        self._plates = {}
        self._mattes = {}
        self.undo_stack, self.redo_stack = [], []
        return self.rgb.shape

    def analyze(self, quality='balanced', progress=None, cancelled=lambda: False):
        photo = engine.analyze(self.image, quality=quality, progress=progress, cancelled=cancelled,
                               image_sha256=engine.image_digest(self.image), lazy_background=True)
        self.photo = photo
        self._lines = {}
        self._plates = {}
        self._mattes = {}
        self._strands = {}
        self.work, _ = engine.working_image(self.rgb, engine.QUALITY[quality]['work'])
        self.restored = store.apply_saved(photo, self.path) if self.path else 0
        main = [p for p in photo.people if not p.background] or photo.people
        self.selected = main[0].id if main else None
        self.undo_stack, self.redo_stack = [], []
        return photo

    def analyze_legacy(self):
        """The 2.3.3 localisation for the same pixels (one primary person)."""
        from tone_relay.reshape import pose_guides
        from tone_relay.retouch import analyze, analyze_pose
        image = self.rgb.astype(np.uint16) * 257
        result = analyze_pose(image, analyze(image))
        h, w = self.rgb.shape[:2]
        lines, markers = pose_guides(result.pose, (h, w))
        size = np.array((w - 1, h - 1), np.float32)
        k = self.photo.scale if self.photo is not None else 1.

        def local(points):            # full-resolution px -> analysis px, so both engines share one canvas transform
            return (np.asarray(points, np.float32) + .5) / k - .5

        faces = result.faces[:, :14] * np.tile((w, h), 7) if len(result.faces) else np.zeros((0, 14), np.float32)
        faces = faces.copy()
        if len(faces):
            faces[:, 2:4] /= k
            faces[:, :2] = local(faces[:, :2])
            faces[:, 4:14] = local(faces[:, 4:14].reshape(-1, 2)).reshape(-1, 10)
        self.legacy = {
            'faces': faces,
            'lines': [(local(np.asarray(a) * size), local(np.asarray(b) * size)) for a, b in lines],
            'markers': [(name, local(np.asarray(p) * size)) for name, p in markers],
            'lips': [None if l is None else local(l * (w, h)) for l in result.lips],
            'eyes': [[None if e is None else local(e * (w, h)) for e in pair] for pair in result.eyes],
            'has_pose': result.pose is not None,
        }
        return self.legacy

    @property
    def person(self):
        return self.photo.person(self.selected) if self.photo and self.selected else None

    def select_at(self, x, y):
        hit = self.photo.at(x, y) if self.photo else None
        if hit is not None:
            self.selected = hit.id
        return hit

    # ---- control points -----------------------------------------------------------------------------
    def handles(self, person=None, tool=None):
        """[(key, (x, y), meta)] for the points the current tool exposes on one person."""
        person = person or self.person
        tool = tool or self.tool
        if person is None:
            return []
        group, joints, regions = TOOLS[tool]
        out = []
        if person.face is not None and person.face.source == 'mesh':
            names = [n for g in T.GROUPS.values() for n in g] if tool == 'all' else T.GROUPS.get(group, ())
            for name in names:
                index = T.POINTS[name]
                side = name.split('_')[0] if name.startswith(('left_', 'right_')) else None
                out.append((f'face/{index}', person.face.mesh[index, :2].copy(),
                            {'name': name, 'hidden': bool(side and person.face.visibility[side] < .35),
                             'confidence': person.face.confidence}))
        if person.keypoints is not None:
            for index in joints:
                if person.keypoint_scores[index] >= surface.MIN_SCORE or f'body/{index}' in person.corrections:
                    out.append((f'body/{index}', person.keypoints[index].copy(),
                                {'name': wholebody.NAMES[index], 'hidden': False, 'confidence': float(person.keypoint_scores[index])}))
            for name in regions:
                region = person.regions.get(name)
                if region is not None and region.center is not None:
                    out.append((f'region/{name}', region.center.copy(),
                                {'name': name, 'hidden': not region.editable, 'confidence': region.confidence}))
        for key, _, meta in out:
            fix = person.corrections.get(key)
            meta['corrected'] = fix is not None
            meta['locked'] = bool(fix and fix.get('locked'))
        return out

    def pick(self, x, y, radius):
        best, distance = None, radius
        for key, xy, meta in self.handles():
            d = float(np.hypot(xy[0] - x, xy[1] - y))
            if d <= distance:
                best, distance = key, d
        return best

    def _remember(self):
        self.undo_stack.append((self.selected, engine.snapshot(self.person)))
        del self.undo_stack[:-200]
        self.redo_stack.clear()

    def begin_drag(self, key):
        if self.person.corrections.get(key, {}).get('locked'):
            return False
        self._remember()
        return True

    def drag(self, key, x, y, *, final=True):
        """Move a point. During a drag (`final=False`) only cheap geometry is rebuilt."""
        person = self.person
        if key.startswith('region/'):
            person.corrections[key] = {'xy': [float(x), float(y)], 'locked': False}
            engine.recompute(person)
        else:
            engine.set_point(person, key, (x, y), linked=self.linked and key.startswith('face/'), update=final or key.startswith('body/'))
        return person

    def nudge(self, key, dx, dy):
        xy = dict((k, p) for k, p, _ in self.handles())[key]
        if self.begin_drag(key):
            self.drag(key, xy[0] + dx, xy[1] + dy)

    def lock(self, key, locked=True):
        self._remember()
        if key.startswith('region/'):
            center = self.person.regions[key[7:]].center
            self.person.corrections.setdefault(key, {'xy': [float(center[0]), float(center[1])]})['locked'] = locked
        else:
            engine.set_lock(self.person, key, locked)
        engine.recompute(self.person)

    def reset(self, key=None):
        self._remember()
        person = self.person
        for k in ([key] if key else list(person.corrections)):
            if k.startswith('region/'):
                person.corrections.pop(k, None)
            else:
                engine.reset_point(person, k)
        engine.recompute(person)

    def undo(self):
        if not self.undo_stack:
            return False
        pid, state = self.undo_stack.pop()
        person = self.photo.person(pid)
        self.redo_stack.append((pid, engine.snapshot(person)))
        engine.restore(person, state)
        return True

    def redo(self):
        if not self.redo_stack:
            return False
        pid, state = self.redo_stack.pop()
        person = self.photo.person(pid)
        self.undo_stack.append((pid, engine.snapshot(person)))
        engine.restore(person, state)
        return True

    def redetect(self, box=None, face_only=False):
        self._remember()
        if face_only:
            return engine.redetect_face(self.photo, self.image, self.person, box)
        return engine.redetect_person(self.photo, self.image, self.person, box)

    # ---- feature reshape ----------------------------------------------------------------------------
    def set_reshape(self, name, value, side=None, *, remember=True):
        """Set one control of the selected person (-1..1). `side` is 'left'/'right' for two-sided controls, None for both."""
        person = self.person
        if person is None or person.face is None or person.face.source != 'mesh':
            return False
        if remember:
            self._remember()
        params = dict(face_reshape.default_params(), **person.reshape)
        if face_reshape.CONTROLS[name][1]:
            pair = list(params[name])
            for i, s in enumerate(('left', 'right')):
                if side in (None, s):
                    pair[i] = float(np.clip(value, -1, 1))
            params[name] = pair
        else:
            params[name] = float(np.clip(value, -1, 1))
        person.reshape = {k: v for k, v in params.items() if np.any(v)}
        return True

    def protection(self, person=None):
        """Glasses / hand-on-face protection for one person: detected from parsing unless the user overrode it."""
        person = person or self.person
        if person is None or person.face is None or person.face.source != 'mesh':
            return None
        return face_reshape.protection(person, glasses=person.protect.get('glasses'), hand=person.protect.get('hand', True))

    def set_protect(self, key, value):
        """value: True / False to force, None to return to automatic detection."""
        self._remember()
        if value is None:
            self.person.protect.pop(key, None)
        else:
            self.person.protect[key] = bool(value)

    def reset_reshape(self):
        if self.person is not None and (self.person.reshape or self.person.body or self.person.retouch):
            self._remember()
            self.person.reshape = {}
            self.person.body = {}
            self.person.retouch = {}

    # ---- skin ---------------------------------------------------------------------------------------
    def set_retouch(self, name, value, *, remember=True):
        """Skin control of the selected person: 'smooth', 'even', 'unify' or 'flyaway', 0..1. Refused when the person has no parsed skin."""
        person = self.person
        if person is None or name not in ('smooth', 'even', 'unify', 'flyaway') or person.parsing is None:
            return False
        if remember:
            self._remember()
        values = dict(person.retouch)
        values[name] = float(np.clip(value, 0, 1))
        person.retouch = {k: v for k, v in values.items() if v > 0}
        return True

    def skin_patches(self, image):
        """[(x0, y0, patch)] of smoothed skin for everyone with skin controls, in `image`'s dtype."""
        out = []
        for person in self.photo.people if self.photo is not None else ():
            if person.retouch:
                patch = skin.smooth(image, self.photo, person, self.work, person.retouch.get('smooth', 0.), person.retouch.get('even', 0.),
                                    person.retouch.get('unify', 0.))
                if patch is not None:
                    out.append(patch)
        return out

    def strands(self, person):
        """Stray hair of one person at its current amount (found once per amount: it takes seconds on a large photo)."""
        amount = person.retouch.get('flyaway', 0.)
        if amount <= 0:
            return None
        key = (person.id, round(amount, 3))
        cache = self.__dict__.setdefault('_strands', {})
        if key not in cache:
            cache.clear()
            cache[key] = flyaway.detect(person, self.photo, self.rgb, amount, lines=self.body_lines(person))
        return cache[key]

    def _edited(self, image):
        """`image` with skin work and then every reshape field applied; (result, [x0, y0, x1, y1] of what changed or None)."""
        k = self.photo.scale
        box = None

        def grow(x0, y0, x1, y1):
            nonlocal box
            box = [x0, y0, x1, y1] if box is None else [min(box[0], x0), min(box[1], y0), max(box[2], x1), max(box[3], y1)]
        result = image
        for x0, y0, patch in self.skin_patches(image):
            if result is image:
                result = image.copy()
            result[y0:y0 + patch.shape[0], x0:x0 + patch.shape[1]] = patch
            grow(x0, y0, x0 + patch.shape[1], y0 + patch.shape[0])
        for person in self.photo.people:
            found = self.strands(person) if person.retouch.get('flyaway') else None
            patch = flyaway.remove(result, self.photo, found, soft=self.soft_hair) if found is not None else None
            if patch is not None:
                x0, y0, pixels = patch
                if result is image:
                    result = image.copy()
                result[y0:y0 + pixels.shape[0], x0:x0 + pixels.shape[1]] = pixels
                grow(x0, y0, x0 + pixels.shape[1], y0 + pixels.shape[0])
        h, w = image.shape[:2]
        # Every reshape field of every person - face, body outline, head/shoulders/neck - in one resampling. In layer
        # mode only the people move and the background stays (see portrait_v2/layer.py). Leg length and height stretch
        # whole rows, background included, by their nature; they are applied afterwards to the whole picture.
        pairs = self.fields()
        rows = [field for _, field in pairs if field.method == 'rows']
        local = [(person, field) for person, field in pairs if field.method != 'rows']
        steps = []
        if local and getattr(self, 'layer_mode', True):
            moving = {id(person): person for person, _ in local}
            self.layer_info = {}
            repair = layer.lama_repair if self.ai_fill and (not self.live or image is self.image) else None
            fine = self.fine_matte(list(moving.values()))
            self.layer_info['matte'] = 'BiRefNet Lite' if fine is not None else 'instance mask'
            steps.append(lambda picture: layer.composite(picture, [f for _, f in local], list(moving.values()), self.work, k,
                                                         repair=repair, cache=self._plates, info=self.layer_info, fine=fine))
            if rows:
                steps.append(lambda picture: warp.apply_chain(picture, rows, k))
        else:
            steps.append(lambda picture: warp.apply_chain(picture, [f for _, f in local] + rows, k))
        for step in steps:
            done = step(result)
            if done is None:
                continue
            x0, y0, pixels = done
            if result is image:
                result = image.copy()
            result[y0:y0 + pixels.shape[0], x0:x0 + pixels.shape[1]] = pixels
            grow(x0, y0, min(w, x0 + pixels.shape[1]), min(h, y0 + pixels.shape[0]))
        return result, box

    def fine_matte(self, people):
        """(matte, matte px per analysis px) of these people from the matting model, computed once per analysis and
        set of people; None when the model is not installed (the layer then uses the instance mask)."""
        if not self.use_fine_matte or not matting.available():
            return None
        key = tuple(sorted(p.id for p in people))
        if self._mattes.get('key') != key:
            h, w = self.work.shape[:2]
            # The matting model needs about 3 GB while it runs. The analysis models are not needed at this moment and
            # are reloaded on the next analysis (a second or two); letting them go keeps 8 GB machines out of trouble.
            import gc
            from tone_relay.portrait_v2 import models
            models.release()
            gc.collect()
            self._mattes = {'key': key, 'matte': matting.build(people, self.rgb, (w, h), self.photo.scale)}
            gc.collect()
            self._plates = {}                       # the background plate belongs to the matte it was made for
        return self._mattes['matte']

    # ---- body reshape -------------------------------------------------------------------------------
    def set_body(self, name, value, side=None, *, remember=True):
        """Set one body control of the selected person (-1..1). Refused (False) when its region was not measured."""
        person = self.person
        if person is None or (name not in body_reshape.CONTROLS and name not in body_reshape.STATURE and name not in body_dense.CONTROLS):
            return False
        state = body_reshape.availability(person)[name]
        pair = name in body_reshape.CONTROLS and body_reshape.CONTROLS[name][0]
        if not state['editable']:
            return False
        if remember:
            self._remember()
        params = dict(body_reshape.default_params(), **person.body)
        if pair:
            values = list(params[name])
            for i, s in enumerate(('left', 'right')):
                if side in (None, s) and state[s]['editable']:
                    values[i] = float(np.clip(value, -1, 1))
            params[name] = values
        else:
            params[name] = float(np.clip(value, -1, 1))
        person.body = {k: v for k, v in params.items() if np.any(v)}
        return True

    def body_lines(self, person):
        """Straight props and background lines around a person (found once per analysis)."""
        if person.id not in self._lines:
            self._lines[person.id] = body_reshape.straight_lines(self.rgb, person, self.photo.scale)
        return self._lines[person.id]

    def body_field(self, person):
        """(Field or None, report) of one person's body controls, from the current (possibly corrected) skeleton."""
        if not person.body or not person.regions:
            return None, {}
        face = person.face.mesh[:, :2] if person.face is not None and person.face.source == 'mesh' else None
        if face is not None:
            hull = cv2.convexHull(face.astype(np.float32)).reshape(-1, 2)
            face = np.concatenate((hull, face[::9]))
        # With the person on a layer of their own the background cannot be bent, so background lines need not hold
        # the outline back; without the layer they do.
        # The same goes for detected objects: they are not part of the person's layer, so they stay put by themselves.
        lines = None if self.layer_mode else self.body_lines(person)
        return body_reshape.build_field(person, person.body, face_points=face, lines=lines, hold_objects=not self.layer_mode)

    def fields(self):
        """[(person, Field)] for everyone with active controls: face fields first, then body fields.

        Built from the CURRENT (possibly corrected) mesh and skeleton."""
        out = []
        if self.photo is None:
            return out
        faces = [p for p in self.photo.people if p.face is not None and p.face.source == 'mesh']
        for person in faces:
            if person.reshape:
                field = face_reshape.build_field(person.face, person.reshape, others=[q.face for q in faces if q is not person],
                                                 protect=self.protection(person))
                if field is not None:
                    out.append((person, field))
        self.body_report = {}
        for person in self.photo.people:
            if person.body:
                field, report = self.body_field(person)
                self.body_report[person.id] = report
                if field is not None:
                    out.append((person, field))
        # Head size, shoulder width and neck: one dense field per person, after the outline-driven widths.
        for person in self.photo.people:
            if any(person.body.get(name) for name in body_dense.CONTROLS):
                field, report = body_dense.field(person, person.body, hold_objects=not self.layer_mode)
                self.body_report.setdefault(person.id, {}).update(report)
                if field is not None:
                    out.append((person, field))
        # Length controls stretch whole rows of the picture; they come last so widths are set on the unstretched body.
        for person in self.photo.people:
            if any(person.body.get(name) for name in body_reshape.STATURE):
                field, report = body_reshape.stature_field(person, person.body)
                self.body_report.setdefault(person.id, {}).update(report)
                if field is not None:
                    out.append((person, field))
        return out

    def patches(self):
        """Edited full-resolution regions for display: [(x0, y0, uint8 patch)]. Skin first, then reshape fields in order."""
        if self.photo is None:
            return []
        fields = self.fields()
        if len(fields) == 1 and not any(p.retouch for p in self.photo.people) and (not getattr(self, 'layer_mode', True) or fields[0][1].method == 'rows'):
            patch = warp.apply_roi(self.rgb, fields[0][1], self.photo.scale)       # the common case: no full copy
            return [patch] if patch is not None else []
        image, box = self._edited(self.rgb)
        if box is None or image is self.rgb:
            return []
        x0, y0, x1, y1 = box
        return [(x0, y0, np.ascontiguousarray(image[y0:y1, x0:x1]))]

    def render(self):
        """The edited photo at full resolution and original bit depth."""
        return self._edited(self.image)[0]

    def export_image(self, path):
        path = Path(path)
        image = self.render()
        if path.suffix.lower() in ('.tif', '.tiff'):
            import tifffile
            tifffile.imwrite(str(path), image, photometric='rgb')
        else:
            data = engine.to_rgb8(image) if path.suffix.lower() in ('.jpg', '.jpeg') else image
            cv2.imwrite(str(path), np.ascontiguousarray(data[..., ::-1]), [cv2.IMWRITE_JPEG_QUALITY, 95])
        return path

    # ---- persistence and export ---------------------------------------------------------------------
    def save(self):
        return store.save(self.photo, self.path)

    def describe(self, person=None):
        """Plain-language status for the side panel: what was measured, how sure, and why anything is disabled."""
        person = person or self.person
        if person is None:
            return '未選取人物'
        lines = [f'人物 #{person.id}　可信度 {person.confidence:.2f}　來源 {"身體＋臉" if person.source == "body" else "僅臉部"}']
        if person.orientation.get('view'):
            names = {'front': '正面', 'three_quarter': '半側', 'profile': '側面', 'back': '背面', 'unknown': '無法判定'}
            lines.append(f'軀幹朝向：{names[person.orientation["view"]]}（正面程度 {person.orientation.get("frontness", 0):.2f}）')
        if person.face is not None:
            f = person.face
            lines.append(f'臉部：yaw {f.yaw:+.0f}° pitch {f.pitch:+.0f}° roll {f.roll:+.0f}°　可信度 {f.confidence:.2f}')
            lines.append(f'　可見度 左 {f.visibility["left"]:.2f} 右 {f.visibility["right"]:.2f}')
            lines += [f'　⚠ {r}' for r in f.reasons]
        else:
            lines.append('臉部：未取得密集網格')
        summary = person.summary()
        if summary['blocked']:
            lines.append('不可調整：')
            lines += [f'　{name}：{"; ".join(why)}' for name, why in summary['blocked'].items()]
        for name in ('chest', 'waist', 'hips'):
            region = person.regions.get(name)
            if region is not None and region.center is not None:
                lines.append(f'{name}：可信度 {region.confidence:.2f}　{region.evidence.get("level", "")}')
        if person.reshape:
            lines.append(f'五官重塑：{len(person.reshape)} 項已調整')
        info = getattr(self, 'layer_info', None)
        if self.layer_mode and info:
            lines.append(f'人物圖層邊緣：{info.get("matte", "")}')
            lines.append(f'人物圖層：露出的背景 {info.get("revealed_px", 0)} px（分析解析度），AI 補背景視窗 本次 {info.get("windows_repaired", 0)} 個'
                         + (f'、失敗 {info["windows_failed"]} 個（改用平滑補法）' if info.get('windows_failed') else ''))
        if getattr(person, 'object_names', None):
            lines.append('偵測到的物件' + ('（人物圖層模式下本來就不動）' if self.layer_mode else '（身形調整時保持不動）') + '：' + '、'.join(person.object_names))
        if person.retouch:
            lines.append('膚質：' + '、'.join(f'{dict(smooth="磨皮", even="均勻膚色", unify="膚色統一度", flyaway="去雜毛")[k]} {v:.0%}' for k, v in person.retouch.items()))
        if person.retouch.get('flyaway'):
            found = self.__dict__.get('_strands', {}).get((person.id, round(person.retouch['flyaway'], 3)))
            if found is not None:
                lines.append(f'去雜毛：選到 {found.pixels} 個像素（細節尺度 {found.scale:.2f}）' + ''.join(f'　⚠ {n}' for n in found.notes))
        if person.body:
            names = {'an arm': '手臂', 'another person': '其他人物', 'the frame edge': '畫面邊界', 'a straight object or line': '直線物體或背景直線', 'an object': '偵測到的物件',
                     'a hand at the head': '手在頭旁', 'hair over the neck': '頭髮蓋住頸部'}
            for control, entry in getattr(self, 'body_report', {}).get(person.id, {}).items():
                held = '、'.join(f'{names.get(k, k)}×{n}' for k, n in entry.get('held', {}).items())
                state = f'已套用 {entry["sections"]} 個輪廓點' if entry.get('applied') else '未套用'
                if entry.get('whole_rows'):
                    state = (f'已套用，上半身移動 {entry["shift"]:+.0f} px（整列拉伸：同高度的其他人與物體會一起被拉長）' if entry.get('applied') else '未套用')
                    if entry.get('limited', 1.) < 1:
                        state += f'　頭頂上方空間不足，只套用 {entry["limited"]:.0%}'
                    if entry.get('feet_out_of_frame'):
                        state += '　腳在畫面外：拉伸到畫面底'
                if entry.get('dense'):
                    state = '已套用' if entry.get('applied') else '未套用'
                    if entry.get('limited', 1.) < 1:
                        state += f'　為避免摺疊只套用 {entry["limited"]:.0%}'
                if entry.get('reason'):
                    state += f'（{entry["reason"]}）'
                lines.append(f'身形 {control}：{state}' + (f'　保持不動：{held}' if held else '')
                             + (f'　手臂跟隨 {entry["carried"]} 處' if entry.get('carried') else '')
                             + ''.join(f'　⚠ {r}' for r in entry.get('reasons', ())))
        guard = self.protection(person)
        if guard is not None:
            if guard.glasses:
                lines.append('保護：眼鏡（眼部一帶維持不動，避免鏡框變形）' + ('' if 'glasses' in person.protect else '　自動偵測'))
            if guard.hand:
                lines.append('保護：手遮住臉的區域維持不動')
        if person.corrections:
            lines.append(f'手動修正 {len(person.corrections)} 點（{sum(v.get("locked", False) for v in person.corrections.values())} 鎖定）')
        lines += [f'備註：{n}' for n in person.notes]
        return '\n'.join(lines)

    def export(self, folder):
        """Write overlays, masks and the analysis JSON for review or for sending back as a test result."""
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        sets = {'overview': ('boxes', 'ids', 'skeleton', 'silhouette', 'body_regions', 'face_contour', 'face_points'),
                'face_mesh': ('face_mesh', 'face_contour'), 'face_parts': ('face_parts',), 'body_parts': ('parts', 'body_regions'),
                'clothing_hair_skin': ('clothing', 'hair', 'skin'), 'occlusion_protected': ('occlusion', 'protected'),
                'confidence': ('skeleton', 'body_regions', 'face_points', 'confidence')}
        written = []
        for name, layers in sets.items():
            target = folder / f'{name}.jpg'
            cv2.imwrite(str(target), overlay.draw(self.work, self.photo, layers)[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 92])
            written.append(target.name)
        h, w = self.work.shape[:2]
        for person in self.photo.people:
            if person.mask is not None:
                cv2.imwrite(str(folder / f'person{person.id}_mask.png'), (person.full_mask((h, w)) * 255).astype(np.uint8))
                cv2.imwrite(str(folder / f'person{person.id}_parts.png'), person.full_mask((h, w), person.parts))
                written += [f'person{person.id}_mask.png', f'person{person.id}_parts.png']
        data = store.export(self.photo)
        data['source_file'] = self.path.name if self.path else None
        data['part_labels'] = list(surface.PARTS)
        data['raster_note'] = 'overlay JPEGs and mask PNGs are in the analysis frame; JSON coordinates are full-resolution pixels'
        (folder / 'analysis.json').write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
        written.append('analysis.json')
        return written
