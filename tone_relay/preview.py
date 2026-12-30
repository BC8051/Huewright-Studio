"""Reusable stages for the settled preview and the low-latency drag preview."""
from concurrent.futures import CancelledError
from dataclasses import dataclass, replace
import logging
from weakref import ref

from .buffers import owned_rgb16
from . import content_guard, denoise_order, light_scene, match_region, relight2, scene_effects, sky
from .color import build_cube
from .color_gpu import accelerator
from .denoise import denoise_key, denoise_rgb
from .grade_widgets import ScopeData
from .imaging import (render_color, resize_photo, resolve_render_depth, resolve_render_mattes,
                      without_depth_light)
from .relight import LightShafts
from .retouch import has_retouch, plan_hair, render_retouch, retouch_warp

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class BaseFrame:
    """The frame a settled render handed to render_color (after retouch, Portrait V2 and denoise) and what it
    was made from. A drag that changes none of these reuses `image` at its full size instead of redoing the
    retouch on a 520 px copy, so the drag preview keeps the settled preview's resolution (2.4.1)."""
    source: object
    portrait: object
    strokes: tuple
    analysis: object
    denoise: float
    image: object
    warp: object = None
    live_v2: bool = False       # `image` is the frame before Portrait V2 and `portrait` has V2 neutral: a V2 drag
                                # applies V2 to it at this size instead of redoing everything at 520 px (2.5)
    found_on: object = None     # the frame before the noise reduction, when `image` is another one (denoise_order.py)

    def matches(self, source, portrait, strokes, analysis, denoise):
        return (self.source is source and self.analysis is analysis and self.denoise == denoise
                and self.portrait == portrait and self.strokes == strokes)


@dataclass(frozen=True)
class PreviewProgress:
    stage: str
    completed: int = 0
    total: int = 0


