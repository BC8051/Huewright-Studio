"""Restore pixels along the strand normal and use LaMa for difficult texture."""
import cv2
import numpy as np

from .color import as_float, smoothstep, to_u16
from .background import compensate
from .flyaways import _kernel, _scaled_mask
from .imaging import LUMA
from .lama import SIDE, inpaint_patch


def _bank(region, valid, x, y, nx, ny, travel):
    """Pick the closest clean sample on one side of each detected hair."""
    h, w = valid.shape
    xx = x[:, None] + nx[:, None] * travel
    yy = y[:, None] + ny[:, None] * travel
    ix = np.rint(xx).astype(np.int32)
    iy = np.rint(yy).astype(np.int32)
    inside = (ix >= 0) & (ix < w) & (iy >= 0) & (iy < h)
    good = inside & valid[iy.clip(0, h - 1), ix.clip(0, w - 1)]
    found = good.any(axis=1)
    nearest = good.argmax(axis=1)
    index = np.arange(len(x))
    sample = cv2.remap(region, xx[index, nearest, None], yy[index, nearest, None],
                       cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)[:, 0]
    return as_float(sample), travel[nearest], found


def _directional(region, plan, marks, x, y):
    h, w = marks.shape
    ph, pw = plan.mask.shape
    possible = cv2.resize(plan.foreground.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST)
    donors = cv2.dilate(marks | possible, np.ones((3, 3), dtype=np.uint8)) == 0
    jy = np.minimum(ph - 1, ((y + .5) * (ph / h)).astype(np.int32))
    jx = np.minimum(pw - 1, ((x + .5) * (pw / w)).astype(np.int32))
    phase = .5 * np.arctan2(plan.normal[jy, jx, 1], plan.normal[jy, jx, 0])
    travel = np.linspace(.95, 13.5 * max(1., w/pw), 20, dtype=np.float32)
    fill = np.empty((len(x), 3), dtype=np.float32)
    reliable = np.empty(len(x), dtype=np.float32)
    for first in range(0, len(x), 10000):
        use = slice(first, first + 10000)
        xx, yy = x[use].astype(np.float32), y[use].astype(np.float32)
        nx, ny = np.cos(phase[use]), np.sin(phase[use])
        left, dl, a = _bank(region, donors, xx, yy, -nx, -ny, travel)
        right, dr, b = _bank(region, donors, xx, yy, nx, ny, travel)
        two = a & b
        ratio = (dl / (dr + dl))[:, None]
        cross = left + (right - left) * ratio
        one = np.where(a[:, None], left, right)
        current = as_float(region[y[use], x[use]])
        fill[use] = np.where(two[:, None], cross, np.where((a | b)[:, None], one, current))
        disagree = np.max(np.abs(left - right), axis=1)
        reliable[use] = np.where(two, 1. - .65 * smoothstep(.036, .19, disagree),
                                 np.where(a | b, .25, 0.))
    return fill, reliable


def _clean_background(photo, excluded):
    """Estimate local color and texture from unmasked background samples."""
    rgb = as_float(photo)
    light = rgb @ LUMA
    base_light = cv2.morphologyEx(light, cv2.MORPH_OPEN, _kernel(5))
    known = cv2.erode(((light < .76) & (light - base_light < .052) & ~excluded).astype(np.uint8),
                      _kernel(2)).astype(bool)
    if not known.any():
        return None
    weights = known.astype(np.float32)
    supported_rgb = rgb * weights[..., None]
    fine_weight = cv2.GaussianBlur(weights, (0, 0), 8.)
    coarse_weight = cv2.GaussianBlur(weights, (0, 0), 34.)
    fine = cv2.GaussianBlur(supported_rgb, (0, 0), 8.) / np.maximum(fine_weight[..., None], 1e-5)
    coarse = cv2.GaussianBlur(supported_rgb, (0, 0), 34.) / np.maximum(coarse_weight[..., None], 1e-5)
    near = smoothstep(.026, .21, fine_weight)
    background = coarse + (fine - coarse) * near[..., None]
    distance = cv2.distanceTransform((~known).astype(np.uint8), cv2.DIST_L2, 5)
    trust = smoothstep(.009, .11, coarse_weight) * (1 - smoothstep(35., 93., distance))
    detail = np.clip(light - cv2.GaussianBlur(light, (0, 0), 2.), -.055, .055)
    variance = cv2.GaussianBlur(detail**2 * weights, (0, 0), 34.) / np.maximum(coarse_weight, 1e-5)
    return background, trust, .013 + 2.4 * np.sqrt(variance)


