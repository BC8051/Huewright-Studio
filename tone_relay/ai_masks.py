"""Offline subject, person, background and sky selections for local grading."""
from concurrent.futures import CancelledError
import logging
from pathlib import Path
from threading import Lock, local

import cv2
import numpy as np

from . import birefnet, colour_range, object_select, people_select, scene
from .color import as_float, smoothstep
from .compute import COREML, CPU, DIRECTML, LABELS, inference_providers, inference_session, note_fallback
from .depth import DEPTH_KINDS, near_matte
from .model_store import BIREFNET, SUBJECT, store


# 3.3: the kinds of single persons (`people_select.py`, 'person@x,y/parts') are known and named without being listed.
AI_MASK_LABELS = people_select.Labels({
    'subject': 'AI 主體',
    'person': 'AI 人物',
    'background': 'AI 背景',
    'sky': 'AI 天空',
    'architecture': 'AI 建築',
    'vegetation': 'AI 植物',
    'mountain': 'AI 山',
    'water': 'AI 水面',
    'ground': 'AI 地面',
    'depth_near': 'AI 深度 · 近景',
    'depth_far': 'AI 深度 · 遠景',
    'bright_range': '亮度 · 高光',
    'dark_range': '亮度 · 陰影',
})
AI_MASK_LABELS.open = ((colour_range.is_kind, colour_range.LABEL),         # 3.3: 'colour@r,g,b/range'
                       (object_select.is_kind, object_select.LABEL))       # 'object@box:…', 'object@pts:…'
SCENE_KINDS = ('sky', 'architecture', 'vegetation', 'mountain', 'water', 'ground')     # one class of the scene model each
MATTE_SIDE = 1536                   # px of the long side an AI selection is kept at
ASSETS = Path(__file__).with_name('assets')
_MODELS = {'subject': 'u2netp.onnx', 'sky': 'skyseg.onnx'}
_MEAN = np.array([.485, .456, .406], dtype=np.float32)
_STD = np.array([.229, .224, .225], dtype=np.float32)
_person = local()
_sessions = {}
_load_lock = Lock()
_subject_lock = Lock()
_subject_session = None
_subject_session_key = None
_subject_failed = set()
_LOG = logging.getLogger(__name__)


def person_probability(image):
    if not hasattr(_person, 'net'):
        data = np.frombuffer((ASSETS / 'person.onnx').read_bytes(), dtype=np.uint8)
        _person.net = cv2.dnn.readNetFromONNX(data)
    height, width = image.shape[:2]
    scale = min(1., 400 / max(height, width))
    small = cv2.resize(image, (max(1, round(width * scale)), max(1, round(height * scale))),
                       interpolation=cv2.INTER_AREA)
    _person.net.setInput(cv2.dnn.blobFromImage(as_float(small) * 2 - 1, size=(192, 192)))
    return _person.net.forward()[0, 1].astype(np.float32)


PERSON_WORK_SIDE = 1560
PERSON_TILE_GRIDS = (3, 6)


