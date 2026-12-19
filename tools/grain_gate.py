"""Grain round gate N1 (docs/studio/LENS-GRAIN-241.md) on the owner's 20 photos at full size.
r = grain(region) / grain(subject); error = |ln(r_out / r_original)| for the transition band and the far region.
usage: grain_gate.py WORK OUT.json"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lr_render import PHOTOS  # noqa: E402
from noise_diag import grain, regions  # noqa: E402  (same regions and measure as the diagnosis)

work, out = Path(sys.argv[1]), Path(sys.argv[2])
extra = json.loads((work / 'extra_photos.json').read_text())
sets = [(pid, 'original.jpg', 'tr-sel2.jpg', 'tr-grain2.jpg') for pid in PHOTOS]
sets += [(pid, 'full-original.jpg', 'full-sel2.jpg', 'full-grain2.jpg') for pid in extra if (work / pid / 'full-sel2.jpg').is_file()]
rows = {}
for pid, o, a, b in sets:
    imgs = {k: cv2.imread(str(work / pid / f)) for k, f in (('orig', o), ('g1', a), ('g2', b))}
    if any(v is None for v in imgs.values()):
        continue
    h, w = imgs['g1'].shape[:2]
    if imgs['orig'].shape[:2] != (h, w):
        continue
    sub, band, far = regions(pid, (h, w), work)
    row = {}
    for k, img in imgs.items():
        s = grain(img, sub)
        row[k] = {name: (grain(img, reg) / s if s and grain(img, reg) is not None else None) for name, reg in (('band', band), ('far', far))}
        row[k]['sub'] = s
    for k in ('g1', 'g2'):
        for name in ('band', 'far'):
            r, r0 = row[k][name], row['orig'][name]
            row[k][f'err_{name}'] = abs(float(np.log(max(r, 1e-4) / max(r0, 1e-4)))) if r is not None and r0 is not None else None
    rows[pid] = row
    print(pid, {k: {n: round(v, 3) for n, v in row[k].items() if v is not None} for k in row}, flush=True)
out.write_text(json.dumps(rows, indent=1))
for name in ('band', 'far'):
    e1 = [r['g1'][f'err_{name}'] for r in rows.values() if r['g1'][f'err_{name}'] is not None]
    e2 = [r['g2'][f'err_{name}'] for r in rows.values() if r['g2'][f'err_{name}'] is not None]
    print(f'{name}: median error grain=1 {np.median(e1):.3f}  grain=2 {np.median(e2):.3f}  ratio {np.median(e2) / np.median(e1):.3f}  n {len(e1)}')
