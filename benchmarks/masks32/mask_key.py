"""How long the window stands still when B is pressed on a photo with many masks (3.2, 1-5), and what is shown then.

    python benchmarks/masks32/mask_key.py <tree> <out.json> [--photo FILE] [--masks 10] [--times 15]

Without --photo: a made picture of 24 million pixels (6000 x 4000, the same everywhere). It gets `--masks` masks:
gradients, ellipses, painted ones and, where the models are, AI selections, several with components and softened edges.
Then, as often as asked, B with a mask chosen that is not a brush (makes a new one), B again (takes the brush up again),
and undo. Measured is the time in the key's own command, and the time until the events after it are done, too (what the
user sees as a stop); the workers rest before every press. Each state's overlay is kept as a digest: run it with two
trees and compare `shown` of the two files.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic, perf_counter, sleep

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


def picture(path):
    import numpy as np
    from PIL import Image
    y, x = np.mgrid[0:4000, 0:6000].astype(np.float32)
    waves = np.sin(x / 97) * np.cos(y / 131)
    rgb = np.stack([96 + 60 * waves + x / 100, 110 + 50 * np.sin((x + y) / 211), 130 - y / 60 + 40 * waves], -1)
    Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).save(path, quality=92)


def masks(count, kinds):
    """`count` masks as somebody makes them: of every kind there is, in turn, every third with components."""
    from tone_relay.imaging import LightMask, MaskPart
    strokes = tuple((.03 + .01 * n, n % 4 == 3,
                     tuple((round(.1 + .08 * n + .02 * k, 5), round(.2 + .03 * k, 5)) for k in range(18)))
                    for n in range(8))
    made = []
    for n in range(count):
        kind = kinds[n % len(kinds)]
        x, y = .15 + .07 * n, .8 - .06 * n
        parts = ()
        if n % 3 == 1:
            parts = (MaskPart('linear', 'subtract', (.1, .1), (.6, .7), feather=.6),
                     MaskPart('brush', 'add', strokes=strokes[:3], feather=.5))
        elif n % 3 == 2 and 'subject' in kinds:
            parts = (MaskPart('subject', 'intersect', feather=.2),)
        made.append(LightMask(kind, (x, y), (min(x + .3, .95), max(y - .25, .05)), exposure=.3 - .05 * n, feather=.3 + .05 * n,
                              inverted=n % 4 == 1, strokes=strokes if kind == 'brush' else (), parts=parts))
    return tuple(made)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('tree')
    parser.add_argument('out')
    parser.add_argument('--photo')
    parser.add_argument('--masks', type=int, default=10)
    parser.add_argument('--times', type=int, default=15)
    options = parser.parse_args()
    sys.path.insert(0, str(Path(options.tree).resolve()))
    import tone_relay
    assert Path(tone_relay.__file__).resolve().is_relative_to(Path(options.tree).resolve()), tone_relay.__file__
    from dataclasses import replace
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from tone_relay import ai_masks, desktop
    from tone_relay.widgets import STYLE
    from tone_relay.workspace import WORKSPACE_MODE_STYLE
    from tone_relay.workspace_style import WORKSPACE_STYLE
    app = QApplication.instance() or QApplication([])
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE + WORKSPACE_STYLE + WORKSPACE_MODE_STYLE)

    calls, plain = [0], desktop.LightMask.coverage

    def counted(self, *arguments, **named):
        calls[0] += 1
        return plain(self, *arguments, **named)
    desktop.LightMask.coverage = counted

    def wait(ready, limit=900):
        end = monotonic() + limit
        while not ready():
            if monotonic() > end:
                raise SystemExit('nothing came of it')
            app.processEvents()
            sleep(.003)

    with TemporaryDirectory(ignore_cleanup_errors=True) as name:
        folder = Path(name)
        photo = Path(options.photo) if options.photo else folder / 'made.jpg'
        if not options.photo:
            picture(photo)
        w = desktop.MainWindow(settings=QSettings(str(folder / 'p.ini'), QSettings.Format.IniFormat), data_dir=folder / 'data')
        w._alert = lambda *said: print('ALERT', *said)
        w.resize(1600, 1000)
        w.show()

        def rest():
            wait(lambda: w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                 and not w.preview_running and w.last_preview == w.preview_revision and not w.jobs)

        def shown():
            image = w.canvas.grade_overlay.toImage()
            outline = w.canvas.light_outline
            return [None if image.isNull() else sha256(bytes(image.constBits())).hexdigest()[:20],
                    [image.width(), image.height()],
                    None if outline is None else [outline.kind, list(outline.start), list(outline.end)],
                    w.light_picker.currentRow(), w.light_picker.count(), w.light_status.text(), w.canvas.brush]
        w.add_files([str(photo)])
        rest()
        kinds = ['linear', 'radial', 'brush']
        small = w.current.photo.image[::4, ::4].copy()
        for kind in ('subject', 'sky'):                 # (some need a model that is fetched on request)
            try:
                ai_masks.resolve_ai_mattes(small, (desktop.LightMask(kind, (0., 0.), (1., 1.)),), require_active=True, gpu=False)
                kinds.append(kind)
            except (ValueError, OSError):
                pass
        w._open_fine('mask')
        w._change_photo('masks', optics=replace(w.current.optics, masks=masks(options.masks, kinds)))
        w._sync()
        w._queue_preview(1)
        rest()
        w.show_light_range.setChecked(True)
        times = {name: [[], [], []] for name in ('new', 'again', 'undo')}
        seen = []

        def press(name, command):
            rest()
            calls[0], began = 0, perf_counter()
            command()
            own = perf_counter() - began
            app.processEvents()
            for kept, value in zip(times[name], (own * 1000, (perf_counter() - began) * 1000, calls[0])):
                kept.append(value)
            state = shown()
            rest()
            seen.append([name, state, shown()])
        for turn in range(options.times + 1):               # (the first is not counted: caches, the first paint)
            w.light_picker.setCurrentRow([0, 1, 3 % options.masks][turn % 3])
            press('new', w._mask_brush)
            press('again', w._mask_brush)
            press('undo', w._undo)
        result = {'photo': [*w.current.photo.image.shape[:2]], 'kinds': kinds, 'masks': options.masks, 'shown': seen,
                  'ms': {}}
        for name, (own, whole, count) in times.items():
            own, whole, count = own[1:], whole[1:], count[1:]
            result['ms'][name] = {'command': round(median(own), 1), 'with_events': round(median(whole), 1),
                                  'most': round(max(whole), 1), 'coverages': median(count), 'presses': len(own)}
            print(f"{name:6} command {median(own):6.1f} ms, with the events after it {median(whole):6.1f} (most {max(whole):.1f}), "
                  f'{median(count):.0f} coverages, {len(own)} presses')
        Path(options.out).write_text(json.dumps(result, indent=1), encoding='utf-8')
        w.close()
        wait(lambda: w.closed, 60)


if __name__ == '__main__':
    main()
