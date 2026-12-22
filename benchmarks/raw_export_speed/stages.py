"""Where a RAW export spends its time (Studio 2.5, 2026-12-22).

Runs the product's own `export_photo` (JPEG, no edits) and times its stages by wrapping the functions it calls.
Nothing in the measured path is reimplemented. "unpack" is the decode time that is neither opening the file nor the
develop: LibRaw's decompression plus the white-balance lookup. "tone apply" and "other" are remainders as well.
Pixels are not compared here; `tests/test_raw_export_speed25.py` does that.

    python benchmarks/raw_export_speed/stages.py PHOTO.RAF --threads 1 2 --passes 3 1 --json out.json
    python benchmarks/raw_export_speed/stages.py PHOTO.RAF --batch 4 --workers 1 2

`--threads` is the OpenMP team size LibRaw gets (the application leaves it at the machine's default); on an
unpatched LibRaw an X-Trans develop still runs on one thread whatever is asked (`libraw_threads.deterministic`).
"""
from argparse import ArgumentParser
from contextlib import contextmanager
import json
import os
from pathlib import Path
import platform
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import numpy as np   # noqa: E402
import rawpy         # noqa: E402
from PIL import Image  # noqa: E402

from tone_relay import batch, exports, imaging, libraw_threads, raw_develop   # noqa: E402
from tone_relay.color import Color, build_cube   # noqa: E402
from tone_relay.edit_state import EditSettings   # noqa: E402
from tone_relay.imaging import Optics   # noqa: E402
from tone_relay.retouch import Retouch   # noqa: E402


class Stages:
    def __init__(self):
        self.seconds = {}
        self._lock = threading.Lock()

    def add(self, name, value):
        with self._lock:
            self.seconds[name] = self.seconds.get(name, 0.) + value

    def wrap(self, module, attribute, name):
        original = getattr(module, attribute)

        def timed(*args, **kwargs):
            start = time.perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                self.add(name, time.perf_counter() - start)
        setattr(module, attribute, timed)
        return lambda: setattr(module, attribute, original)


@contextmanager
def instrumented(stages):
    undo = [stages.wrap(imaging, 'open_raw', 'open'),
            stages.wrap(exports, 'load_photo', '_load total'),
            stages.wrap(imaging, '_develop_selected', '_selected total')]

    guard = raw_develop.deterministic

    @contextmanager
    def timed_guard(raw, **kwargs):
        with guard(raw, **kwargs) as single:
            start = time.perf_counter()
            try:
                yield single
            finally:
                stages.add('libraw develop', time.perf_counter() - start)
    raw_develop.deterministic = timed_guard
    undo.append(lambda: setattr(raw_develop, 'deterministic', guard))

    undo.append(stages.wrap(raw_develop, '_embedded_preview', 'camera preview'))
    undo.append(stages.wrap(raw_develop, 'owned_rgb16', 'copy out of libraw'))
    undo.append(stages.wrap(raw_develop, '_tone_curve', 'tone curve fit'))
    undo.append(stages.wrap(imaging, 'develop_camera_raw', '_develop total'))
    undo.append(stages.wrap(exports, 'render_color', 'colour render'))
    undo.append(stages.wrap(exports, '_encoder_rgb8', 'to 8 bit'))
    save = Image.Image.save

    def timed_save(self, *args, **kwargs):
        start = time.perf_counter()
        try:
            return save(self, *args, **kwargs)
        finally:
            stages.add('jpeg encode and write', time.perf_counter() - start)
    Image.Image.save = timed_save
    undo.append(lambda: setattr(Image.Image, 'save', save))
    try:
        yield
    finally:
        for step in reversed(undo):
            step()


def set_threads(count):
    runtime = libraw_threads.omp_runtime()
    if runtime is None:
        return None
    if count:
        runtime.omp_set_num_threads(int(count))
    return runtime.omp_get_max_threads()


