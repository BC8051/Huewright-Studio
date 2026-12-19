"""Eye / mouth mask placement under head roll. Reference = Face Mesh contours of the upright photo, rotated.

usage: face_mask_eval.py REPO IMAGE [IMAGE...]
Prints IoU of the eye-feature mask and the mouth mask against the reference polygons, per roll angle.
"""
import sys, json
from pathlib import Path
import numpy as np, cv2

sys.path.insert(0, sys.argv[1])
from tone_relay.imaging import load_photo
from tone_relay import retouch


def polygons(analysis, shape):
    h, w = shape
    eyes, lips = [], []
    for pair in analysis.eyes:
        for o in pair:
            if o is not None:
                eyes.append(o * [w, h])
    for o in analysis.lips:
        if o is not None:
            lips.append(o * [w, h])
    return eyes, lips


def rotate(image, angle):
    h, w = image.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.)
    return cv2.warpAffine(image, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT), m


def fill(shape, polys):
    mask = np.zeros(shape, np.uint8)
    for p in polys:
        cv2.fillPoly(mask, [np.round(p).astype(np.int32)], 1)
    return mask.astype(bool)


def iou(a, b):
    u = (a | b).sum()
    return float((a & b).sum() / u) if u else float('nan')


def feature_masks(shape, analysis):
    if hasattr(retouch, 'feature_masks'):
        f = retouch.feature_masks(shape, analysis)
        return f.eyes, f.mouth
    _, eyes, _ = retouch.make_masks(shape, analysis.faces)
    mouth = np.zeros(shape, np.float32)
    h, w = shape
    for face in analysis.faces:
        ex, ey, fx, fy, _, _, mx, my, nx, ny = face[4:14] * np.tile((w, h), 5)
        fw, fh = face[2:4] * [w, h]
        m = ((mx + nx) / 2, (my + ny) / 2 + fh * .009)
        retouch._ellipse(mouth, m, (max(fw * .07, np.hypot(mx - nx, my - ny) * .55), fh * .065))
    mouth = cv2.GaussianBlur(mouth, (0, 0), max(.65, min(shape) / 780))
    return eyes, mouth


out = []
for name in sys.argv[2:]:
    image = load_photo(Path(name), 1560).image
    upright = retouch.analyze(image)
    eyes0, lips0 = polygons(upright, image.shape[:2])
    if not eyes0 or not lips0:
        print(name, 'no mesh reference'); continue
    for angle in (0, 10, -15, 25, -35):
        rotated, m = rotate(image, angle)
        ref_eyes = [cv2.transform(p[None].astype(np.float32), m)[0] for p in eyes0]
        ref_lips = [cv2.transform(p[None].astype(np.float32), m)[0] for p in lips0]
        analysis = retouch.analyze(rotated)
        if __import__('os').environ.get('FALLBACK') == '1':
            from dataclasses import replace as _r
            analysis = _r(analysis, lips=(), eyes=())
        eyes, mouth = feature_masks(rotated.shape[:2], analysis)
        row = dict(image=Path(name).name, angle=angle, faces=len(analysis.faces),
                   eye_iou=round(iou(eyes > .5, fill(eyes.shape, ref_eyes)), 3),
                   mouth_iou=round(iou(mouth > .5, fill(mouth.shape, ref_lips)), 3))
        out.append(row)
        print(json.dumps(row), flush=True)
eye = np.nanmean([r['eye_iou'] for r in out]); mouth = np.nanmean([r['mouth_iou'] for r in out])
tilted = [r for r in out if abs(r['angle']) >= 15]
print('MEAN eye', round(eye, 3), 'mouth', round(mouth, 3),
      '| tilted>=15 eye', round(np.nanmean([r['eye_iou'] for r in tilted]), 3),
      'mouth', round(np.nanmean([r['mouth_iou'] for r in tilted]), 3))
