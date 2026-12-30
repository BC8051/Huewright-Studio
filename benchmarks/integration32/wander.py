"""Photos that are edited, renamed, exchanged, moved, thrown away and put back, imported and sent through Photoshop, in random order: is every edit on its photo?

    PYTHONPATH=. python benchmarks/integration32/wander.py [sequences=240] [first seed=0]

The catalog alone, used as the window uses it (moved_photos._look_for_moved, ._apply_moved; no .xmp). Every file says in its content which photo it is,
and `Truth` knows what the user gave it: edits, rating, tag and flag of the photo and of each virtual copy, snapshots, places in albums, what a rule gave. After every
opening of a folder each photo must have exactly that. The files: bursts of one size and one time as .RAF, .ORF beside .ORI, RAW with JPEG, edited TIFFs (these two with
times of their own)."""
from collections import Counter
from dataclasses import dataclass, field, replace
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import time_ns

import numpy as np

from tone_relay import card_import, photo_copies, photoshop
from tone_relay.card_journal import Journal
from tone_relay.color import Color
from tone_relay.copy_settings import modified
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, _key, file_signature
from tone_relay.open_rules import Gift, Rule
from tone_relay.photo_copies import path_of

STAMP = 1_700_000_000 * 10**9
SIZES = {'.RAF': 230_000, '.JPG': 60_000, '.ORF': 210_000, '.ORI': 210_000, '.tif': 90_000}
NOTHING = 0., CatalogMark()


def state_of(value):
    return EditSettings(grade=Color(exposure=value)) if value else EditSettings()


@dataclass
class Truth:
    versions: dict = field(default_factory=lambda: {0: NOTHING})        # number -> (exposure, mark)
    snapshots: dict = field(default_factory=dict)                       # (number, name) -> exposure
    albums: set = field(default_factory=set)                            # (album, number)
    given: float | None = None
    top: int = 0                                                        # the highest number of a copy there ever was

    def everything(self):
        return dict(versions=self.versions, snapshots=self.snapshots, albums=self.albums, given=self.given)


def make(path, number):
    """The file of photo `number`: its size and time are those of its kind."""
    size = SIZES[path.suffix]
    body = np.random.default_rng(number).bytes(size - 12)
    path.write_bytes(b'PHOTO%07d' % number + body)
    # (The RAW files are a burst of one moment. The others are ordinary photos, each with a time of its own.)
    os.utime(path, ns=(STAMP + (number * 10**9 if path.suffix in ('.tif', '.JPG') else 0),) * 2)
    return path


def who(path):
    with open(path, 'rb') as file:
        return int(file.read(12)[5:])


