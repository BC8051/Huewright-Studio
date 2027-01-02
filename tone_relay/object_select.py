"""A thing of the photo as a selection (3.3): 物件, as Lightroom's Objects.

The photographer brushes roughly over a thing or drags a rectangle round it; MobileSAM (Zhang et al. 2023, Apache-2.0: a
TinyViT image encoder distilled from Segment Anything, with SAM's prompt encoder and mask decoder) answers with the thing.
The model is not part of the program: the model library offers it (45 MB), and without it the program says what to install.

Like the selection of one person (`people_select.py`) it is an AI-mask kind that says in its name what it selects, so that a
mask, a mask's part, a record and the copied settings carry it without a field of their own:

    object@box:0.1000,0.2000,0.4300,0.9700              a rectangle (left, top, right, bottom)
    object@pts:0.1000,0.4500;0.2000,0.5800;0.3000,0.7200    points along a brush stroke

in fractions of the developed frame. The places move with a change of the frame and of the lens correction; pasted onto
another photo they mean the same places there, whatever lies at them.

The photo is looked at once (the encoder, on a frame of 1024 px, a few seconds) and the answer kept with the photo's other AI
selections; each selection after that is the decoder alone (a fifth of a second). The outline the model gives is 256 px
wide: it is drawn to the photo's own edges with the guided filter the scene selections use.
"""
from math import isfinite
from threading import Lock

import cv2
import numpy as np

PREFIX = 'object@'
LABEL = 'AI 物件'
SIDE = 1024                 # px of the long side the model sees
MOST = 8                    # points of a stroke that are kept
NEEDS = '物件選取需要 MobileSAM，請在模型庫安裝。'
FAILED = '物件選取模型無法執行，可能是記憶體不足。請關閉其他程式後再試。'
_MEAN = np.array([123.675, 116.28, 103.53], np.float32)     # (inside the pinned encoder: here for the contract's sake)
_lock = Lock()
_sessions = None            # (path of the encoder, encoder, decoder)


# --- the kind ----------------------------------------------------------------------------------------------------------

def _text(values):
    return ','.join(f'{min(max(float(v), 0.), 1.):.4f}' for v in values)


def box_kind(start, end):
    """The kind of the thing inside a rectangle dragged from `start` to `end` ((x, y) in fractions)."""
    (x0, x1), (y0, y1) = sorted((start[0], end[0])), sorted((start[1], end[1]))
    return f'{PREFIX}box:{_text((x0, y0, x1, y1))}'


def stroke_kind(points):
    """The kind of the thing a brush stroke went over: up to MOST of its points, evenly along it."""
    points = [tuple(point) for point in points]
    if len(points) > MOST:
        lengths = np.concatenate(([0.], np.cumsum(np.hypot(*np.diff(np.array(points, np.float64), axis=0).T))))
        if lengths[-1] > 0:
            marks = np.linspace(0, lengths[-1], MOST)
            points = [points[int(np.searchsorted(lengths, mark, side='left').clip(0, len(points) - 1))] for mark in marks]
        else:
            points = points[:1]
    points = list(dict.fromkeys(_text(point) for point in points))
    return f'{PREFIX}pts:{";".join(points)}' if points else None


def parse(kind):
    """('box', (x0, y0, x1, y1)) or ('pts', ((x, y), ...)) of an object kind; None for anything else."""
    if not isinstance(kind, str) or not kind.startswith(PREFIX) or len(kind) > 220:
        return None
    how, _, where = kind[len(PREFIX):].partition(':')
    try:
        groups = [tuple(float(value) for value in group.split(',')) for group in where.split(';')]
    except ValueError:
        return None
    if not all(isfinite(value) and 0 <= value <= 1 for group in groups for value in group):
        return None
    if how == 'box' and len(groups) == 1 and len(groups[0]) == 4 and groups[0][0] <= groups[0][2] and groups[0][1] <= groups[0][3]:
        return 'box', groups[0]
    if how == 'pts' and 1 <= len(groups) <= MOST and all(len(group) == 2 for group in groups):
        return 'pts', tuple(groups)
    return None


def is_kind(kind):
    return parse(kind) is not None


def clean(kind):
    """The kind as this version writes it, or None."""
    known = parse(kind)
    if known is None:
        return None
    return box_kind(known[1][:2], known[1][2:]) if known[0] == 'box' else stroke_kind(known[1])


def moved(kind, point):
    """The kind with its places taken to another frame. `point`: (x, y) before -> (x, y) now. Other kinds as they are."""
    known = parse(kind)
    if known is None:
        return kind
    if known[0] == 'box':
        return box_kind(point(known[1][:2]), point(known[1][2:]))
    return stroke_kind([point(place) for place in known[1]])


def mask_for(kind):
    """The mask of an object kind (`box_kind`, `stroke_kind`): without feather, as the other AI selections are made."""
    from .imaging import LightMask
    return LightMask(kind, (.5, .5), (.75, .5), exposure=0., feather=0.)