def person_matte_tiles(image):
    """'AI 人物' without the scene model (2.8; it is not installed): the whole-frame PP-HumanSeg pass plus overlapping tiles for small, distant people.

    2.4.0 ran one 192 x 192 pass over the whole frame, so a person shorter than about a tenth of the frame was
    lost (owner report: distant people missed). Measured on people pasted into the three RAW fixtures
    (docs/studio/KNOWN-ISSUES-2.4.1.md): recall at 110 px tall 0.15 -> 0.92, at 60 px 0 -> 0.65. Tile-only
    regions are kept only when they are upright, person-like blobs, which removes the puddle and road-mark
    false positives that plain tiling adds. Same model file, no new weights."""
    h, w = image.shape[:2]
    scale = min(1., PERSON_WORK_SIDE / max(h, w))
    work = (cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
            if scale < 1 else image)
    height, width = work.shape[:2]
    base = cv2.resize(person_probability(work), (width, height), interpolation=cv2.INTER_LINEAR)
    extra = np.zeros_like(base)
    for grid in PERSON_TILE_GRIDS:
        th, tw = min(height, int(np.ceil(height / grid * 1.3))), min(width, int(np.ceil(width / grid * 1.3)))
        if min(th, tw) < 48:
            continue
        for row in range(grid):
            for column in range(grid):
                y0 = min(max(0, int(row * height / grid - (th - height / grid) / 2)), height - th)
                x0 = min(max(0, int(column * width / grid - (tw - width / grid) / 2)), width - tw)
                tile = work[y0:y0 + th, x0:x0 + tw]
                found = cv2.resize(person_probability(tile), (tw, th), interpolation=cv2.INTER_LINEAR)
                np.maximum(extra[y0:y0 + th, x0:x0 + tw], found, out=extra[y0:y0 + th, x0:x0 + tw])
    added = ((extra > .5) & (base < .5)).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(added)
    keep = np.zeros(count, bool)
    for index in range(1, count):
        _, _, bw, bh, area = stats[index]
        keep[index] = bh >= 1.15 * bw and area >= 24 and area >= .30 * bw * bh
    allowed = keep[labels] | (base >= .5)
    allowed = cv2.dilate(allowed.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    return np.where(allowed, np.maximum(base, extra), base).astype(np.float32)


def _u2net(image, kind, path=None):
    if path is None:
        path = ASSETS / _MODELS[kind]
    with _load_lock:
        if path not in _sessions:
            import onnxruntime as ort

            options = ort.SessionOptions()
            options.intra_op_num_threads = 4
            options.inter_op_num_threads = 1
            options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
            # (as for the fine model below: 510 in place of 1157 MB with both networks loaded, the same values, no slower)
            options.enable_cpu_mem_arena = False
            options.enable_mem_pattern = False
            session = ort.InferenceSession(str(path), sess_options=options,
                                           providers=['CPUExecutionProvider'])
            _sessions[path] = (session, session.get_inputs()[0].name, session.get_outputs()[0].name)
        session, input_name, output_name = _sessions[path]
    sample = as_float(cv2.resize(image, (320, 320), interpolation=cv2.INTER_AREA))
    sample /= max(float(sample.max()), 1e-6)
    rgb = np.ascontiguousarray(((sample - _MEAN) / _STD).transpose(2, 0, 1)[None])
    return session.run([output_name], {input_name: rgb})[0][0, 0]


def _selected_subject():
    manager = store()
    if manager is None:
        return SUBJECT, ASSETS / _MODELS['subject']
    model = manager.active('subject')
    folder = manager.location(model) if model is not None else None
    return model, folder / model.files[0].name if folder is not None else None


def _subject_onnx_session(ort, path, provider, relaxed=False):
    if provider != CPU:
        return inference_session(ort, path, provider, static_input=True, allow_cpu_nodes=relaxed)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 3
    options.inter_op_num_threads = 1
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
    options.enable_cpu_mem_arena = False
    options.enable_mem_pattern = False
    return ort.InferenceSession(str(path), sess_options=options, providers=[CPU])


def _birefnet(image, path, gpu, again=False):
    """`again`: try the CPU although it failed before (an export: what failed then may have been short memory)."""
    import onnxruntime as ort

    global _subject_session, _subject_session_key
    from . import lens_gpu
    # Same switch as depth.py. Under the strict rule (every node on the GPU provider) Core ML and DirectML
    # always refuse BiRefNet Lite with ONNX Runtime 1.23/1.24: Core ML takes 5254 of 6109 nodes, DirectML
    # leaves nodes on the CPU. DirectML refuses in ~2 s, but Core ML first compiles 48 partitions, which cost
    # 67 s on the hosted Apple Silicon runner and 205 s on Mac Intel (Actions run 50586018330) before the
    # same CPU session ran. Skip that attempt unless the experimental Lens Blur GPU switch is on; the output
    # is unchanged because the CPU session was always the one that ran. CUDA is still tried strictly.
    relaxed = bool(gpu) and lens_gpu.enabled()
    tensor = birefnet.input_tensor(image)
    with _subject_lock:
        for provider in inference_providers(ort, gpu):
            if provider in (COREML, DIRECTML) and not relaxed:
                continue
            key = path, provider, relaxed and provider != CPU
            if key in _subject_failed and not (again and provider == CPU):
                continue
            try:
                if _subject_session_key != key:
                    _subject_session = _subject_session_key = None
                    _subject_session = _subject_onnx_session(ort, path, provider, key[2])
                    _subject_session_key = key
                answer = birefnet.predict(_subject_session, tensor)
                _subject_failed.discard(key)
                return answer, LABELS[provider]
            except Exception as error:
                _LOG.warning('BiRefNet Lite %s unavailable: %s', provider, error)
                note_fallback('subject', provider, error)
                _subject_session = _subject_session_key = None
                _subject_failed.add(key)
    raise RuntimeError('BiRefNet 遮罩推論失敗')


def subject_probability(image, *, gpu=True, strict=False, selection=None, again=False):
    """Return foreground probabilities, the completed inference provider and model."""
    model, path = _selected_subject() if selection is None else selection
    if model is BIREFNET and path is not None:
        manager = store()
        if manager is not None and not manager.model_fits(model):
            if strict:
                raise ValueError('可供 BiRefNet 使用的記憶體不足')
        else:
            try:
                probability, provider = _birefnet(image, path, gpu, again)
                return probability, provider, model
            except RuntimeError:
                if strict:
                    raise
        folder = manager.location(SUBJECT) if manager is not None else ASSETS
        path = folder / SUBJECT.files[0].name if folder is not None else None
    if path is None:
        raise ValueError('主體模型完整性校驗失敗，請到本機 AI 模型中心修復')
    return _u2net(image, 'subject', path), LABELS[CPU], SUBJECT


def _refine_edges(image, probability, *, soft_edge=False):
    h, w = image.shape[:2]
    ratio = min(1., 960 / max(h, w))
    size = (max(1, round(w * ratio)), max(1, round(h * ratio)))
    guide = cv2.cvtColor(as_float(cv2.resize(image, size, interpolation=cv2.INTER_AREA)), cv2.COLOR_RGB2GRAY)
    matte = cv2.resize(probability, size, interpolation=cv2.INTER_LINEAR)
    mean_light = cv2.blur(guide, (9, 9))
    mean_matte = cv2.blur(matte, (9, 9))
    variance = cv2.blur(guide * guide, (9, 9)) - mean_light**2
    covariance = cv2.blur(guide * matte, (9, 9)) - mean_light * mean_matte
    gain = covariance / (np.maximum(variance, 0.) + .001)
    refined = cv2.blur(gain, (9, 9)) * guide + cv2.blur(mean_matte - gain * mean_light, (9, 9))
    if soft_edge:
        return np.clip(refined, 0., 1.).astype(np.float32, copy=False)
    return smoothstep(.16, .84, refined).astype(np.float32)


def _resized(plane, size):
    return cv2.resize(plane, size, interpolation=cv2.INTER_LINEAR)


def matte_size(image, side=MATTE_SIDE):
    """(width, height) an AI selection is kept at."""
    h, w = image.shape[:2]
    scale = min(1., side / max(h, w))
    return max(1, round(w * scale)), max(1, round(h * scale))


def person_region(scores):
    """The cells of `scene.analyze` that belong to people: the person class, and what they wear or carry (a
    backpack, an umbrella, a prop; a costume taken for an animal) where it touches them."""
    top = scores.argmax(0)
    people = scene.share(scores, 'person') > .4
    count, labels, stats, _ = cv2.connectedComponentsWithStats(people.astype(np.uint8), connectivity=4)
    for index in range(1, count):
        if stats[index, cv2.CC_STAT_AREA] < 3:
            people[labels == index] = False
    if not people.any():
        return people
    grown = people.copy()
    kernel = np.ones((3, 3), np.uint8)
    _, bodies = cv2.connectedComponents(people.astype(np.uint8), connectivity=4)
    for kinds, contact, largest in scene.CARRIED:
        count, labels, stats, _ = cv2.connectedComponentsWithStats(
            (np.isin(top, kinds) & ~people).astype(np.uint8), connectivity=4)
        for index in range(1, count):
            thing = labels == index
            beside = np.unique(bodies[cv2.dilate(thing.astype(np.uint8), kernel).astype(bool) & people])
            if stats[index, cv2.CC_STAT_AREA] > largest * np.isin(bodies, beside[beside > 0]).sum():
                continue
            rim = cv2.dilate(thing.astype(np.uint8), kernel).astype(bool) & ~thing
            if (rim & grown).sum() >= contact * max(1, rim.sum()):
                grown |= thing
    return grown


def _groups_of(region, most=2):
    """The larger people, near ones together: (cells, their region, box in cells x0, y0, x1, y1), largest first.
    Smaller than 2 % of the photo they are not worth a run of the cutout network: at that size the scene
    model's outline is as good."""
    near = cv2.dilate(region.astype(np.uint8), np.ones((5, 5), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(near)
    cells = region.size
    found = []
    for index in range(1, count):
        part = region & (labels == index)
        if part.sum() >= cells * .02:
            ys, xs = np.nonzero(part)
            found.append((int(part.sum()), part, (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)))
    found.sort(key=lambda item: -item[0])
    return found[:most]


def person_matte(image, scores, cutout=None):
    """'AI 人物': where people are comes from the scene model, their edges (hair, fingers) from `cutout`, the
    subject network run on each larger person on its own: `cutout(crop)` -> probabilities.

    The cutout alone takes the most striking thing of the crop, with whatever stands beside it; it counts only
    on and close to the person's own cells. People it does not find, and small ones, keep the scene model's
    outline."""
    size = matte_size(image)
    region = person_region(scores)
    share = np.maximum(scene.share(scores, 'person'), np.where(region, .75, 0.)).astype(np.float32)
    share[~cv2.dilate(region.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)] = 0
    result = _outline(image, share, size)
    if cutout is None:
        return result
    sure = smoothstep(.6, .85, _resized(share, size))
    # Another object beside the person (a table, a cup, a bench): what the cutout takes of it is not the person.
    other = scores[list(scene.THINGS)].sum(0)
    other[region] = 0
    other = smoothstep(.45, .75, _resized(other.astype(np.float32), size))
    height, width = image.shape[:2]
    rows, columns = region.shape
    for _, part, (x0, y0, x1, y1) in _groups_of(region):
        extent = max(x1 - x0, y1 - y0)
        pad = max(3., extent * .12)
        left, top = max(0., x0 - pad) / columns, max(0., y0 - pad) / rows
        right, bottom = min(columns, x1 + pad) / columns, min(rows, y1 + pad) / rows
        crop = image[int(top * height):max(int(top * height) + 1, round(bottom * height)),
                     int(left * width):max(int(left * width) + 1, round(right * width))]
        if min(crop.shape[:2]) < 32:
            continue
        # The same window on the matte's grid.
        a, b = int(left * width) / width * size[0], int(top * height) / height * size[1]
        c, d = a + crop.shape[1] / width * size[0], b + crop.shape[0] / height * size[1]
        a, b, c, d = round(a), round(b), min(size[0], round(c)), min(size[1], round(d))
        if c - a < 8 or d - b < 8:
            continue
        alpha = _resized(cutout(crop).astype(np.float32), (c - a, d - b))
        mine = cv2.resize(part.astype(np.uint8) * 255, size, interpolation=cv2.INTER_LINEAR)[b:d, a:c] > 127
        others = cv2.resize((region & ~part).astype(np.uint8) * 255, size, interpolation=cv2.INTER_LINEAR)[b:d, a:c] > 127
        if not mine.any() or (alpha[mine] > .5).mean() < .6:
            continue                                        # another thing of the crop was cut out
        cell = max(size) / max(rows, columns)
        reach = max(2.5 * cell, extent * cell * .05)
        away = cv2.distanceTransform((~mine).astype(np.uint8), cv2.DIST_L2, 5)
        inside = cv2.distanceTransform(mine.astype(np.uint8), cv2.DIST_L2, 5)
        gate = (1 - smoothstep(reach * .5, reach, away)) * (1 - other[b:d, a:c] * smoothstep(.5 * cell, 1.2 * cell, away))
        # Inside, the scene model fills what the cutout left out (a dark leg, a second person).
        core = smoothstep(cell, 2.2 * cell, inside) * sure[b:d, a:c]
        fused = np.maximum(alpha * gate, core)
        # People of the crop the cutout passed over (smaller ones behind) keep the scene model's outline.
        count, labels = cv2.connectedComponents(mine.astype(np.uint8))
        for index in range(1, count):
            body = labels == index
            if (alpha[body] > .5).mean() < .5:
                near = cv2.dilate(body.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=max(1, round(cell / 2)))
                fused = np.where(near > 0, np.maximum(fused, result[b:d, a:c]), fused)
        window = result[b:d, a:c]
        result[b:d, a:c] = np.where(others & ~mine, np.maximum(window, fused), fused)
    return np.clip(result, 0., 1.).astype(np.float32)


def _outline(image, share, size, *, low=.22, high=.68, radius=None):
    """The share of a class (cells of the scene model) as a selection of `size` that ends at the photo's own
    edges: a guided filter over the colours, one and a half cells wide (or `radius` px), then a steeper slope."""
    guide = as_float(cv2.resize(image, size, interpolation=cv2.INTER_AREA))
    matte = _resized(share.astype(np.float32), size)
    if not (matte > .02).any() or (matte > .98).all():
        return np.clip(matte, 0., 1.)
    radius = max(2, round(max(size) / max(share.shape) * 1.5)) if radius is None else radius
    box = lambda plane: cv2.blur(plane, (2 * radius + 1, 2 * radius + 1))
    mean, mean_matte = box(guide), box(matte)
    r, g, b = (guide[..., c] for c in range(3))
    mr, mg, mb = (mean[..., c] for c in range(3))
    eps = 4e-4
    rr, rg, rb = box(r * r) - mr * mr + eps, box(r * g) - mr * mg, box(r * b) - mr * mb
    gg, gb, bb = box(g * g) - mg * mg + eps, box(g * b) - mg * mb, box(b * b) - mb * mb + eps
    cr, cg, cb = (box(guide[..., c] * matte) - mean[..., c] * mean_matte for c in range(3))
    # The symmetric 3 x 3 system of every pixel, by its cofactors.
    a11, a12, a13 = gg * bb - gb * gb, rb * gb - rg * bb, rg * gb - rb * gg
    a22, a23, a33 = rr * bb - rb * rb, rb * rg - rr * gb, rr * gg - rg * rg
    det = np.maximum(rr * a11 + rg * a12 + rb * a13, 1e-12)
    x = (a11 * cr + a12 * cg + a13 * cb) / det
    y = (a12 * cr + a22 * cg + a23 * cb) / det
    z = (a13 * cr + a23 * cg + a33 * cb) / det
    base = mean_matte - x * mr - y * mg - z * mb
    fine = box(x) * r + box(y) * g + box(z) * b + box(base)
    return smoothstep(low, high, fine).astype(np.float32)


def _believed_sky(share, fine):
    """The scene model's sky without the areas it is itself unsure of and in which SkySeg sees none (a white
    ceiling). Either one alone is wrong too often: SkySeg misses cloudy and night skies the scene model is sure of."""
    support = cv2.resize(fine.astype(np.float32), share.shape[::-1], interpolation=cv2.INTER_AREA)
    count, labels = cv2.connectedComponents((share > .2).astype(np.uint8), connectivity=4)
    for index in range(1, count):
        part = labels == index
        core = share[part & (share > .45)]
        if (core.size == 0 or core.mean() < .6) and support[part].mean() < .1:
            share = np.where(part, 0., share).astype(np.float32)
    return share


def sky_matte(image, scores, fine):
    """'AI 天空': the scene model says where sky can be; `fine` (SkySeg's probabilities) adds what shows between
    branches and leaves, which the scene model gives to the tree. SkySeg alone took dark floors and the
    foliage itself for sky, so between leaves a pixel also has to have the colour of the sky around it."""
    size = matte_size(image)
    share = _believed_sky(scene.share(scores, 'sky'), fine)
    sky = _outline(image, share, size)
    through = _resized(np.minimum(scores[list(scene.SEE_THROUGH)].sum(0) + share, 1.).astype(np.float32), size)
    fine = _resized(fine.astype(np.float32), size)
    allowed = smoothstep(.45, .7, through)
    sure = (sky > .9) & (fine > .5)
    if sure.mean() < .004:
        sure = (fine > .95) & (allowed > .9)
        if sure.mean() < .002:
            return sky
    colours = as_float(cv2.resize(image, size, interpolation=cv2.INTER_AREA))
    # The sky's colour around each place: the mean of the sure sky, near ones counting most.
    small = (max(1, size[0] // 8), max(1, size[1] // 8))
    weight = cv2.resize(sure.astype(np.float32), small, interpolation=cv2.INTER_AREA)
    total = cv2.resize(colours * sure[..., None].astype(np.float32), small, interpolation=cv2.INTER_AREA)
    sigma = max(small) * .08
    near, all_over = cv2.GaussianBlur(weight, (0, 0), sigma), max(float(weight.sum()), 1e-6)
    mean = ((cv2.GaussianBlur(total, (0, 0), sigma) + total.sum((0, 1)) / all_over * 2e-3)
            / (near + 2e-3)[..., None])
    apart = np.abs(colours - cv2.resize(mean.astype(np.float32), size, interpolation=cv2.INTER_LINEAR)).max(2)
    alike = 1 - smoothstep(.12, .30, apart)
    return np.maximum(sky, np.minimum(fine * alike, allowed)).astype(np.float32)


def subject_matte(image, probability, scores=None):
    """'AI 主體' from the subject network's probabilities. With the scene model: what the network took of the
    surroundings (sky, walls, ground, trees) away from the things it selected is dropped, and people it
    selected are whole. A subject that is itself a building, a tree or a view is left as it is."""
    size = matte_size(image)
    matte = _resized(probability.astype(np.float32), size)
    if scores is None:
        return np.clip(matte, 0., 1.)
    rows, columns = scores.shape[1:]
    cells = cv2.resize(matte, (columns, rows), interpolation=cv2.INTER_AREA)
    chosen = cells > .5
    if not chosen.any():
        return np.clip(matte, 0., 1.)
    around = scores[list(scene.SURROUNDINGS)].sum(0)
    things = around < .5
    if (chosen & things).sum() < .35 * chosen.sum():
        return np.clip(matte, 0., 1.)
    far = cv2.distanceTransform((~(chosen & things)).astype(np.uint8), cv2.DIST_L2, 5)
    drop = smoothstep(.6, .9, around) * smoothstep(2., 4., far)
    matte *= 1 - _resized(drop.astype(np.float32), size)
    people = person_region(scores)
    count, labels = cv2.connectedComponents(people.astype(np.uint8), connectivity=4)
    whole = np.zeros_like(people)
    for index in range(1, count):
        part = labels == index
        if (chosen & part).sum() >= .6 * part.sum():
            whole |= part
    if whole.any():
        inside = cv2.distanceTransform(whole.astype(np.uint8), cv2.DIST_L2, 5)
        matte = np.maximum(matte, _resized(smoothstep(1.5, 3., inside).astype(np.float32), size))
    return np.clip(matte, 0., 1.).astype(np.float32)


def _cutout(gpu, again=False):
    """The fine subject network for one crop, or None when it is not installed, does not fit in memory or is not
    the subject network in use (the Lite quality is for computers that are short of memory)."""
    manager = store()
    if manager is None or not manager.model_fits(BIREFNET) or manager.active('subject') is not BIREFNET:
        return None
    folder = manager.location(BIREFNET)
    if folder is None:
        return None
    path = folder / BIREFNET.files[0].name
    return lambda crop: _birefnet(crop, path, gpu, again)[0]


def scene_scores(image, known, progress=None):
    """The scene model's class shares for the photo, once per photo (`known`); None without the model."""
    weights = known.get('_scene_key')
    if weights is None:
        return None
    if '_scene' not in known:
        if progress:
            progress('建立遮罩 · EoMT Small')
        try:
            known['_scene'] = scene.analyze(image, weights)
        except Exception as error:
            _LOG.warning('Scene model unavailable: %s', error)
            known['_scene'] = None
    return known['_scene']


def clear_model_sessions():
    global _subject_session, _subject_session_key
    scene.clear_session()
    object_select.clear_session()
    with _load_lock:
        _sessions.clear()
    with _subject_lock:
        _subject_session = _subject_session_key = None
        _subject_failed.clear()


# 3.0 (owner, 2026-12-26): said, with a warning sign. The coarser network selected 6.0 % of a test photo where the
# fine one selected 2.6 %, and nothing told the user that the fine model's file was damaged or gone.
FINE_LOST = '精細主體模型（BiRefNet Lite）損壞或遺失，目前改用較粗略的模型，選取範圍會不同。請到模型庫修復。'


def fine_subject_lost():
    """The fine subject network is the one this computer would use, and its file is damaged or gone (not: never
    installed, too little memory, the Lite quality or U²-Net-P chosen by the user)."""
    manager = store()
    if manager is None or not manager.model_fits(BIREFNET) or not manager.lost(BIREFNET):
        return False
    chosen = manager._read_state('subject').get('current')
    return chosen == BIREFNET.version or (chosen != SUBJECT.version and manager.quality_profile() != 'lite')


SCENE_FAILED = '場景模型 EoMT Small 無法執行，可能是記憶體不足。請關閉其他程式後再試。'
FINE_FAILED = '精細主體模型無法執行，可能是記憶體不足。請關閉其他程式後再試，或在模型庫選 Lite。'


def _resolve_one(image, base, known, selection, progress, gpu, require_active):
    """One selection of `resolve_ai_mattes`; None: its model is not installed."""
    coarse = known['_coarse']

    def report(text):
        if progress:
            progress(text)

    if base in ('bright_range', 'dark_range'):
        h, w = image.shape[:2]
        scale = min(1., 960 / max(h, w))
        sampled = cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
        light = cv2.cvtColor(as_float(sampled), cv2.COLOR_RGB2GRAY)
        return smoothstep(.48, .92, light) if base == 'bright_range' else 1 - smoothstep(.08, .50, light)
    if base == 'depth_near':
        report('建立遮罩 · Depth Anything V2 Small')
        return _refine_edges(image, near_matte(image, gpu, known))
    scores = scene_scores(image, known, progress)
    if scores is None and known.get('_scene_key') is not None:      # installed, and it could not run
        if require_active:
            raise ValueError(SCENE_FAILED)
        if base not in ('subject', 'person', 'sky'):
            raise ValueError(SCENE_FAILED)
        coarse.add(base)
    if base == 'subject':
        model, _ = selection
        report(f'建立遮罩 · {"BiRefNet Lite" if model is BIREFNET else "U²-Net-P"}')
        probability, provider, used = subject_probability(image, gpu=gpu, selection=selection, again=require_active)
        if model is BIREFNET and used is not BIREFNET and store() is not None and store().model_fits(BIREFNET):
            if require_active:
                raise ValueError(FINE_FAILED)
            coarse.add(base)
        # 2.8: BiRefNet's own edges are kept. The filter that followed them made them a third worse
        # against real alpha mattes (docs/studio/AI-MASKS-2.8.md).
        matte = subject_matte(image, probability, scores) if used is BIREFNET else _refine_edges(image, probability)
        report(f'遮罩推論 · {"BiRefNet Lite" if used is BIREFNET else "U²-Net-P"} · {provider}')
        return matte
    if base == 'person' and scores is not None:
        cutout = _cutout(gpu, require_active)
        if cutout is not None:
            report('建立遮罩 · BiRefNet Lite')
        try:
            return person_matte(image, scores, cutout)
        except CancelledError:
            raise
        except Exception as error:
            if cutout is None:
                raise
            if require_active:
                raise ValueError(FINE_FAILED) from error
            _LOG.warning('People keep the outline of the scene model: %s', error)
            coarse.add(base)
            return person_matte(image, scores)
    if base == 'sky' and scores is not None:
        report('建立遮罩 · SkySeg')
        try:
            fine = _u2net(image, 'sky')
        except Exception as error:                      # part of the program: broken here, it is broken in the export
            _LOG.warning('The sky keeps the outline of the scene model: %s', error)
            return _outline(image, scene.share(scores, 'sky'), matte_size(image))
        return sky_matte(image, scores, fine)
    if scores is not None:
        return _outline(image, scene.share(scores, base), matte_size(image))
    if base in ('person', 'sky'):                       # without the scene model: the networks of 2.4
        report(f'建立遮罩 · {"PPHumanSeg" if base == "person" else "SkySeg"}')
        return _refine_edges(image, person_matte_tiles(image) if base == 'person' else _u2net(image, base))
    if require_active:
        raise ValueError('匯出此 AI 遮罩需要先安裝場景模型 EoMT Small')
    return None


def scene_key(known):
    """Note in a photo's cache which scene weights it is made with. Installed or removed since: nothing made with them is kept."""
    weights = scene.model_file()
    if known.get('_scene_key', weights) != weights:
        for kind in ('_scene', '_scene_people', '_people', 'person', 'subject', *SCENE_KINDS,
                     *(kind for kind in list(known) if people_select.is_kind(kind))):
            known.pop(kind, None)
        known.pop('_failed', None)
        known.pop('_coarse', None)
    known['_scene_key'] = weights


def _person_one(image, kind, known, progress, gpu, require_active):
    """The selection of one person (3.3, `people_select.py`)."""
    people = people_select.find(image, known, progress=progress)
    cutout = _cutout(gpu, require_active)
    try:
        matte = people_select.matte_of(image, kind, known, gpu=gpu, again=require_active, cutout=cutout, progress=progress)
    except CancelledError:              # (the preview was cancelled: the fine network did not fail, nothing is kept)
        raise
    except Exception as error:
        if cutout is None or people.wholes is not None:
            raise
        if require_active:
            raise ValueError(FINE_FAILED) from error
        _LOG.warning('A person keeps the outline of the scene model: %s', error)
        matte = people_select.matte_of(image, kind, known, gpu=gpu, cutout=None, progress=progress)
    if cutout is not None and not people.fine:
        if require_active:
            raise ValueError(FINE_FAILED)
        known['_coarse'].add(kind)
    return matte


def resolve_ai_mattes(image, masks, cache=None, *, progress=None, gpu=True, require_active=False):
    """Resolve each requested selection once. The background complements the subject.

    A network that cannot run (short memory, a damaged file) never costs the rest of the photo on screen: the
    selection is made by the coarser network (its kind is then in `result['_coarse']`), or left out with the reason
    in `result['_failed']`. `result['_lost']`: the kinds made by the coarser network because the fine one's file is
    damaged or gone (FINE_LOST). An export (`require_active`) raises instead: it must not differ from the preview."""
    known = {} if cache is None else cache
    result = {}
    scene_key(known)
    failed, coarse = known.setdefault('_failed', {}), known.setdefault('_coarse', set())
    for kind in dict.fromkeys(mask.kind for mask in masks if mask.kind in AI_MASK_LABELS):
        if kind in DEPTH_KINDS:
            manager = store()
            path = manager.model_path('depth') if manager is not None else None
            if path is None:
                if require_active:
                    raise ValueError('匯出此深度遮罩需要先安裝 Depth Anything V2 Small')
                continue
            base = 'depth_near'
            if known.get('_depth_matte_key') != (path, gpu):
                known.pop(base, None)
                failed.pop(base, None)
                known['_depth_matte_key'] = path, gpu
        else:
            base = 'subject' if kind == 'background' else kind
        selection = None
        single = people_select.is_kind(base)
        if object_select.is_kind(base):             # (a model of its own: MobileSAM from the model library)
            if base not in known and base not in failed:
                try:
                    if progress and '_object' not in known and object_select.available():
                        progress('建立遮罩 · MobileSAM')
                    known[base] = object_select.matte(image, base, known)
                except CancelledError:
                    raise
                except Exception as error:
                    missing = isinstance(error, ValueError) and str(error) == object_select.NEEDS
                    if require_active:
                        raise error if isinstance(error, ValueError) else ValueError(object_select.FAILED) from error
                    _LOG.warning('Object selection failed: %s', error)
                    failed[base] = object_select.NEEDS if missing else object_select.FAILED
            if base in known:
                result[kind] = known[base]
            continue
        if colour_range.is_kind(base):              # (no model, and nothing of the photo's other selections)
            if base not in known:
                # (the range slider makes another kind at every step: only those asked for now are kept)
                asked = {mask.kind for mask in masks}
                for former in [name for name in known if name not in asked and colour_range.is_kind(name)]:
                    del known[former]
                known[base] = colour_range.matte(image, base, progress=progress and (lambda *_: progress('RAW 重新顯影…')))
            result[kind] = result[colour_range.stored(kind)] = known[base]      # (the window asks by the kind of the record)
            continue
        if base in ('subject', 'person') or single:
            selection = _selected_subject()
            key = selection, gpu
            if known.get('_subject_matte_key') != key:
                known.pop('_people', None)
                for made in ('subject', 'person', *(made for made in list(known) if people_select.is_kind(made))):
                    known.pop(made, None)
                    failed.pop(made, None)
                    coarse.discard(made)
                known['_subject_matte_key'] = key
        if base not in known and base not in failed:
            try:
                matte = (_person_one(image, base, known, progress, gpu, require_active) if single
                         else _resolve_one(image, base, known, selection, progress, gpu, require_active))
            except CancelledError:
                raise
            except Exception as error:
                if require_active:
                    raise
                _LOG.warning('AI selection %s failed: %s', base, error)
                failed[base] = str(error) or type(error).__name__
                matte = None
            if matte is not None:
                known[base] = matte
        if base not in known:
            continue
        result[kind] = 1 - known[base] if kind in ('background', 'depth_far') else known[base]
    if failed:
        result['_failed'] = dict(failed)
    if coarse:
        result['_coarse'] = frozenset(coarse)
    lost = frozenset(kind for kind in result if kind in ('subject', 'background', 'person') or people_select.is_kind(kind))
    if lost and fine_subject_lost():
        result['_lost'] = lost          # made without the fine network, whose file is damaged or gone
    return result
