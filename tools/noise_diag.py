"""Item 2 diagnosis: fine grain (|Y - Gaussian σ1 of Y|, 8-bit units, median) in regions of the full-size outputs.
Regions come from the subject mask at 1/8 size: subject, band 1-6 % outside it (transition), far background (> 15 %).
usage: noise_diag.py WORK LR_DIR variant OUT.json"""
import json, sys
from pathlib import Path
import cv2, numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lr_render import PHOTOS
def regions(pid, shape, work):
    h, w = shape
    sh, sw = max(1, h // 8), max(1, w // 8)
    m = cv2.resize(np.load(work / pid / 's2x-planes.npz')['subject'].astype(np.float32), (sw, sh)) > .5
    s = min(sh, sw)
    d = lambda f: cv2.dilate(m.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * max(1, round(f * s)) + 1,) * 2)) > 0  # noqa: E731
    up = lambda r: cv2.resize(r.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST) > 0  # noqa: E731
    return up(m & ~(cv2.erode(m.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0) | m), up(d(.06) & ~d(.01)), up(~d(.15))


def grain(img, region):
    y = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    g = np.abs(y - cv2.GaussianBlur(y, (0, 0), 1.0))
    return float(np.median(g[region])) if region.any() else None


if __name__ == '__main__':
    work, lr_dir, variant, out = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4]
    res = {}
    for pid in PHOTOS:
        tr = cv2.imread(str(work / pid / f'{variant}.jpg'))
        lr = cv2.imread(str(lr_dir / PHOTOS[pid][1]))
        orig = cv2.imread(str(work / pid / 'original.jpg'))
        if tr is None or lr is None:
            continue
        h, w = tr.shape[:2]
        lr = cv2.resize(lr, (w, h), interpolation=cv2.INTER_AREA) if lr.shape[:2] != (h, w) else lr
        sub, band, far = regions(pid, (h, w), work)
        row = {}
        for name, img in (('orig', orig), ('tr', tr), ('lr', lr)):
            if img is None or img.shape[:2] != (h, w):
                continue
            row.update({f'{name}_sub': grain(img, sub), f'{name}_band': grain(img, band), f'{name}_far': grain(img, far)})
        res[pid] = row
        print(f'{pid:18}', {k: round(v, 2) for k, v in row.items() if v is not None}, flush=True)
    Path(out).write_text(json.dumps(res, indent=1))
