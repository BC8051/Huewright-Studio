"""A fine matte for the person layer.

The instance mask that tells people apart comes off a 640-px grid: on a 40 MP photo its outline is good to a dozen
pixels and it has no notion of partly transparent hair. BiRefNet Lite (MIT; the same pinned file ToneRelay's model
library offers) outlines the subject of a crop much more closely. It does not know WHO the subject is, though - in
a crop around one person it will happily include their neighbour or the chair they sit on. So the two are combined:
the instance mask decides which person, within a margin; BiRefNet decides where exactly the edge runs inside that
margin, and how opaque it is.
"""
import cv2
import numpy as np

from . import models

KEY = 'matte_birefnet'
SIDE = 1024
MEAN = np.array((.485, .456, .406), np.float32)
STD = np.array((.229, .224, .225), np.float32)
PAD = .10            # of the person's box, added on every side of the crop
MARGIN = .035        # of the box's longer side: how far outside the instance mask the fine matte may reach
CORE = .03           # of the box's longer side: this far inside the instance mask the person is solid whatever the matte says
LIMIT = 4096         # longer side of the matte raster
GRID_RADIUS = 16     # px: reach / core radii above twice this are worked on a reduced grid (see combine)


def available():
    return models.available(KEY)


def _guided(alpha, guide, radius):
    """Edge-aware refinement (guided filter): the matte's edge follows the photo's edges at the matte's resolution."""
    k = (2 * radius + 1, 2 * radius + 1)
    mean_g, mean_a = cv2.blur(guide, k), cv2.blur(alpha, k)
    var = cv2.blur(guide * guide, k) - mean_g ** 2
    cov = cv2.blur(guide * alpha, k) - mean_g * mean_a
    gain = cov / (np.maximum(var, 0.) + 1e-3)
    return np.clip(cv2.blur(gain, k) * guide + cv2.blur(mean_a - gain * mean_g, k), 0, 1)


