"""Edge round blind test renders at full size (private photos; outputs stay in WORK).

Part 1 (10 tuning photos):  WORK/<id>/tr-new.jpg   falloff 2, v2 focus, Amount matched to Lightroom (eq_new.json)
Part 2 (6 validation photos): WORK/<id>/full-old.jpg and full-new.jpg at the product default Amount .50
                              (old = 2.4.1 v2 focus, falloff 1; new = v2 focus, falloff 2)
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
base = LensBlur(enabled=True, amount=.5, mode='subject', auto_focus=2, depth_model=DEPTH_FP32.version,
                subject_model=SUBJECT.version)
eq_new = json.loads((work / 'eq_new.json').read_text())
extra = json.loads((work / 'extra_photos.json').read_text())
jobs = [(pid, root / '原檔' / PHOTOS[pid][0], {'tr-new': replace(base, falloff=2, amount=eq_new[pid]['new'])})
        for pid in PHOTOS]
jobs += [(pid, Path(v['path']), {'full-old': base, 'full-new': replace(base, falloff=2)}) for pid, v in extra.items()]
for pid, source, variants in jobs:
    folder = work / pid
    folder.mkdir(exist_ok=True)
    todo = {k: v for k, v in variants.items() if not (folder / f'{k}.jpg').is_file()}
    if not todo:
        continue
    image = load_photo(source).image
    if not (folder / 'full-original.jpg').is_file() and pid in extra:
        Image.fromarray((image >> 8).astype(np.uint8)).save(folder / 'full-original.jpg', quality=95, subsampling=0)
    maps = analyze(image, base, cache={}, gpu=False)
    for name, s in todo.items():
        Image.fromarray((maps.render(image, s) >> 8).astype(np.uint8)).save(folder / f'{name}.jpg', quality=95, subsampling=0)
        print(pid, name, 'done', flush=True)
