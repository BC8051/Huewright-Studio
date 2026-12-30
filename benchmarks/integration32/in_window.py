"""The random combinations of one_picture.py in the window itself: its view at 100 %, the file it exports, and the file made by a batch from
what the catalog gives back in another process's place, are one picture.

    python in_window.py <count> <seed> <photo...>"""
from dataclasses import replace
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[0] / 'edited32')]
import one_picture                      # noqa: E402
from older import CATALOG, Window       # noqa: E402

import cv2                              # noqa: E402
import numpy as np                      # noqa: E402
import tifffile                         # noqa: E402

from tone_relay import sky_store        # noqa: E402
from tone_relay.batch import process_batch      # noqa: E402
from tone_relay.color_gpu import accelerator    # noqa: E402
from tone_relay.edit_state import EditSettings, EditStore       # noqa: E402
from tone_relay.exports import Formats          # noqa: E402
from tone_relay.imaging import load_photo       # noqa: E402
from tone_relay.look_thumbnail import shown     # noqa: E402
from tone_relay.retouch import analyze          # noqa: E402


def main(count, seed, *photos):
    one_picture.stand_ins()
    accelerator.set_enabled(False)
    faults = 0
    with TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        root = Path(folder).resolve()
        (root / 'photos').mkdir()
        (root / 'data').mkdir()
        for photo in photos:
            shutil.copyfile(photo, root / 'photos' / Path(photo).name)
        window = Window(root)
        w = window.w
        w.background_looks = False
        cv2.imwrite(str(root / 'sky.png'), one_picture.new_sky()[..., ::-1])
        person = load_photo(one_picture.ROOT / 'tone_relay' / 'assets' / 'demo_source.jpg').image
        pictures = {'sky': sky_store.add(root / 'sky.png'), 'other': np.ascontiguousarray(person[..., [2, 0, 1]])}
        window.folder(root / 'photos')
        quiet = lambda: (w.current.photo is not None and not w.preview_running and w.last_preview == w.preview_revision     # noqa: E731
                         and not w.live_running and w.current not in w.detecting and w.decoded_right())
        w.decoded_right = lambda: w.current.decoded_options == (w.current.raw, w.current.negative)
        for index in range(int(count)):
            began = time.time()
            shot = window.show(w.photos[index % len(w.photos)])
            window.wait(quiet, 600)
            random = np.random.default_rng([int(seed), index])
            about, state = one_picture.settings_for(shot.file, shot.photo, analyze(shot.photo.image), random, pictures)
            state = replace(one_picture.stored(state, shot.file), raw=replace(state.raw, lens_settled=shot.raw.lens_settled))
            w._change_photo('test', **{name: value for name, value in state.changes().items() if name != 'lens_kept'})
            w._sync()
            window.idle()
            window.pump(.5)
            if shot.portrait.in_use:
                w._request_detection()
            window.wait(quiet, 600)
            w.canvas.actual_size()
            window.wait(lambda: w.canvas.detail_after is not None and w.detail_target is None and quiet() and w.detail_level == 'full', 600)
            full = shown(w.canvas.detail_after.pixels, shot.geometry, shot.crop)
            w.canvas.fit() if hasattr(w.canvas, 'fit') else None
            files = {}
            for name in ('window', 'catalog'):
                out = root / name
                shutil.rmtree(out, ignore_errors=True)
                out.mkdir()
                if name == 'window':
                    photo = w._snapshot(shot)
                else:
                    w._save_catalog()
                    window.idle()
                    read = EditStore(root / 'data' / CATALOG).read_many([shot.file])[shot.file]
                    photo = one_picture.batch_photo(shot.file, read)
                result, = process_batch([photo], None, destination=out, suffix='', formats=Formats(tiff=True))
                files[name] = tifffile.imread(result.outputs[0]) if result.outputs else np.zeros((1, 1, 3), np.uint16)
                if result.problems:
                    print('   ', name, result.problems)
            found = [(name, one_picture.apart(full, file)) for name, file in files.items() if not np.array_equal(full, file)]
            faults += bool(found)
            print(index, shot.title, *about, '|', found or 'one picture', f'{time.time() - began:.0f} s', flush=True)
            w._change_photo('back', **{name: value for name, value in EditSettings().changes().items() if name != 'lens_kept'})
            w._sync()
            window.idle()
        for text in dict.fromkeys(window.said):
            print('said:', text[:200])
        print(count, 'photos,', faults, 'with another picture')
        sys.stdout.flush()
        os._exit(0)


if __name__ == '__main__':
    main(*sys.argv[1:])
