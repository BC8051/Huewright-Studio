"""Displacement-field warping for Portrait V2.

Every tool contributes vertex displacements; ONE backward field is interpolated from all control points and the
original image is resampled once, at any resolution. Three interpolators are provided so they can be compared:
thin-plate spline, piecewise-affine on a Delaunay mesh, and affine moving least squares.
"""
from dataclasses import dataclass

import cv2
import numpy as np

GRID = 160          # field samples along the longer ROI side
SMOOTH = .6         # Gaussian sigma (grid cells) that rounds the creases between mesh triangles


@dataclass(eq=False)
class Field:
    """Backward map on a region: source = output + offsets (analysis px). Zero outside `roi`."""
    roi: tuple                  # x0, y0, x1, y1 in analysis px (float)
    offsets: np.ndarray         # H x W x 2 float32, analysis px
    min_jacobian: float
    limited: float              # 1.0 = as requested; < 1 = scaled down to avoid fold-over
    method: str

    def sample(self, points):
        """Offsets at analysis-px points (bilinear, zero outside the ROI)."""
        pts = np.asarray(points, np.float32).reshape(-1, 2)
        x0, y0, x1, y1 = self.roi
        gh, gw = self.offsets.shape[:2]
        gx = (pts[:, 0] - x0) / (x1 - x0) * (gw - 1)
        gy = (pts[:, 1] - y0) / (y1 - y0) * (gh - 1)
        out = cv2.remap(self.offsets, gx[None], gy[None], cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)[0]
        return out.reshape(np.shape(points))

    def forward(self, points, iterations=12):
        """Where source points end up in the output: solve y + offsets(y) = p by fixed-point iteration."""
        p = np.asarray(points, np.float32).reshape(-1, 2)
        y = p.copy()
        for _ in range(iterations):
            y = p - self.sample(y)
        return y.reshape(np.shape(points))


def _grid(roi, n=GRID):
    x0, y0, x1, y1 = roi
    w, h = x1 - x0, y1 - y0
    gw, gh = (n, max(8, round(n * h / w))) if w >= h else (max(8, round(n * w / h)), n)
    xs = np.linspace(x0, x1, gw, dtype=np.float32)
    ys = np.linspace(y0, y1, gh, dtype=np.float32)
    return np.stack(np.meshgrid(xs, ys), -1)


def _tps(targets, values, grid):
    """Exact thin-plate interpolation of `values` given at `targets`, evaluated on `grid`."""
    n = len(targets)
    scale = float(np.ptp(targets, axis=0).max()) or 1.
    t = (targets - targets.mean(0)) / scale
    d2 = ((t[:, None] - t[None]) ** 2).sum(-1)
    k = np.where(d2 > 0, d2 * np.log(d2 + 1e-12), 0.) * .5
    a = np.zeros((n + 3, n + 3), np.float64)
    a[:n, :n] = k + 1e-9 * np.eye(n)
    a[:n, n] = 1
    a[:n, n + 1:] = t
    a[n, :n] = 1
    a[n + 1:, :n] = t.T
    b = np.zeros((n + 3, 2), np.float64)
    b[:n] = values
    coef = np.linalg.solve(a, b)
    g = ((grid.reshape(-1, 2) - targets.mean(0)) / scale).astype(np.float64)
    out = np.empty((len(g), 2), np.float64)
    for start in range(0, len(g), 4096):                    # bounded memory
        block = g[start:start + 4096]
        r2 = ((block[:, None] - t[None]) ** 2).sum(-1)
        u = np.where(r2 > 0, r2 * np.log(r2 + 1e-12), 0.) * .5
        out[start:start + 4096] = u @ coef[:n] + coef[n] + block @ coef[n + 1:]
    return out.reshape(grid.shape).astype(np.float32)


