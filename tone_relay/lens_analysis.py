"""Pinned local analysis. A cache belongs to one renderer and adjusted source."""
from base64 import b64decode
import hashlib
import os
import threading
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
from .lens_blur import LensBlur, prune_thin, relative_map, render_lens, select_subject
from .model_store import REGISTRY, store
from .portrait_matte import portrait_alpha

DEVICE = 'device-gdepth-v1'


# (Whole sentences: each has its English and Simplified Chinese in ui_strings.json.)
_NEEDS = {'depth': '鏡頭模糊需要深度模型，請在模型庫安裝或修復', 'subject': '鏡頭模糊需要主體模型，請在模型庫安裝或修復',
          'portrait_alpha': '鏡頭模糊需要人像透明度模型，請在模型庫安裝或修復'}


def _registered(family, version):
    manager = store()
    if manager is not None:
        item = (next((m for m in REGISTRY if m.version == version and m.family == family), None)
                if version else manager.active(family))
        if item is not None and manager.model_fits(item):
            folder = manager.location(item)
            if folder is not None:
                return item, folder / item.files[0].name
    # (3.0: in plain words. It was 'Lens Blur · q4-c3b67641 · 請在模型庫安裝或修復模型'.)
    raise ValueError(_NEEDS.get(family, '鏡頭模糊需要的模型還沒有安裝，請在模型庫安裝或修復'))


def pin_models(settings, manager, previous=None):
    """Capture versions on activation. Existing saved versions remain authoritative.

    New-edit defaults apply only when `previous` is given and is the untouched default (the photo never had any
    lens blur settings), i.e. the user turns lens blur on for the first time in the panel. Syncing or copying
    settings from another photo passes no `previous` and keeps the source's values. New edits start with
    subject selection v2 when BiRefNet Lite is installed and fits this machine (owner blind test 4,
    docs/studio/LENS-SELECT-241.md) and with grain matching (owner decision after blind test 5,
    docs/studio/LENS-GRAIN-241.md)."""
    def active(family):
        item = manager.active(family) if manager is not None else None
        return item.version if item else ''
    fields = dict(depth_model=settings.depth_model or active('depth'),
                  subject_model=settings.subject_model or active('subject'))
    if previous is not None and previous == LensBlur():
        if NEW_EDIT_GRAIN == 2:
            fields['grain'] = 2
        if NEW_EDIT_SUBJECT_SELECT == 2 and manager is not None:
            from .model_store import BIREFNET
            try:
                ready = manager.location(BIREFNET) is not None and manager.model_fits(BIREFNET)
            except Exception:      # noqa: BLE001 - a broken model store just keeps the 2.4.0 behaviour
                ready = False
            if ready:
                fields['subject_select'] = 2
    return replace(settings, **fields)


NEW_EDIT_SUBJECT_SELECT = 2   # 1 restores the 2.4.0 default for new edits
NEW_EDIT_GRAIN = 2            # 1: new edits start without grain matching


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
    sample: np.ndarray | None = None      # analysis frame, kept for the on-demand confidence view
    depth_model: object = None
    faces: tuple = ()                     # 2.4.1: normalised (x, y, w, h) face boxes (YuNet), for auto_focus 2

    @cached_property
    def _refine(self):
        return edge_refiner(self.subject, self.alpha, strand_depth(self.depth, self.alpha))

    @cached_property
    def confidence(self):
        """Studio 2.4 hint (F7 study): 1 where the depth agrees with a horizontally flipped inference,
        0 for the least consistent 10 % of the frame. F7 measured ~2× depth error there (Spearman .21–.26);
        a hint for brush corrections, never used to change the depth."""
        if self.sample is None:
            return None
        flipped, _ = depth_map(np.ascontiguousarray(self.sample[:, ::-1]), gpu=False, cache=None, model=self.depth_model)
        flipped = cv2.resize(np.asarray(flipped, np.float32)[:, ::-1], self.depth.shape[::-1],
                             interpolation=cv2.INTER_LINEAR)
        gap = cv2.GaussianBlur(np.abs(self.depth - flipped), (0, 0), max(1., max(self.depth.shape) / 300))
        cut = float(np.percentile(gap, 90))
        return (gap < cut).astype(np.float32)

    def render(self, image, settings, **kwargs):
        if kwargs.get('visualize') == 'confidence':
            try:
                kwargs['confidence'] = self.confidence
            except Exception:       # noqa: BLE001 - a hint only: show the plain depth view
                kwargs['confidence'] = None
        return render_lens(image, self.depth, settings, subject=self.subject,
                           refine=self._refine, faces=self.faces, **kwargs)


