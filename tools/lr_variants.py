"""Edge/transition round: screening renders at 2048 px (private photos; outputs stay in WORK).

    python lr_variants.py REPO ROOT MODELS ASSETS WORK [photos] [variants]

Each variant uses v2 focus at the Lightroom-matched Amount (WORK/eq.json). Files: WORK/<id>/s2k-<variant>.jpg,
plus s2k-original.jpg at the same size (the metrics compare against it).
"""
import json
import sys
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

VARIANTS = {
    'eq': {},
    'alpha': {'alpha': True},
    't30': {'transition': .3},
    't50': {'transition': .5},
    'alpha_t30': {'alpha': True, 'transition': .3},
    'alpha_t50': {'alpha': True, 'transition': .5},
    'f2': {'falloff': 2},
    'f2p45': {'falloff': 2, 'protect': (.05, .45)},
    'f2p35': {'falloff': 2, 'protect': (.02, .35)},
    'f2p25': {'falloff': 2, 'protect': (.0, .25)},
    'f2s35': {'falloff': 2, 'protect': (.02, .35), 'solid': True},
    'f2s45': {'falloff': 2, 'protect': (.05, .45), 'solid': True},
    'new': {'falloff': 2, 'protect': (.02, .35), 'solid': True},     # product constants, same as f2s35
    'newm': {'falloff': 2, 'protect': (.02, .35), 'solid': True, 'matched': True},   # strength matched to eq
    'sel': {'select': 2},   # candidate 1 (rendered before edge protection existed; file kept)
    'sel2': {'select': 2},  # candidate 2 = product code with edge protection
    'sel3': {'select': 3},  # round 2 candidate 3 (thin pruning + interval from core)
    'sel4': {'select': 4},  # round 3 candidate 4 (pruning for the interval estimate only)
    'hair2': {'select': 2, 'hair': 2},  # hair round: tighter protection window
}

if __name__ == '__main__':
    repo, root, models, assets, work = (Path(p) for p in sys.argv[1:6])
    only = sys.argv[6].split(',') if len(sys.argv) > 6 and sys.argv[6] else None
    which = sys.argv[7].split(',') if len(sys.argv) > 7 and sys.argv[7] else list(VARIANTS)
    sys.path.insert(0, str(repo))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import tone_relay.retouch as retouch
    retouch.ASSETS = assets
    from lr_render import PHOTOS
    from tone_relay.imaging import load_photo, resize_photo
    from tone_relay.lens_analysis import analyze
    from tone_relay.lens_blur import LensBlur
    from tone_relay.model_store import DEPTH_FP32, MODNET, SUBJECT, configure_store
    configure_store(models)
    eq = json.loads((work / 'eq.json').read_text())
    extra = json.loads((work / 'extra_photos.json').read_text()) if (work / 'extra_photos.json').is_file() else {}
    photos = {pid: v[0] for pid, v in PHOTOS.items()}
    photos.update({pid: v['file'] for pid, v in extra.items()})
    for pid, original in photos.items():
        if only and pid not in only:
            continue
        folder = work / pid
        folder.mkdir(parents=True, exist_ok=True)
        source = root / '原檔' / original if pid in PHOTOS else Path(extra[pid]['path'])
        image = resize_photo(load_photo(source).image, 2048)
        if not (folder / 's2k-original.jpg').is_file():
            Image.fromarray((image >> 8).astype(np.uint8)).save(folder / 's2k-original.jpg', quality=95, subsampling=0)
        amount = eq.get(pid, {}).get('eq', extra.get(pid, {}).get('amount', .5))
        base = LensBlur(enabled=True, amount=float(amount), mode='subject', auto_focus=2,
                        depth_model=DEPTH_FP32.version, subject_model=SUBJECT.version)
        caches = {}
        for name in which:
            path = folder / f's2k-{name}.jpg'
            if path.is_file():
                continue
            spec = VARIANTS[name]
            if spec.get('matched'):
                base_amount = json.loads((work / 'val_matched.json').read_text())[pid]
            else:
                base_amount = base.amount
            s = replace(base, amount=base_amount, transition=spec.get('transition', 0.), falloff=spec.get('falloff', 1),
                        subject_select=spec.get('select', 1), hair=spec.get('hair', 1), alpha_model=MODNET.version if spec.get('alpha') else '')
            cache = caches.setdefault(bool(spec.get('alpha')), {})
            maps = analyze(image, s, cache=cache, gpu=False)
            if spec.get('alpha') and not (folder / 'alpha.npy').is_file() and maps.alpha is not None:
                np.save(folder / 'alpha.npy', maps.alpha)
            if not (folder / 's2k-planes.npz').is_file():
                np.savez(folder / 's2k-planes.npz', depth=maps.depth, subject=maps.subject,
                         faces=np.array(maps.faces, np.float32).reshape(-1, 4))
            import tone_relay.lens_blur as lens_blur_module
            lens_blur_module.MATTE_PROTECT = spec.get('protect', (.15, .65))
            lens_blur_module.SUBJECT_SOLID = bool(spec.get('solid'))
            out = maps.render(image, s)
            Image.fromarray((out >> 8).astype(np.uint8)).save(path, quality=95, subsampling=0)
            print(pid, name, 'done', flush=True)