def triangulate(points, roi):
    """Delaunay triangles (index triples) of control points inside `roi`."""
    x0, y0, x1, y1 = roi
    sub = cv2.Subdiv2D((int(np.floor(x0)) - 2, int(np.floor(y0)) - 2, int(np.ceil(x1 - x0)) + 5, int(np.ceil(y1 - y0)) + 5))
    index = {}
    for i, (x, y) in enumerate(points):
        key = (round(float(x), 2), round(float(y), 2))
        if key not in index and x0 - 1 <= x <= x1 + 1 and y0 - 1 <= y <= y1 + 1:
            index[key] = i
            sub.insert((float(key[0]), float(key[1])))
    tris = []
    for t in sub.getTriangleList():
        ids = [index.get((round(float(t[k]), 2), round(float(t[k + 1]), 2))) for k in (0, 2, 4)]
        if None not in ids and len(set(ids)) == 3:
            tris.append(ids)
    return np.asarray(tris, np.int32)


def _piecewise(targets, values, grid, triangles, roi):
    gh, gw = grid.shape[:2]
    x0, y0, x1, y1 = roi
    to_grid = lambda p: np.column_stack(((p[:, 0] - x0) / (x1 - x0) * (gw - 1), (p[:, 1] - y0) / (y1 - y0) * (gh - 1)))
    tg = to_grid(targets)
    owner = np.full((gh, gw), -1, np.int32)
    for i, tri in enumerate(triangles):
        cv2.fillConvexPoly(owner, np.rint(tg[tri] * 16).astype(np.int32), int(i), lineType=cv2.LINE_8, shift=4)
    # Rasterised triangles can leave one-pixel cracks along shared edges; give those pixels a neighbouring triangle.
    hull = np.zeros((gh, gw), np.uint8)
    cv2.fillConvexPoly(hull, cv2.convexHull(np.rint(tg).astype(np.int32)), 1)
    for _ in range(3):
        gaps = (owner < 0) & (hull > 0)
        if not gaps.any():
            break
        grown = cv2.dilate((owner + 1).astype(np.float32), np.ones((3, 3), np.uint8)).astype(np.int32) - 1
        owner[gaps] = grown[gaps]
    out = np.zeros((gh, gw, 2), np.float32)
    ys, xs = np.nonzero(owner >= 0)
    tri = triangles[owner[ys, xs]]
    a, b, c = tg[tri[:, 0]], tg[tri[:, 1]], tg[tri[:, 2]]
    p = np.column_stack((xs, ys)).astype(np.float64)
    v0, v1, v2 = b - a, c - a, p - a
    den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
    den = np.where(np.abs(den) < 1e-9, 1e-9, den)
    u = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
    v = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
    u, v = np.clip(u, -.05, 1.05), np.clip(v, -.05, 1.05)
    out[ys, xs] = ((1 - u - v)[:, None] * values[tri[:, 0]] + u[:, None] * values[tri[:, 1]] + v[:, None] * values[tri[:, 2]])
    # Remove the creases between triangles; the mesh is dense, so a small blur is enough.
    return cv2.GaussianBlur(out, (0, 0), SMOOTH) if SMOOTH else out


def _mls(targets, values, grid, alpha=1.4):
    """Affine moving least squares (Schaefer et al. 2006) for the backward map."""
    src = targets + values                                  # where each output control point samples from
    g = grid.reshape(-1, 2).astype(np.float64)
    out = np.empty_like(g)
    q, p = targets.astype(np.float64), src.astype(np.float64)
    for start in range(0, len(g), 2048):
        v = g[start:start + 2048]
        w = 1. / (((v[:, None] - q[None]) ** 2).sum(-1) ** alpha + 1e-8)
        ws = w.sum(1, keepdims=True)
        qs, ps = (w @ q) / ws, (w @ p) / ws
        qh, ph = q[None] - qs[:, None], p[None] - ps[:, None]
        m1 = np.einsum('gn,gni,gnj->gij', w, qh, qh)
        m2 = np.einsum('gn,gni,gnj->gij', w, qh, ph)
        m = np.linalg.solve(m1 + 1e-9 * np.eye(2), m2)
        out[start:start + 2048] = np.einsum('gi,gij->gj', v - qs, m) + ps - v
    return out.reshape(grid.shape).astype(np.float32)