def _repair_windows(priority, limit):
    """Choose windows with overlap and room to see the surrounding background."""
    height, width = priority.shape
    windows = []
    for _ in range(limit):
        score = cv2.boxFilter(priority, cv2.CV_32F, (SIDE - 96, SIDE - 96),
                              normalize=False, borderType=cv2.BORDER_CONSTANT)
        _, high, _, (cx, cy) = cv2.minMaxLoc(score)
        if high < 9.:
            break
        left, top = max(0, min(cx - SIDE // 2, width - SIDE)), max(0, min(cy - SIDE // 2, height - SIDE))
        right, bottom = min(left + SIDE, width), min(top + SIDE, height)
        box = (left, top, right, bottom)
        if box in windows:
            break
        windows.append(box)
        priority[top + (42 if top else 0):bottom - (42 if bottom < height else 0),
                 left + (42 if left else 0):right - (42 if right < width else 0)] = 0
    return windows


def _inpaint_texture(region, plan, x, y, uncertain, progress, grain):
    """Rebuild nearby groups, retaining a margin of intact surroundings."""
    h, w = region.shape[:2]
    ph, pw = plan.mask.shape
    priority = np.zeros((ph, pw), np.float32)
    px = (x.astype(np.float32) + .5) * np.float32(pw/w) - .5
    py = (y.astype(np.float32) + .5) * np.float32(ph/h) - .5
    jx = np.rint(px).astype(np.intp).clip(0, pw-1)
    jy = np.rint(py).astype(np.intp).clip(0, ph-1)
    np.maximum.at(priority, (jy, jx), uncertain)
    if np.count_nonzero(priority >= .20) < 12:
        return None, None
    photo = cv2.resize(region, (pw, ph), interpolation=cv2.INTER_AREA)
    model_mask = plan.mask
    backdrop = None
    if plan.dense is not None:
        nearby = cv2.dilate(plan.dense.astype(np.uint8), _kernel(5)).astype(bool)
        protected = plan.foreground if plan.reconstruction_guard is None else plan.reconstruction_guard
        model_mask = plan.mask | (nearby & ~protected).astype(np.uint8)
        excluded = protected | plan.foreground | (model_mask != 0)
        backdrop = _clean_background(photo, excluded)
    support = np.zeros(len(x), dtype=np.float32)
    weights = np.zeros(len(x), dtype=np.float32)
    output = np.zeros((len(x), 3), dtype=np.float32)
    patches = 5 if plan.dense is not None and np.count_nonzero(plan.dense) > 2500 else 2
    windows = _repair_windows(priority, patches)
    if progress is not None and windows:
        progress(0, len(windows))
    for index, (left, top, right, bottom) in enumerate(windows, 1):
        pad_right, pad_bottom = SIDE - (right - left), SIDE - (bottom - top)
        context = cv2.copyMakeBorder(photo[top:bottom, left:right], 0, pad_bottom, 0, pad_right,
                                     cv2.BORDER_REFLECT_101)
        missing = cv2.copyMakeBorder(model_mask[top:bottom, left:right], 0, pad_bottom, 0, pad_right,
                                     cv2.BORDER_CONSTANT)
        synthesized = inpaint_patch(context, missing)
        if synthesized is None:
            break
        if not np.isfinite(synthesized).all():
            continue
        synthesized = compensate(as_float(context), synthesized, missing, grain=grain)
        if backdrop is not None:
            crop = np.s_[top:bottom, left:right]
            donor, trust, texture = (layer[crop] for layer in backdrop)
            patch = synthesized[:bottom-top, :right-left]
            valid = ((model_mask[crop] != 0) | ~excluded[crop]).astype(np.float32)
            support_weight = cv2.GaussianBlur(valid, (0, 0), 5.5)
            base = cv2.GaussianBlur(patch * valid[..., None], (0, 0), 5.5)
            base /= np.maximum(support_weight[..., None], 1e-5)
            chromatic_jump = np.max(np.abs(base - donor), axis=-1)
            mix = trust * (.56 + .42 * smoothstep(.027, .16, chromatic_jump)) * plan.dense[crop]
            textured = donor + np.clip(patch - base, -texture[..., None], texture[..., None])
            patch += (textured - patch) * mix[..., None]
        # Smoothly combine overlapping windows instead of switching to
        # a different reconstruction at a hard window boundary.
        margin = np.minimum.reduce([
            px-left if left else np.full_like(px, 64.),
            py-top if top else np.full_like(py, 64.),
            right-1-px if right < pw else np.full_like(px, 64.),
            bottom-1-py if bottom < ph else np.full_like(py, 64.),
        ])
        weight = smoothstep(10., 49., margin)
        accepted = ((jx >= left) & (jx < right) & (jy >= top) & (jy < bottom)
                    & (weight > 0.) & (uncertain >= .14))
        count = np.flatnonzero(accepted)
        strength = weight[accepted]**2
        for start in range(0, len(count), 10000):
            indices = count[start:start+10000]
            values = cv2.remap(synthesized, (px[indices]-left)[:, None], (py[indices]-top)[:, None],
                              cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            output[indices] += values[:, 0] * strength[start:start+len(indices), None]
        weights[accepted] += strength
        support[accepted] = np.maximum(support[accepted], weight[accepted])
        if progress is not None:
            progress(index, len(windows))
    output /= np.maximum(weights[:, None], 1e-7)
    return output, support


def repair_flyaways(image, plan, amount, *, neural=True, progress=None, feathering=0., grain=0.):
    """Composite into the sparse repair matte, preserving all other source pixels."""
    if plan is None or amount <= 0:
        return
    left, top, right, bottom = plan.bounds
    region = image[top:bottom, left:right]
    marks = _scaled_mask(plan.mask, (right-left, bottom-top))
    y, x = np.nonzero(marks)
    if len(x) == 0:
        return
    original = as_float(region[y, x])
    fill, confidence = _directional(region, plan, marks, x, y)
    dense = (_scaled_mask(plan.dense, (right-left, bottom-top))[y, x] != 0
             if plan.dense is not None else np.zeros(len(x), dtype=bool))
    blend = np.zeros_like(confidence)
    if neural:
        priority = np.maximum(1 - confidence, dense.astype(np.float32))
        predicted, context = _inpaint_texture(region, plan, x, y, priority, progress, grain)
        if context is not None:
            # Use the original bank colors for isolated strands. Fully replace
            # the dense veil wherever the model has intact surrounding context.
            blend = np.where(dense, smoothstep(.10, .70, context),
                             context * (1 - smoothstep(.24, .93, confidence)))
            fill += (predicted - fill) * blend[:, None]
    edge = cv2.distanceTransform(marks, cv2.DIST_L2, 3)[y, x]
    feather = smoothstep(0., 1.25 + 2.5 * feathering, edge)
    if dense.any():
        # Feather in mask space so the blend stays the same at 100% and
        # when rendering the original resolution.
        envelope = cv2.morphologyEx(plan.mask, cv2.MORPH_CLOSE, _kernel(5))
        distance = cv2.distanceTransform(envelope, cv2.DIST_L2, 5)
        rows = y[dense].astype(np.float32) * (distance.shape[0] / marks.shape[0])
        columns = x[dense].astype(np.float32) * (distance.shape[1] / marks.shape[1])
        pixels = distance[np.minimum(rows.astype(np.intp), distance.shape[0]-1),
                          np.minimum(columns.astype(np.intp), distance.shape[1]-1)]
        feather[dense] *= smoothstep(0., 4.2 + 5. * feathering, pixels)
        # In backlit clusters an implausibly brighter prediction can copy
        # the luminous wig into the background. Retain the original there.
        before = original[dense] @ LUMA
        after = fill[dense] @ LUMA
        feather[dense] *= 1 - smoothstep(.03, .12, after - before) * smoothstep(.33, .63, before)
    reliable_fill = np.where(dense, smoothstep(.18, .78, blend), blend)
    directional = smoothstep(.05, .54, confidence)
    receptive = np.maximum(reliable_fill, np.where(dense, .58 * directional, directional))
    strength = np.where(dense & neural, smoothstep(0., .94, amount), np.clip(amount, 0., 1.))
    opacity = feather * strength * receptive
    region[y, x] = to_u16(original + (fill - original) * opacity[:, None])
