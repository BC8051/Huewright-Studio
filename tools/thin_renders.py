"""Hair blind renders (private): candidate 2 + hair = 2 at the same Amounts as the existing grain = 1 renders.
10 Lightroom photos: tr-sel2.jpg at eq.json -> tr-hair2.jpg; 6 seen + 4 fresh: full-sel2.jpg -> full-hair2.jpg."""
import json, sys
from dataclasses import replace
from pathlib import Path
import numpy as np
from PIL import Image
repo, root, models, assets, work = (Path(p) for p in sys.argv[1:6])
sys.path.insert(0, str(repo)); sys.path.insert(0, str(Path(__file__).resolve().parent))
import tone_relay.retouch as retouch
retouch.ASSETS = assets
from lr_render import PHOTOS
from tone_relay.imaging import load_photo
from tone_relay.lens_analysis import analyze
from tone_relay.lens_blur import LensBlur
from tone_relay.model_store import DEPTH_FP32, SUBJECT, configure_store
configure_store(models)
base = LensBlur(enabled=True, mode='subject', auto_focus=2, subject_select=4,
                depth_model=DEPTH_FP32.version, subject_model=SUBJECT.version)
extra = json.loads((work / 'extra_photos.json').read_text())
eq = json.loads((work / 'eq.json').read_text())
amounts = {**json.loads((work / 'sel2_seen_amounts.json').read_text()), **json.loads((work / 'sel2_fresh_amounts.json').read_text())}
jobs = [(pid, root / '原檔' / PHOTOS[pid][0], 'tr-sel4', float(eq[pid]['eq'])) for pid in PHOTOS if pid == 'DSCF0376']
jobs += [(pid, Path(extra[pid]['path']), 'full-sel4', float(a)) for pid, a in amounts.items() if pid == 'DSC05518']
for pid, source, name, amount in jobs:
    out = work / pid / f'{name}.jpg'
    if out.is_file():
        continue
    image = load_photo(source).image
    s = replace(base, amount=amount)
    maps = analyze(image, s, cache={}, gpu=False)
    Image.fromarray((maps.render(image, s) >> 8).astype(np.uint8)).save(out, quality=95, subsampling=0)
    print(pid, name, amount, 'done', flush=True)