def jacobian(offsets, roi):
    """Determinant of d(source)/d(output) on the field grid; <= 0 means the image folds over."""
    x0, y0, x1, y1 = roi
    gh, gw = offsets.shape[:2]
    sx, sy = (x1 - x0) / (gw - 1), (y1 - y0) / (gh - 1)
    dxx = np.gradient(offsets[..., 0], axis=1) / sx
    dxy = np.gradient(offsets[..., 0], axis=0) / sy
    dyx = np.gradient(offsets[..., 1], axis=1) / sx
    dyy = np.gradient(offsets[..., 1], axis=0) / sy
    return (1 + dxx) * (1 + dyy) - dxy * dyx


def build(points, displacement, roi, *, method='piecewise', triangles=None, min_det=.30, grid=GRID):
    """Backward field moving `points` by `displacement` (both N x 2, analysis px). Zero displacement = anchor.

    If the requested edit would compress any area below `min_det` of its size (heading for a fold), the whole
    edit is scaled back and `limited` reports the factor.
    """
    points = np.asarray(points, np.float32)
    displacement = np.asarray(displacement, np.float32)
    samples = int(grid)
    grid = _grid(roi, samples)

    def solve(k):
        targets, values = points + k * displacement, -k * displacement
        if method == 'tps':
            field = _tps(targets, values, grid)
        elif method == 'piecewise':
            field = _piecewise(targets, values, grid, triangles if triangles is not None else triangulate(points, roi), roi)
        elif method == 'mls':
            field = _mls(targets, values, grid)
        else:
            raise ValueError(method)
        # Fade to exactly zero at the ROI edge so nothing outside moves and tiles join without seams.
        gh, gw = field.shape[:2]
        edge = np.minimum.outer(np.minimum(np.arange(gh), np.arange(gh)[::-1]), np.minimum(np.arange(gw), np.arange(gw)[::-1]))
        field *= np.clip(edge / max(2., .06 * samples), 0, 1)[..., None].astype(np.float32)
        return field, float(jacobian(field, roi).min())

    k = 1.
    field, det = solve(k)
    for _ in range(6):
        if det >= min_det:
            break
        k *= .75
        field, det = solve(k)
    return Field(tuple(map(float, roi)), field, det, k, method)


