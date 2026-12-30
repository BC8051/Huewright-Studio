"""Eyes of two photos of one size and one time whose names are exchanged (3.2): the store goes by the picture."""
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tone_relay import eyes
from tone_relay.edit_state import file_signature
from tone_relay.eyes import Eye, EyeStore, Face, Found
from tone_relay.thumbnail_cache import ThumbnailCache

FIRST, SECOND, OTHER = (Found('faces', (x, .5), .2, (Face((x - .1, .3, x + .1, .7), (Eye(x, .5, .05),)),), None, (300, 200)) for x in (.2, .7, .5))


class Shot:
    """As much of a photo of the list as `MovedPhotos._forget_pictures` asks for."""
    def __init__(self, signature):
        self.signature, self.entry = signature, SimpleNamespace(setIcon=lambda _: None)


class ExchangedEyes32Tests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.a, self.b, self.alone = (self.folder / name for name in ('a.ARW', 'b.ARW', 'alone.ARW'))
        for path, byte, size in ((self.a, 1, 90_000), (self.b, 2, 90_000), (self.alone, 3, 95_000)):
            path.write_bytes(bytes([byte]) * size)
            os.utime(path, (1_790_000_000, 1_790_000_000))
        self.cache = ThumbnailCache(self.folder / 'thumbs')
        self.cache.listed({path: file_signature(path) for path in (self.a, self.b, self.alone)})

    def store(self):
        return EyeStore(self.folder / 'data', self.cache.shares)

    def exchange(self):
        aside = self.folder / 'aside'
        self.a.rename(aside)
        self.b.rename(self.a)
        aside.rename(self.b)

    def get(self, store, path):
        found = store.get(path, file_signature(path))
        return found and (found.source, found.point[0])

    def test_what_was_found_and_what_was_said_by_hand_go_along_with_the_picture(self):
        for fresh in (False, True):                     # (in one session, and with what is kept only)
            for order in ((self.a, self.b), (self.b, self.a)):
                with self.subTest(fresh=fresh, first=order[0].name), TemporaryDirectory() as data:
                    store = make = lambda: EyeStore(data, self.cache.shares)
                    store = make()
                    store.put(self.a, file_signature(self.a), FIRST)
                    store.put(self.b, file_signature(self.b), SECOND)
                    store.choose(self.a, file_signature(self.a), (.33, .4), FIRST)
                    store.keep_lids(self.a, file_signature(self.a), 'lids of a', 1)
                    self.exchange()
                    try:
                        store = make() if fresh else store
                        got = {path: (self.get(store, path), store.lids_of(path, file_signature(path), 1)) for path in order}
                        self.assertEqual(got, {self.a: (('faces', .7), None), self.b: (('user', .33), 'lids of a')})
                    finally:
                        self.exchange()
                    again = make() if fresh else store
                    self.assertEqual((self.get(again, self.a), self.get(again, self.b)), (('user', .33), ('faces', .7)))

    def test_a_place_written_after_the_exchange_does_not_take_the_other_ones(self):
        store = self.store()
        store.choose(self.a, file_signature(self.a), (.33, .4), FIRST)
        self.exchange()
        store.put(self.a, file_signature(self.a), SECOND)           # (searched, before anybody asked for the other)
        self.assertEqual((self.get(self.store(), self.a), self.get(self.store(), self.b)), (('faces', .7), ('user', .33)))
        store.forget(self.a)
        self.assertEqual((self.get(self.store(), self.a), self.get(self.store(), self.b)), (None, ('user', .33)))

    def test_when_the_window_sees_that_a_name_has_another_photo(self):
        """`moved_photos._forget_pictures`: nothing that can be told apart is lost; the rest is forgotten, as before."""
        store = self.store()
        store.choose(self.a, file_signature(self.a), (.33, .4), FIRST)
        store.put(self.alone, file_signature(self.alone), OTHER)
        self.exchange()
        for path in (self.a, self.b, self.alone):
            store.replaced(path)
        self.assertEqual([self.get(self.store(), path) for path in (self.a, self.b, self.alone)], [None, ('user', .33), None])

    def test_the_window_itself_does_not_forget_a_place_that_can_be_told_apart(self):
        from tone_relay.moved_photos import MovedPhotos
        store = self.store()
        store.choose(self.a, file_signature(self.a), (.33, .4), FIRST)
        self.exchange()
        shots = {path: Shot(file_signature(path)) for path in (self.a, self.b)}
        window = SimpleNamespace(thumb_cache=self.cache, photo_index=shots, thumbnail_requested=set(), quick_looks={}, prints_pool=None,
                                 eyes=SimpleNamespace(records={}, _kept=lambda name, *arguments: getattr(store, name)(*arguments)),
                                 _job=lambda work, _done, **_: work(None))
        MovedPhotos._forget_pictures(window, [self.a, self.b])
        self.assertEqual((self.get(self.store(), self.a), self.get(self.store(), self.b)), (None, ('user', .33)))

    def test_entries_of_earlier_versions_stay_and_earlier_versions_read_ours(self):
        store = EyeStore(self.folder / 'data')                      # (3.1.0 knows of no `shares`)
        store.choose(self.a, file_signature(self.a), (.33, .4), FIRST)
        store.put(self.b, file_signature(self.b), SECOND)
        store = self.store()
        self.assertEqual((self.get(store, self.a), self.get(store, self.b)), (('user', .33), ('faces', .7)))
        self.exchange()
        self.assertEqual((self.get(store, self.a), self.get(store, self.b)), (('faces', .7), ('user', .33)))
        with sqlite3.connect(self.folder / 'data' / 'eyes.sqlite3') as db:
            rows = dict(db.execute("SELECT path, found FROM eyes WHERE path NOT LIKE '#%'"))
            self.assertEqual(len(db.execute('SELECT * FROM eyes LIMIT 1').fetchone()), 7)       # (an earlier version writes seven values)
        db.close()
        self.assertEqual(set(rows), {str(self.a), str(self.b)})
        old = EyeStore(self.folder / 'data')
        self.assertEqual((self.get(old, self.a), self.get(old, self.b)), (('faces', .7), ('user', .33)))
        self.assertEqual(eyes.VERSION, 1)

    def test_only_photos_that_share_size_and_time_are_read(self):
        store, read, former = self.store(), [], eyes.content_of
        with patch.object(eyes, 'content_of', lambda path: (read.append(Path(path).name), former(path))[1]):
            store.put(self.alone, file_signature(self.alone), OTHER)
            self.assertEqual(self.get(store, self.alone), ('faces', .5))
            self.assertEqual(store.lids({path: file_signature(path) for path in (self.a, self.b, self.alone)}, 1), {})
            store.keep_lids(self.alone, file_signature(self.alone), 'x', 1)
            self.assertEqual(store.lids({path: file_signature(path) for path in (self.a, self.b, self.alone)}, 1), {self.alone: 'x'})
            self.assertEqual(read, [])
            self.get(store, self.a)
        self.assertEqual(read, ['a.ARW'])

    def test_two_equal_files_keep_their_places(self):
        """A copy of the photo beside it, made by a program that keeps its time."""
        self.b.write_bytes(self.a.read_bytes())
        os.utime(self.b, (1_790_000_000, 1_790_000_000))
        store = self.store()
        store.choose(self.a, file_signature(self.a), (.33, .4), FIRST)
        for _ in range(3):
            self.assertEqual((self.get(self.store(), self.a), self.get(self.store(), self.b)), (('user', .33),) * 2)


if __name__ == '__main__':
    unittest.main()
