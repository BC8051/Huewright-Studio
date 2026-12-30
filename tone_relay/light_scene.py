"""What relighting version 2 knows of a photo (`relight2.LightScene`): one depth and one subject matte per edit.

3.0.1 and before estimated the depth twice, once from the preview and once from the full-size frame of the export, so
the same lamp fell a little differently in the file than on the screen. Version 2 takes both maps from ONE frame,
whoever asks first: the photo developed at the preview's size (`SIDE`) with the edit's own RAW and negative options, and
with the retouching that changes what is where (`CONTENT`: repairs, clones, liquify, the body and face shape). Skin,
teeth, dodge and burn are left out: they change no surface, and a skin slider must not cost a network run. Portrait V2
is left out too: its frame is made in two steps on screen (`defer_v2`) and once more, from another analysis, in an export.

    preview       `for_screen(photo at SIDE, ...)`          the settled frame; a drag uses the scene of that frame
    100 % view    the same call with the same frame (`origin`), so the same scene object
    export        `frame(...)` gives that frame (the one the window holds, or developed again: the same pixels), `for_photo`

The subject matte only scales the relief of a lamp that lies on everything. The small network of the program does that
(0.2 s, the same on every computer), so that the first lamp does not wait 13 s for the fine model on a computer without a
GPU. A lamp that lies on the subject or on the background is cut out with the subject model the user has chosen, as in
version 1.
"""
from concurrent.futures import CancelledError
from dataclasses import replace
import logging
from threading import Lock, RLock
from weakref import ref

from . import ai_masks, relight2
from .depth import relative_depth
from .imaging import LightMask, RAW_EXTS, load_photo, resize_photo
from .model_store import BIREFNET, store
from .retouch import Retouch, needs_method, render_retouch

SIDE = 1560                 # the preview's size (desktop.PREVIEW)
CONTENT = ('ai_remove', 'region', 'heal', 'clone', 'liquify')
AIMED = ('spot', 'softbox', 'ring')     # the kinds whose direction version 1 stores the other way round
KEEP = 4                    # photos whose scenes are kept (35 to 45 MB each with the light of four lamps)
_SUBJECT = (LightMask('subject', (0., 0.), (1., 1.), exposure=0.),)
_LOG = logging.getLogger(__name__)
_known = []                 # newest first
_known_lock = Lock()


class _Known:
    """The maps and scenes of one frame with one set of repairs and shapes."""

    def __init__(self, frame, settings, analysis):
        me = ref(self)

        def gone(_):
            # The photo is not loaded any more. The next one with lamps would throw this away; until then (perhaps never) the
            # maps of up to `KEEP` photos stayed. Whoever works with them holds the frame, so nobody does. (No lock is
            # taken here: this runs wherever the last reference ends.)
            item = me()
            if item is not None:
                item.maps.clear()
                item.scenes.clear()
                item.analysis = None
        self.frame, self.settings, self.analysis = ref(frame, gone), settings, analysis
        self.maps = {}          # what `depth_map` and `resolve_ai_mattes` keep
        self.scenes = {}
        self.partial = False    # a repair could not be made (its model is missing): good for the screen only
        self.lock = RLock()


def forget():
    """Drop every scene (a model was installed or removed)."""
    with _known_lock:
        _known.clear()


def _content(portrait, strokes):
    """(shape, strokes, method): what decides what is where. The spots healed by hand are filled with the steps the photo
    was retouched with (`Retouch.method`); where there are none, the two methods give one picture and share a scene."""
    strokes = tuple(stroke for stroke in strokes if stroke.kind in CONTENT)
    alone = Retouch(shape=portrait.shape)
    return portrait.shape, strokes, portrait.method if needs_method(alone, strokes) else alone.method


def _find(frame, settings, analysis, strict):
    with _known_lock:
        _known[:] = [item for item in _known if item.frame() is not None]
        for index, item in enumerate(_known):
            if (item.frame() is frame and item.settings == settings and item.analysis is analysis
                    and not (strict and item.partial)):
                _known.insert(0, _known.pop(index))
                return item
        item = _Known(frame, settings, analysis)
        _known.insert(0, item)
        del _known[KEEP:]
        return item


def frame(path, image, raw, negative, held=None, *, progress=None):
    """The photo at the preview's size as the preview develops it, for an export. `held`: that very frame when the window
    has it (`Edit.photo.image` of these options). `image`: the full-size frame, from which an ordinary picture is
    reduced as `load_photo` does it; a RAW is developed at half size for the preview, which gives other pixels, and
    a negative is turned, and the manual vignetting lifts the corners (3.2), after it was reduced: these are read again."""
    if held is not None:
        return held
    if image is not None and path.suffix.lower() not in RAW_EXTS and negative.mode == 'off' and not raw.vignetting:
        return resize_photo(image, SIDE)
    return load_photo(path, SIDE, raw_options=raw, negative=negative, progress=progress).image