def detect_faces(sample):
    """YuNet boxes as normalised (x, y, w, h), the detector 人像修飾 uses. () if the model is missing."""
    try:
        from .retouch import ASSETS
        model = np.frombuffer((ASSETS / 'face.onnx').read_bytes(), dtype=np.uint8)
    except (ImportError, OSError):
        return ()
    detector = cv2.FaceDetectorYN.create('onnx', model, np.empty(0, np.uint8), (640, 640), .77, .3, 80)
    from .imaging import resize_photo
    for side in (640, 352):
        reduced = (resize_photo(sample, side) >> 8).astype(np.uint8) if sample.dtype == np.uint16 else \
            np.clip(resize_photo(sample, side) * 255, 0, 255).astype(np.uint8)
        h, w = reduced.shape[:2]
        pixels = np.zeros((side, side, 3), np.uint8)
        pixels[:h, :w] = reduced[..., ::-1]
        detector.setInputSize((side, side))
        _, found = detector.detect(pixels)
        if found is not None and len(found):
            return tuple((float(x / w), float(y / h), float(bw / w), float(bh / h)) for x, y, bw, bh in found[:, :4])
    return ()


# On-disk cache of model outputs (depth, subject probability, portrait alpha, faces) so reopening a photo or
# exporting it does not run the models again. Keyed by a hash of the analysis sample and the model versions;
# results stay on this computer. None disables it (tests, command-line tools).
ANALYSIS_DIR = None
ANALYSIS_LIMIT = 800 * 2 ** 20
_DISK_LOCK = threading.Lock()


def configure_analysis_cache(folder, limit=None):
    global ANALYSIS_DIR, ANALYSIS_LIMIT
    ANALYSIS_DIR = Path(folder) if folder else None
    if limit is not None:
        ANALYSIS_LIMIT = int(limit)


def _sample_digest(sample):
    digest = hashlib.sha1(np.ascontiguousarray(sample).view(np.uint8))
    digest.update(repr((sample.shape, str(sample.dtype))).encode())
    return digest.hexdigest()


def _disk_path(stage, digest, *parts):
    tag = hashlib.sha1(repr((stage, parts)).encode()).hexdigest()[:16]
    return ANALYSIS_DIR / f'{digest[:2]}' / f'{digest}-{stage}-{tag}.npz'


def _disk_read(target):
    try:
        with np.load(target, allow_pickle=False) as z:
            data = {k: z[k] for k in z.files}
        os.utime(target)
        return data
    except (OSError, ValueError, KeyError, EOFError):
        return None


def _disk_write(target, **arrays):
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(f'.{os.getpid()}.{threading.get_ident()}.tmp')
        with open(temp, 'wb') as handle:
            np.savez_compressed(handle, **arrays)
        os.replace(temp, target)
        _disk_prune()
    except OSError:
        pass


def _disk_prune():
    with _DISK_LOCK:
        try:
            files = [(f.stat().st_mtime, f.stat().st_size, f) for f in ANALYSIS_DIR.glob('*/*.npz')]
        except OSError:
            return
        total = sum(size for _, size, _ in files)
        for _, size, f in sorted(files):
            if total <= ANALYSIS_LIMIT:
                break
            try:
                f.unlink()
                total -= size
            except OSError:
                pass


