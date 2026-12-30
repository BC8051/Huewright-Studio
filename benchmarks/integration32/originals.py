"""A long session of everything that writes a file, in the folder of the photos themselves: no photo, and no file that was there, may change.

    PYTHONPATH=. python benchmarks/integration32/originals.py [steps=160] [seed=1]     exports of one photo and of many in versions, collages, TIFFs for Photoshop,
                                                                                       pages for a client, card imports in both directions, .xmp, the catalog
    PYTHONPATH=. python benchmarks/integration32/originals.py full                     the same writers when the disk is full (a limit on the size of a file) and
                                                                                       when the folder may only be read (as another user; needs root, Linux)

Every file has its SHA-256 and its time taken before each step and after it; and an audit hook says at once when a photo is opened for writing, renamed or removed."""
from collections import Counter
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time_ns

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'tests'), str(Path(__file__).resolve().parent)]

import numpy as np                                                                                              # noqa: E402
from PIL import Image                                                                                           # noqa: E402

from synthetic_raw301 import jpeg_of, mosaic, scene, write_raw                                                  # noqa: E402
from tone_relay import card_import, client_proof, export_presets, exports, photoshop, sidecar    # noqa: E402
from tone_relay.batch import BatchPhoto, process_batch                                                          # noqa: E402
from tone_relay.card_journal import Journal                                                                     # noqa: E402
from tone_relay.color import Color, build_cube                                                                  # noqa: E402
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, file_signature                          # noqa: E402
from tone_relay.exports import Formats, Target, export_photo, export_targets                                    # noqa: E402
from tone_relay.file_names import NameRule, Part                                                                # noqa: E402
from tone_relay.imaging import Optics                                                                           # noqa: E402
from tone_relay.photo_copies import path_of                                                                     # noqa: E402
from tone_relay.retouch import Retouch                                                                          # noqa: E402

PROTECTED, TOUCHED = set(), []


def watching(event, args):
    """What is done to a photo by whatever way."""
    if not PROTECTED:
        return
    try:
        if event == 'open' and (isinstance(args[1], str) and set(args[1]) & set('wax+') or args[1] is None and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_TRUNC)):
            hit = [args[0]]
        elif event in ('os.rename', 'shutil.move', 'shutil.copyfile'):         # (a hard link never takes the place of a file)
            hit = [args[1]] if event == 'shutil.copyfile' else args[:2]
        elif event in ('os.remove', 'os.truncate', 'os.utime', 'os.chmod'):
            hit = [args[0]]
        else:
            return
        TOUCHED.extend((event, os.fspath(one)) for one in hit if not isinstance(one, int) and os.fspath(one) in PROTECTED)
    except (TypeError, IndexError):
        pass


def seen(folder):
    return {path: (sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns) for path in sorted(folder.rglob('*')) if path.is_file()}


def photos_in(folder):
    folder.mkdir(parents=True, exist_ok=True)
    rng, made = np.random.default_rng(4), []
    picture = scene(300, 200)
    for name in ('a.jpg', 'a.tif', 'a.png', 'A_Huewright.jpg', 'a_Rendered.tif', 'b.jpeg', 'a-編輯.tif', 'e é.jpg', 'a_02.jpg', 'x.cube.jpg'):
        pixels = np.clip(np.linspace(20, 230, 300)[None, :, None] + rng.normal(0, 8, (200, 300, 3)), 0, 255).astype(np.uint8)
        Image.fromarray(pixels).save(folder / name)
        made.append(folder / name)
    for name in ('a.ARW', 'DSC2.ARW'):
        write_raw(folder / name, sensor=mosaic(picture), jpeg=jpeg_of(picture))
        made.append(folder / name)
    return made


def entry(path, state):
    return BatchPhoto(path, None, state.grade, Optics(), Retouch(), (), None, None, .65, .85, .4, crop=state.crop)