class Session:
    """The catalog between the start of the program and its end, as the window uses it."""
    def __init__(self, world):
        self.world, self.store = world, EditStore(world.root / 'data' / 'c.sqlite3')
        self.shots = {}             # path (of photo or copy) -> [exposure, mark]
        self.signatures = {}

    def open(self, folder):
        store, world = self.store, self.world
        gone = store.deleted()
        paths = sorted(path for path in folder.iterdir() if path.suffix in SIZES and path not in gone)
        paths = list(photoshop.beside(paths))
        self.signatures = {path: file_signature(path) for path in paths}
        doubted = store.doubtful(self.signatures)
        states, marks = store.read_many(paths), store.read_marks(paths)
        self.shots = {path: [states[path].grade.exposure if path in states else 0., marks.get(path, CatalogMark())] for path in paths}
        for path in paths:
            self.shots.update({path_of(path, copy.number): [copy.state.grade.exposure, copy.mark] for copy in store.copies.get(path, ())})
        photos, back, others = {}, {}, set()
        for path in paths:
            plain = (not modified(states.get(path, EditSettings())) and self.shots[path][1] == CatalogMark() and not store.copies.get(path)
                     and path not in store.with_snapshots)
            rows = path in store.with_snapshots or path in store.with_albums or path in store.given
            if not modified(states.get(path, EditSettings())) and self.shots[path][1] == CatalogMark() and store.of_another(path, self.signatures[path]):
                others.add(path)
                photos[path] = self.signatures[path]
            elif not (plain and not rows):
                back[path] = self.signatures[path]
            else:
                photos[path] = self.signatures[path]
        found, unsure = store.find_moved(photos, back=back, others=others)
        bare = store.unprinted(self.signatures)
        store.make_prints({path: self.signatures[path] for path in bare})
        world.count['unsure'] += unsure
        self.apply(found)
        world.count['recognised'] += len(found)
        return len(doubted), unsure

    def apply(self, found):
        store, edits, marks = self.store, [], []
        found = {path: record for path, record in found.items() if record.old or record.takes}
        for path, record in found.items():
            state = EditSettings() if record.state is None and record.takes else record.state
            shot, was = self.shots[path], list(self.shots[path])
            if state is not None:
                shot[0] = state.grade.exposure
            if record.mark is not None:
                shot[1] = record.mark
            if shot[0] != was[0] or record.takes:
                edits.append(path)
            if shot[1] != was[1] or record.takes:
                marks.append(path)
            here = {number_of(one) for one in self.shots if one != path and one.parent.parent == path}
            for copy in record.copies:
                self.shots[path_of(path, copy.number)] = [copy.state.grade.exposure, copy.mark]
                here.discard(copy.number)
                edits.append(path_of(path, copy.number))
                marks.append(path_of(path, copy.number))
            for number in here:                     # (of the photo that had this name)
                store.gone_copies.add(_key(path_of(path, number)))
                edits.append(path_of(path, number))
        pairs = {record.old: path for path, record in found.items() if record.old and not record.there and not record.kept}
        store.note_moved(pairs, kept={(record.kept, record.old): path for path, record in found.items() if record.kept})
        store.bind({path: record.own for path, record in found.items()})
        store.due_rows.update((_key(path), record) for path, record in found.items() if record.takes)
        rows = {path: (self.signatures[path], record) for path, record in found.items() if (record.snapshots or record.albums or record.opened) and not record.takes}
        if rows:
            store.bring_rows(rows)
        self.save(edits, marks)

    def save(self, edits, marks=()):
        """Edits and marks, each in its own transaction, then the fingerprints."""
        store, now = self.store, time_ns()
        of = lambda path: self.signatures[file_of(path)]
        if edits:
            store.save_many([(path, of(path), now, state_of(self.shots[path][0])) for path in edits])
        if marks:
            store.save_many([], marks=[(path, of(path), now, self.shots[path][1]) for path in marks if _key(path) not in store.gone_copies])
        for path in [path for path in edits if _key(path) in store.gone_copies]:
            store.gone_copies.discard(_key(path))
            self.shots.pop(path, None)
        files = {file_of(path) for path in (*edits, *marks)}
        store.make_prints({path: self.signatures[path] for path in files if not store.has_read(path, self.signatures[path])})


def number_of(path):
    return photo_copies.number_of(path)


def file_of(path):
    return Path(photo_copies.file_of(path))


