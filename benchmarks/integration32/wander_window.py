"""wander.py with the real window: photos are edited there, and renamed, exchanged, moved, thrown away and imported outside.

    PYTHONPATH=.:tests QT_QPA_PLATFORM=offscreen python benchmarks/integration32/wander_window.py [sequences=24] [first seed=0]

Every photo says in its pixels which one it is. TIFFs of one size and one time (a burst) and JPEGs, each with a time of its own; edits, marks, virtual copies,
snapshots and places in an album. The `.xmp` files: none, along with their photos, or left where they were. After every opening each photo has to show, and
the catalog has to have, what was given to it. Counted: how often the question of 3.0 comes (a photo that was changed by another program; answered no)."""
from collections import Counter
from dataclasses import replace
import os
from pathlib import Path
import sys
import unittest.mock

import numpy as np
from PIL import Image

import test_moved_prints32 as moved
from tone_relay import card_import, photo_copies, photoshop
from tone_relay.card_journal import Journal
from tone_relay.edit_state import CatalogMark, EditStore
from tone_relay.photo_copies import path_of

KINDS = '.tif', '.jpg'
number_of, file_of = photo_copies.number_of, lambda path: Path(photo_copies.file_of(path))


def make(path, number):
    """32 squares of black and white in the first row of squares are the number."""
    pixels = np.random.default_rng(number).integers(90, 160, (120, 192, 3), np.uint8)
    for bit in range(12):
        pixels[:16, bit * 16:bit * 16 + 16] = 255 if number >> bit & 1 else 0
    Image.fromarray(pixels).save(path, **({'quality': 95} if path.suffix == '.jpg' else {}))
    os.utime(path, ns=(moved.STAMP + (number * 10**9 if path.suffix == '.jpg' else 0),) * 2)
    return path


def who(path):
    with Image.open(path) as image:
        pixels = np.asarray(image.convert('L'))
    return sum(1 << bit for bit in range(12) if pixels[8, bit * 16 + 8] > 127)