def apply_roi(image, field, scale=1., *, interpolation=cv2.INTER_CUBIC):
    """Resample only the field's region. Returns (x0, y0, patch) in image px, or None when nothing moves."""
    if field is None or not np.any(field.offsets):
        return None
    h, w = image.shape[:2]
    to_px = lambda v: (v + .5) * scale - .5
    x0, y0 = max(0, int(np.floor(to_px(field.roi[0])))), max(0, int(np.floor(to_px(field.roi[1]))))
    x1, y1 = min(w, int(np.ceil(to_px(field.roi[2]))) + 1), min(h, int(np.ceil(to_px(field.roi[3]))) + 1)
    if x1 <= x0 or y1 <= y0:
        return None
    patch = np.empty((y1 - y0, x1 - x0) + image.shape[2:], image.dtype)
    gh, gw = field.offsets.shape[:2]
    rx0, ry0, rx1, ry1 = field.roi
    step = 1024
    for ty in range(y0, y1, step):
        for tx in range(x0, x1, step):
            bx, by = min(x1, tx + step), min(y1, ty + step)
            xs = np.arange(tx, bx, dtype=np.float32)
            ys = np.arange(ty, by, dtype=np.float32)
            ax, ay = (xs + .5) / scale - .5, (ys + .5) / scale - .5            # analysis px of each output pixel
            gx = np.broadcast_to(((ax - rx0) / (rx1 - rx0) * (gw - 1))[None], (len(ys), len(xs))).astype(np.float32)
            gy = np.broadcast_to(((ay - ry0) / (ry1 - ry0) * (gh - 1))[:, None], (len(ys), len(xs))).astype(np.float32)
            off = cv2.remap(field.offsets, gx, gy, cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
            mx = xs[None] + off[..., 0] * scale
            my = ys[:, None] + off[..., 1] * scale
            lx, ly = max(0, int(mx.min()) - 3), max(0, int(my.min()) - 3)
            hx, hy = min(w, int(mx.max()) + 4), min(h, int(my.max()) + 4)
            patch[ty - y0:by - y0, tx - x0:bx - x0] = cv2.remap(image[ly:hy, lx:hx], mx - lx, my - ly, interpolation,
                                                                borderMode=cv2.BORDER_REPLICATE)
    return x0, y0, patch


def apply(image, field, scale=1., *, interpolation=cv2.INTER_CUBIC):
    """Resample `image` once through `field`. `scale` = image px per analysis px. dtype and bit depth are kept.

    Only the ROI is touched; with an all-zero field the input array itself is returned.
    """
    done = apply_roi(image, field, scale, interpolation=interpolation)
    if done is None:
        return image
    x0, y0, patch = done
    out = image.copy()
    out[y0:y0 + patch.shape[0], x0:x0 + patch.shape[1]] = patch
    return out


def chain_source(fields, xs, ys, scale=1.):
    """Where each output pixel (columns `xs`, rows `ys`, image px) comes from in the photo, in analysis px, after
    `fields` have been applied in order: (ax, ay), each len(ys) x len(xs)."""
    ax = np.broadcast_to(((np.asarray(xs, np.float32) + .5) / scale - .5)[None], (len(ys), len(xs))).copy()
    ay = np.broadcast_to(((np.asarray(ys, np.float32) + .5) / scale - .5)[:, None], (len(ys), len(xs))).copy()
    for f in reversed(fields):
        gh, gw = f.offsets.shape[:2]
        rx0, ry0, rx1, ry1 = f.roi
        off = cv2.remap(f.offsets, (ax - rx0) / (rx1 - rx0) * (gw - 1), (ay - ry0) / (ry1 - ry0) * (gh - 1), cv2.INTER_CUBIC,
                        borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        ax += off[..., 0]
        ay += off[..., 1]
    return ax, ay

def apply_chain(image, fields, scale=1., *, interpolation=cv2.INTER_CUBIC):
    """Several fields applied in order (the first acts on the photo first) with ONE resampling of the pixels.

    Applying fields one after another resamples the picture each time and softens it a little each time. Here the
    backward maps are composed instead: for an output pixel, the last field says where it comes from in the picture
    before it, the one before that where that point comes from, and so on down to the photo, which is then read once.
    Returns (x0, y0, patch) in image px, or None when nothing moves.
    """
    fields = [f for f in fields if f is not None and np.any(f.offsets)]
    if not fields:
        return None
    if len(fields) == 1:
        return apply_roi(image, fields[0], scale, interpolation=interpolation)
    h, w = image.shape[:2]
    to_px = lambda v: (v + .5) * scale - .5
    x0 = max(0, int(np.floor(to_px(min(f.roi[0] for f in fields)))))
    y0 = max(0, int(np.floor(to_px(min(f.roi[1] for f in fields)))))
    x1 = min(w, int(np.ceil(to_px(max(f.roi[2] for f in fields)))) + 1)
    y1 = min(h, int(np.ceil(to_px(max(f.roi[3] for f in fields)))) + 1)
    if x1 <= x0 or y1 <= y0:
        return None
    patch = np.empty((y1 - y0, x1 - x0) + image.shape[2:], image.dtype)
    step = 1024
    for ty in range(y0, y1, step):
        for tx in range(x0, x1, step):
            bx, by = min(x1, tx + step), min(y1, ty + step)
            xs = np.arange(tx, bx, dtype=np.float32)
            ys = np.arange(ty, by, dtype=np.float32)
            ax, ay = chain_source(fields, xs, ys, scale)
            mx, my = (ax + .5) * scale - .5, (ay + .5) * scale - .5
            lx, ly = max(0, int(mx.min()) - 3), max(0, int(my.min()) - 3)
            hx, hy = min(w, int(mx.max()) + 4), min(h, int(my.max()) + 4)
            if hx <= lx or hy <= ly:
                patch[ty - y0:by - y0, tx - x0:bx - x0] = image[ty:by, tx:bx]
                continue
            patch[ty - y0:by - y0, tx - x0:bx - x0] = cv2.remap(image[ly:hy, lx:hx], mx - lx, my - ly, interpolation,
                                                                borderMode=cv2.BORDER_REPLICATE)
    return x0, y0, patch