class World:
    def __init__(self, root, seed, count):
        self.root, self.rng, self.count = root, np.random.default_rng(seed), count
        self.truth, self.next, self.log, self.names, self.tiffs, self.had = {}, 1, [], 0, set(), {}
        self.folders = [root / 'photos' / name for name in 'AB']
        self.trash, self.gone = root / 'trash', {}      # number -> its file there
        for folder in (*self.folders, self.trash, root / 'card' / 'DCIM' / '100'):
            folder.mkdir(parents=True)
        for stem in range(4):
            for ending in (('.RAF', '.JPG'), ('.ORF', '.ORI'), ('.RAF',), ('.ORF', '.JPG', '.ORI'))[stem]:
                self.new(self.folders[0] / f'DSCF{stem:04}{ending}')
        for stem in range(3):
            self.new(self.folders[1] / f'P{stem}.RAF')
        # Three more frames of the burst with edits, in a folder nobody opens. Without them (every fourth sequence) a frame that was never
        # edited is not moved: where one record and one photo alone have a size and a time, and the photo was renamed or moved after the
        # record was made, those say enough (docs/studio/CATALOG-3.2.md), and it is offered the edits. Known, not looked for here.
        self.witnesses = seed % 4 != 0
        elsewhere = root / 'photos' / 'C'
        elsewhere.mkdir()
        store = EditStore(root / 'data' / 'c.sqlite3')
        for index, ending in enumerate(('.RAF', '.RAF', '.ORF', '.ORI') if self.witnesses else ()):
            path = self.new(elsewhere / f'W{index}{ending}')
            store.save_many([(path, file_signature(path), 5, state_of(1.5))])
            store.make_prints({path: file_signature(path)})
        self.albums = []
        session = Session(self)
        self.albums = [session.store.add_album(name).id for name in ('one', 'two')]
        session.store.save_rules([(None, Rule('r', denoise=20))])

    def new(self, path):
        number, self.next = self.next, self.next + 1
        self.truth[number] = Truth()
        return make(path, number)

    def one(self, options):
        options = sorted(options)
        return options[int(self.rng.integers(len(options)))] if options else None

    def files(self, folder=None):
        return [path for place in ([folder] if folder else self.folders) if place.is_dir() for path in place.iterdir() if path.suffix in SIZES]

    def say(self, *what):
        self.log.append(' '.join(map(str, what)))
        self.count[what[0]] += 1

    # ---- what the user does in the program ----
    def edit(self, session, path):
        number, version = who(path), self.one([0, *(n for n in self.truth[who(path)].versions if n)])
        truth, where = self.truth[number], path_of(path, version)
        kind = self.rng.integers(10)
        value = round(float(self.rng.uniform(-4, 4)), 3) or .1
        mark = CatalogMark(int(self.rng.integers(6)), f't{number}-{len(self.log)}', int(self.rng.integers(-1, 2)))
        store, now = session.store, session.signatures[path]
        if kind <= 2:
            session.shots[where][0] = value
            session.save([where])
            truth.versions[version] = value, truth.versions[version][1]
            self.say('edited', path.name, version, value)
        elif kind == 3:
            session.shots[where][1] = mark
            session.save([], [where])
            truth.versions[version] = truth.versions[version][0], mark
            self.say('rated', path.name, version, mark.tag)
        elif kind == 4:
            truth.top += 1
            made = path_of(path, truth.top)
            session.shots[made] = [value, mark]
            session.save([made], [made])
            truth.versions[truth.top] = value, mark
            self.say('copy', path.name, truth.top, value)
        elif kind == 5 and version and truth.versions[0] != NOTHING:
            # (Of a photo with nothing but copies: one that is deleted after a journey is there again when the photo is back where it was. Known.)
            store.gone_copies.add(_key(where))
            session.save([where])
            del truth.versions[version]
            truth.snapshots = {key: one for key, one in truth.snapshots.items() if key[0] != version}
            truth.albums = {key for key in truth.albums if key[1] != version}
            self.say('copy deleted', path.name, version)
        elif kind in (6, 7):
            name = f's{len(self.log)}'
            store.add_snapshot(where, now, name, state_of(value))
            truth.snapshots[version, name] = value
            store.make_prints({path: now})
            self.say('snapshot', path.name, version, name, value)
        elif kind == 8:
            album = self.one(self.albums)
            if (album, version) in truth.albums:
                store.set_in_album(album, [where], False)
                truth.albums.discard((album, version))
                self.say('out of album', path.name, version)
            else:
                store.put_in_album(album, [(where, now)])
                truth.albums.add((album, version))
                store.make_prints({path: now})
                self.say('album', path.name, version)
        elif kind == 9 and truth.given is None and not version and path not in store.given:
            store.keep_given([store.give(path, now, Gift(state_of(value), ('r',)))])
            truth.given = value
            store.make_prints({path: now})
            self.say('rule', path.name, value)

    # ---- what happens to the files ----
    def rename(self, pairs):
        """All at once. -> whether it was done: an ordinary photo does not get a name again that it once had to give to another one. (What was
        made for that one under the name in between, snapshots say, is then seen beside its earlier edits: known, and not repaired.)"""
        for old, new in pairs:
            if old.suffix in ('.tif', '.JPG') and new.name in self.had.setdefault(who(old), set()):
                return False
        for old, new in pairs:
            self.had.setdefault(who(old), set()).update((old.name, new.name))
        held = []
        for index, (old, new) in enumerate(pairs):
            aside = old.with_name(f'~{index}')
            old.rename(aside)
            held.append((aside, new))
        for aside, new in held:
            assert not new.exists(), new
            aside.rename(new)
        return True

    def outside(self):
        kind, place = self.rng.integers(10), self.one(self.folders)
        files = self.files(place)
        fresh = lambda path: path.with_name(f'N{self.names:03}{path.suffix}')
        self.names += 1
        if not self.witnesses and kind in (0, 5):
            files = [path for path in files if path.suffix in ('.tif', '.JPG') or self.truth[who(path)].everything() != Truth().everything()]
        if kind == 0 and files:
            path = self.one(files)
            self.rename([(path, fresh(path))])
            self.say('renamed', path.name, fresh(path).name)
        elif kind in (1, 2):                    # two of a kind change names, or all of them in a ring
            ending = self.one(SIZES)
            group = sorted(path for path in files if path.suffix == ending)
            if len(group) > 1:
                group = group if kind == 2 else [group[i] for i in self.rng.permutation(len(group))[:2]]
                if self.rename([(path, group[(index + 1) % len(group)]) for index, path in enumerate(group)]):
                    self.say('exchanged', *(path.name for path in group))
        elif kind == 3 and files:               # the ORF is called as the ORI was, and the other way round
            path = self.one(files)
            twin = next((path.with_suffix(ending) for ending in ('.ORI', '.ORF', '.JPG', '.RAF') if path.suffix != ending and path.with_suffix(ending).exists()), None)
            if twin is not None and twin.suffix in ('.ORI', '.ORF') and path.suffix in ('.ORI', '.ORF'):
                self.rename([(path, twin), (twin, path)])
                self.say('ORF/ORI exchanged', path.name)
        elif kind == 4:                         # a folder moves
            index = self.folders.index(place)
            target = place.with_name(f'{place.name[0]}{self.names}')
            place.rename(target)
            self.folders[index] = target
            self.say('folder moved', place.name, target.name)
        elif kind == 5 and files:               # a photo goes to the other folder
            path, other = self.one(files), self.folders[1 - self.folders.index(place)]
            target = other / path.name if not (other / path.name).exists() else fresh(other / path.name)
            path.rename(target)
            self.say('moved', path.name, target.parent.name, target.name)
        elif kind == 6 and len(files) > 3:      # thrown away
            path = self.one(files)
            number = who(path)
            self.gone[number] = path.rename(self.trash / f'{number}{path.suffix}')
            self.say('thrown away', path.name, number)
        elif kind == 7 and self.gone:           # and put back, under some name
            number = self.one(self.gone)
            path = self.gone.pop(number)
            target = place / f'{self.one(["DSCF0001", "DSCF0002", "P1", f"R{self.names}"])}{path.suffix}'
            target = fresh(target) if target.exists() or target.name in self.had.get(number, ()) else target
            path.rename(target)
            self.say('put back', target.name, number)
        elif kind == 8 and files:               # a TIFF for Photoshop, made by the program and saved there
            path = self.one(files)
            made = place / f'{photoshop.name_for(path, place)}.tif'
            assert photoshop.photo_of(made.stem) is not None and not made.exists()
            # (Under a name an edited one had that was thrown away it is that photo, changed by another program: what the name has stays with it.)
            if made.name not in self.tiffs:
                self.tiffs.add(made.name)
                self.new(made)
                self.say('Photoshop', path.name, made.name)
        elif kind == 9:                         # a card with three frames of the same size and time
            card = self.root / 'card'
            for old in (card / 'DCIM' / '100').iterdir():
                old.unlink()
            made = [self.new(card / 'DCIM' / '100' / f'DSCF{index:04}{ending}') for index, ending in enumerate(('.RAF', '.ORF', '.ORI'))]
            before = {path: who(path) for path in files}
            with Journal(self.root / 'data' / 'card-import.sqlite3') as journal:
                result = card_import.run(card_import.scan(card), card_import.Choice(card, place, role='r'), journal)
            assert result.copied == 3 and not result.failed, result
            now = {path: who(path) for path in self.files(place)}
            assert before.items() <= now.items() and sorted(now.values()) == sorted((*before.values(), *map(who, made)))
            self.say('card', place.name)

    def check(self, session):
        """Each photo has what it was given, and nothing else."""
        store = session.store
        inside = {}
        for album in self.albums:
            for one in store.album_photos(album)[0]:
                inside.setdefault(file_of(one.path), set()).add((album, number_of(one.path)))
        fresh = EditStore(store.location)               # (as it is stored, not as this session has it)
        paths = [path for path in session.signatures]
        states, marks = fresh.read_many(paths), fresh.read_marks(paths)
        for path in paths:
            number = who(path)
            truth, copies = self.truth[number], {copy.number: (copy.state.grade.exposure, copy.mark) for copy in fresh.copies.get(path, ())}
            found = dict(versions={0: (states[path].grade.exposure if path in states else 0., marks.get(path, CatalogMark())), **copies},
                         snapshots={(version, one.name): round(fresh.snapshot_state(path_of(path, version), one.made)[0].grade.exposure, 3)
                                    for version in truth.versions for one in fresh.snapshots(path_of(path, version))},
                         albums=inside.get(path, set()), given=fresh.states[fresh.given[path].name].grade.exposure if path in fresh.given else None)
            found['given'] = None if found['given'] is None else round(found['given'], 3)
            wanted = truth.everything()
            shown = {number_of(one): (round(value, 3), mark) for one, (value, mark) in session.shots.items() if file_of(one) == path}
            assert shown == wanted['versions'], (path.name, number, 'shown', shown, wanted['versions'])
            for what in wanted:
                assert found[what] == wanted[what], (path.name, number, what, 'is', found[what], 'and was', wanted[what])
            self.count['photos looked at'] += 1


def sequence(seed, count):
    with TemporaryDirectory() as folder:
        world = World(Path(folder).resolve(), seed, count)
        try:
            for _ in range(8):
                session = Session(world)
                for place in world.rng.permutation(2):
                    session.open(world.folders[place])
                    world.say('opened', world.folders[place].name)
                    world.check(session)
                    for _ in range(world.rng.integers(1, 7)):
                        path = world.one(session.signatures)
                        if path is not None:
                            world.edit(session, path)
                    world.check(session)
                for _ in range(world.rng.integers(1, 5)):
                    world.outside()
        except Exception as error:                  # noqa: BLE001
            return f'{type(error).__name__}: {error}', world.log
    return None, world.log


def main(sequences=240, first=0):
    count, failed = Counter(), Counter()
    for seed in range(int(first), int(first) + int(sequences)):
        error, log = sequence(seed, count)
        if error:
            failed[seed] = 1
            if len(failed) <= 4:
                print(f'seed {seed}, {len(log)} steps: {error[:900]}\n    ' + '\n    '.join(log[-40:]))
    for name, times in sorted(count.items()):
        print(f'{times:7} {name}')
    print(sequences, 'sequences,', len(failed), 'went wrong:', *list(failed)[:30])
    return bool(failed)


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
