"""Time and memory of 場景特效 (scene_effects.py): the drawing alone, on a photo enlarged to a size, one process each.

    python benchmarks/scene_effects32_cost.py PHOTO [--models FOLDER] [--megapixels 1.6 24 40]"""
import argparse
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def peak():
    return int(next(line for line in Path('/proc/self/status').read_text().splitlines() if line.startswith('VmHWM')).split()[1]) // 1024


def once(path, models, mode, kind, amount):
    from tone_relay import model_store, scene_effects as fx
    from tone_relay.color import build_cube
    from tone_relay.edit_state import EditSettings
    from tone_relay.exports import Formats, export_photo
    from tone_relay.imaging import Optics, load_photo
    model_store.configure_store(models)
    edit = replace(fx.start(kind), amount=amount) if kind != 'none' else fx.EffectEdit()
    if mode == 'export':
        optics = Optics(vignette=.2, scene_effects=edit)
        with TemporaryDirectory() as folder:
            began = perf_counter()
            export_photo(path, folder, 'a', Formats(jpeg=True), build_cube(), optics, state=EditSettings(optics=optics), render_workers=2)
            return {'export s': round(perf_counter() - began, 1), 'peak MB': peak()}
    image = load_photo(path, 1560).image
    began = perf_counter()
    scene = fx.look(image)
    times = {'finding s': round(perf_counter() - began, 1)}
    fx._petal_forms()
    steps = []
    for i in range(5):                          # a drag of 方向, then of another slider
        began = perf_counter()
        plan = fx.Plan(scene, replace(edit, angle=5. * i))
        plan.lay(image)
        steps.append(round(perf_counter() - began, 3))
    began = perf_counter()
    plan.lay(image.copy())
    return {**times, 'pieces': len(plan.pieces), 'a step s': sorted(steps)[2], 'kept layer s': round(perf_counter() - began, 3)}


def main():
    ask = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ask.add_argument('photo'), ask.add_argument('--models', default=str(ROOT / 'models'))
    ask.add_argument('--megapixels', type=float, nargs='*', default=[24, 40]), ask.add_argument('--once', nargs=3)
    given = ask.parse_args()
    if given.once:
        print(json.dumps(once(given.photo, given.models, given.once[0], given.once[1], float(given.once[2]))))
        return
    import cv2
    import numpy as np

    def run(path, *what):
        done = subprocess.run([sys.executable, __file__, path, '--models', given.models, '--once', *what], capture_output=True, text=True)
        return done.stdout.strip() or done.stderr[-600:]
    for kind in ('petals', 'snow', 'sparks', 'rain'):
        for amount in ('.5', '1'):
            print('preview', kind, amount, run(given.photo, 'preview', kind, amount), flush=True)
    image = cv2.imdecode(np.fromfile(given.photo, np.uint8), cv2.IMREAD_COLOR)
    with TemporaryDirectory() as folder:
        for size in given.megapixels:
            k = (size * 1e6 / (image.shape[0] * image.shape[1])) ** .5
            path = str(Path(folder) / f'{size:.0f}.jpg')
            cv2.imwrite(path, cv2.resize(image, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC), [1, 95])
            for kind in ('none', 'petals', 'snow', 'sparks', 'rain'):
                print(f'{size:.0f} MP', kind, run(path, 'export', kind, '1'), flush=True)


if __name__ == '__main__':
    main()
