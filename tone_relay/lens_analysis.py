"""Pinned local analysis. A cache belongs to one renderer and adjusted source."""
from base64 import b64decode
from dataclasses import dataclass, replace
from functools import cached_property
from io import BytesIO
from pathlib import Path
from weakref import ref
from xml.etree import ElementTree

import cv2
import numpy as np
from PIL import Image

from .ai_masks import subject_probability
from .depth import depth_map
from .depth_refinement import edge_refiner, strand_depth
from .lens_blur import relative_map, render_lens
from .model_store import REGISTRY, store
from .portrait_matte import portrait_alpha

DEVICE = 'device-gdepth-v1'


def _registered(family, version):
    manager = store()
    if manager is not None:
        item = (next((m for m in REGISTRY if m.version == version and m.family == family), None)
                if version else manager.active(family))
        if item is not None and manager.model_fits(item):
            folder = manager.location(item)
            if folder is not None:
                return item, folder / item.files[0].name
    raise ValueError(f'Lens Blur · {version or family} · 請在模型庫安裝或修復模型')


def pin_models(settings, manager):
    """Capture versions on activation. Existing saved versions remain authoritative."""
    def active(family):
        item = manager.active(family)
        return item.version if item else ''
    return replace(settings, depth_model=settings.depth_model or active('depth'),
                   subject_model=settings.subject_model or active('subject'))


def device_plane(path, frame):
    """Read explicit optical-axis Google Depth metadata with a shared orientation."""
    from .imaging import _orientation
    if not path:
        raise ValueError('缺少可對位的裝置深度圖')
    if Path(path).suffix.lower() in ('.heif', '.heic', '.hif'):
        import pillow_heif
        heif = pillow_heif.open_heif(path)
        packet, orientation = heif.info.get('xmp'), 1
        # Container transforms have already been applied to the main image.
        # Unlabelled HEIF auxiliary planes can be disparity or linear depth.
        if (heif.info.get('original_orientation') or 1) != 1:
            raise ValueError('缺少可對位的裝置深度圖')
    else:
        with Image.open(path) as photo:
            packet = photo.info.get('xmp')
            orientation = photo.getexif().get(274, 1)
    if not packet or len(packet) > 32_000_000 or orientation not in range(1, 9):
        raise ValueError('缺少可對位的裝置深度圖')
    ns = '{http://ns.google.com/photos/1.0/depthmap/}'
    fields = {}
    for node in ElementTree.fromstring(packet).iter():
        fields.update({k[len(ns):]: v for k, v in node.attrib.items() if k.startswith(ns)})
        if node.tag.startswith(ns):
            fields[node.tag[len(ns):]] = node.text
    near, far = float(fields.get('Near', 0)), float(fields.get('Far', 0))
    kind = fields.get('Format')
    if (not 0 < near < far < float('inf') or kind not in ('RangeInverse', 'RangeLinear')
            or fields.get('MeasureType', 'OpticalAxis') != 'OpticalAxis'
            or fields.get('Mime') not in ('image/png', 'image/jpeg')):
        raise ValueError('缺少可對位的裝置深度圖')
    with Image.open(BytesIO(b64decode(fields['Data'], validate=True))) as plane:
        if (plane.mode not in ('L', 'I;16') or min(plane.size) < 8 or max(plane.size) > 8192
                or plane.getexif().get(274, 1) != 1):
            raise ValueError('缺少可對位的裝置深度圖')
        z = _orientation(np.asarray(plane), orientation)
    h, w = frame
    if abs((z.shape[1] / z.shape[0]) / (w/h) - 1) > .01:
        raise ValueError('缺少可對位的裝置深度圖')
    fraction = z.astype(np.float32) / np.iinfo(z.dtype).max
    if kind == 'RangeInverse':
        return relative_map(1. - fraction, 'inverse')
    return relative_map(near + fraction * (far - near), 'metric')


@dataclass(frozen=True, eq=False)
class LensMaps:
    depth: np.ndarray
    subject: np.ndarray
    alpha: np.ndarray | None
    backends: tuple
    versions: tuple
    protect_interior: bool = False
    backing: np.ndarray | None = None
    ambiguous: bool = False
    evidence: object = None   # F5 DepthEvidence when layer mode is on

    @cached_property
    def _refine(self):
        return edge_refiner(self.subject, self.alpha, strand_depth(self.depth, self.alpha),
                            protect_interior=self.protect_interior)

    def render(self, image, settings, **kwargs):
        view = kwargs.get('visualize')
        if settings.enabled and view in ('subject', 'alpha'):
            from .color import to_u16
            source = self.subject if view == 'subject' else self.alpha
            if source is None:
                raise ValueError('Enable MODNet for the opacity view')
            mask = cv2.resize(source, image.shape[1::-1])
            return to_u16(np.repeat(mask[..., None], 3, axis=2))
        if settings.planes:
            if self.alpha is None or self.backing is None:
                raise ValueError('Missing registered plane data')
            from .lens_blur import sample_plane

            def separate(rgb, z, frame, box):
                a = sample_plane(self.alpha, frame, box)
                rear = sample_plane(self.backing, frame, box)
                front = np.full_like(rear, settings.planes[2])
                return np.where(a >= .5, front, rear), (a, front, rear)

            return render_lens(image, self.depth, settings, subject=self.subject, refine=separate, **kwargs)
        # Drag previews use the bounded R2 approximation; the layered render
        # runs on release and for export, like other still-quality passes.
        if settings.layers and not settings.gradient and not view and not kwargs.get('live'):
            from .lens_multilayer import render_auto
            alpha = self.alpha if self.alpha is not None else np.zeros_like(self.subject)
            return render_auto(image, self.depth, alpha, self.subject, settings,
                               progress=kwargs.get('progress'))[0]
        if settings.renderer == 2 and settings.gradient:
            # Do not let a portrait refiner pull an explicitly drawn plane
            # back onto the old geometry.
            return render_lens(image, self.depth, settings, subject=self.subject, **kwargs)
        return render_lens(image, self.depth, settings, subject=self.subject,
                           refine=self._refine, opaque_only=self.alpha is None, **kwargs)


