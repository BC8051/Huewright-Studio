"""Is every piece of 場景特效 at the same place in the preview, the 100 % view and the file?

    python benchmarks/scene_effects32_places.py PHOTO... [--models FOLDER]

Each photo with each kind goes through `PreviewRenderer` and `export_photo` (one was never opened). Pieces that touch no other are
looked for in the preview and in the file by what they changed: how many are seen in one and not in the other, and how far apart
the middles of the change are, in px of the preview."""
import argparse
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np                                                                              # noqa: E402
import tifffile                                                                                 # noqa: E402
from tone_relay import light_scene, model_store, scene_effects as fx                            # noqa: E402
from tone_relay.color import build_cube                                                         # noqa: E402
from tone_relay.edit_state import EditSettings                                                  # noqa: E402
from tone_relay.exports import Formats, export_photo                                            # noqa: E402
from tone_relay.film import Film                                                                # noqa: E402
from tone_relay.imaging import Optics, load_photo                                               # noqa: E402
from tone_relay.preview import PreviewRenderer                                                  # noqa: E402
from tone_relay.retouch import Retouch                                                          # noqa: E402

COLOUR = (None, .65, .85, .4, EditSettings().grade, None, ())


def seen(change, plan, alone):
    """(x, y, strength) of what each piece `alone` changed, in fractions of the frame; None where it is not seen."""
    h, w = change.shape
    painter = fx.Painter(plan, (h, w), fx.Light(np.full((8, 8, 3), 30000, np.uint16)))
    found = {}
    for i in alone:
        (hx, hy), x, y = painter.half[i], painter.cx[i], painter.cy[i]
        x0, x1, y0, y1 = max(0, int(x - hx)), min(w, int(x + hx) + 2), max(0, int(y - hy)), min(h, int(y + hy) + 2)
        if x0 >= x1 or y0 >= y1:
            continue                            # (in the margin, outside the photo)
        part = change[y0:y1, x0:x1]
        if part.max() > 4:
            ys, xs = np.mgrid[y0:y1, x0:x1]
            found[i] = ((xs + .5) * part).sum() / part.sum() / w, ((ys + .5) * part).sum() / part.sum() / h
    return found


def main():
    ask = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ask.add_argument('photos', nargs='+'), ask.add_argument('--models', default=str(ROOT / 'models'))
    given = ask.parse_args()
    model_store.configure_store(given.models)
    for path in given.photos:
        preview, full = load_photo(path, 1560), load_photo(path).image
        shape = preview.size[::-1]
        for kind in fx.KINDS:
            optics = Optics(scene_effects=fx.start(kind))

            def render(image, **options):
                return PreviewRenderer(scopes=False, keep_going=True).render(image, COLOUR, optics, Retouch(), (), None, Film(),
                                                                             frame_shape=shape, **options)
            small, _, _, _, mattes = render(preview.image)
            view = render(full, origin=preview.image)[0]
            files = []
            for held in (preview.image, None):
                if held is None:
                    light_scene.forget()
                with TemporaryDirectory() as folder:
                    files.append(tifffile.imread(export_photo(path, folder, 'a', Formats(tiff=True), build_cube(), optics,
                                                              state=EditSettings(optics=optics), light_frame=held)[0]))
            plan, h, w = mattes['_effects'], *preview.image.shape[:2]
            changes = [np.abs(a.astype(np.int32) - b).max(-1).astype(np.float32) / 257 for a, b in ((small, preview.image), (files[0], full))]
            if kind == 'rain':              # (its haze is everywhere: only what stands out from it)
                import cv2
                changes = [np.abs(c - cv2.blur(c, (31 * len(c) // h | 1,) * 2)) for c in changes]
            painter = fx.Painter(plan, (h, w), fx.Light(preview.image))
            x, y, half = painter.cx, painter.cy, painter.half + 1
            near = np.abs(x[:, None] - x) < half[:, None, 0] + half[None, :, 0]
            near &= np.abs(y[:, None] - y) < half[:, None, 1] + half[None, :, 1]
            alone = np.nonzero(near.sum(1) == 1)[0]
            first, second = (seen(change, plan, alone) for change in changes)
            both = first.keys() & second.keys()
            apart = np.array([np.hypot((first[i][0] - second[i][0]) * w, (first[i][1] - second[i][1]) * h) for i in both] or [0.])
            print(f'{Path(path).name:16} {kind:7} pieces {len(plan.pieces):5}  alone {len(alone):4}  seen in both {len(both):4}  only preview '
                  f'{len(first.keys() - both):3}  only file {len(second.keys() - both):3}  apart px: median {np.median(apart):.2f} '
                  f'99 % {np.quantile(apart, .99):.2f}  view=file {np.array_equal(view, files[0])}  unopened=file '
                  f'{np.array_equal(files[1], files[0])}', flush=True)


if __name__ == '__main__':
    main()