class Walk(moved.Window):
    locals().update(dict.fromkeys(name for name in dir(moved.Window) if name.startswith('test')))
    seed, count = 0, None

    def runTest(self):
        rng = self.rng = np.random.default_rng(self.seed)
        self.xmp = ('none', 'along', 'left')[self.seed % 3]
        self.truth, self.log, self.next = {}, [], 1         # number -> {version: (exposure, mark), 'snapshots': {(version, name): value}, 'album': {version}}
        self.names, self.had, self.album, self.renamed = 0, {}, None, set()
        self.enterContext(unittest.mock.patch.object(self.desktop.MainWindow, '_ask_changed', lambda w, text: self.say('asked: changed by another program')))
        self.enterContext(unittest.mock.patch.object(self.desktop.MainWindow, '_tell_copies', lambda w: None))
        self.enterContext(unittest.mock.patch.object(self.desktop.MainWindow, '_ask_name', lambda w, *_: self.name))
        self.enterContext(unittest.mock.patch.object(self.desktop.MainWindow, '_ask_copies', lambda w, count: True))
        self.enterContext(unittest.mock.patch.object(self.desktop.MainWindow, '_ask_sidecar', lambda w, shot: self.say('asked: .xmp changed elsewhere')))
        self.enterContext(unittest.mock.patch.object(self.desktop.MainWindow, '_ask_gone', lambda w, count: self.say('asked: .xmp gone') or True))
        self.folders = [self.photos, self.folder / 'other']
        self.folders[1].mkdir()
        for index in range(5):
            self.new(self.photos / f'DSCF{index:04}.tif')
        for index in range(3):
            self.new(self.photos / f'DSCF{index + 7:04}.jpg')
        for index in range(2):
            self.new(self.folders[1] / f'P{index}.tif')
        for _ in range(4):
            w = self.window(beside=self.xmp != 'none')
            w.background_looks = False
            if self.album is None:
                self.album = w.catalog.add_album('A')
            for place in rng.permutation(2):
                folder = self.folders[place]
                self.open(w, folder)
                self.renamed.discard(folder)
                self.say('opened', folder.name)
                self.check(w)
                for _ in range(rng.integers(1, 5) if w.photos else 0):
                    self.change(w)
                self.check(w)
                if rng.integers(3) == 0 and w.photos:
                    self.while_open(w, folder)
                    self.check(w)
            self.close(w)
            for _ in range(rng.integers(1, 4)):
                self.outside()

    def open(self, w, folder=None):
        w.browse_folder(folder)
        there = sum(path.suffix in KINDS for path in folder.iterdir())
        self.wait(lambda: w.folder == folder and len({shot.file for shot in w.photos}) == there, 'folder')
        self.settled(w)

    def say(self, *what):
        self.log.append(' '.join(map(str, what)))
        self.count[what[0] if not str(what[0]).startswith('asked') else what[0]] += 1

    def new(self, path):
        number, self.next = self.next, self.next + 1
        self.truth[number] = {'versions': {0: (0., CatalogMark())}, 'snapshots': {}, 'album': set()}
        return make(path, number)

    def one(self, options):
        options = sorted(options)
        return options[int(self.rng.integers(len(options)))]

    def show(self, w, shot):
        w._set_gallery(False)
        w.list.clearSelection()
        w.list.setCurrentItem(shot.entry)
        shot.entry.setSelected(True)
        self.wait(lambda: w.current is shot and shot.photo is not None, 'the photo')
        self.settled(w)

    def change(self, w):
        shot = w.photo_index[self.one(shot.path for shot in w.photos)]
        truth, version = self.truth[who(shot.file)], number_of(shot.path)
        self.show(w, shot)
        kind, value = self.rng.integers(8), round(float(self.rng.uniform(-3, 3)), 2) or .1
        exposure, mark = truth['versions'][version]
        if kind <= 1:
            self.assertTrue(w._change_photo('曝光度', grade=replace(shot.grade, exposure=value)) or value == exposure)
            truth['versions'][version] = value, mark
            self.say('edited', shot.path.name, value)
        elif kind == 2:
            rating = int(self.rng.integers(1, 6))
            w._set_photo_mark(rating=rating)
            truth['versions'][version] = exposure, replace(mark, rating=rating)
            self.say('rated', shot.path.name, rating)
        elif kind == 3:
            w._make_copies()
            self.settled(w)
            made = number_of(w.current.path)
            self.assertNotIn(made, truth['versions'])
            truth['versions'][made] = exposure, mark
            self.say('copy', shot.path.name, made)
        elif kind == 4 and version and truth['versions'][0] != (0., CatalogMark()):
            w._drop_copies([shot])
            del truth['versions'][version]
            truth['snapshots'] = {key: one for key, one in truth['snapshots'].items() if key[0] != version}
            truth['album'].discard(version)
            self.say('copy deleted', shot.path.name)
        elif kind in (5, 6):
            self.name = f's{len(self.log)}'
            w._make_snapshot()
            truth['snapshots'][version, self.name] = exposure
            self.say('snapshot', shot.path.name, self.name)
        elif kind == 7 and version not in truth['album']:
            w._add_to_album(self.album, [shot])
            truth['album'].add(version)
            self.say('album', shot.path.name)
        self.settled(w)

    def while_open(self, w, folder):
        """A card is imported into the folder that is open; or a TIFF comes back from Photoshop."""
        if self.rng.integers(2):
            card = self.folder / f'card{len(self.log)}'
            (card / 'DCIM').mkdir(parents=True)
            for index in range(3):
                self.new(card / 'DCIM' / f'DSCF{index:04}.tif')
            choice = card_import.Choice(card, folder)
            with Journal(self.folder / 'data' / 'card-import.sqlite3') as journal:
                result = card_import.run(card_import.scan(card), choice, journal)
            self.assertEqual((result.copied, result.failed), (3, []))
            self.say('card', folder.name)
            self.open(w, folder)
        else:
            shot = w.photo_index[self.one({shot.file for shot in w.photos})]
            made = folder / f'{photoshop.name_for(shot.file, folder)}.tif'
            if made.name in self.had:           # (that name had another one, with what it was given: a changed file)
                return
            self.had[made.name] = set()
            self.new(made)
            os.utime(made, ns=(moved.STAMP + self.next * 10**9,) * 2)
            w._bring_back(made, shot.file)
            self.wait(lambda: made in w.photo_index, 'there again')
            self.say('Photoshop', shot.file.name, made.name)
            self.settled(w)

    def rename(self, pairs):
        for old, new in pairs.items():
            if new.name in self.had.setdefault(who(old), set()) or photoshop.photo_of(old.stem) is not None:
                return
        for old, new in pairs.items():
            self.had[who(old)].update((old.name, new.name))
        self.say('renamed', *(f'{old.parent.name}/{old.name}>{new.parent.name}/{new.name}' for old, new in pairs.items()))
        self.renamed.update(old.parent for old in pairs)
        moved.change_names(pairs, companions=self.xmp == 'along')

    def outside(self):
        place, other = self.rng.permutation(np.array(self.folders, dtype=object))
        # (A photo that has nothing, and one record of the burst that has: wander.py on what is not looked for here.)
        files = sorted(path for path in place.iterdir() if path.suffix in KINDS)
        some = [path for path in files if path.suffix == '.jpg' or self.truth[who(path)] != {'versions': {0: (0., CatalogMark())}, 'snapshots': {}, 'album': set()}]
        kind = self.rng.integers(5)
        self.names += 1
        if kind == 0 and some:
            path = self.one(some)
            self.rename({path: path.with_name(f'N{self.names:03}{path.suffix}')})
        elif kind in (1, 2):
            ending = self.one(KINDS)
            group = [path for path in files if path.suffix == ending]
            if len(group) > 1:
                self.rename({path: group[(index + 1) % len(group)] for index, path in enumerate(group)})
        elif kind == 3 and not (self.xmp == 'left' and place in self.renamed):
            # (Files that stayed behind, in a folder that is then moved: whose they are is not known where the photo has nothing in the catalog.)
            index = self.folders.index(place)
            self.folders[index] = place.rename(place.with_name(f'F{self.names}'))
            self.say('folder moved', place.name, self.folders[index].name)
        elif kind == 4 and some:
            path = self.one(some)
            self.rename({path: other / f'M{self.names:03}{path.suffix}'})

    def check(self, w):
        inside = {}
        for one in w.catalog.album_photos(self.album.id)[0]:
            inside.setdefault(file_of(one.path), set()).add(number_of(one.path))
        store = EditStore(w.catalog.location)
        files = sorted({shot.file for shot in w.photos})
        states, marks = store.read_many(files), store.read_marks(files)
        for file in files:
            truth, copies = self.truth[who(file)], {copy.number: (copy.state.grade.exposure, copy.mark) for copy in store.copies.get(file, ())}
            stored = {0: (states[file].grade.exposure if file in states else 0., marks.get(file, CatalogMark())), **copies}
            shown = {number_of(shot.path): (shot.grade.exposure, shot.catalog_mark) for shot in w.photos if shot.file == file}
            tidy = lambda versions: {version: (round(value, 2), mark) for version, (value, mark) in versions.items()}
            kept = {(version, one.name): round(store.snapshot_state(path_of(file, version), one.made)[0].grade.exposure, 2)
                    for version in truth['versions'] for one in store.snapshots(path_of(file, version))}
            self.assertEqual((tidy(shown), tidy(stored), kept, inside.get(file, set())),
                             (truth['versions'],) * 2 + (truth['snapshots'], truth['album']), f'{file.name}, photo {who(file)}')
            self.count['photos looked at'] += 1


def main(sequences=24, first=0):
    count, failed = Counter(), []
    Walk.setUpClass()
    for seed in range(int(first), int(first) + int(sequences)):
        test = Walk()
        test.seed, test.count = seed, count
        result = unittest.TestResult()
        test.run(result)
        for _, text in (*result.failures, *result.errors):
            failed.append(seed)
            print(f'seed {seed} ({test.xmp}):', text[-1800:], '\n    '.join(test.log[-30:]), sep='\n', flush=True)
        print(seed, 'wrong' if failed and failed[-1] == seed else 'right', flush=True)
    for name, times in sorted(count.items()):
        print(f'{times:7} {name}')
    print(sequences, 'sequences,', len(set(failed)), 'went wrong:', *dict.fromkeys(failed))


if __name__ == '__main__':
    main(*sys.argv[1:])