def prepare_lab(image, maps, settings):
    """Prepare once per analysis key. Do not cache the photo on LensMaps."""
    from .lens_surface import ambiguous_texture, fit_surface, ramp
    from .model_store import BIREFNET
    if settings.renderer != 2:
        return maps
    z, a = maps.depth, maps.alpha
    detail = ambiguous = False
    if settings.gradient and not settings.planes:
        # Keep the edited aspect ratio independent of the model patch lattice.
        h, w = image.shape[:2]
        f = min(1., 1560 / max(h, w))
        z = ramp((max(2, round(h*f)), max(2, round(w*f))), settings.gradient, full=settings.full_plane)
    elif settings.depth_model != DEVICE:
        z, fitted = fit_surface(z)
        if not fitted and not settings.planes:
            ambiguous = ambiguous_texture(image, z)
        if not fitted and a is not None and settings.subject_model == BIREFNET.version:
            from .color import as_float, srgb_to_linear
            from .lens_detail import portrait_detail
            detail = True
            size = a.shape[::-1]
            proxy = srgb_to_linear(as_float(cv2.resize(image, size, interpolation=cv2.INTER_AREA)))
            high, new_alpha, seeds = portrait_detail(proxy, cv2.resize(z, size), a,
                                                       cv2.resize(maps.subject, size))
            if seeds.any():
                z, a = high, new_alpha
    evidence = None
    if settings.layers and not settings.gradient:
        from .lens_confidence import assess
        evidence = assess(image, z, exclude=maps.subject)
        ambiguous = ambiguous or evidence.low_confidence
    backing = None
    if settings.planes:
        far, near, front = settings.planes
        if a is None or not 0 <= far <= near <= front <= 1:
            raise ValueError('Expected ordered depths and portrait alpha')
        backing = np.full_like(a, far)
        if settings.gradient:
            backing += (near-far) * ramp(a.shape, settings.gradient, full=settings.full_plane)
            np.minimum(backing, front, out=backing)
        backing.setflags(write=False)
        # Only for picking and the histogram. Render both layers separately.
        z = np.where(a >= .5, front, backing).astype('f')
    z.setflags(write=False)
    if a is not None:
        a.setflags(write=False)
    return replace(maps, depth=z, alpha=a, protect_interior=detail, backing=backing, ambiguous=ambiguous,
                   evidence=evidence)


def analyze(image, settings, *, cache=None, gpu=False, progress=None, path=None, geometry_changed=False):
    """Only cache successful model outputs. Camera depth is invalid after geometry edits."""
    def stage(text):
        if progress:
            progress(text)

    if cache is None:
        cache = {}
    if cache.get('source', lambda: None)() is not image:
        cache.clear()
        cache['source'] = ref(image)

    device = settings.depth_model == DEVICE
    if device and geometry_changed:
        raise ValueError('修飾後請使用 AI 深度')
    dep = (None, path) if device else _registered('depth', settings.depth_model)
    sub = _registered('subject', settings.subject_model)
    mat = _registered('portrait_alpha', settings.alpha_model) if settings.alpha_model else None
    key = (dep, sub, mat, gpu, settings.renderer, settings.gradient, settings.planes, settings.full_plane,
           settings.layers)
    if cache.get('key') == key:
        return cache['maps']
    from .imaging import resize_photo
    # Match the editor's analysis grid. The render still consumes the full RGB16 frame.
    sample = resize_photo(image, 1560)
    stage('鏡頭模糊 · 深度分析')
    if device:
        depth, provider = device_plane(path, image.shape[:2]), 'GDepth'
    else:
        depth, provider = depth_map(sample, gpu=gpu, cache=cache, model=dep[0])
    stage('鏡頭模糊 · 主體分析')
    if cache.get('subject_key') != (sub, gpu):
        cache['subject_result'] = subject_probability(sample, gpu=gpu, strict=True, selection=sub)
        cache['subject_key'] = sub, gpu
    probability, subject_provider, used = cache['subject_result']
    alpha, alpha_provider = None, None
    if mat:
        stage('鏡頭模糊 · 人像透明度')
        if cache.get('alpha_key') != mat:
            cache['alpha_result'] = portrait_alpha(resize_photo(sample, 1536), weight=mat[1])
            cache['alpha_key'] = mat
        alpha, alpha_provider = cache['alpha_result']
    for plane in (depth, probability, alpha):
        if plane is not None:
            plane.setflags(write=False)
    maps = LensMaps(depth, probability, alpha, (provider, subject_provider, alpha_provider),
                    (DEVICE if device else dep[0].version, used.version, settings.alpha_model))
    maps = prepare_lab(sample, maps, settings)
    cache.update(key=key, maps=maps)
    return maps
