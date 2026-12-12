"""Reusable stages for the settled preview and the low-latency drag preview."""
from dataclasses import dataclass, replace

from .ai_masks import resolve_ai_mattes
from .buffers import owned_rgb16
from .color import build_cube
from .color_gpu import accelerator
from .denoise import denoise_rgb
from .depth import depth_map
from .grade_widgets import ScopeData
from .imaging import render_color, render_mask_requests, resize_photo
from .relight import LightShafts, studio_active, studio_needs_subject
from .retouch import has_retouch, plan_hair, render_retouch, retouch_warp


@dataclass(frozen=True)
class PreviewProgress:
    stage: str
    completed: int = 0
    total: int = 0


class PreviewRenderer:
    def __init__(self, live=False, *, scopes=True):
        self.live = live
        self.scopes = scopes and not live
        self.source = None
        self.working = None
        self.color_settings = None
        self.film = None
        self.cube = None
        self.portrait_settings = None
        self.adjusted = None
        self.warp = None
        self.hair_analysis = None
        self.hair_geometry = None
        self.hair_plan = None
        self.ai_cache = {}
        self.denoise_settings = None
        self.denoised = None

    def render(self, source, color, optics, portrait, strokes, analysis, film=None, cached_ai=None, *, progress=None):
        def report(stage, completed=0, total=0):
            if progress is not None:
                progress(PreviewProgress(stage, completed, total))

        report('準備渲染…')
        if self.source is not source:
            self.source = source
            self.working = resize_photo(source, 520) if self.live else source
            self.portrait_settings = None
            self.hair_analysis = None
            self.hair_plan = None
        if (self.color_settings is None or self.color_settings[0] is not color[0]
                or self.color_settings[1:] != color[1:] or film != self.film):
            self.cube = build_cube(*color, size=17 if self.live else None, film=film)
            self.color_settings = color
            self.film = film
        settings = (portrait, strokes, analysis)
        if (self.portrait_settings is None or self.portrait_settings[:2] != settings[:2]
                or self.portrait_settings[2] is not analysis):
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
            self.adjusted = render_retouch(self.working, portrait, strokes, analysis,
                                           reshape=False, detect_pose=False,
                                           hair_plan=self.hair_plan, fast=self.live, progress=report)
            if self.warp is not None:
                self.adjusted = self.warp.apply(self.adjusted)
            self.portrait_settings = settings
            self.ai_cache.clear()
            self.denoise_settings = None
            self.denoised = None
        effective = film.apply_optics(optics) if film is not None else optics
        adjusted = self.adjusted
        if effective.denoise and not self.live:
            settings = effective.denoise, accelerator.enabled
            if self.denoise_settings != settings:
                self.denoised = denoise_rgb(
                    adjusted, effective.denoise, gpu=accelerator.enabled,
                    progress=(lambda done, total: report('AI 降噪', done, total)) if progress else None)
                self.denoise_settings = settings
            adjusted = self.denoised
        elif not effective.denoise:
            self.denoise_settings = None
            self.denoised = None
        effective = replace(effective, denoise=0.) if effective.denoise else effective
        mattes = (dict(cached_ai or {}) if self.live else
                  resolve_ai_mattes(self.adjusted, render_mask_requests(effective, include_overlays=True), self.ai_cache,
                                    progress=report, gpu=accelerator.enabled))
        depth = None
        if effective.relight or studio_active(effective):
            if self.live:
                depth = mattes.get('_relight_depth')
                if depth is None:
                    # The first drag has no depth yet. Start inference when the edit settles.
                    effective = replace(effective, relight=0., studio_lights=(), light_shafts=LightShafts())
                elif studio_needs_subject(effective) and 'subject' not in mattes:
                    effective = replace(effective, studio_lights=(), light_shafts=LightShafts())
            else:
                if '_depth_result' not in self.ai_cache:
                    report('估計場景深度 · Depth Anything V2 Small')
                depth, provider = depth_map(self.adjusted, gpu=accelerator.enabled, cache=self.ai_cache)
                mattes['_relight_depth'] = depth
                mattes['_relight_backend'] = provider
                report(f'AI 打光 · {provider}')
        report('渲染照片…')
        pixels = render_color(adjusted, self.cube, effective, use_gpu=not self.live, ai_mattes=mattes,
                              depth=depth,
                              progress=(lambda done, total: report('色彩渲染區塊', done, total)) if progress else None)
        pixels = owned_rgb16(pixels)
        return pixels, self.warp, ScopeData.sample(pixels) if self.scopes else None, self.hair_plan, mattes