def part_for(kind, mode='add'):
    """The same as a component of a mask (加入 / 減去 / 相交)."""
    from .imaging import MaskPart
    return MaskPart(kind, mode, feather=0.)


# --- the model ---------------------------------------------------------------------------------------------------------

def model_files():
    """(encoder, decoder) of the installed model, or None: not installed, damaged or gone."""
    from .model_store import OBJECT, store
    manager = store()
    folder = manager.location(OBJECT) if manager is not None else None
    return None if folder is None else (folder / OBJECT.files[0].name, folder / OBJECT.files[1].name)


def available():
    return model_files() is not None


def _open(files):
    global _sessions
    import onnxruntime as ort
    with _lock:
        if _sessions is None or _sessions[0] != files[0]:
            _sessions = None
            options = ort.SessionOptions()
            options.intra_op_num_threads = 4
            options.inter_op_num_threads = 1
            options.enable_cpu_mem_arena = False        # (as the other networks: what one photo needed is given back)
            options.enable_mem_pattern = False
            _sessions = (files[0], *(ort.InferenceSession(str(path), sess_options=options, providers=['CPUExecutionProvider'])
                                     for path in files))
        return _sessions[1:]


def clear_session():
    global _sessions
    with _lock:
        _sessions = None


def frame_for(image):
    """The photo as the encoder takes it: float32 RGB 0..255 (height, width, 3), the long side SIDE px; and the scale."""
    h, w = image.shape[:2]
    scale = SIDE / max(h, w)
    size = max(1, round(w * scale)), max(1, round(h * scale))
    small = cv2.resize(image, size, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    small = small.astype(np.float32) * np.float32(255 / (65535 if image.dtype == np.uint16 else 255))
    return np.ascontiguousarray(small[..., :3]), size


def embed(image, files):
    """What the encoder answers for a photo: (embedding [1, 256, 64, 64], (width, height) the photo has for the model)."""
    frame, size = frame_for(image)
    encoder, _ = _open(files)
    embedding = encoder.run(None, {'input_image': frame})[0]
    if embedding.shape != (1, 256, 64, 64) or not np.isfinite(embedding).all():
        raise ValueError('物件選取模型輸出無效')
    return embedding, size


def prompt(kind, size):
    """(point_coords [1, n, 2], point_labels [1, n]) of a kind for a frame of `size`, as SAM's decoder takes them: 1 a point on
    the thing, 2 and 3 the corners of a box, -1 the point that stands in for a box that is not there."""
    how, where = parse(kind)
    if how == 'box':
        places, labels = [where[:2], where[2:]], [2., 3.]
    else:
        places, labels = [*where, (0., 0.)], [*([1.] * len(where)), -1.]
    coords = np.array(places, np.float32) * np.array(size, np.float32)
    return coords[None], np.array(labels, np.float32)[None]


def select(embedding, size, kind, shape, files):
    """The model's answer for a kind: float32 (height, width) of `shape`, 0..1. Of its answers the one it is surest of."""
    _, decoder = _open(files)
    coords, labels = prompt(kind, size)
    masks, sure, _ = decoder.run(None, {
        'image_embeddings': embedding, 'point_coords': coords, 'point_labels': labels,
        'mask_input': np.zeros((1, 1, 256, 256), np.float32), 'has_mask_input': np.zeros(1, np.float32),
        'orig_im_size': np.array(shape, np.float32)})
    if masks.ndim != 4 or masks.shape[2:] != tuple(shape) or not np.isfinite(masks).all():
        raise ValueError('物件選取模型輸出無效')
    logits = masks[0, int(np.argmax(sure[0]))].astype(np.float32)
    return 1. / (1. + np.exp(-np.clip(logits, -32., 32.)))


def matte(image, kind, known=None):
    """The selection of an object kind on a photo: float32 0..1 at the size AI selections are kept at. The photo is looked at
    once and kept in `known`. Raises ValueError(NEEDS) without the model. None: not an object kind."""
    from .ai_masks import _outline, matte_size
    if not is_kind(kind):
        return None
    files = model_files()
    if files is None:
        raise ValueError(NEEDS)
    known = {} if known is None else known
    held = known.get('_object')
    if held is None or held[0] != files[0]:
        held = known['_object'] = (files[0], *embed(image, files))
    size = matte_size(image)
    rough = select(held[1], held[2], kind, size[::-1], files)
    if not (rough > .5).any():
        return np.zeros(size[::-1], np.float32)
    # The model's outline is 256 px wide: drawn to the photo's own edges, over the width of one of its pixels.
    fine = _outline(image, rough, size, low=.3, high=.7, radius=max(2, round(max(size) / 256)))
    reach = 2 * max(2, round(max(size) / 256)) + 1
    near = cv2.dilate((rough > .5).astype(np.uint8), np.ones((reach, reach), np.uint8)) > 0
    return np.where(near, fine, 0.).astype(np.float32)
