"""Which earlier record of the catalog belongs to a photo that was renamed or moved (EditStore.find_moved, no Qt).

By size and time, as since 2.8: the only record whose file is gone for the only photo, or the one of the same name in another
folder. Where several fit (3.2), by the content of the files: the fingerprint that was stored with a record (photo_prints.py)
and that of the photo, read now. The number the file system has for a file only says where nothing has happened and nothing
has to be read; it never decides who gets the edits.

What is not clear is nobody's: the photo is counted as unsure, and nothing is applied."""
from collections import Counter
from concurrent.futures import CancelledError
from dataclasses import replace
from pathlib import Path

from . import photo_prints
from .edit_state import CatalogMark, MovedRecord, _folded, _gone, _key, _kin, _left_file, file_signature, same_file

UNSURE = object()


class Alike:
    """The records and photos of one size and one time."""
    def __init__(self):
        self.records, self.placeless, self.photos = [], [], []      # names, photo_prints.Left, paths
        self.names = set()              # of the photos, without their folders
        self.crowd = 0                  # all that are known of this size and time: records, and photos with one or without
        # Of the records: whose file is gone, and in whose place is another photo by now, as far as can be told unread.
        self.away = self.taken = None
        self.looks = None


class Search:
    """One search. `listed`: path -> signature of all photos asked about; `photos`: those the catalog has nothing for.
    `brought`: {path: whether it was written here for a photo of this name} of photos that show what a settings file says.
    `copies`: only virtual copies are looked for, for photos that have their edits."""

    def __init__(self, store, photos, back, stop=lambda: False, brought=None, copies=False):
        self.copies = copies
        self.store, self.photos, self.back, self.stop, self.brought = store, photos, back, stop, brought or {}
        self.listed = {**photos, **back}
        self.names = {_key(path): path for path in self.listed}
        self.looked = {}                # path -> fingerprint of its file, read in this search
        self.nodes, self.fresh = {}, {}     # files that are what they were under another number; with another header
        self.strangers = {}             # path -> the fingerprint of the photo whose edits it shows
        self.rows, self.texts, self.groups, self.folded = {}, {}, {}, {}

    # ---- reading ----
    def content(self, path):
        """The fingerprint of a file, read now. Not from an earlier look in this session: what is applied goes by it."""
        if self.stop():
            raise CancelledError
        if path not in self.looked:
            self.looked[path] = self.store.content(path, self.listed.get(path))
        return self.looked[path]

    # ---- 1: photos that show the edits of another one, which had their name ----
    def check_names(self, wait):
        for path, row in self.store.doubtful(self.listed, wait).items():
            text = self.content(path)
            if text is None:
                continue                    # (it cannot be read now)
            if text == row.text:
                self.nodes[_key(path)] = getattr(self.listed[path], 'node', '')
            elif path in self.photos or photo_prints.same_picture(text, row.text):  # (the record of one of `photos` says nothing)
                self.fresh[_key(path)] = self.listed[path], text
            else:
                self.strangers[path] = row.text

    # ---- 2: what can be meant for one another ----
    def gather(self, wanted, rows, texts, placeless):
        self.rows, self.texts = rows, texts
        for kind, items in (('records', ((name, row[0]) for name, row in rows.items())),
                            ('placeless', ((one, one.signature) for one in placeless)), ('photos', wanted.items())):
            for item, signature in items:
                group = self.groups.setdefault(_kin(signature), {}).setdefault(tuple(signature), Alike())
                getattr(group, kind).append(item)
                group.crowd += kind != 'photos'
                if kind == 'photos':
                    group.names.add(item.name)
        for signature in self.listed.values():
            group = self.groups.get(_kin(signature), {}).get(tuple(signature))
            if group is not None:
                group.crowd += 1
        for name in rows:
            self.folded.setdefault(_folded(name), []).append(name)

    def near(self, signature):
        """The groups a photo of this size and time belongs to (more than one: disks that keep local times, `same_file`)."""
        groups = [group for of, group in self.groups.get(_kin(signature), {}).items() if same_file(of, signature)]
        for group in groups:
            if group.away is None:          # (worked out once, not for each photo: 2500 files of one time took 12 s)
                group.away = [name for name in group.records if _gone(name, None, self.rows[name][0])]
                here = set(group.away)
                group.taken = [name for name in group.records
                               if name in self.texts and name not in here and not self.is_home(name)]
        return groups

    def is_home(self, name):
        """Whether the file at a record's path is the one it was made for, as far as that is known without reading."""
        try:
            path = self.names.get(name)
            now = self.listed[path] if path is not None else file_signature(Path(name))
            return name in self.nodes or name in self.fresh or self.store._stays(self.texts[name].node, now, name)
        except OSError:
            return True

    def twins(self, groups, look, mine):
        """Whether another of these photos looks the same."""
        for group in groups:
            if group.looks is None:
                texts = [text for path in group.photos if (text := self.content(path)) is not None]
                group.looks = {like: Counter(map(like, texts)) for like in photo_prints.LOOKS}
        return sum(group.looks[look][mine] for group in groups) > 1

    # ---- 3: whose record it is ----
    def newest(self, names):
        return max(names, key=lambda name: self.rows[name][1])

    def by_content(self, path, text, away, taken, placeless, groups):
        """-> the record's name, a photo_prints.Left, UNSURE; None: none of the records with a fingerprint is this photo's."""
        for look in photo_prints.LOOKS:                 # (exactly; else but for the header, which may be another by now)
            mine = look(text)
            hits = [name for name in away if name in self.texts and look(self.texts[name].text) == mine]
            # (A name another photo has now. Has it this picture as well, this one is a copy of it, and was not renamed.)
            hits += [name for name in taken if look(self.texts[name].text) == mine
                     and (other := self.content(self.names.get(name, Path(name)))) is not None
                     and not photo_prints.same_picture(other, text)]
            spare = [] if hits else [one for one in placeless if look(one.text) == mine]
            if not hits and not spare:
                continue
            named = [name for name in hits if Path(name).name == path.name]
            if named:
                return self.newest(named)
            if len(hits) > 1 or self.twins(groups, look, mine):
                return UNSURE
            return hits[0] if hits else max(spare, key=lambda one: one.revision)
        return None

    def by_size_and_time(self, path, now, away, groups):
        """As before 3.2, for records without a fingerprint. -> the record's name, UNSURE or None."""
        named = [name for name in away if Path(name).name == path.name]
        if named:
            return self.newest(named)
        candidates = [name for name in away if self.rows[name][0] == tuple(now)]
        if not candidates:
            return None
        if len(candidates) > 1:
            left = [name for name in candidates if _left_file(name)]
            if len(left) == 1:              # (its settings file is still where the photo was last)
                candidates = left
        if len(candidates) == 1 and sum(len(group.photos) for group in groups) == 1:
            return candidates[0]
        # (Not said of a photo when the record is that of another one here, by its name.)
        return None if any(Path(name).name in group.names for name in candidates for group in groups) else UNSURE

    def decide(self, path, now):
        """The record of one photo: its name, a photo_prints.Left, UNSURE or None."""
        own, groups = _key(path), self.near(now)
        away = [name for group in groups for name in group.away if name != own]
        # (One name but for its case: Windows and macOS say that it is still there.)
        away += [name for name in self.folded.get(_folded(own), ()) if name != own and name not in away
                 and same_file(self.rows[name][0], now) and _gone(name, path, self.rows[name][0])]
        taken = [name for group in groups for name in group.taken if name != own and name not in away]
        placeless = [one for group in groups for one in group.placeless]
        printed = [name for name in away if name in self.texts]
        # (One record and one photo, and nothing else of their size and time: those say enough. A frame of a burst that alone was
        # renamed is not the one whose file is missing because no other was renamed.)
        crowd = sum(group.crowd for group in groups) > 2
        if not (path in self.strangers or taken or placeless or crowd and printed):
            return self.by_size_and_time(path, now, away, groups)
        text = self.content(path)
        if text is None:
            return UNSURE if away else None
        found = self.by_content(path, text, away, taken, placeless, groups)
        if self.brought.get(path) and found is not UNSURE and not (isinstance(found, str) and Path(found).name == path.name):
            # What it shows comes from a settings file of its name, which was written for another photo and stayed behind.
            former = [name for name in printed if Path(name).name == path.name]
            if former:
                self.strangers[path] = self.texts[self.newest(former)].text
        if found is not None:
            return found
        bare = [name for name in away if name not in self.texts]
        if path in self.strangers:          # (its name says nothing any more)
            return UNSURE if any(self.rows[name][0] == tuple(now) for name in bare) else None
        return self.by_size_and_time(path, now, bare, groups)

    # ---- all of it ----
    def run(self, wait):
        """-> ({path: MovedRecord}, how many could not be told apart)."""
        store = self.store
        if not self.copies:
            self.check_names(wait)
        wanted = {**self.photos, **{path: self.listed[path] for path in self.strangers}}
        self.gather(wanted, *store._run(lambda db: store._candidates(db, {size for size, _ in wanted.values()}, self.copies), wait))
        chosen = {path: self.decide(path, now) for path, now in wanted.items()}
        taken = {name for kin in self.groups.values() for group in kin.values() for name in group.taken or ()}

        def read(db):
            made = {}
            for path, one in chosen.items():
                record = (None if one is None or one is UNSURE else
                          store._left_record(db, one, path) if isinstance(one, photo_prints.Left) else
                          store._moved_record(db, one, path, self.rows[one][1]))
                if path in self.strangers:  # (its edits are another photo's: they go, whether it has any of its own or not)
                    record = replace(record or MovedRecord('', None, CatalogMark()), takes=self.strangers[path])
                made[path] = record and replace(record, there=one in taken, own=self.looked.get(path) or '')
            return made

        made = store._run(read, wait)
        back = {path: now for path, now in self.back.items() if path not in self.strangers}
        ends = store._run(lambda db: store._journeys(db, back), wait)
        for path, text in ends.items():     # (back at a path it was brought over from: is it that photo?)
            if text and (mine := self.content(path)) is not None and not photo_prints.same_picture(mine, text):
                del back[path]
        made.update(store._run(lambda db: store._came_back(db, back), wait))
        store._renew_prints(self.nodes, self.fresh)
        return ({path: record for path, record in made.items() if record is not None},
                sum(one is UNSURE and path not in self.brought for path, one in chosen.items()))    # (those have their edits)
