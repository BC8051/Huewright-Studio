"""Faces with shut, narrow, covered and turned eyes for the tests and the measurement of 3.2 (`eyelids`), drawn from a portrait."""
import cv2
import numpy as np

from tone_relay import eyes
from tone_relay.portrait_landmarks import EYE_OPENINGS


def known(image):
    """The main face, worked out."""
    found = eyes._known_faces(eyes._shrunk(image, 1600), image, None, lambda: None)
    return found[0] if found and len(found[0].points) else None


def lids(image, face, upper, lower=0.):
    """The upper lid drawn down over `upper` of the opening, the lower one up over `lower` of it (1, 0: shut), with their lashes; the skin
    above and below is stretched."""
    height, width = image.shape[:2]
    out = image.copy()
    for ring in EYE_OPENINGS:
        p = face.points[list(ring), :2] * (width, height)
        a, b = p[0], p[8]
        wide = np.linalg.norm(b - a)
        along = (b - a) / wide
        down = np.array((-along[1], along[0]))
        down = down if down[1] > 0 else -down
        rim = lambda which: sorted(((q - a) @ along / wide, (q - a) @ down) for q in p[which])
        top, bottom = np.array(rim(list(range(9)))).T, np.array(rim([0, 15, 14, 13, 12, 11, 10, 9, 8])).T
        x0, y0 = np.maximum(np.floor(p.min(axis=0) - wide * .6).astype(int), 0)
        x1, y1 = np.minimum(np.ceil(p.max(axis=0) + wide * .6).astype(int), (width, height))
        away = np.stack(np.meshgrid(np.arange(x0, x1), np.arange(y0, y1)), -1) - a
        s, t = away @ along / wide, away @ down
        fade = np.clip(1 - np.maximum(np.maximum(-s, s - 1), 0) / .12, 0, 1)
        up, low = np.interp(s, *top), np.interp(s, *bottom)
        gap = np.maximum(low - up, 0)
        crease, pouch = up - .32 * wide, low + .30 * wide
        new_up = up + upper * gap * fade
        new_low = np.maximum(low - lower * gap * fade, new_up)
        source = t.copy()
        over = (t > crease) & (t <= new_up)
        source[over] = (crease + (t - crease) * (up - crease) / np.maximum(new_up - crease, 1e-6))[over]
        under = (t >= new_low) & (t < pouch)
        source[under] = (pouch - (pouch - t) * (pouch - low) / np.maximum(pouch - new_low, 1e-6))[under]
        place = a + (s * wide)[..., None] * along + source[..., None] * down
        out[y0:y1, x0:x1] = cv2.remap(image, *(place[..., n].astype(np.float32) for n in (0, 1)), cv2.INTER_CUBIC)
    return out


def under_a_hand(image, face):
    height, width = image.shape[:2]
    out = image.copy()
    skin = image[int(face.points[50, 1] * height), int(face.points[50, 0] * width)]
    for ring in EYE_OPENINGS:
        p = face.points[list(ring), :2] * (width, height)
        wide = np.linalg.norm(p[8] - p[0])
        cv2.ellipse(out, tuple(int(v) for v in p.mean(axis=0)), (int(wide * .9), int(wide * .6)), 0, 0, 360, tuple(int(v) for v in skin), -1)
    return out


def turned(image, face, yaw=0., bend=0.):
    """The face as a relief of the model's points, turned to the side or bent down by so many degrees."""
    height, width = image.shape[:2]
    p = face.points[:468] * (width, height, width)
    middle, back = p.mean(axis=0), p[:, 2].max()
    hull = cv2.convexHull(p[:, :2].astype(np.float32))[:, 0]
    hull = hull[::max(1, len(hull) // 24)]
    ring = lambda far: np.column_stack((middle[:2] + (hull - middle[:2]) * far, np.full(len(hull), back)))
    before = np.vstack((p, ring(1.35), ring(1.9)))
    y, x = np.radians(yaw), np.radians(-bend)
    matrix = (np.array([[1, 0, 0], [0, np.cos(x), np.sin(x)], [0, -np.sin(x), np.cos(x)]])
              @ np.array([[np.cos(y), 0, -np.sin(y)], [0, 1, 0], [np.sin(y), 0, np.cos(y)]]))
    after = (before - middle) @ matrix.T + middle
    n, m = len(p), len(hull)
    after[n + m:] = before[n + m:]
    after[n:n + m, :2] = (after[n:n + m, :2] + before[n:n + m, :2]) / 2
    plane, places = cv2.Subdiv2D((-width, -height, 3 * width, 3 * height)), {}
    key = lambda q: (round(float(np.float32(q[0])), 2), round(float(np.float32(q[1])), 2))
    for at, q in enumerate(before[:, :2]):
        plane.insert((float(q[0]), float(q[1])))
        places[key(q)] = at
    corners = [[places.get(key(q)) for q in row.reshape(3, 2)] for row in plane.getTriangleList()]
    out = image.copy()
    for row in sorted((row for row in corners if None not in row), key=lambda row: -after[row][:, 2].mean()):
        a, b = before[row][:, :2].astype(np.float32), after[row][:, :2].astype(np.float32)
        x0, y0 = np.maximum(np.floor(b.min(axis=0)).astype(int) - 1, 0)
        x1, y1 = np.minimum(np.ceil(b.max(axis=0)).astype(int) + 2, (width, height))
        if x1 - x0 < 2 or y1 - y0 < 2 or abs((b[1] - b[0])[0] * (b[2] - b[0])[1] - (b[1] - b[0])[1] * (b[2] - b[0])[0]) < .5:
            continue
        there = cv2.warpAffine(image, cv2.getAffineTransform(b - np.float32((x0, y0)), a), (int(x1 - x0), int(y1 - y0)),
                               flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
        mask = np.zeros((y1 - y0, x1 - x0), np.uint8)
        cv2.fillConvexPoly(mask, np.rint(b - (x0, y0)).astype(np.int32), 1)
        out[y0:y1, x0:x1][mask > 0] = there[mask > 0]
    return out