def _version_of(version):
    return next((item for item in REGISTRY if item.version == version), None)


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
    select = getattr(settings, 'subject_select', 1)
    if select in (2, 3, 4):
        from .compute import clear_fallback, note_fallback
        from .model_store import BIREFNET
        try:
            sub = _registered('subject', BIREFNET.version)
            clear_fallback('subject_select')
        except ValueError as error:   # BiRefNet missing or too large here: keep the pinned model, say so
            note_fallback('subject_select', sub[0].label, f'主體選取 v2 無法使用 BiRefNet：{error}')
    mat = _registered('portrait_alpha', settings.alpha_model) if settings.alpha_model else None
    key = (dep, sub, mat, gpu, select)
    if cache.get('key') == key:
        return cache['maps']
    from .imaging import resize_photo
    # Match the editor's analysis grid. The render still consumes the full RGB16 frame.
    sample = resize_photo(image, 1560)
    disk = ANALYSIS_DIR is not None and not device
    if disk and cache.get('_digest_of') is not sample:
        cache['_digest'], cache['_digest_of'] = _sample_digest(sample), sample
    digest = cache.get('_digest') if disk else None
    stage('鏡頭模糊 · 深度分析')
    if device:
        depth, provider = device_plane(path, image.shape[:2]), 'GDepth'
    else:
        dkey = ('depth', dep[0].version, bool(gpu))
        if cache.get('_disk_depth_key') == dkey:
            depth, provider = cache['_disk_depth']
        else:
            stored = _disk_read(_disk_path(*dkey[:1], digest, *dkey[1:])) if disk else None
            if stored is not None and stored['depth'].ndim == 2:
                depth, provider = stored['depth'].astype(np.float32), str(stored['provider'])
            else:
                depth, provider = depth_map(sample, gpu=gpu, cache=cache, model=dep[0])
                if disk:
                    _disk_write(_disk_path(*dkey[:1], digest, *dkey[1:]), depth=np.asarray(depth, np.float32),
                                provider=np.array(provider))
            cache['_disk_depth_key'], cache['_disk_depth'] = dkey, (depth, provider)
    stage('鏡頭模糊 · 主體分析')
    if cache.get('subject_key') != (sub, gpu):
        skey = (sub[0].version if sub[0] is not None else str(sub[1]), bool(gpu))
        stored = _disk_read(_disk_path('subject', digest, *skey)) if disk else None
        used = _version_of(str(stored['used'])) if stored is not None else None
        if stored is not None and used is not None:
            cache['subject_result'] = stored['probability'].astype(np.float32), str(stored['provider']), used
        else:
            cache['subject_result'] = subject_probability(sample, gpu=gpu, strict=True, selection=sub)
            if disk:
                prob, prov, used = cache['subject_result']
                _disk_write(_disk_path('subject', digest, *skey), probability=np.asarray(prob, np.float16),
                            provider=np.array(prov), used=np.array(used.version))
        cache['subject_key'] = sub, gpu
    probability, subject_provider, used = cache['subject_result']
    alpha, alpha_provider = None, None
    if mat:
        stage('鏡頭模糊 · 人像透明度')
        if cache.get('alpha_key') != mat:
            akey = (mat[0].version if mat[0] is not None else str(mat[1]),)
            stored = _disk_read(_disk_path('alpha', digest, *akey)) if disk else None
            if stored is not None:
                cache['alpha_result'] = stored['alpha'].astype(np.float32), str(stored['provider'])
            else:
                cache['alpha_result'] = portrait_alpha(resize_photo(sample, 1536), weight=mat[1])
                if disk:
                    _disk_write(_disk_path('alpha', digest, *akey), alpha=np.asarray(cache['alpha_result'][0], np.float16),
                                provider=np.array(cache['alpha_result'][1]))
            cache['alpha_key'] = mat
        alpha, alpha_provider = cache['alpha_result']
    if 'faces' not in cache:
        stored = _disk_read(_disk_path('faces', digest)) if disk else None
        if stored is not None:
            cache['faces'] = tuple(tuple(float(v) for v in row) for row in stored['faces'].reshape(-1, 4))
        else:
            try:
                cache['faces'] = detect_faces(sample)
                if disk:
                    _disk_write(_disk_path('faces', digest), faces=np.asarray(cache['faces'], np.float64).reshape(-1, 4))
            except Exception:      # noqa: BLE001 - faces only refine auto_focus 2; never block the render
                cache['faces'] = ()
    if select in (2, 3, 4):
        probability = select_subject(probability, depth, cache['faces'])
    if select == 3:
        probability = prune_thin(probability)
    for plane in (depth, probability, alpha):
        if plane is not None:
            plane.setflags(write=False)
    maps = LensMaps(depth, probability, alpha, (provider, subject_provider, alpha_provider),
                    (DEVICE if device else dep[0].version, used.version, settings.alpha_model),
                    None if device else sample, None if device else dep[0], cache['faces'])
    cache.update(key=key, maps=maps)
    return maps
