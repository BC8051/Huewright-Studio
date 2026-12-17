"""Skin tone uniformity ("unify") on real photos with face and other bare skin (OCHuman images).

    python -m benchmarks.portrait_v2.eval_unify <image dir> out.json [--people 60]

For the largest person of each photo that has a meshed face and at least 1,500 analysis px of other skin (neck is part
of the face class here, so "other" means arms and legs):
  gap         Lab a,b distance between the face's and the limbs' colour, measured against the person's skin line at
              equal lightness (see skin.skin_line): before, and after unify = 1
  lightness   mean absolute change of Lab L on skin (should stay near zero: the control moves colour, not light)
  texture     energy of fine detail on skin after / before (1 = kept)
  outside     largest change of any pixel that is not skin (must be 0)
There is no ground truth for "the right" skin colour; this only shows that the control does what it says.
"""
import glob
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np

from tone_relay.portrait_v2 import engine, skin
from tone_relay.portrait_v2.parsing import INDEX


def main(root, out, count=60):
    files = sorted(glob.glob(str(Path(root) / '*.jpg')))
    rows = []
    for fn in files:
        if len(rows) >= count:
            break
        rgb = cv2.imread(fn)[..., ::-1].copy()
        photo = engine.analyze(rgb, quality='balanced')
        work, _ = engine.working_image(rgb, engine.QUALITY['balanced']['work'])
        people = [p for p in photo.people if p.face is not None and p.face.source == 'mesh' and p.parsing is not None]
        if not people:
            continue
        person = max(people, key=lambda p: p.face.interocular)
        w, _ = skin.weight(person, work)
        face = (person.parsing == INDEX['face']) & (w > .6)
        limbs = np.isin(person.parsing, [INDEX[n] for n in ('left_arm', 'right_arm', 'left_leg', 'right_leg')]) & (w > .6)
        if face.sum() < 1500 or limbs.sum() < 1500:
            continue
        start = time.perf_counter()
        patch = skin.smooth(rgb, photo, person, work, 0., 0., 1.)
        seconds = time.perf_counter() - start
        if patch is None:
            continue
        x0, y0, new = patch
        result = rgb.copy()
        result[y0:y0 + new.shape[0], x0:x0 + new.shape[1]] = new
        wx0, wy0, wx1, wy1 = person.window
        k = photo.scale
        box = (int(wx0 * k), int(wy0 * k), min(rgb.shape[1], int(np.ceil(wx1 * k))), min(rgb.shape[0], int(np.ceil(wy1 * k))))
        size = (box[2] - box[0], box[3] - box[1])
        lift = lambda m: cv2.resize(m.astype(np.float32), size, interpolation=cv2.INTER_LINEAR) > .5
        f, l, s = lift(face), lift(limbs), lift(w > .02)
        cut = lambda im: im[box[1]:box[3], box[0]:box[2]]
        lab = lambda im: cv2.cvtColor(cut(im).astype(np.float32) / 255, cv2.COLOR_RGB2Lab)
        la, lb = lab(rgb), lab(result)
        line = skin.skin_line(la, f.astype(np.float32))
        if line is None:
            continue
        l0, a0, b0, sa, sb = line

        def gap(v):
            off = np.stack((v[..., 1] - (a0 + sa * (v[..., 0] - l0)), v[..., 2] - (b0 + sb * (v[..., 0] - l0))), -1)
            return float(np.linalg.norm(off[l].mean(0) - off[f].mean(0)))
        fine = lambda im: (cut(im)[..., 1].astype(np.float32) - cv2.GaussianBlur(cut(im)[..., 1].astype(np.float32), (0, 0), 1.5))[s]
        outside = np.abs(result.astype(int) - rgb.astype(int)).max(-1)
        outside[box[1]:box[3], box[0]:box[2]][lift(w > .0)] = 0
        rows.append({'file': Path(fn).name, 'gap_before': gap(la), 'gap_after': gap(lb),
                     'lightness': float(np.abs(lb[..., 0] - la[..., 0])[s].mean()),
                     'texture': float(np.mean(fine(result) ** 2) / max(np.mean(fine(rgb) ** 2), 1e-6)),
                     'outside': int(outside.max()), 'seconds': seconds})
        print(len(rows), rows[-1], flush=True)
    med = lambda key: float(np.median([r[key] for r in rows]))
    notable = [r for r in rows if r['gap_before'] >= 4.]
    summary = {'people': len(rows), 'gap_before_median': med('gap_before'), 'gap_after_median': med('gap_after'),
               'people_with_gap_4_or_more': len(notable),
               'their_gap_before_median': float(np.median([r['gap_before'] for r in notable])) if notable else None,
               'their_gap_after_median': float(np.median([r['gap_after'] for r in notable])) if notable else None,
               'gap_got_larger': sum(r['gap_after'] > r['gap_before'] + .3 for r in rows),
               'lightness_median': med('lightness'), 'texture_median': med('texture'),
               'outside_max': max(r['outside'] for r in rows), 'seconds_median': med('seconds')}
    Path(out).write_text(json.dumps({'summary': summary, 'rows': rows}, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], int(sys.argv[sys.argv.index('--people') + 1]) if '--people' in sys.argv else 60)
