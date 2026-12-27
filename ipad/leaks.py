"""Which part of the iPad build does not give memory back? Small loops, one per part (experiment, 2026-12-28)."""
import gc
import sys
import threading
import tracemalloc

import cv2
import numpy as np
from PIL import Image


class Told:
    count = 0

    def __del__(self):
        Told.count += 1


def local():
    kept = Told()
    return id(kept)


def grown(memory, work, times=20):
    """MB more after `times` runs of `work` than before."""
    work()
    gc.collect()
    before = memory()['now'] if 'now' in memory() else 0
    for _ in range(times):
        work()
    gc.collect()
    return (memory().get('now') or 0) - before


def run(memory, photo, app, log):
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QImage, QPainter, QPixmap

    def say(*words):        # (Python on iOS sends what is printed to the system's log: a file is surer)
        with open(log, 'a', encoding='utf-8') as stream:
            print('PROBE', *words, file=stream)
    for name, call in (('direct', local), ('thread', lambda: (lambda t: (t.start(), t.join()))(threading.Thread(target=local)))):
        Told.count = 0
        call()
        say('local object freed at return,', name, Told.count == 1)
    Told.count = 0
    QTimer.singleShot(0, local)
    for _ in range(20):
        app.processEvents()
    say('local object freed at return, Qt timer', Told.count == 1)
    source = np.random.default_rng(1).random((2000, 2000, 3), dtype=np.float32)      # 46 MB
    small = (source * 65535).astype(np.uint16)
    matrix = np.eye(3, dtype=np.float32)
    grid = np.stack(np.meshgrid(np.arange(2000, dtype=np.float32), np.arange(2000, dtype=np.float32)), -1)
    works = {
        'np.zeros': lambda: np.zeros_like(source) + 1, 'np.astype': lambda: source.astype(np.float64),
        'np.matmul': lambda: source @ matrix, 'np.take': lambda: np.take(np.arange(65536, dtype=np.float32), small),
        'cv2.resize': lambda: cv2.resize(source, (1500, 1500)), 'cv2.blur': lambda: cv2.blur(source, (5, 5)),
        'cv2.GaussianBlur': lambda: cv2.GaussianBlur(source, (0, 0), 2), 'cv2.transform': lambda: cv2.transform(source, matrix),
        'cv2.transform u16': lambda: cv2.transform(small, matrix), 'cv2.remap': lambda: cv2.remap(source, grid, None, cv2.INTER_LINEAR),
        'cv2.merge': lambda: cv2.merge([source[..., 0], source[..., 1], source[..., 2]]),
        'cv2.addWeighted': lambda: cv2.addWeighted(source, .5, source, .5, 0), 'cv2.multiply': lambda: cv2.multiply(source, source),
        'cv2 dst=': lambda: cv2.blur(source, (3, 3), dst=np.empty_like(source)),
        'cv2 strided in': lambda: cv2.blur(source[:, ::2], (3, 3)),
        'PIL': lambda: Image.fromarray((small >> 8).astype(np.uint8)).resize((900, 900)),
        'QImage': lambda: QImage(small.tobytes()[:4000 * 1000], 1000, 1000, QImage.Format.Format_RGB32).copy()}

    def painted():
        picture = QPixmap(1000, 1000)
        painter = QPainter(picture)
        painter.fillRect(0, 0, 9, 9, 0)
    works['QPainter on a pixmap'] = painted
    for name, work in works.items():
        say('grew', grown(memory, work), 'MB in 20:', name)
    result = cv2.blur(source, (3, 3))
    say('refcount of a cv2 result', sys.getrefcount(result), 'base', type(result.base), 'numpy', sys.getrefcount(np.zeros(3)))
    painter = QPainter()
    say('refcount of a QPainter', sys.getrefcount(painter))
    import rawpy

    def opened(finish):
        with rawpy.imread(str(photo)) as raw:
            if finish:
                raw.postprocess(half_size=True, output_bps=16)
    say('grew', grown(memory, lambda: opened(False), 3), 'MB in 3: rawpy open')
    say('grew', grown(memory, lambda: opened(True), 3), 'MB in 3: rawpy half-size develop')
    from tone_relay.imaging import load_photo
    load_photo(photo, 1560)
    tracemalloc.start(6)
    first = tracemalloc.take_snapshot()
    load_photo(photo, 1560)
    gc.collect()
    now = tracemalloc.take_snapshot()
    say('preview develop kept', memory())
    for entry in now.compare_to(first, 'traceback')[:8]:
        say(round(entry.size_diff / 2**20, 1), 'MB', entry.count_diff, 'blocks', ' < '.join(
            f'{frame.filename.rsplit("/", 1)[-1]}:{frame.lineno}' for frame in reversed(list(entry.traceback))))
    tracemalloc.stop()
    say('DONE')
