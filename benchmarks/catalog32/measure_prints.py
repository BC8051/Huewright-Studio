"""What the fingerprints of 3.2 cost (docs/studio/CATALOG-3.2.md). Run from the root of the tree:

    python benchmarks/catalog32/measure_prints.py [photos] [photos of one time]

Files of one size in a temporary folder (400 KB each: three places of 64 KB are read whatever the size), every photo edited."""
from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, time_ns

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402

from tone_relay import photo_prints  # noqa: E402
from tone_relay.color import Color  # noqa: E402
from tone_relay.edit_state import EditSettings, EditStore, file_signature  # noqa: E402

COUNT = int(sys.argv[1]) if len(sys.argv) > 1 else 2500
BURST = int(sys.argv[2]) if len(sys.argv) > 2 else 8
SIZE = 400_000
reads = 0
_real = photo_prints.fingerprint


def _counted(path, size):
    global reads
    reads += 1
    return _real(path, size)


photo_prints.fingerprint = _counted


def timed(what, work):
    global reads
    reads, began = 0, perf_counter()
    result = work()
    print(f'{what:58} {1000 * (perf_counter() - began):8.0f} ms   files read {reads:5}')
    return result


def main():
    with TemporaryDirectory() as folder:
        top = Path(folder).resolve()
        photos = top / 'photos'
        photos.mkdir()
        random = np.random.default_rng(1)
        paths = []
        for index in range(COUNT):
            path = photos / f'DSCF{index:05d}.RAF'
            path.write_bytes(random.bytes(SIZE))
            stamp = (1_700_000_000 + 2 * (index // BURST)) * 10**9
            os.utime(path, ns=(stamp, stamp))
            paths.append(path)
        print(f'{COUNT} photos of one size, {BURST} of each time')
        store = EditStore(top / 'data' / 'c.sqlite3')
        signatures = {path: file_signature(path) for path in paths}
        store.save_many([(path, now, time_ns(), EditSettings(grade=Color(exposure=(index % 90 + 1) / 100)))
                         for index, (path, now) in enumerate(signatures.items())])
        timed('fingerprints of all of them, in the background, once', lambda: store.make_prints(signatures))

        def session():
            return EditStore(store.location), {path: file_signature(path) for path in sorted(photos.iterdir())}

        def ask(what):
            fresh, now = session()
            timed(f'{what}: while the folder opens', lambda: fresh.doubtful(now))
            stored = fresh.read_many(now)
            found, unsure = timed(f'{what}: after it', lambda: fresh.find_moved(
                {path: one for path, one in now.items() if path not in stored},
                back={path: one for path, one in now.items() if path in stored}))
            print(f'{"":10}found {len(found)}, unsure {unsure}')
            return found

        ask('nothing has happened')
        first, second = paths[0], paths[1]
        spare = first.rename(photos / 'spare')
        second.rename(first)
        spare.rename(second)
        ask('two have changed names')
        fresh = EditStore(store.location)
        spare = first.rename(photos / 'spare')
        second.rename(first)
        spare.rename(second)
        shutil.copytree(photos, top / 'backup')
        shutil.rmtree(photos)
        shutil.move(top / 'backup', photos)
        ask('the folder is back from a backup, the first time')
        ask('the folder is back from a backup, the second time')
        for index, path in enumerate(sorted(photos.iterdir())):
            path.rename(photos / f'Alice-{(index * 7) % COUNT:05d}.RAF')
        found = ask('all renamed')
        assert len(found) == COUNT
        with closing(sqlite3.connect(fresh.location)) as db:
            table, = db.execute("SELECT sum(length(path) + length(print) + length(node) + 32) FROM photo_prints").fetchone()
        print(f'the table: {table / COUNT:.0f} bytes a photo')


if __name__ == '__main__':
    main()
