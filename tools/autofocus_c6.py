"""Task A candidate C6 (frozen as in LENS-AUTOFOCUS-A.md A-5) and its validation on the new set (A-6).

Private photos; output stays in the working folder.
"""
import json
import sys
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np

repo, photos, models, assets, out = (Path(p) for p in sys.argv[1:6])
sys.path.insert(0, str(repo))
import tone_relay.retouch as retouch  # noqa: E402
retouch.ASSETS = assets
from tone_relay.imaging import load_photo  # noqa: E402
from tone_relay.lens_analysis import analyze  # noqa: E402
from tone_relay.lens_blur import LensBlur, _weighted_quantile, focus_range, signed_coc, subject_focus_v2  # noqa: E402
from tone_relay.model_store import DEPTH_FP32, SUBJECT, configure_store  # noqa: E402

S = LensBlur(enabled=True, amount=.5, mode='subject', depth_model=DEPTH_FP32.version, subject_model=SUBJECT.version)
SET = {'DSCF0393': (.464, .856), 'DSCF0411': (.226, .918), 'DSCF0422': (.722, 1.0), 'DSCF0425': (.461, .815)}


def c6(depth, subject, faces):
    base = focus_range(depth, S, subject)
    h, w = depth.shape
    sub = cv2.resize(subject, (w, h))
    n, lab, st, _ = cv2.connectedComponentsWithStats((sub > .5).astype(np.uint8))
    if n <= 1:
        return base
    areas = st[1:, cv2.CC_STAT_AREA]
    keep = np.isin(lab, 1 + np.flatnonzero(areas >= .1 * areas.max())).astype(np.uint8)
    r = max(1, round(.02 * min(h, w)))
    core = cv2.erode(keep, np.ones((2 * r + 1,) * 2, np.uint8)) > 0
    if core.sum() < 50:
        core = keep > 0
    v, s = depth[core], sub[core] ** 3
    lo, hi = _weighted_quantile(v, s, .10) - .04, _weighted_quantile(v, s, .995) + .04
    lo, hi = min(lo, base[0]), max(hi, base[1])
    for x, y, bw, bh in faces:
        inner = depth[max(0, int((y + bh * .25) * h)):int((y + bh * .75) * h) + 1,
                      max(0, int((x + bw * .25) * w)):int((x + bw * .75) * w) + 1]
        if inner.size:
            a, b = np.percentile(inner, (10, 90))
            lo, hi = min(lo, float(a) - .04), max(hi, float(b) + .04)
    return max(0., float(lo)), min(1., float(hi))


if __name__ == '__main__':
    configure_store(models)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for pid, manual in SET.items():
        image = load_photo(photos / f'{pid}.jpg').image
        maps = analyze(image, S, cache={}, gpu=False)
        depth, faces = maps.depth, maps.faces
        h, w = depth.shape
        sub = cv2.resize(maps.subject, (w, h))
        mask = sub > .5
        face = np.zeros((h, w), bool)
        for x, y, bw, bh in faces:
            face[max(0, int(y * h)):int((y + bh) * h) + 1, max(0, int(x * w)):int((x + bw) * w) + 1] = True
        if not face.any():
            n, lab, st, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
            if n > 1:
                k = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
                face = (lab == k) & (np.arange(h)[:, None] < st[k, 1] + .2 * st[k, 3])
        r = max(1, round(8 * max(h, w) / 1560))
        kern = np.ones((2 * r + 1,) * 2, np.uint8)
        edge = (cv2.dilate(mask.astype(np.uint8), kern) > 0) & ~(cv2.erode(mask.astype(np.uint8), kern) > 0)
        bg = sub < .1
        row = dict(id=pid, size=list(image.shape[:2]), faces=len(faces), manual=manual)
        for key, iv in (('v1', focus_range(depth, S, maps.subject)),
                        ('v2', subject_focus_v2(depth, replace(S, auto_focus=2), maps.subject, faces)[0]),
                        ('c6', c6(depth, maps.subject, faces))):
            bl = np.abs(signed_coc(depth, iv)) * 1560 * .023 * .5 > .5
            row[key] = dict(interval=[round(iv[0], 4), round(iv[1], 4)],
                            face=round(float(bl[face].mean()), 4) if face.any() else None,
                            subject=round(float(bl[mask].mean()), 4), edge=round(float(bl[edge].mean()), 4),
                            background=round(float(bl[bg].mean()), 4) if bg.any() else None,
                            err=[round(iv[0] - manual[0], 4), round(iv[1] - manual[1], 4)])
        rows.append(row)
        np.savez(out / f'{pid}-planes.npz', depth=depth, subject=maps.subject)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    c, b = [r['c6'] for r in rows], [r['v1'] for r in rows]
    g = dict(M1=all((x['face'] or 0) <= .02 for x in c), M2=float(np.mean([x['subject'] for x in c])) <= .10,
             M3_low=round(float(np.mean([abs(x['err'][0]) for x in c])), 4),
             M3_high=round(float(np.mean([abs(x['err'][1]) for x in c])), 4),
             M4_needed=[r['id'] for r in rows if (r['c6']['face'] or 0) > .02 or r['c6']['subject'] > .05],
             M5=all(y['edge'] - x['edge'] <= .03 for x, y in zip(b, c)),
             M6=all(y['background'] >= .7 * x['background'] for x, y in zip(b, c) if x['background']))
    g['M3'] = g['M3_low'] <= .08 and g['M3_high'] <= .08
    g['M4'] = len(g['M4_needed']) <= 1
    g['all'] = all(g[k] for k in ('M1', 'M2', 'M3', 'M4', 'M5', 'M6'))
    for k in ('v1', 'v2'):
        g[f'{k}_mean_abs_err'] = [round(float(np.mean([abs(r[k]['err'][i]) for r in rows])), 4) for i in (0, 1)]
    print('GATES', json.dumps(g, ensure_ascii=False))
    (out / 'c6_validation.json').write_text(json.dumps(dict(rows=rows, gates=g), indent=1, ensure_ascii=False))
