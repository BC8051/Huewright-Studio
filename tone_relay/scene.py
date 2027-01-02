"""What is where in a photo: people, sky, water, plants, buildings, mountains and ground, by one local model.

EoMT Small (TU Eindhoven, MIT; "Your ViT is Secretly an Image Segmentation Model", CVPR 2025), trained on COCO
panoptic. The weights are the authors' own `model.safetensors`, unchanged, from the model library. The graph that
runs them is `assets/scene_eomt.onnx` (213 KB, written by scripts/make_scene_graph.py): it holds no weights, and
`assets/scene_eomt.json` says at which offset of that file each of its tensors lies.

2.8 (owner 2026-12-25: "the AI masks are not accurate: people and background take in the foreground, or things
around the person"). Until then 'AI 人物' was PP-HumanSeg at 192 x 192 px and 'AI 天空' a 320 px sky network.
Measured in docs/studio/AI-MASKS-2.8.md."""
from hashlib import sha1
import json
import logging
from pathlib import Path
from threading import Lock

import cv2
import numpy as np

from .color import as_float


SIDE = 640
GRID = SIDE // 4                    # the masks come out at a quarter of the input
_MEAN = np.array([.485, .456, .406], dtype=np.float32)
_STD = np.array([.229, .224, .225], dtype=np.float32)
ASSETS = Path(__file__).with_name('assets')
_LOG = logging.getLogger(__name__)

# COCO panoptic classes (index of the model's output) of each selection; the landscape ones are grouped as in
# Lightroom's landscape masks.
PERSON = 0
GROUPS = {
    'person': (PERSON,),
    'sky': (119,),
    'architecture': (82, 91, 101, 107, 109, 110, 129),          # bridge, house, roof, tent, brick, stone, building
    'vegetation': (58, 88, 116, 125),                           # potted plant, flower, tree, grass
    'mountain': (124,),
    'water': (99, 103, 113),                                    # river, sea, other water
    # gravel, sand, snow, dirt, rock; floors, platform, playing field, rails, road, stairs, pavement, rug
    'ground': (90, 102, 105, 126, 130, 87, 96, 97, 98, 100, 106, 122, 123, 132),
}
# Things a person wears, carries or holds: they belong to the person where they touch it. (classes, the least share
# of the thing's outline that lies on the person, the largest size against the person's)
CARRIED = (
    ((24, 25, 26, 27, 28, 81, 107, 108), .15, 1.5),             # backpack, umbrella, handbag, tie, suitcase, blanket, tent (a cape), towel
    (tuple(range(29, 39)) + (43, 63, 65, 67, 73, 76, 77, 78, 79, 88), .12, .5),     # sports gear, knife, laptop, phone, book, toys, flower
    ((39, 40, 41, 44), .25, .06),                               # a bottle, a glass, a cup, a spoon in the hand
    (tuple(range(14, 24)), .45, 1.),                            # an animal mostly surrounded by the person: a costume taken for one
)
# What the sky shows through: trees, fences, nets, plants.
SEE_THROUGH = (58, 88, 94, 116, 117)
THINGS = tuple(range(1, 80))        # everything of the model that is an object, not a person
# Surroundings: what a subject stands in, never a subject itself when there is one.
SURROUNDINGS = tuple(range(80, 88)) + tuple(range(89, 133))

_session = None
_session_key = None
_last = None            # (which photo, its answer): the last one asked about
_lock = Lock()


def model_file():
    """The installed or packaged weights, or None (no such model here: the callers use the earlier networks)."""
    from .model_store import store
    manager = store()
    return manager.model_path('scene') if manager is not None else None


def _open(weights):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    options.enable_cpu_mem_arena = False
    options.enable_mem_pattern = False
    index = json.loads((ASSETS / 'scene_eomt.json').read_text(encoding='utf-8'))
    data = np.fromfile(weights, np.uint8)               # (not a memory map: the file may be replaced or removed)
    if data.size != index['size']:
        raise ValueError('場景模型檔案大小不符')
    names, values = [], []
    for name, offset, shape in index['tensors']:
        count = int(np.prod(shape))
        values.append(ort.OrtValue.ortvalue_from_numpy(
            np.frombuffer(data, np.float32, count=count, offset=offset).reshape(shape)))
        names.append(name)
    options.add_external_initializers(names, values)
    session = ort.InferenceSession(str(ASSETS / 'scene_eomt.onnx'), sess_options=options,
                                   providers=['CPUExecutionProvider'])
    return session, values, data                        # (the session reads them: they live as long as it does)


def clear_session():
    global _session, _session_key, _last
    with _lock:
        _session = _session_key = _last = None


