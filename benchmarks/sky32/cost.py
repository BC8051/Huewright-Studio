"""Time and memory of an export with and without another sky, and of the window's renders.

    python benchmarks/sky32/cost.py PHOTO SKY.jpg [--models FOLDER] [--megapixels 24 40]

Each measurement runs in a process of its own (the peak of a process never falls)."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def peak():
    text = Path('/proc/self/status').read_text()
    return int(next(line for line in text.splitlines() if line.startswith('VmHWM')).split()[1]) // 1024


def once(photo, sky_file, models, mode):
    from dataclasses import replace
    from tone_relay import model_store, sky_store
    from tone_relay.color import build_cube
    from tone_relay.edit_state import EditSettings
    from tone_relay.exports import Formats, export_photo
    from tone_relay.film import Film
    from tone_relay.imaging import Optics, load_photo
    from tone_relay.preview import PreviewRenderer
    from tone_relay.retouch import Retouch
    model_store.configure_store(models)
    edit = sky_store.add(sky_file).edit() if mode != 'plain' else None
    optics = Optics(vignette=.2, **({'sky': edit} if edit else {}))
    if mode != 'window':
        with TemporaryDirectory() as folder:
            began = perf_counter()
            export_photo(photo, folder, 'a', Formats(jpeg=True), build_cube(), optics, state=EditSettings(optics=optics), render_workers=2)
            return {'export s': round(perf_counter() - began, 1), 'peak MB': peak()}
    preview = load_photo(photo, 1560)
    colour = (None, .65, .85, .4, EditSettings().grade, None, ())
    render = lambda r, image, o, **k: r.render(image, colour, o, Retouch(), (), None, Film(), frame_shape=preview.size[::-1], **k)   # noqa: E731
    times = {}

    def timed(name, call):
        began = perf_counter()
        result = call()
        times[name] = round(perf_counter() - began, 2)
        return result
    settled = PreviewRenderer(scopes=False)
    first = timed('first preview s', lambda: render(settled, preview.image, optics))
    timed('preview, another slider s', lambda: render(settled, preview.image, replace(optics, vignette=.3)))
    timed('preview, a sky slider s', lambda: render(settled, preview.image, replace(optics, sky=replace(edit, height=.2))))
    live = PreviewRenderer(live=True)
    for i in range(4):
        timed(f'drag of a sky slider, step {i + 1} s', lambda: render(live, preview.image, replace(optics, sky=replace(edit, height=.1 * i)),
                                                                     cached_ai=first[4], base=settled.base, workers=2))
    for i in range(2):
        timed(f'drag of another slider, step {i + 1} s', lambda: render(live, preview.image, replace(optics, vignette=.1 * i),
                                                                       cached_ai=first[4], base=settled.base, workers=2))
    full = load_photo(photo).image
    before = peak()
    timed('100 % view s', lambda: render(PreviewRenderer(scopes=False), full, optics, origin=preview.image))
    return {**times, 'peak MB before the 100 % view': before, 'peak MB': peak()}


def main():
    ask = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ask.add_argument('photo'), ask.add_argument('sky')
    ask.add_argument('--models', default=str(ROOT / 'models')), ask.add_argument('--megapixels', type=float, nargs='*', default=[24, 40])
    ask.add_argument('--once')
    given = ask.parse_args()
    if given.once:
        print(json.dumps(once(given.photo, given.sky, given.models, given.once)))
        return
    import cv2
    image = cv2.imread(given.photo)
    with TemporaryDirectory() as folder:
        for size in given.megapixels:
            k = (size * 1e6 / (image.shape[0] * image.shape[1])) ** .5
            path = str(Path(folder) / f'{size:.0f}.jpg')
            cv2.imwrite(path, cv2.resize(image, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC), [1, 95])
            for mode in ('plain', 'sky', 'window'):
                done = subprocess.run([sys.executable, __file__, path, given.sky, '--models', given.models, '--once', mode],
                                      capture_output=True, text=True)
                print(f'{size:.0f} MP {mode}:', done.stdout.strip() or done.stderr[-800:], flush=True)


if __name__ == '__main__':
    main()
