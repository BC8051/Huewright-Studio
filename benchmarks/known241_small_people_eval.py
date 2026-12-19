"""Recall of the 'AI 人物' mask for people pasted at decreasing sizes into real backgrounds (known alpha).

usage: small_people_eval.py REPO OUT.json
"""
import sys, json
from pathlib import Path
import numpy as np, cv2

sys.path.insert(0, sys.argv[1])
from tone_relay.imaging import load_photo
import tone_relay.ai_masks as _am
from tone_relay.ai_masks import resolve_ai_mattes
person_probability = getattr(_am, '_reference_person', _am.person_probability)
from tone_relay.imaging import LightMask

import os
COCO = Path(os.environ.get('KNOWN241_COCO', '../coco')); FIX = Path(os.environ.get('TR_RAW_QA', '../fixtures'))
cutouts = []
for name, box in tuple((n, None) for n in ('000000000785.jpg', '000000000872.jpg', '000000007386.jpg', '000000001000.jpg', '000000003156.jpg')):
    path = COCO / name if (COCO / name).exists() else FIX / name
    rgb = load_photo(path).image
    p = person_probability(rgb)
    p = cv2.resize(p, (rgb.shape[1], rgb.shape[0]))
    alpha = (p > .5).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(alpha)
    for k in range(1, n):
        x, y, w, h, area = stats[k]
        if h > 90 and area > 1500 and h > w * 1.1:
            a = (labels[y:y+h, x:x+w] == k).astype(np.float32)
            cutouts.append((rgb[y:y+h, x:x+w], cv2.GaussianBlur(a, (0, 0), 1.)))
print(len(cutouts), 'cutouts', [c[0].shape[:2] for c in cutouts], flush=True)

backgrounds = [load_photo(FIX / n, 1560).image for n in ('70D-full.CR2', 'a7RV-lossless-large.ARW', 'X-T5.RAF')]
rng = np.random.default_rng(7)
rows = []
for b, bg in enumerate(backgrounds):
    for height in (420, 220, 110, 60, 34):
        canvas = bg.astype(np.float32).copy()
        truth = np.zeros(bg.shape[:2], np.float32)
        H, W = bg.shape[:2]
        placed = 0
        for rgb, a in cutouts:
            s = height / rgb.shape[0]
            r = cv2.resize(rgb, None, fx=s, fy=s, interpolation=cv2.INTER_AREA).astype(np.float32)
            al = cv2.resize(a, (r.shape[1], r.shape[0]), interpolation=cv2.INTER_AREA)
            h, w = al.shape
            y = int(H * .55 + rng.integers(0, max(1, int(H * .45) - h)))
            y = min(y, H - h)
            x = int(rng.integers(0, W - w))
            if truth[y:y+h, x:x+w].max() > 0:
                continue
            canvas[y:y+h, x:x+w] = canvas[y:y+h, x:x+w] * (1 - al[..., None]) + r * al[..., None]
            truth[y:y+h, x:x+w] = np.maximum(truth[y:y+h, x:x+w], al)
            placed += 1
        image = canvas.astype(np.uint16)
        mask = LightMask('person', (0., 0.), (1., 1.))
        got = resolve_ai_mattes(image, (mask,))['person']
        got = cv2.resize(got, (W, H))
        t, g = truth > .5, got > .5
        recall = float((t & g).sum() / max(1, t.sum()))
        spill = float((g & ~cv2.dilate(t.astype(np.uint8), np.ones((15, 15), np.uint8)).astype(bool)).sum() / (H * W))
        row = dict(background=b, height=height, people=placed, recall=round(recall, 3), spill_pct=round(spill * 100, 3))
        rows.append(row)
        print(json.dumps(row), flush=True)
        if b == 0 and height in (110, 60):
            cv2.imwrite(f'small_{height}.jpg',
                        ((image >> 8).astype(np.uint8)[..., ::-1] * .6 + (g[..., None] * [0, 0, 255]) * .4).astype(np.uint8))
for h in (420, 220, 110, 60, 34):
    sel = [r['recall'] for r in rows if r['height'] == h]
    print('height', h, 'mean recall', round(float(np.mean(sel)), 3),
          'spill', round(float(np.mean([r['spill_pct'] for r in rows if r['height'] == h])), 3))
Path(sys.argv[2]).write_text(json.dumps(rows, indent=1))
