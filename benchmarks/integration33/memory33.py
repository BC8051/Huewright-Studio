"""Memory and time of the new selections.

    PYTHONPATH=. python benchmarks/integration33/memory33.py row <store> <photo with persons> [how many=30]
    PYTHONPATH=. python benchmarks/integration33/memory33.py large <store> <photo with persons> [megapixels=40]

row:   photo after photo as a user goes through a folder with the mask page open: the persons are looked for (no cache of the
       caller: the module keeps the last three), one person's selection is made, an object is selected (its embedding is kept in
       the photo's own cache, which is dropped with the photo). The memory of the process after each: does it stay where it is?
large: a frame of 40 MP. At once, on three threads: the search for persons on the preview's frame (the mask page), the settled
       preview with a person's, an object's and a scene selection, and the same selections on the whole frame (a file being
       written). Time of each and the peak of the process."""
import gc
import os
from pathlib import Path
import resource
import sys
from threading import Thread
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2                                                                  # noqa: E402
import numpy as np                                                          # noqa: E402

from tone_relay import ai_masks, model_store, object_select, people_select  # noqa: E402
from tone_relay.color import Color                                         # noqa: E402
from tone_relay.color_gpu import accelerator                                # noqa: E402
from tone_relay.retouch import Retouch                                      # noqa: E402
from tone_relay.imaging import LightMask, Optics, load_photo                # noqa: E402
from tone_relay.preview import PreviewRenderer                              # noqa: E402


def now():
    with open('/proc/self/statm') as file:
        return int(file.read().split()[1]) * os.sysconf('SC_PAGE_SIZE') / 2 ** 20


def peak():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def row(store, photo, count=30):
    model_store.configure_store(store)
    frame = load_photo(photo, 1560).image
    h, w = frame.shape[:2]
    print(f'start {now():.0f} MB', flush=True)
    seen = []
    for index in range(int(count)):
        shift = 3 * index                                           # (another frame each time: moved, and lighter or darker)
        other = np.ascontiguousarray(np.clip(np.roll(frame, shift, 1).astype(np.float32) * (.8 + .4 * (index % 5) / 4), 0, 65535).astype(np.uint16))
        began = time.time()
        persons = people_select.persons(other)
        if persons:
            people_select.matte(other, None, persons[0])
            people_select.matte(other, None, persons[-1], ('hair', 'clothes'))
        cache = {}
        if object_select.available():
            ai_masks.resolve_ai_mattes(other, (LightMask(object_select.box_kind((.1, .2), (.5, .9)), (.5, .5), (.75, .5)),), cache, gpu=False)
        del cache, other
        gc.collect()
        seen.append(now())
        print(f'{index:3} {len(persons)} persons {time.time() - began:5.1f} s  now {seen[-1]:6.0f} MB  peak {peak():6.0f} MB  kept frames {len(people_select._RECENT)}', flush=True)
    print(f'photos 5 to 10: {np.mean(seen[5:10]):.0f} MB; the last five: {np.mean(seen[-5:]):.0f} MB; peak {peak():.0f} MB')


def large(store, photo, megapixels=40):
    accelerator.set_enabled(False)
    model_store.configure_store(store)
    small = load_photo(photo).image
    h, w = small.shape[:2]
    scale = (float(megapixels) * 1e6 / (h * w)) ** .5
    native = cv2.resize(small, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_CUBIC)
    preview = cv2.resize(native, (1560, round(1560 * native.shape[0] / native.shape[1])), interpolation=cv2.INTER_AREA)
    persons = people_select.persons(preview, known={})
    place = persons[0].place if persons else (.3, .45)
    masks = (LightMask(people_select.kind_of(place), (.5, .5), (.75, .5), exposure=.5), LightMask('sky', (.5, .5), (.75, .5), exposure=-.5),
             *((LightMask(object_select.box_kind((.1, .2), (.5, .9)), (.5, .5), (.75, .5), exposure=.3),) if object_select.available() else ()))
    ai_masks.clear_model_sessions()
    people_select._RECENT.clear()
    gc.collect()
    print(f'{native.shape[1]} x {native.shape[0]} px, {len(persons)} persons; before {now():.0f} MB', flush=True)
    took, failed = {}, {}

    def timed(name, work):
        began = time.time()
        try:
            work()
        except Exception as error:      # noqa: BLE001
            failed[name] = f'{type(error).__name__} {error}'
        took[name] = time.time() - began
    optics = Optics(masks=masks)
    jobs = [Thread(target=timed, args=('the page looks for persons and selects one', lambda: people_select.matte(preview, None, people_select.persons(preview)[0]))),
            Thread(target=timed, args=('the settled preview', lambda: PreviewRenderer(keep_going=True, scopes=False).render(
                preview, (None, 1., 1., 0., Color(), None, ()), optics, Retouch(), (), None, None, frame_shape=native.shape[:2]))),
            Thread(target=timed, args=('the selections of the whole frame (a file)', lambda: ai_masks.resolve_ai_mattes(native, masks, {}, gpu=False, require_active=True)))]
    began = time.time()
    for job in jobs:
        job.start()
    for job in jobs:
        job.join()
    print({name: f'{seconds:.1f} s' for name, seconds in took.items()}, f'all {time.time() - began:.1f} s', 'failed:', failed, f'peak {peak():.0f} MB, after {now():.0f} MB')


if __name__ == '__main__':
    {'row': row, 'large': large}[sys.argv[1]](*sys.argv[2:])