def combine(alpha, instance, others, reach, core):
    """The fine matte, held to the person the instance mask names. All rasters share one grid.

    `alpha` float 0..1 from the matting model, `instance` bool (this person), `others` bool (other people),
    `reach` / `core` in px of this grid."""
    disc = lambda r: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * int(r) + 1, 2 * int(r) + 1))
    own = instance.astype(np.uint8)

    def band(mask, radius, sigma, op):
        """`mask` grown (dilate) or shrunk (erode) by `radius`, then blurred by `sigma`: a smooth 0..1 raster.

        On a 4096-px grid the disc is some 140 px across and these two operations took 19 of the 29 seconds of a
        matte (2 cores). The result is smooth over tens of pixels, so above a radius of GRID_RADIUS it is computed
        on a grid reduced to that radius and enlarged again (measured: tests/test_portrait_v2_speed25.py)."""
        factor = max(1, int(radius // GRID_RADIUS))
        if factor == 1:
            return cv2.GaussianBlur(op(mask, disc(max(1, radius))).astype(np.float32), (0, 0), max(1., sigma))
        h, w = mask.shape
        small = cv2.resize(mask.astype(np.float32), (max(1, round(w / factor)), max(1, round(h / factor))),
                           interpolation=cv2.INTER_AREA)
        # A cell counts as set when any of its pixels is (growing) or all of them are (shrinking): a part thinner
        # than a cell is then grown, or eaten, as on the full grid, instead of depending on where the cells fall.
        small = (small > 0).astype(np.uint8) if op is cv2.dilate else (small >= 1. - 1e-6).astype(np.uint8)
        small = cv2.GaussianBlur(op(small, disc(max(1, round(radius / factor - .5)))).astype(np.float32), (0, 0),
                                 max(1., sigma / factor))
        return cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)

    allowed = band(own, reach, .35 * reach, cv2.dilate)
    solid = band(own, core, .5 * core, cv2.erode)
    # Deep inside the instance mask the person is solid whatever the matting model thinks: it judges "the subject of
    # the picture" and now and then leaves out a part of the costume (a fur tail, a cape) that the detector, and the
    # reshaping that follows, count as this person. Splitting the person there would tear the layer in two.
    out = np.maximum(alpha * np.clip(allowed * 1.2, 0, 1), solid)
    if others is not None and others.any():
        theirs = band(others.astype(np.uint8), core, .5 * core, cv2.erode)
        out = out * (1 - theirs)
    out = np.clip(out, 0, 1).astype(np.float32)
    out[out < .01] = 0                      # exactly nothing away from the person: that background must stay bit-identical
    return out


def _open():
    """A session for one matte. The model needs gigabytes while it runs and the matte is computed once per photo, so
    the session is not kept: its memory goes back as soon as the matte is made (no arena, no reuse)."""
    import onnxruntime as ort
    options = ort.SessionOptions()
    options.log_severity_level = 3
    options.enable_cpu_mem_arena = False
    options.enable_mem_pattern = False
    return ort.InferenceSession(str(models.verify(KEY)), options, providers=models.providers())


def _predict(session, rgb8):
    tensor = ((cv2.resize(rgb8, (SIDE, SIDE), interpolation=cv2.INTER_AREA if max(rgb8.shape[:2]) > SIDE else cv2.INTER_LINEAR)
               .astype(np.float32) / 255. - MEAN) / STD).transpose(2, 0, 1)[None]
    logits = session.run(None, {session.get_inputs()[0].name: np.ascontiguousarray(tensor)})[0]
    logits = np.asarray(logits, np.float32).reshape(SIDE, SIDE)
    return 1. / (1. + np.exp(-np.clip(logits, -32, 32)))


def build(people, image, work_size, scale, probabilities=None):
    """(matte float32 0..1, matte px per analysis px) for `people` together, or None when the model is not installed.

    `image` is the full-resolution photo (uint8 or uint16), `work_size` (width, height) of the analysis frame, `scale`
    image px per analysis px. `probabilities` (dict, person id -> the network's output for that person's crop) is
    read and filled when given: the network sees every crop at 1024 px whatever the photo's size, so one run per
    person serves the preview and the full-size frame, and only the edge refinement is redone per size."""
    if not available() or not people:
        return None
    ww, wh = work_size
    ms = float(min(scale, max(1., LIMIT / max(ww, wh))))
    mw, mh = int(round(ww * ms)), int(round(wh * ms))
    out = np.zeros((mh, mw), np.float32)
    h, w = image.shape[:2]
    session = None
    for person in people:
        if person.mask is None:
            continue
        bx0, by0, bx1, by1 = [float(v) for v in person.box]
        wx0, wy0, wx1, wy1 = person.window
        side = max(bx1 - bx0, by1 - by0)
        pad = PAD * side
        ax0, ay0 = max(float(wx0), bx0 - pad), max(float(wy0), by0 - pad)                 # analysis px, inside the person's window
        ax1, ay1 = min(float(wx1), bx1 + pad), min(float(wy1), by1 + pad)
        fx0, fy0, fx1, fy1 = int(ax0 * scale), int(ay0 * scale), min(w, int(np.ceil(ax1 * scale))), min(h, int(np.ceil(ay1 * scale)))
        if fx1 - fx0 < 16 or fy1 - fy0 < 16:
            continue
        crop = image[fy0:fy1, fx0:fx1]
        crop8 = crop if crop.dtype == np.uint8 else (crop >> 8).astype(np.uint8)
        prob = probabilities.get(person.id) if probabilities is not None else None
        if prob is None:
            session = session or _open()
            prob = _predict(session, np.ascontiguousarray(crop8))
            if probabilities is not None:
                probabilities[person.id] = prob
        mx0, my0 = int(round(fx0 / scale * ms)), int(round(fy0 / scale * ms))
        mx1, my1 = min(mw, int(round(fx1 / scale * ms))), min(mh, int(round(fy1 / scale * ms)))
        size = (mx1 - mx0, my1 - my0)
        if size[0] < 8 or size[1] < 8:
            continue
        alpha = cv2.resize(prob, size, interpolation=cv2.INTER_LINEAR)
        guide = cv2.cvtColor(cv2.resize(crop8, size, interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.
        alpha = _guided(alpha, guide, max(2, int(round(size[1] / SIDE * 2))))
        # The instance mask and the neighbours, on the same grid.
        gx = (np.arange(size[0], dtype=np.float32) + mx0 + .5) / ms - .5 - wx0
        gy = (np.arange(size[1], dtype=np.float32) + my0 + .5) / ms - .5 - wy0
        mapx, mapy = np.meshgrid(gx, gy)
        instance = cv2.remap(person.mask.astype(np.float32), mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0) >= .5
        others = (cv2.remap(person.others.astype(np.float32), mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0) >= .5
                  if person.others is not None else None)
        mine = combine(alpha, instance, others, MARGIN * side * ms, CORE * side * ms)
        out[my0:my1, mx0:mx1] = np.maximum(out[my0:my1, mx0:mx1], mine)
    del session
    return out, ms