class Session:
    def __init__(self, root, seed=1):
        self.root, self.rng, self.count = root, np.random.default_rng(seed), Counter()
        self.folder = root / 'photos'
        self.photos = photos_in(self.folder)
        self.store, self.ledger = EditStore(root / 'data' / 'c.sqlite3'), sidecar.Ledger(root / 'data' / 'l.sqlite3')
        self.selections = client_proof.Selections(root / 'data' / 'client.sqlite3')

    def state(self):
        return EditSettings(grade=Color(exposure=round(float(self.rng.uniform(-1, 1)), 2)), crop=(.1, .1, .9, .8) if self.rng.integers(2) else (0., 0., 1., 1.))

    def formats(self):
        kinds = {name: bool(self.rng.integers(3) == 0) for name in ('tiff', 'png', 'jpeg', 'webp', 'psd', 'cube', 'linear_dng')}
        kinds = kinds if any(kinds.values()) else {'jpeg': True}
        return Formats(**kinds, plain_names=bool(self.rng.integers(3)), long_edge=int(self.rng.integers(2)) * 120)

    def some(self, count=1):
        return [self.photos[index] for index in self.rng.permutation(len(self.photos))[:count]]

    def step(self, kind):
        """-> the files it says it has made"""
        if kind == 'one photo':
            path, state = self.some()[0], self.state()
            stem = [path.stem, 'a', path.stem + '_Huewright', 'fresh'][self.rng.integers(4)]
            try:
                return export_photo(path, self.folder, stem, self.formats(), build_cube(None, .65, .85, .4, state.grade), state=state)
            except (FileExistsError, OSError):          # (the name was typed, and is taken: said, and nothing is written)
                self.count['refused: the name is taken'] += 1
                return []
        if kind in ('many', 'versions'):
            chosen, state, names = self.some(4), self.state(), None
            chosen = [*chosen, chosen[0]]               # (a photo and its virtual copy have one file)
            if kind == 'versions':
                rules = (None, NameRule(), NameRule((Part('original'),)), NameRule((Part('text', 'a'),)), NameRule((Part('number'),)))
                presets = [export_presets.Preset(f'k{index}', 'same' if index < 2 else f'v{index}', rule=rules[self.rng.integers(len(rules))]) for index in range(3)]
                versions = [replace(export_presets.ready(preset, self.folder, preset.name), formats=self.formats()) for preset in presets]
                names = export_presets.VersionNames(versions)
            results = process_batch([entry(path, state) for path in chosen], destination=self.folder, suffix=['', '_Huewright'][self.rng.integers(2)],
                                    formats=None if names else self.formats(), names=names, workers=int(self.rng.integers(1, 4)))
            assert not any(result.problems for result in results), [result.problems for result in results]
            return [file for result in results for file in result.outputs]
        if kind == 'photoshop':
            path, state = self.some()[0], self.state()
            stem = photoshop.name_for(path, self.folder)
            outcome, = export_targets(path, (Target(self.folder, stem, Formats(tiff=True, plain_names=True)),), build_cube(None, .65, .85, .4, state.grade), state=state)
            assert outcome.error is None, outcome.error
            return outcome.outputs
        if kind == 'client':
            def render(photos, folder):
                return [(result.outputs, result.problems) for result in process_batch(photos, destination=folder, suffix='', formats=Formats(jpeg=True, plain_names=True, long_edge=100))]
            made = client_proof.make([client_proof.Entry(entry(path, self.state()), path, 0, path.stem) for path in self.some(3)], client_proof.Options(title='a'), self.folder,
                                     self.selections, render)
            return [path for path in made.folder.rglob('*') if path.is_file()]
        if kind == 'collage':
            picture = np.full((80, 120, 3), 30000, np.uint16)
            try:
                return exports.export_picture(picture, Target(self.folder, ['a', 'collage'][self.rng.integers(2)], Formats(jpeg=True, plain_names=True)))
            except OSError:
                self.count['refused: the name is taken'] += 1
                return []
        if kind == 'xmp':
            path, state, at = self.some()[0], self.state(), time_ns()
            mark = CatalogMark(int(self.rng.integers(6)))
            done = sidecar.write(sidecar.Record(path, state, mark, (at, at)), self.ledger)
            return [done.file]
        if kind == 'catalog':
            for path in self.some(3):
                at, now = time_ns(), file_signature(path)
                self.store.save_many([(path, now, at, self.state()), (path_of(path, 1), now, at, self.state())], marks=[(path, now, at, CatalogMark(3))])
                self.store.add_snapshot(path, now, 's', self.state())
                self.store.make_prints({path: now})
                self.store.find_moved({path: now}, back={path: now})
            return []
        if kind in ('import into it', 'import out of it'):
            card = self.root / 'card'
            shutil.rmtree(card, ignore_errors=True)
            if kind == 'import into it':
                (card / 'DCIM').mkdir(parents=True)
                for name in ('a.jpg', 'a.ARW', 'a.xmp', 'new.jpg'):
                    (card / 'DCIM' / name).write_bytes(self.rng.bytes(3000))
                source, target = card, self.folder
            else:
                source, target = self.folder, self.root / 'copied' / str(self.rng.integers(1 << 30))
                target.mkdir(parents=True)
            rule = NameRule((Part('original'),)) if self.rng.integers(2) else card_import.RULE
            with Journal(self.root / 'data' / 'import.sqlite3') as journal:
                result = card_import.run(card_import.scan(source), card_import.Choice(source, target, rule=rule), journal)
            assert not result.failed, result.failed
            return [path for path in target.iterdir()] if target != self.folder else None
        raise AssertionError(kind)