class PreviewRenderer:
    def __init__(self, live=False, *, scopes=True, defer_v2=False, gpu=True, keep_going=False, rays_final=False):
        self.live = live
        self.rays_final = rays_final        # 3.2: Creative Rays at the file's quality at once (rays_final.py)
        # 3.0: for a picture on screen. A stored LaMa repair whose model is not installed (or cannot run) is left
        # out and named in `mattes['_skipped']`; before, such a photo had no preview at all. Off (the default) the
        # error is raised: the check of a new repair before it is stored relies on that.
        self.keep_going = keep_going
        self.repairs_skipped = ()
        self.scopes = scopes and not live
        self.gpu = gpu              # False: the colour step stays on the CPU (2.8, small background thumbnails)
        self.source = None
        self.origin = None
        self.working = None
        self.color_settings = None
        self.cube_key = None
        self.film = None
        self.cube = None
        self.base_cube = None
        self.part_cubes = {}        # {part of the person: cube} when the match is on parts only (match_region.py)
        self.guard_plan = None
        self.portrait_settings = None
        self.adjusted = None
        self.warp = None
        self.hair_analysis = None
        self.hair_geometry = None
        self.hair_plan = None
        self.ai_cache = {}
        self.late_ai = None         # (denoised frame, its AI selections) for a photo that finds them there (denoise_order.py)
        self.lens_cache = []
        self.denoise_settings = None
        self.denoised = None
        self.base = None            # BaseFrame of the last completed settled render (read by the GUI thread)
        self.base_v2 = None         # the same render's frame before Portrait V2 (BaseFrame.live_v2), or None
        self.before_v2 = None       # that frame while a settled render is in progress
        self.defer_v2 = defer_v2    # interactive preview: do not wait for Portrait V2's background repair
        self.v2_waiting = None      # (analysis, edit) when the last settled render left repair windows for later
        self.v2_stamp = 0           # portrait_v2.studio.REPAIRS when `adjusted` was made
        self.live_base = None       # (BaseFrame, side, resized image) used by the drag preview
        self.live_found_on = None   # (that image, the same of `BaseFrame.found_on`), made when it is asked for
        self.live_maps = None       # (frame, resize_photo(frame, 1100)) for region frames of that base
        self.sky_plan = None        # sky.Plan of the last settled render: with the frames it has laid the sky on
        self.effect_plan = None     # scene_effects.Plan, the same

    def _lens_cache(self, alignment):
        # Bound the working set independently of the editor's thumbnail cache.
        # Weak source references never pin a RAW frame or a retouched copy.
        for i, (source, key, cache) in enumerate(self.lens_cache):
            if source() is self.source and key == alignment:
                self.lens_cache.insert(0, self.lens_cache.pop(i))
                return cache
        cache = {}
        self.lens_cache = [(ref(self.source), alignment, cache)] + [
            row for row in self.lens_cache if row[0]() is not None][:2]
        return cache

    def _noisy_frame(self, base, pre):
        """The frame before the noise reduction: the content guard finds its regions there and Creative Rays its light, as in
        the file."""
        if base is None or base.found_on is None:
            return self.adjusted
        shown = self.live_base[2]
        if self.live_found_on is None or self.live_found_on[0] is not shown:
            frame = base.found_on
            self.live_found_on = shown, frame if shown is base.image else resize_photo(frame, max(shown.shape[:2]))
        frame = self.live_found_on[1]
        return frame if pre is None else pre.apply(frame)

    def _v2_outdated(self, portrait):
        """Portrait V2's background repair finished after the frame in hand was made."""
        if self.live or not portrait.v2.active:
            return False
        from .portrait_v2 import studio as pv2
        return self.v2_stamp != pv2.REPAIRS[0]

    def _portrait_v2(self, edit, report):
        """Studio 2.4 Portrait V2 on the retouched frame. Analysed once per source on the settled preview; a drag
        reuses that analysis and never runs a model. Missing models or a failed analysis leave the frame as is."""
        from .portrait_v2 import studio as pv2
        try:
            if pv2.missing():
                report('人像 V2 · 請先下載模型')
                return self.adjusted
            if self.live:
                found = pv2.cached_for(self.adjusted, self.origin)
                return pv2.apply(self.adjusted, edit, found, live=True)
            # One analysis per photo: the full-size frame of the photo on screen (`origin` = the editor's frame)
            # uses the preview's, with its matte and repaired background, instead of making its own.
            shared = None
            if self.origin is not None and self.origin is not self.working:
                shared = pv2.cached_for(self.adjusted, self.origin)
            if shared is None:
                report('人像 V2 · 分析人物…')
            found = shared if shared is not None else pv2.analysis_for(self.working)
            report('人像 V2 · 套用調整…')
            info = {}
            self.v2_stamp = pv2.REPAIRS[0]
            done = pv2.apply(self.adjusted, edit, found, defer=self.defer_v2, info=info)
            self.v2_waiting = (found, edit) if info.get('windows_waiting') else None
            return done
        except Exception as error:          # noqa: BLE001 - the rest of the edit still renders
            import logging
            logging.getLogger(__name__).warning('Portrait V2 skipped: %s', error)
            report('人像 V2 · 無法套用：{error}'.format(error=str(error)[:80]))
            return self.adjusted

    def _sky(self, edit, portrait, strokes, analysis, light_frame, skipped, report):
        """The `sky.Plan` of this photo, or None (the photo is shown with its own sky and `skipped` says why). Kept with the AI
        selections of the frame, so that a second render of the same frame lays the sky no second time."""
        try:
            if portrait.v2.active:
                # (its frame is made here and nowhere else: the sky is looked for on it)
                plan = sky.plan(None, edit, portrait, strokes, analysis, progress=report, made=self.adjusted, own=self.ai_cache)
            else:
                frame = self.origin if light_frame is None else light_frame()
                made = (self.adjusted if frame is self.working and max(frame.shape[:2]) <= light_scene.SIDE
                        and not self.repairs_skipped else None)
                plan = sky.plan(frame, edit, portrait, tuple(strokes), analysis, strict=False, progress=report, made=made,
                                known=self.ai_cache)
        except CancelledError:
            raise
        except Exception as error:          # noqa: BLE001 - the photo is shown with its own sky
            _LOG.warning('Another sky skipped: %s', error)
            skipped['sky'] = str(error)
            return None
        held = self.sky_plan
        if held is not None and held.area is plan.area and held.picture is plan.picture:
            plan = held.of(edit) or plan
        self.sky_plan = plan
        return plan

    def _effects(self, edit, portrait, strokes, analysis, light_frame, skipped, report):
        """The `scene_effects.Plan` of this photo, or None (`skipped` says why), as `_sky`."""
        try:
            if portrait.v2.active:
                plan = scene_effects.plan(None, edit, portrait, strokes, analysis, progress=report, made=self.adjusted, own=self.ai_cache)
            else:
                frame = self.origin if light_frame is None else light_frame()
                made = (self.adjusted if frame is self.working and max(frame.shape[:2]) <= light_scene.SIDE
                        and not self.repairs_skipped else None)
                plan = scene_effects.plan(frame, edit, portrait, tuple(strokes), analysis, strict=False, progress=report, made=made)
        except CancelledError:
            raise
        except Exception as error:          # noqa: BLE001 - the photo is shown without them
            _LOG.warning('Scene effects skipped: %s', error)
            skipped['scene_effects'] = str(error)
            return None
        held = self.effect_plan
        if held is not None and held.scene is plan.scene:
            plan = held.of(edit)
        self.effect_plan = plan
        return plan

    def render(self, source, color, optics, portrait, strokes, analysis, film=None, cached_ai=None, *,
               frame_shape=None, progress=None, lens_view=False, lens_path=None, origin=None,
               base=None, side=None, workers=1, pre=None, region=None, light_frame=None):
        """`origin`: the editor's decoded frame when `source` is a derived copy (live Kelvin preview); settled
        per-photo analyses (Portrait V2, the scene of the lamps) are looked up by that frame, never by shape.
        `light_frame`: returns the photo at the preview's size (light_scene.frame) when neither of the two is that.

        Drag preview only: `base` is the settled render's BaseFrame when the drag leaves retouch, analysis and
        denoise untouched; the frame is then that image scaled to `side` px (None = its own size) and coloured
        with the settled cube size, so a drag frame at full size equals the settled frame. `pre` is an optional
        colour transform of that frame (the provisional RAW white-balance preview). `region` (x0, y0, x1, y1)
        returns only that part of the base frame's result (a zoomed-in view of the full-size frame): the same
        pixels the settled full-size render has there. Colour and effect tiles only: the caller does not ask
        for a region with Lens Blur, Creative Rays, content guard or `pre`."""
        def report(stage, completed=0, total=0):
            if progress is not None:
                progress(PreviewProgress(stage, completed, total))

        report('準備渲染…')
        self.origin = source if origin is None else origin
        based = self.live and base is not None
        if self.source is not source:
            self.source = source
            self.working = (None if based else resize_photo(source, 520)) if self.live else source
            self.portrait_settings = None
            self.hair_analysis = None
            self.hair_plan = None
            self.sky_plan = self.effect_plan = None
        elif self.live and not based and self.working is None:
            self.working = resize_photo(source, 520)
            self.portrait_settings = None
        cube_size = None if based or not self.live else 17
        cube_key = cube_size
        if (self.color_settings is None or self.color_settings[0] is not color[0]
                or self.color_settings[1:] != color[1:] or film != self.film or self.cube_key != cube_key):
            guard = color[5] if len(color) > 5 else None
            regions = color[6] if len(color) > 6 and color[0] is not None else ()
            # Content guard: the same edit without the reference match is what protected pixels get.
            self.base_cube = (build_cube(None, *color[1:5], size=cube_size, film=film)
                              if (guard is not None or regions) and color[0] is not None else None)
            self.part_cubes = match_region.cubes(color[0], regions, *color[1:5], cube_size, film=film) if regions else {}
            self.cube = self.base_cube if regions else build_cube(*color[:5], size=cube_size, film=film)
            self.color_settings = color
            self.film = film
            self.cube_key = cube_key
            self.guard_plan = None
        settings = (portrait, strokes, analysis)
        if based:
            held = self.live_base
            if held is None or held[0] is not base or held[1] != side:
                image = base.image
                if side is not None and side < max(image.shape[:2]):
                    image = resize_photo(image, side)
                self.live_base = held = (base, side, image)
                self.live_maps = None
                self.ai_cache.clear()
            self.adjusted = held[2] if pre is None else pre.apply(held[2])
            if base.live_v2 and portrait.v2.active:
                self.adjusted = self._portrait_v2(portrait.v2, report)
            self.warp = base.warp
            if pre is not None:
                self.ai_cache.clear()
            self.portrait_settings = None           # a later drag without a base redoes the 520 px retouch
        elif (self.portrait_settings is None or self.portrait_settings[:2] != settings[:2]
                or self.portrait_settings[2] is not analysis or self._v2_outdated(portrait)):
            hair_geometry = (*portrait.hair_geometry, tuple(stroke for stroke in strokes if stroke.kind == 'hair_keep'))
            if self.hair_analysis is not analysis or self.hair_geometry != hair_geometry:
                if portrait.flyaway:
                    report('偵測雜毛…')
                self.hair_plan = (plan_hair(self.working, analysis, portrait, strokes)
                                  if analysis is not None and portrait.flyaway else None)
                self.hair_analysis = analysis
                self.hair_geometry = hair_geometry
            if has_retouch(portrait, strokes):
                report('套用局部修飾…')
            self.warp = retouch_warp(self.working.shape[:2], portrait, strokes, analysis)
            repairs = [] if self.keep_going else None
            self.adjusted = render_retouch(self.working, portrait, strokes, analysis,
                                           reshape=False, detect_pose=False,
                                           hair_plan=self.hair_plan, fast=self.live, progress=report,
                                           skipped=repairs)
            self.repairs_skipped = tuple(repairs or ())
            if self.warp is not None:
                self.adjusted = self.warp.apply(self.adjusted)
            self.before_v2 = self.adjusted if not self.live else None
            self.v2_waiting = None
            if portrait.v2.active:
                self.adjusted = self._portrait_v2(portrait.v2, report)
            self.portrait_settings = settings
            self.ai_cache.clear()
            self.denoise_settings = None
            self.denoised = None
        effective = film.apply_optics(optics) if film is not None else optics
        adjusted = self.adjusted
        if effective.denoise and not self.live:
            settings = effective.denoise, effective.denoise_detail, accelerator.enabled
            if self.denoise_settings != settings:
                self.denoised = denoise_rgb(
                    adjusted, effective.denoise, detail=effective.denoise_detail, gpu=accelerator.enabled,
                    progress=(lambda done, total: report('AI 降噪', done, total)) if progress else None)
                self.denoise_settings = settings
                self.late_ai = None
            adjusted = self.denoised
        elif not effective.denoise:
            self.denoise_settings = None
            self.denoised = self.late_ai = None
        if not self.live:
            # Published as one attribute write; the GUI thread only ever sees a complete record.
            self.base = BaseFrame(source, portrait, tuple(strokes), analysis, denoise_key(effective), adjusted,
                                  self.warp, found_on=self.adjusted if adjusted is not self.adjusted else None)
            self.base_v2 = (BaseFrame(source, replace(portrait, v2=type(portrait.v2)()), tuple(strokes), analysis, 0.,
                                      self.before_v2, self.warp, live_v2=True)
                            if self.before_v2 is not None and not effective.denoise else None)
        effective = replace(effective, denoise=0.) if effective.denoise else effective
        rays_quality = 'live' if self.live else 'preview'
        if self.live:
            mattes = dict(cached_ai or {})
            depth = mattes.get('_relight_depth')
            shafts = effective.light_shafts
            lights = effective.studio_lights
            if effective.light_model == 1:          # (version 2 has its own scene: `in_hand` below)
                if depth is None:
                    lights = tuple(light for light in lights if not light.needs_depth)
                if 'subject' not in mattes:
                    lights = tuple(light for light in lights if light.scope not in ('subject', 'background'))
            if not shafts.procedural and (depth is None or 'subject' not in mattes):
                shafts = LightShafts()
            effective = replace(effective, relight=effective.relight if depth is not None else 0.,
                                studio_lights=lights, light_shafts=shafts)
            effective, scene = light_scene.in_hand(effective, mattes.get('_light_scene'))
            rays_inputs = mattes.get('_rays_aux')
            if effective.rays.active and rays_inputs is None:
                # No settled analysis yet: never run the depth / subject models inside a drag.
                effective = replace(effective, rays=replace(effective.rays, enabled=False))
        else:
            found_on, known = self.adjusted, self.ai_cache
            if adjusted is not found_on and denoise_order.late(effective):          # (as the file of such a photo is made)
                if self.late_ai is None or self.late_ai[0] is not adjusted:
                    self.late_ai = adjusted, {}
                found_on, known = self.late_ai
            mattes = resolve_render_mattes(found_on, effective, known,
                                           include_overlays=True, progress=report, gpu=accelerator.enabled)
            # 3.0: an effect whose model is not installed (or cannot run) is left out of this frame and the window
            # says so (`mattes['_skipped']`). Before, the whole preview failed and the photo could not be looked at
            # until the effect was switched off; a missing Creative Rays core was already treated this way.
            skipped = mattes['_skipped'] = {}
            if self.repairs_skipped:
                skipped['repair'] = self.repairs_skipped[0]
            try:
                depth, provider = resolve_render_depth(self.adjusted, effective, self.ai_cache,
                                                       gpu=accelerator.enabled, progress=report)
            except CancelledError:
                raise
            except Exception as error:              # noqa: BLE001 - the rest of the edit still renders
                _LOG.warning('Lighting that needs depth skipped: %s', error)
                skipped['relight'] = str(error)
                depth = provider = None
                effective = without_depth_light(effective)
            if depth is not None:
                mattes['_relight_depth'] = depth
                mattes['_relight_backend'] = provider
            # The lamps of version 2: one scene for this frame, the 100 % view and the export (light_scene.py).
            frame = self.origin
            if light_frame is not None and relight2.active(effective):
                frame = light_frame()
            own = (self.adjusted, self.ai_cache) if (
                frame is self.working and max(frame.shape[:2]) <= light_scene.SIDE and not portrait.v2.active
                and not self.repairs_skipped) else None
            effective, scene, provider = light_scene.for_screen(
                frame, effective, portrait, tuple(strokes), analysis, gpu=accelerator.enabled, progress=report,
                skipped=skipped, made=own)
            if scene is not None:
                mattes['_light_scene'] = scene
                if provider is not None:
                    mattes.setdefault('_relight_backend', provider)
            rays_inputs = None
            if effective.rays.active:
                from . import creative_rays
                rays_inputs = creative_rays.analysis_inputs(self.adjusted, self.ai_cache, gpu=accelerator.enabled,
                                                            progress=report)
                mattes['_rays_aux'] = rays_inputs
        new_sky = None
        if effective.sky.active:
            if self.live:
                held = mattes.get('_sky')           # (never a model inside a drag)
                new_sky = held.of(effective.sky) if held is not None else None
            elif not lens_view:
                new_sky = self._sky(effective.sky, portrait, strokes, analysis, light_frame, skipped, report)
                mattes['_sky'] = new_sky
                if new_sky is not None and not new_sky.area.found:
                    mattes['_sky_note'] = sky.NO_SKY
        effects = None
        if effective.scene_effects.active:
            if self.live:
                held = mattes.get('_effects')
                effects = held.of(effective.scene_effects) if held is not None else None
            elif not lens_view:
                effects = self._effects(effective.scene_effects, portrait, strokes, analysis, light_frame, skipped, report)
                mattes['_effects'] = effects
        if effective.rays.active and not self.live:
            # (the frame `render_color` takes the light from: with a new sky the one that has it, which its plan keeps)
            bright = self.adjusted if new_sky is None else new_sky.lay(adjusted)
            if self.rays_final or creative_rays.prepared(bright, effective.rays, *rays_inputs):
                rays_quality = 'final'
            else:
                mattes['_rays_waiting'] = bright, effective.rays, rays_inputs
        parts = None
        if self.part_cubes:
            found = mattes.get('_match_parts')
            if not self.live:
                frame = self.origin
                if light_frame is not None:
                    frame = light_frame()
                try:
                    found = match_region.on_photo(
                        frame, portrait, tuple(strokes), analysis, strict=False, progress=report,
                        made=self.adjusted if frame is self.working and max(frame.shape[:2]) <= light_scene.SIDE
                        and not portrait.v2.active and not self.repairs_skipped else None)
                except CancelledError:
                    raise
                except Exception as error:          # noqa: BLE001 - the rest of the edit still renders
                    _LOG.warning('Match on parts skipped: %s', error)
                    skipped['parts'] = str(error)
                    found = None
                mattes['_match_parts'] = found
            parts = match_region.plan(found, self.part_cubes, self.base_cube)
        lens_maps = mattes.get('_lens')
        if effective.lens.active or (lens_view and effective.lens.enabled):
            alignment = id(source), portrait, strokes, id(analysis)
            lens = effective.lens
            key = alignment, lens.depth_model, lens.subject_model, lens.alpha_model
            if self.live:
                if lens_maps is None or mattes.get('_lens_key') != key:
                    lens_maps = None
                    mattes.pop('_lens', None)
                    effective = replace(effective, lens=replace(effective.lens, enabled=False))
            else:
                from .lens_analysis import analyze
                try:
                    lens_maps = analyze(self.adjusted, effective.lens, gpu=accelerator.enabled,
                                        cache=self._lens_cache(alignment), progress=report,
                                        path=lens_path, geometry_changed=self.warp is not None or bool(strokes))
                except CancelledError:
                    raise
                except Exception as error:          # noqa: BLE001 - the photo is shown without Lens Blur
                    _LOG.warning('Lens Blur skipped: %s', error)
                    mattes['_skipped']['lens'] = str(error)
                    lens_maps = None
                    lens_view = False
                    effective = replace(effective, lens=replace(effective.lens, enabled=False))
                else:
                    mattes['_lens'], mattes['_lens_key'] = lens_maps, key
        guard_plan = None
        if self.base_cube is not None and (guard := self.color_settings[5]) is not None and (parts is None or parts.layers):
            # Keyed by the frame object itself (held here), not id(): a freed frame's id can be reused by the next
            # photo, which then inherited the previous photo's protected regions (2.4.0).
            key, found_on = guard.spatial_key(), self._noisy_frame(base if based else None, pre)
            if self.guard_plan is None or self.guard_plan[0] is not found_on or self.guard_plan[1] != key:
                if guard.spatial:
                    report('分析內容保護區域…')
                self.guard_plan = found_on, key, content_guard.plan(found_on, guard, self.base_cube)
            guard_plan = self.guard_plan[2]
        report('渲染照片…')
        maps_source = None
        if based and region is not None:
            if pre is not None or guard_plan is not None or parts is not None:
                raise ValueError('region frames take neither a pre-transform nor the content guard nor parts')
            if self.live_maps is None or self.live_maps[0] is not adjusted:
                # The whole frame at the size the effect maps are built from, kept for the drag.
                self.live_maps = adjusted, resize_photo(adjusted, 1100)
            maps_source = self.live_maps[1]
        pixels = render_color(adjusted, self.cube, effective, use_gpu=self.gpu and not self.live, workers=workers,
                              region=region if based else None, maps_source=maps_source,
                              ai_mattes=mattes, guard=guard_plan, parts=parts, sky=new_sky, effects=effects,
                              depth=depth, light_scene=scene, frame_shape=frame_shape or source.shape[:2],
                              lens_maps=lens_maps, lens_live=self.live, lens_view=lens_view,
                              lens_progress=lambda i, n: report('鏡頭模糊 · CPU', i, n),
                              rays_inputs=rays_inputs, rays_quality=rays_quality,
                              rays_live=self.live, rays_progress=report,
                              rays_source=self._noisy_frame(base if based else None, pre) if effective.rays.active else None,
                              progress=(lambda done, total: report('色彩渲染區塊', done, total)) if progress else None)
        pixels = owned_rgb16(pixels)
        return pixels, self.warp, ScopeData.sample(pixels) if self.scopes else None, self.hair_plan, mattes