def one_export(photo, threads, passes):
    os.environ['TONERELAY_XTRANS_PASSES'] = str(passes)
    cube = build_cube(None, 1., 1., 0., Color())
    stages = Stages()
    with tempfile.TemporaryDirectory() as folder:
        effective = set_threads(threads)
        start = time.perf_counter()
        with instrumented(stages):
            outputs = exports.export_photo(photo, folder, 'bench', exports.Formats(jpeg=True), cube,
                                           state=EditSettings())
        total = time.perf_counter() - start
        size = sum(Path(path).stat().st_size for path in outputs)
    seconds = stages.seconds
    develop = seconds.pop('_develop total', 0.)
    seconds['unpack'] = seconds.pop('_load total', 0.) - seconds.get('open', 0.) - seconds.pop('_selected total', 0.)
    seconds['tone apply'] = develop - sum(seconds.get(k, 0.) for k in
                                         ('camera preview', 'libraw develop', 'copy out of libraw', 'tone curve fit'))
    seconds['other'] = total - sum(seconds.values())
    order = ('open', 'unpack', 'camera preview', 'libraw develop', 'copy out of libraw', 'tone curve fit',
             'tone apply', 'colour render', 'to 8 bit', 'jpeg encode and write', 'other')
    return {'threads': effective, 'passes': passes, 'total': round(total, 3), 'jpeg_bytes': size,
            'stages': {name: round(seconds.get(name, 0.), 3) for name in order}}


def one_batch(photo, count, workers, passes):
    os.environ['TONERELAY_XTRANS_PASSES'] = str(passes)
    entry = batch.BatchPhoto(Path(photo), None, Color(), Optics(), Retouch(), (), None, None, 1., 1., 0.)
    with tempfile.TemporaryDirectory() as folder:
        start = time.perf_counter()
        results = batch.process_batch([entry] * count, destination=folder, formats=exports.Formats(jpeg=True),
                                      workers=workers)
        total = time.perf_counter() - start
    problems = [text for result in results for text in result.problems]
    return {'photos': count, 'workers': workers, 'passes': passes, 'total': round(total, 3),
            'per_photo': round(total / count, 3), 'problems': problems}


def main():
    parser = ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('photo', type=Path)
    parser.add_argument('--threads', type=int, nargs='+', default=[0], help='OpenMP threads for LibRaw; 0 = default')
    parser.add_argument('--passes', type=int, nargs='+', default=[3], choices=(1, 3))
    parser.add_argument('--batch', type=int, default=0, help='also export this many copies through process_batch')
    parser.add_argument('--workers', type=int, nargs='+', default=[1, 2])
    parser.add_argument('--json', type=Path)
    args = parser.parse_args()

    with imaging.open_raw(args.photo) as raw:
        xtrans = libraw_threads.is_xtrans(raw)
        shape = (raw.sizes.height, raw.sizes.width)
    report = {
        'photo': args.photo.name, 'sensor': 'X-Trans' if xtrans else 'Bayer or other', 'size': shape,
        'machine': platform.platform(), 'cpus': os.cpu_count(), 'python': platform.python_version(),
        'numpy': np.__version__, 'rawpy': rawpy.__version__, 'libraw': rawpy.libraw_version,
        'openmp': bool(rawpy.flags.get('OPENMP')), 'deterministic_parallel_xtrans': libraw_threads.wavefront(),
        'exports': [], 'batches': [],
    }
    print(json.dumps({k: v for k, v in report.items() if k not in ('exports', 'batches')}, ensure_ascii=False))
    for passes in args.passes:
        for threads in args.threads:
            entry = one_export(args.photo, threads, passes)
            report['exports'].append(entry)
            print(f"passes {passes}  threads {entry['threads']}  total {entry['total']:.2f} s")
            for name, value in entry['stages'].items():
                print(f'    {name:24s}{value:7.2f}  {100 * value / entry["total"]:5.1f}%')
    if args.batch:
        set_threads(0)
        for passes in args.passes:
            for workers in args.workers:
                entry = one_batch(args.photo, args.batch, workers, passes)
                report['batches'].append(entry)
                print(f"batch of {args.batch}  passes {passes}  workers {workers}  total {entry['total']:.2f} s"
                      f"  per photo {entry['per_photo']:.2f} s  {entry['problems'] or ''}")
    os.environ.pop('TONERELAY_XTRANS_PASSES', None)
    if args.json:
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