def session(steps=160, seed=1):
    sys.addaudithook(watching)
    with TemporaryDirectory() as folder:
        one = Session(Path(folder).resolve(), int(seed))
        first = seen(one.folder)
        PROTECTED.update(map(str, one.photos))
        kinds = 'one photo', 'one photo', 'many', 'versions', 'photoshop', 'client', 'collage', 'xmp', 'xmp', 'catalog', 'import into it', 'import out of it'
        before = first
        for number in range(int(steps)):
            kind = kinds[one.rng.integers(len(kinds))]
            made = one.step(kind)
            now = seen(one.folder)
            one.count[kind] += 1
            changed = {path for path, value in before.items() if now.get(path) != value}
            assert not changed - {file for file in made or () if kind == 'xmp'}, (number, kind, changed)
            fresh = now.keys() - before.keys()
            if made is not None and kind != 'import out of it':
                assert fresh <= set(map(Path, made)), (number, kind, fresh - set(made))
                assert len(set(made)) == len(made), (number, kind, made)
                assert kind == 'xmp' or set(map(Path, made)) == fresh, (number, kind, made, fresh)
            one.count['files made in the folder'] += len(fresh)
            assert not list(one.folder.rglob('.tonerelay-*')) and not list(one.folder.rglob('*.part')), 'half a file'
            if len(now) > 260:                          # (what was made is taken away again, or every step reads thousands)
                for path in now.keys() - first.keys():
                    path.unlink()
                for path in one.folder.iterdir():
                    if path.is_dir():
                        shutil.rmtree(path)
                now = seen(one.folder)
            before = now
        assert all(before[path] == value for path, value in first.items())
        assert not TOUCHED, TOUCHED[:5]
        for name, times in sorted(one.count.items()):
            print(f'{times:6} {name}')
        print(f'{len(first)} photos: content and time unchanged; none of them was opened for writing, renamed or removed')


# ---- no room, no right ----
def child(what, root, kind, seed):
    """One writer in a process that cannot write more than `LIMIT` bytes to a file, or is not allowed to write into the folder."""
    import resource
    import signal
    root = Path(root)
    one = Session.__new__(Session)
    one.root, one.rng, one.count, one.folder = root, np.random.default_rng(int(seed)), Counter(), root / 'photos'
    one.photos = sorted(path for path in one.folder.iterdir() if path.suffix.lower() in ('.jpg', '.jpeg', '.tif', '.png', '.arw') and path.name[0] != 'q')
    data = root / 'data' if what == 'full' else root / 'mine'
    one.store, one.ledger, one.selections = EditStore(data / 'c.sqlite3'), sidecar.Ledger(data / 'l.sqlite3'), client_proof.Selections(data / 'client.sqlite3')
    if what == 'full':
        signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
        size = (data / 'c.sqlite3').stat().st_size
        resource.setrlimit(resource.RLIMIT_FSIZE, (size + 100 if kind == 'catalog' else int(one.rng.integers(1, 2500)),) * 2)
    else:
        os.setgid(65534)
        os.setuid(65534)
    try:
        for _ in range(30 if kind == 'catalog' else 1):
            made = one.step(kind)
        print('went through', len(made or ()))
    except Exception as error:                          # noqa: BLE001
        print('said:', type(error).__name__, str(error)[:110].replace('\n', ' '))


def no_room():
    with TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        root.chmod(0o755)
        one = Session(root)
        states = {path: EditSettings(grade=Color(exposure=index / 10)) for index, path in enumerate(one.photos)}
        one.store.save_many([(path, file_signature(path), 5, state) for path, state in states.items()])
        for path in one.photos[:4]:
            sidecar.write(sidecar.Record(path, states[path], CatalogMark(2), (5, 5)), one.ledger)
        (root / 'mine').mkdir(mode=0o777)
        (root / 'mine').chmod(0o777)
        before, wrong = seen(one.folder), 0
        for what in ('full', 'read only'):
            for kind in ('one photo', 'many', 'versions', 'photoshop', 'client', 'collage', 'xmp', 'import into it', 'catalog'):
                if what == 'read only' and kind == 'catalog':
                    continue
                for seed in range(3):
                    if what == 'read only':
                        (root / 'mine').chmod(0o777)
                        shutil.rmtree(root / 'card', ignore_errors=True)
                    run = subprocess.run([sys.executable, __file__, 'child', what, root, kind, str(seed)], capture_output=True, text=True, env={**os.environ, 'TMPDIR': '/tmp'})
                    now = seen(one.folder)
                    left = [path.name for path in now.keys() - before.keys()]
                    changed = [path.name for path, value in before.items() if now.get(path) != value]
                    print(f'{what:9} {kind:16} {run.stdout.strip() or run.stderr.strip()[-200:]}', '' if not changed else f'CHANGED {changed}', f'| new files: {left}' if left else '')
                    wrong += bool(changed)
                    for path in now.keys() - before.keys():
                        path.unlink()
                    for path in one.folder.iterdir():
                        if path.is_dir():
                            print('          a folder is left:', path.name)
                            shutil.rmtree(path)
        again = EditStore(root / 'data' / 'c.sqlite3')
        with closing(sqlite3.connect(again.location)) as db:
            sound = db.execute('PRAGMA integrity_check').fetchone()[0]
        kept = again.read_many(one.photos)
        print('catalog', sound, '| photos with edits:', len(kept), 'of', len(states), '| files changed in', wrong, 'runs')


if __name__ == '__main__':
    if sys.argv[1:2] == ['child']:
        child(*sys.argv[2:6])
    elif sys.argv[1:2] == ['full']:
        no_room()
    else:
        session(*sys.argv[1:3])
