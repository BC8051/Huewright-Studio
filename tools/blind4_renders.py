"""Fresh-photo validation blind test renders (private; outputs stay in WORK).
WORK/<id>/full-old.jpg  current default (auto focus v2, falloff 1, subject_select 1) at .50
WORK/<id>/full-sel2.jpg candidate 2 (subject_select 2), strength-matched by sel2_fresh_amounts.json (capped at 1.0)
WORK/<id>/full-original.jpg the decoded original
"""
import json
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
from PIL import Image

repo, models, assets, work = (Path(p) for p in sys.argv[1:5])
sys.path.insert(0, str(repo))
import tone_relay.retouch as retouch  # noqa: E402
retouch.ASSETS = assets
from tone_relay.imaging import load_photo  # noqa: E402
from tone_relay.lens_analysis import analyze  # noqa: E402
from tone_relay.lens_blur import LensBlur  # noqa: E402
from tone_relay.model_store import DEPTH_FP32, SUBJECT, configure_store  # noqa: E402

configure_store(models)
base = LensBlur(enabled=True, amount=.5, mode='subject', auto_focus=2, depth_model=DEPTH_FP32.version,
                subject_model=SUBJECT.version)
extra = json.loads((work / 'extra_photos.json').read_text())
amounts = json.loads((work / 'sel2_fresh_amounts.json').read_text())
for pid, amount in amounts.items():
    folder = work / pid
    image = None
    for name, s in (('full-old', base), ('full-sel2', replace(base, subject_select=2, amount=amount))):
        if (folder / f'{name}.jpg').is_file():
            continue
        if image is None:
            image = load_photo(Path(extra[pid]['path'])).image
            Image.fromarray((image >> 8).astype(np.uint8)).save(folder / 'full-original.jpg', quality=95, subsampling=0)
        maps = analyze(image, s, cache={}, gpu=False)
        Image.fromarray((maps.render(image, s) >> 8).astype(np.uint8)).save(folder / f'{name}.jpg', quality=95, subsampling=0)
        print(pid, name, s.amount, 'done', flush=True)