def picture(frame, portrait=Retouch(), strokes=(), analysis=None, *, skipped=None, progress=None):
    """The frame with what changes its content. `skipped`: as for `render_retouch`."""
    shape, strokes, method = _content(portrait, strokes)
    return render_retouch(resize_photo(frame, SIDE), Retouch(shape=shape, method=method), strokes, analysis,
                          skipped=skipped, progress=progress)


def _is_picture(portrait, strokes, analysis):
    """Whether the settled preview's retouched frame of these settings is `picture` already."""
    if portrait.shape.body_active and (analysis is None or not analysis.pose_checked):
        return False                        # (that frame does not wait for the pose; the window makes it again)
    plain = replace(portrait, v2=Retouch().v2, hair_search=0., hair_protect=0., hair_grain=0., hair_blend=0.)
    return (plain == Retouch(shape=portrait.shape, method=portrait.method)
            and all(s.kind in (*CONTENT, 'hair_keep') for s in strokes))


def _borrow(maps, cache):
    """Take the depth and the subject the caller has already estimated from the same picture. Copies of the entries,
    not the caller's dictionary: it is emptied and filled from another picture when the retouching changes."""
    for names in (('_depth_key', '_depth_result'), ('_scene_key', '_scene'), ('_subject_matte_key', 'subject')):
        if names[-1] in cache and names[-1] not in maps and names[-1] not in cache.get('_coarse', ()):
            maps.update({name: cache[name] for name in names if name in cache})


def _relief_subject(image, maps):
    if '_relief_subject' not in maps:
        try:
            probability = ai_masks._u2net(image, 'subject')
            maps['_relief_subject'] = ai_masks._refine_edges(image, probability)
        except Exception as error:          # noqa: BLE001 - the lamps work without it
            _LOG.warning('Subject matte for the relief of the lamps unavailable: %s', error)
            maps['_relief_subject'] = None
    return maps['_relief_subject']


def _chosen_subject(image, maps, gpu, progress, strict):
    """(matte, whether the fine model made it). `strict`, for an export: no coarser network in its place."""
    if strict and 'subject' in {*maps.get('_coarse', ()), *maps.get('_failed', ())}:
        for name in ('subject', '_coarse', '_failed'):
            maps.pop(name, None)
    mattes = ai_masks.resolve_ai_mattes(image, _SUBJECT, maps, gpu=gpu, progress=progress, require_active=strict)
    matte = mattes.get('subject')
    if matte is None:
        raise ValueError(mattes.get('_failed', {}).get('subject', '主體選取失敗'))
    manager = store()
    fine = (manager is not None and manager.active('subject') is BIREFNET and manager.model_fits(BIREFNET)
            and 'subject' not in mattes.get('_coarse', ()))
    return matte, fine


def _wanted(optics, gpu):
    """What the lamps of this edit need: (depth model or False, 'chosen' subject model or 'relief' or False, gpu)."""
    manager = store()
    depth = manager.model_path('depth') if manager is not None else None
    chosen = ai_masks._selected_subject() if relight2.needs_subject(optics) else None
    return (depth if relight2.needs_depth(optics) else False,
            ('chosen', chosen) if chosen is not None else 'relief' if relight2.wants_subject(optics) else False, bool(gpu))


def resolve(image, optics, maps=None, *, gpu=True, progress=None, strict=False):
    """The scene of exactly this picture for the lamps of `optics`, or None when version 2 has nothing to do."""
    if not relight2.active(optics):
        return None
    maps = {} if maps is None else maps
    relative = subject = relief = None
    fine = False
    if relight2.needs_depth(optics):
        if progress and '_depth_result' not in maps:
            progress('估計場景深度 · Depth Anything V2 Small')
        relative = relative_depth(image, gpu=gpu, cache=maps)
    if relight2.wants_subject(optics):
        relief = _relief_subject(image, maps)
    if relight2.needs_subject(optics):
        # (the relief stays that of the small network: a lamp put on the subject must not change the other lamps)
        subject, fine = _chosen_subject(image, maps, gpu, progress, strict)
        return relight2.prepare(relative, subject, image, fine, relief=relief)
    return relight2.prepare(relative, relief, image, fine)


def found(frame, name, look, portrait=Retouch(), strokes=(), analysis=None, *, strict=True, progress=None, made=None,
          said='分析人物部位…'):
    """What `look(picture)` finds on the photo's shared picture, kept beside its scenes under `name` (the parts of the
    person: match_region.py; the sky: sky.py). The other arguments as for `for_photo`. `look` None: only what is known already, or None."""
    settings = _content(portrait, strokes)
    if look is None:
        with _known_lock:
            return next((item.maps.get(name) for item in _known if item.frame() is frame and item.settings == settings), None)
    item = _find(frame, settings, analysis if settings[0] != Retouch().shape or settings[1] else None, strict)
    while not item.lock.acquire(timeout=.2):
        if progress:
            progress(said)
    try:
        if name not in item.maps:
            if progress:
                progress(said)
            if made is not None and _is_picture(portrait, strokes, analysis):
                image = made
            else:
                left_out = []
                image = picture(frame, portrait, strokes, analysis, skipped=None if strict else left_out,
                                progress=progress)
                item.partial = item.partial or bool(left_out)
            item.maps[name] = look(image)
        return item.maps[name]
    finally:
        item.lock.release()


