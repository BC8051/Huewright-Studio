"""Task B step 1: re-render ToneRelay from the owner's originals (private; outputs stay in WORK).

For each of the 10 photos: analysis once (same models as the owner's catalog), then full-size renders
  v1      2.4.0 automatic subject focus, Amount .50 (owner's default)
  v2      auto_focus 2, Amount .50
  manual  the owner's catalog settings
  eqN     automatic v1 at the Amount that matches Lightroom's blur strength (written later by lr_metrics)
Outputs: 8-bit sRGB JPEG q95 at full size (like the Lightroom exports) + planes for the metrics.
Resumable: existing files are skipped.
"""
import json
import sys
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
from PIL import Image


PHOTOS = {  # id: (original, Lightroom export, owner's manual interval or None)
    'DSC01498': ('DSC01498.jpg', 'DSC01498.jpg', (0.349, 0.682)),
    'DSCF0011': ('DSCF0011.HIF', 'DSCF0011.jpg', None),
    'DSCF0013-bunny': ('DSCF0013.HIF', 'DSCF0013.jpg', None),
    'DSCF0013-fountain': ('DSCF0013.jpg', 'DSCF0013-2.jpg', (0.45, 1.0)),
    'DSCF0018': ('DSCF0018.HIF', 'DSCF0018.jpg', None),
    'DSCF0043': ('DSCF0043.jpg', 'DSCF0043.jpg', (0.475, 1.0)),
    'DSCF0047': ('DSCF0047.jpg', 'DSCF0047.jpg', None),
    'DSCF0349': ('DSCF0349.HIF', 'DSCF0349.jpg', (0.417, 1.0)),
    'DSCF0359': ('DSCF0359.HIF', 'DSCF0359.jpg', (0.466, 1.0)),
    'DSCF0376': ('DSCF0376.jpg', 'DSCF0376.jpg', (0.645, 1.0)),
}


def save_jpeg(path, image16):
    Image.fromarray((image16 >> 8).astype(np.uint8)).save(path, quality=95, subsampling=0)


if __name__ == '__main__':
    repo, root, models, assets, work = (Path(p) for p in sys.argv[1:6])
    only = sys.argv[6].split(',') if len(sys.argv) > 6 and sys.argv[6] else None
    amounts = json.loads(sys.argv[7]) if len(sys.argv) > 7 else {}
    sys.path.insert(0, str(repo))
    import tone_relay.retouch as retouch
    retouch.ASSETS = assets
    from tone_relay.imaging import load_photo
    from tone_relay.lens_analysis import analyze
    from tone_relay.lens_blur import LensBlur, focus_range
    from tone_relay.model_store import DEPTH_FP32, SUBJECT, configure_store
    configure_store(models)
    base = LensBlur(enabled=True, amount=.5, mode='subject', depth_model=DEPTH_FP32.version,
                    subject_model=SUBJECT.version)
    for pid, (original, _, manual) in PHOTOS.items():
        if only and pid not in only:
            continue
        folder = work / pid
        folder.mkdir(parents=True, exist_ok=True)
        image = load_photo(root / '原檔' / original).image
        if not (folder / 'original.jpg').is_file():
            save_jpeg(folder / 'original.jpg', image)
        maps = analyze(image, base, cache={}, gpu=False)
        np.savez(folder / 'planes.npz', depth=maps.depth, subject=maps.subject,
                 faces=np.array(maps.faces, np.float32).reshape(-1, 4))
        variants = {'v1': base, 'v2': replace(base, auto_focus=2)}
        if manual:
            variants['manual'] = replace(base, mode='manual', low=manual[0], high=manual[1])
        else:
            variants['manual'] = base          # the owner kept automatic focus on this photo
        for key, value in amounts.get(pid, {}).items():
            variants[key] = replace(base, amount=float(value), auto_focus=2)   # v2 focus at a matched Amount
        info = {}
        for name, settings in variants.items():
            path = folder / f'tr-{name}.jpg'
            info[name] = dict(amount=settings.amount, mode=settings.mode, auto_focus=settings.auto_focus,
                              interval=[round(v, 4) for v in focus_range(maps.depth, settings, maps.subject, maps.faces)])
            if path.is_file():
                continue
            save_jpeg(path, maps.render(image, settings))
            print(pid, name, 'done', flush=True)
        previous = json.loads((folder / 'renders.json').read_text()) if (folder / 'renders.json').is_file() else {}
        previous.update(info)
        (folder / 'renders.json').write_text(json.dumps(previous, indent=1))