def input_tensor(image):
    """The photo in the upper left of a 640 px square, and the size it has there."""
    height, width = image.shape[:2]
    scale = SIDE / max(height, width)
    h, w = max(1, round(height * scale)), max(1, round(width * scale))
    small = as_float(cv2.resize(image, (w, h), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR))
    square = np.zeros((SIDE, SIDE, 3), np.float32)
    square[:h, :w] = small
    square = (square - _MEAN) / _STD
    return np.ascontiguousarray(square.transpose(2, 0, 1)[None], np.float32), (h, w)


def class_scores(classes, masks):
    """Per class the sum over the queries of P(class) x P(pixel): (133, GRID, GRID)."""
    classes = classes[0] - classes[0].max(1, keepdims=True)
    weights = np.exp(classes)
    weights /= weights.sum(1, keepdims=True)
    pixels = 1. / (1. + np.exp(-np.clip(masks[0], -32., 32.)))
    return np.tensordot(weights[:, :-1].T.astype(np.float32), pixels.astype(np.float32), axes=1)


def _run(image, weights=None):
    """(classes, masks) of the model's queries for a photo, and the size (h, w) the photo has in its 640 px square."""
    global _session, _session_key
    weights = model_file() if weights is None else Path(weights)
    if weights is None:
        raise ValueError('場景模型尚未安裝')
    global _last
    tensor, (h, w) = input_tensor(image)
    mark = weights, sha1(tensor.tobytes()).hexdigest()
    with _lock:
        if _last is not None and _last[0] == mark:      # (3.3: the people of a photo are read from the answer its classes came from)
            return _last[1]
        if _session_key != weights:
            _session = _session_key = None
            _session = _open(weights)
            _session_key = weights
        classes, masks = _session[0].run(None, {'pixel_values': tensor})
        if not (np.isfinite(classes).all() and np.isfinite(masks).all()):
            raise ValueError('場景模型輸出無效')
        _last = mark, (classes, masks, (h, w))
    return classes, masks, (h, w)


def _shares(classes, masks, h, w):
    scores = class_scores(classes, masks)
    # Rows and columns of the photo alone, on a grid whose cells are the photo's (the last one may be partial).
    full = np.stack([cv2.resize(plane, (SIDE, SIDE), interpolation=cv2.INTER_LINEAR)[:h, :w] for plane in scores]) \
        if (h % 4 or w % 4) else None
    if full is not None:
        size = (max(1, round(w / 4)), max(1, round(h / 4)))
        scores = np.stack([cv2.resize(plane, size, interpolation=cv2.INTER_AREA) for plane in full])
    else:
        scores = scores[:, :h // 4, :w // 4]
    return scores / np.maximum(scores.sum(0, keepdims=True), 1e-6)


def analyze(image, weights=None):
    """(133, h, w) shares of the classes of COCO panoptic at a quarter of the 640 px frame; they sum to 1."""
    classes, masks, (h, w) = _run(image, weights)
    return _shares(classes, masks, h, w)


SURE_PERSON = .8        # of a query's class: below, what it shows is a part of somebody or nobody (measured: PEOPLE-3.3.md)
OWN = .6                # of a query's mask that no surer query claims: less, and it is a second answer for the same thing
LEAST_PERSON = .002     # of the frame


def persons_of(classes, masks, h, w):
    """The people of the photo one by one, as the model's own queries tell them apart (3.3): [(how sure, whose each pixel
    is: bool (h, w) on the 640 px frame, the query's own mask: float32 0..1)], the surest first. The panoptic model gives
    every person a query of his own; `class_scores` adds them up, this keeps them apart. No other model is asked."""
    logits = classes[0] - classes[0].max(1, keepdims=True)
    share = np.exp(logits)
    share /= share.sum(1, keepdims=True)
    score, label = share[:, :-1].max(1), share[:, :-1].argmax(1)
    # Only people take cells from each other: a table a hand lies on has a query too, and the hand is still the person's.
    kept = np.nonzero((label == PERSON) & (score >= SURE_PERSON))[0]
    if not len(kept):
        return []
    pixels = 1. / (1. + np.exp(-np.clip(masks[0][kept].astype(np.float32), -32., 32.)))
    pixels = np.stack([cv2.resize(plane, (SIDE, SIDE), interpolation=cv2.INTER_LINEAR)[:h, :w] for plane in pixels])
    owner = (pixels * score[kept][:, None, None]).argmax(0)
    found = []
    for index, query in enumerate(kept):
        whole = pixels[index] >= .5
        own = whole & (owner == index)
        if not whole.any() or own.sum() < OWN * whole.sum() or own.mean() < LEAST_PERSON:
            continue
        found.append((float(score[query]), own, pixels[index].astype(np.float32)))
    return sorted(found, key=lambda item: -item[0])


def people(image, weights=None):
    """`persons_of` a photo. The model is not run again for the photo `analyze` was asked about last."""
    classes, masks, (h, w) = _run(image, weights)
    return persons_of(classes, masks, h, w)


def share(scores, kind):
    return np.minimum(scores[list(GROUPS[kind])].sum(0), 1.)
