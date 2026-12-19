"""Precompute analysis planes on a fixed random subset of P3M-500-NP (public, MIT; kept in the workspace only).
For each image: DA V2 depth (relative), raw BiRefNet Lite probability, raw U2Net-P probability, YuNet faces,
and the ground-truth alpha, all at the analysis resolution. Subset: 200 images, random.Random(20261219).
usage: p3m_planes.py REPO MODELS ASSETS P3M_DIR OUT_DIR [rest]
"rest" (round 3): the 300 images not in round 2's subset, listed in OUT_DIR/rest.txt.
"""
import random
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

repo, models, assets, p3m, out = (Path(p) for p in sys.argv[1:6])
sys.path.insert(0, str(repo))
import tone_relay.retouch as retouch  # noqa: E402
retouch.ASSETS = assets
from tone_relay.lens_analysis import analyze  # noqa: E402
from tone_relay.lens_blur import LensBlur  # noqa: E402
from tone_relay.model_store import BIREFNET, DEPTH_FP32, SUBJECT, configure_store  # noqa: E402

configure_store(models)
names = sorted(p.stem for p in (p3m / 'image').glob('*.jpg'))
subset = sorted(random.Random(20261219).sample(names, 200))
out.mkdir(parents=True, exist_ok=True)
(out / 'subset.txt').write_text('\n'.join(subset) + '\n')
if len(sys.argv) > 6 and sys.argv[6] == 'rest':
    subset = sorted(set(names) - set(subset))
    (out / 'rest.txt').write_text('\n'.join(subset) + '\n')
for name in subset:
    target = out / f'{name}.npz'
    if target.is_file():
        continue
    with Image.open(p3m / 'image' / f'{name}.jpg') as im:
        rgb = np.asarray(im.convert('RGB'))
    image = rgb.astype(np.uint16) * 257
    cache = {}
    planes = {}
    for key, model in (('birefnet', BIREFNET.version), ('u2', SUBJECT.version)):
        s = LensBlur(enabled=True, mode='subject', auto_focus=2, depth_model=DEPTH_FP32.version, subject_model=model)
        maps = analyze(image, s, cache=cache, gpu=False)
        planes[key] = np.asarray(maps.subject, np.float16)
    planes['depth'] = np.asarray(maps.depth, np.float16)
    planes['faces'] = np.asarray(maps.faces, np.float32).reshape(-1, 4)
    with Image.open(p3m / 'mask' / f'{name}.png') as im:
        gt = np.asarray(im.convert('L'), np.float32) / 255
    planes['gt'] = cv2.resize(gt, planes['depth'].shape[::-1], interpolation=cv2.INTER_AREA).astype(np.float16)
    planes['shape'] = np.array(rgb.shape[:2])
    np.savez_compressed(target, **planes)
    print(name, rgb.shape, flush=True)
