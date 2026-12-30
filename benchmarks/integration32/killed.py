"""The process is ended with SIGKILL while it stores edits, virtual copies, snapshots, places in albums, .xmp files, the daily copy, or repairs the catalog.

    PYTHONPATH=. python benchmarks/integration32/killed.py [how often=40]

What it said it had stored must be there, whole; of what it was at, all or nothing; the catalog is sound; no half of a settings file beside a photo."""
from collections import Counter
from contextlib import closing
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import sleep

import numpy as np

from tone_relay import sidecar
from tone_relay.color import Color
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, file_signature
from tone_relay.photo_copies import path_of

PHOTOS = 40


def state_of(step):
    return EditSettings(grade=Color(exposure=round(step % 997 / 200, 3), points=()), tone=step % 101)


def child(root, first):
    root = Path(root)
    store, ledger = EditStore(root / 'c.sqlite3'), sidecar.Ledger(root / 'l.sqlite3')
    photos = [root / 'p' / f'{index}{(".jpg", ".RAF")[index % 2]}' for index in range(PHOTOS)]
    album = (store.albums() or [store.add_album('A')])[0]
    store.read_many(photos)

    def say(*what):
        os.write(1, (' '.join(map(str, what)) + '\n').encode())
    say('ready')
    for step in range(int(first), 10**9):
        path = photos[step % PHOTOS]
        now, state, mark = file_signature(path), state_of(step), CatalogMark(step % 6, f't{step}', step % 3 - 1)
        copy = path_of(path, 1 + step // PHOTOS % 3)
        store.save_many([(path, now, step + 1, state), (copy, now, step + 1, state)], marks=[(path, now, step + 1, mark), (copy, now, step + 1, mark)])
        say('saved', step)
        store.add_snapshot(copy, now, f's{step}', state)
        say('snapshot', step)
        store.put_in_album(album.id, [(copy, now)])
        say('album', step)
        sidecar.write(sidecar.Record(path, state, mark, (step + 1, step + 1)), ledger)
        say('beside', step)
        if step % 9 == 0:
            for old in store.backups():
                old.unlink()
            store.backup()
            say('copy', step)


def main(times=40):
    rng, count = np.random.default_rng(3), Counter()
    with TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        (root / 'p').mkdir()
        photos = [root / 'p' / f'{index}{(".jpg", ".RAF")[index % 2]}' for index in range(PHOTOS)]
        for path in photos:
            path.write_bytes(path.name.encode() * 30)
        original = {path: path.read_bytes() for path in photos}
        first, last, shots, inside, written, halves = 0, {}, {}, set(), {}, set()
        for turn in range(int(times)):
            if turn % 8 == 7:                       # ended during the repair of a damaged catalog, too
                data = bytearray((root / 'c.sqlite3').read_bytes())
                data[8192:12288] = rng.bytes(4096)
                (root / 'before').write_bytes((root / 'c.sqlite3').read_bytes())
                (root / 'c.sqlite3').write_bytes(data)
                run = subprocess.Popen([sys.executable, __file__, 'child', root, '0'], stdout=subprocess.DEVNULL)
                while run.poll() is None and not list(root.glob('c.new-*')) and not list(root.glob('c.damaged-*')):
                    sleep(.0005)
                sleep(float(rng.uniform(0, .03)))
                run.send_signal(signal.SIGKILL)
                run.wait()
                count['killed at a repair'] += 1
                count['  the catalog had been replaced by then' if list(root.glob('c.damaged-*')) else '  before the new one was in its place'] += 1
                assert (root / 'c.sqlite3').is_file() or list(root.glob('c.damaged-*')), 'no catalog'
                left = (root / 'c.sqlite3').read_bytes() if (root / 'c.sqlite3').is_file() else b''
                assert left == bytes(data) or EditStore(root / 'c.sqlite3').recovered is None, 'half a repair'
                for file in (*root.glob('c.new-*'), *root.glob('c.damaged-*'), root / 'c.sqlite3-journal'):
                    file.unlink(missing_ok=True)
                os.replace(root / 'before', root / 'c.sqlite3')
            run = subprocess.Popen([sys.executable, __file__, 'child', root, str(first)], stdout=subprocess.PIPE)
            assert run.stdout.readline() == b'ready\n'
            sleep(float(rng.uniform(.02, .4)))
            run.send_signal(signal.SIGKILL)
            said = [line.split() for line in run.stdout.read().decode().split('\n')[:-1]]
            run.wait()
            for what, step in said:
                step = int(step)
                count[what] += 1
                index, number = step % PHOTOS, 1 + step // PHOTOS % 3
                if what == 'saved':
                    last[index, 0] = last[index, number] = step
                elif what == 'snapshot':
                    shots[step] = index, number
                elif what == 'album':
                    inside.add((index, number))
                elif what == 'beside':
                    written[index] = step
            done = int(said[-1][1]) if said else first - 1
            first, journal = done + 2, (root / 'c.sqlite3-journal').exists()        # (the step it was at may be there or not)
            count['killed'] += 1
            count['  in a transaction (a journal was left)'] += journal
            half = {file.name for file in root.glob('p/.tonerelay-*')}
            count['  while it wrote a file beside a photo'] += len(half - halves)
            halves |= half
            count['  during the daily copy'] += bool(list(root.glob('catalog-backups/.*')))
            again = EditStore(root / 'c.sqlite3')
            read, marks = again.read_many(photos), again.read_marks(photos)
            assert again.recovered is None and not again.unread, 'the catalog was damaged'
            with closing(sqlite3.connect(again.location)) as db:
                assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            now = {}
            for index, path in enumerate(photos):
                now[index, 0] = read.get(path), marks.get(path)
                now.update({(index, copy.number): (copy.state, copy.mark) for copy in again.copies.get(path, ())})
            going = done + 1, done                       # (the step after the last one it spoke of: all or nothing)
            for (index, number), step in last.items():
                state, mark = now[index, number]
                fit = [one for one in {step, *(one for one in going if one % PHOTOS == index and (not number or 1 + one // PHOTOS % 3 == number))}
                       if state.says_the_same(state_of(one)) and mark == CatalogMark(one % 6, f't{one}', one % 3 - 1)]
                assert fit, (index, number, step)
                last[index, number] = max(fit)
            for one in going:                            # photo and copy are one transaction
                a, b = (now.get((one % PHOTOS, number), (None, None))[1] for number in (0, 1 + one // PHOTOS % 3))
                assert (a is not None and a.tag == f't{one}') == (b is not None and b.tag == f't{one}'), 'half a transaction'
                if a is not None and a.tag == f't{one}':
                    last[one % PHOTOS, 0] = last[one % PHOTOS, 1 + one // PHOTOS % 3] = one
            for step, (index, number) in shots.items():
                where = path_of(photos[index], number)
                found = [one for one in again.snapshots(where) if one.name == f's{step}']
                assert len(found) == 1 and again.snapshot_state(where, found[0].made)[0].says_the_same(state_of(step)), step
            album, = again.albums()
            there = {str(place.path) for place in again.album_photos(album.id)[0]}
            assert {str(path_of(photos[index], number)) for index, number in inside} <= there
            for index, step in written.items():
                contents = sidecar.find(photos[index]).contents
                fit = [one for one in {step, *(one for one in going if one % PHOTOS == index)} if contents.state is not None and contents.state.says_the_same(state_of(one))]
                assert fit and not contents.damaged, (index, step)
                written[index] = max(fit)
            for copy in again.backups():
                with closing(sqlite3.connect(copy)) as db:
                    assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert all(path.read_bytes() == data for path, data in original.items())
        left = [file.name for file in (root / 'p').iterdir() if file.name.startswith('.tonerelay-')]
        print(*(f'{times:6} {name}' for name, times in count.items()), sep='\n')
        print('checked at the end:', len(last), 'versions,', len(shots), 'snapshots,', len(inside), 'places in the album,', len(written), '.xmp; temporary files left beside the photos:', len(left))


if __name__ == '__main__':
    child(*sys.argv[2:]) if sys.argv[1:2] == ['child'] else main(*sys.argv[1:])
