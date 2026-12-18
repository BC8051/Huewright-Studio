"""Subject-selection round blind test renders at full size (private photos; outputs stay in WORK).

Part L (10 tuning photos): WORK/<id>/tr-sel2.jpg  candidate 2 (subject_select 2) at the Lightroom-matched Amount (eq.json)
Part T (6 seen photos):    WORK/<id>/full-sel2.jpg candidate 2, strength-matched to full-old.jpg (sel2_seen_amounts.json)
"""
import json
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
from PIL import Image

repo, root, models, assets, work = (Path(p) for p in sys.argv[1:6])
sys.path.insert(0, str(repo))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import tone_relay.retouch as retouch  # noqa: E402
retouch.ASSETS = assets
from lr_render import PHOTOS  # noqa: E402
from tone_relay.imaging import load_photo  # noqa: E402
from tone_relay.lens_analysis import analyze  # noqa: E402
from tone_relay.lens_blur import LensBlur  # noqa: E402
from tone_relay.model_store import DEPTH_FP32, SUBJECT, configure_store  # noqa: E402

configure_store(models)
base = LensBlur(enabled=True, amount=.5, mode='subject', auto_focus=2, subject_select=2,
                depth_model=DEPTH_FP32.version, subject_model=SUBJECT.version)
eq = json.loads((work / 'eq.json').read_text())
seen = json.loads((work / 'sel2_seen_amounts.json').read_text())
extra = json.loads((work / 'extra_photos.json').read_text())
jobs = [(pid, root / '原檔' / PHOTOS[pid][0], 'tr-sel2', float(eq[pid]['eq'])) for pid in PHOTOS]
jobs += [(pid, Path(extra[pid]['path']), 'full-sel2', float(seen[pid])) for pid in seen]
for pid, source, name, amount in jobs:
    out = work / pid / f'{name}.jpg'
    if out.is_file():
        continue
    image = load_photo(source).image
    s = replace(base, amount=amount)
    maps = analyze(image, s, cache={}, gpu=False)
    Image.fromarray((maps.render(image, s) >> 8).astype(np.uint8)).save(out, quality=95, subsampling=0)
    print(pid, name, amount, 'done', flush=True)