def for_photo(frame, optics, portrait=Retouch(), strokes=(), analysis=None, *, gpu=True, progress=None, strict=True,
              skipped=None, made=None):
    """(scene, provider of the depth or None) of a photo for the lamps of `optics`; (None, None) without lamps of
    version 2. `frame`: the photo at the preview's size; the scene is kept for as long as that array lives.
    `strict`: raise when a repair or the chosen subject model cannot run (an export); otherwise the repair is left
    out and the coarser network stands in. `skipped`: a list for the reasons. `made`: (picture, its AI cache) of the
    caller: the frame it has retouched, used when these settings make it the same as `picture`."""
    if not relight2.active(optics):
        return None, None
    settings = _content(portrait, strokes)
    item = _find(frame, settings, analysis if settings[0] != Retouch().shape or settings[1] else None, strict)
    while not item.lock.acquire(timeout=.2):        # another render makes it: wait, and stay cancellable
        if progress:
            progress('估計場景深度 · Depth Anything V2 Small')
    try:
        wanted = _wanted(optics, gpu)
        scene = item.scenes.get(wanted)
        coarse = strict and 'subject' in item.maps.get('_coarse', ())
        if scene is None or (coarse and wanted[1] not in (False, 'relief')):
            if made is not None and _is_picture(portrait, strokes, analysis):
                image, cache = made
                _borrow(item.maps, cache)
            else:
                left_out = []
                image = picture(frame, portrait, strokes, analysis, skipped=None if strict else left_out,
                                progress=progress)
                item.partial = bool(left_out)
                if skipped is not None:
                    skipped.extend(left_out)
            scene = item.scenes[wanted] = resolve(image, optics, item.maps, gpu=gpu, progress=progress, strict=strict)
        estimated = item.maps.get('_depth_result') if relight2.needs_depth(optics) else None
        return scene, estimated[2] if estimated is not None else None
    finally:
        item.lock.release()


def for_screen(frame, optics, portrait=Retouch(), strokes=(), analysis=None, *, gpu=True, progress=None, skipped=None,
               made=None):
    """`for_photo` for a picture on screen: (edit to draw, scene, provider). Lamps whose model is missing or cannot run
    are left out, as in version 1; `skipped['relight']` says why."""
    if not relight2.active(optics):
        return optics, None, None

    def without(depth, scope):
        return replace(optics, studio_lights=tuple(
            lamp for lamp in optics.studio_lights
            if not (depth and lamp.needs_depth or scope and lamp.scope in ('subject', 'background'))))
    # (with as many of the lamps as can be: which of the two maps could not be made shows in what works without it)
    edits = {edit.studio_lights: edit for edit in (optics, without(True, False), without(False, True), without(True, True))}
    for edit in sorted(edits.values(), key=lambda edit: -len(edit.studio_lights)):
        try:
            return edit, *for_photo(frame, edit, portrait, strokes, analysis, gpu=gpu, progress=progress, strict=False,
                                    made=made)
        except CancelledError:
            raise
        except Exception as error:          # noqa: BLE001 - the rest of the edit still renders
            _LOG.warning('Lamps skipped: %s', error)
            if skipped is not None:
                skipped.setdefault('relight', str(error))
    return replace(optics, studio_lights=()), None, None


def in_hand(optics, scene):
    """(edit, scene) for a drag frame: what is known already, never a model. A lamp whose depth is not there yet is
    drawn flat: when the button is let go the picture then changes by a quarter to a half of what it would if the
    lamp were missing until then (measured on three photos). One that lies on the subject, the background, the near or
    the far part gives no light yet - without its outline it would light everything - but keeps the ambient light
    turned down."""
    if not relight2.active(optics):
        return optics, None
    scene = scene or relight2.LightScene()
    lamps = []
    for lamp in optics.studio_lights:
        if lamp.active and (lamp.scope in ('subject', 'background') and scene.subject is None
                            or lamp.scope in ('near', 'far') and scene.depth is None):
            lamp = replace(lamp, use_depth=False, scope='all', strength=0.)
        elif lamp.use_depth and scene.depth is None:
            lamp = replace(lamp, use_depth=False)
        lamps.append(lamp)
    return replace(optics, studio_lights=tuple(lamps)), scene


def turned_about(lamp):
    """The lamp with its direction named from the other end. Version 2 stores for every kind where the light comes FROM.
    Version 1 does so for the directional light only; for spot, softbox and ring it stores where the light goes TO.
    So: a stored lamp of version 1 for version 2, and a lamp of version 2 as its handle on the photo is drawn."""
    return replace(lamp, azimuth=float((lamp.azimuth + 180) % 360)) if lamp.kind in AIMED else lamp
