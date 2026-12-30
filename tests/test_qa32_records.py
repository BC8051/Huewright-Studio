"""3.2, the deep test of what is stored: faults found by the random runs of benchmarks/integration32 (damaged.py, wander.py), each made small."""
from base64 import b64encode
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from tone_relay import sidecar  # noqa: E402
from tone_relay.color import Color  # noqa: E402
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, encode_state, file_signature  # noqa: E402


def edited(exposure):
    return EditSettings(grade=Color(exposure=exposure))


class Folder(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.store = EditStore(self.folder / 'data' / 'c.sqlite3')

    def photo(self, name, content=None):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content or name.encode() * 40)
        return path


class Damaged(Folder):
    """A bit of the catalog has changed on the disk. SQLite does not notice that; the photos beside the damaged one have to open."""
    def setUp(self):
        super().setUp()
        self.photos = [self.photo(f'IMG_{number:04}.jpg') for number in range(300)]
        self.now = {path: file_signature(path) for path in self.photos}
        self.store.save_many([(path, now, 5, edited(.5)) for path, now in self.now.items()],
                             marks=[(path, now, 5, CatalogMark(3, f'tag{path.stem[4:]}')) for path, now in self.now.items()])

    def places(self, text):
        data, at, found = self.store.location.read_bytes(), -1, []
        while (at := data.find(text, at + 1)) >= 0:
            found.append(at)
        return data, found

    def test_one_letter_of_a_tag_does_not_close_the_folder(self):
        data, (at, *_) = self.places(b'tag0200')
        self.store.location.write_bytes(data[:at] + b'\xf4' + data[at + 1:])
        marks = EditStore(self.store.location).read_marks(self.photos)
        self.assertEqual((len(marks), {mark.rating for mark in marks.values()}), (300, {3}))
        self.assertEqual(marks[self.photos[200]].tag, '\ufffdag0200')

    def test_nor_does_one_letter_of_a_name_wherever_it_stands(self):
        data, found = self.places(b'IMG_0200.jpg')
        self.assertGreaterEqual(len(found), 6)              # (in three tables and their indexes)
        for at in found:
            for letter in (b'O', b'\xf4'):
                with self.subTest(at=at, letter=letter):
                    self.store.location.write_bytes(data[:at + 1] + letter + data[at + 2:])
                    again = EditStore(self.store.location)
                    states, marks = again.read_many(self.photos), again.read_marks(self.photos)
                    self.assertGreaterEqual(min(len(states), len(marks)), 299)
                    with closing(sqlite3.connect(self.store.location)) as db:       # (the names were damaged in one place only)
                        self.assertEqual({count for count, in db.execute('SELECT count(*) FROM edits UNION ALL SELECT count(*) FROM photo_marks')}, {300})

    def test_nor_does_a_letter_of_a_column(self):
        self.store.backup()
        data, found = self.places(b'state BLOB')
        self.assertGreaterEqual(len(found), 3)
        for at in found:
            with self.subTest(at=at):
                self.store.location.write_bytes(data[:at] + b'\xf4' + data[at + 1:])
                again = EditStore(self.store.location)
                self.assertEqual((len(again.read_many(self.photos)), len(again.read_marks(self.photos))), (300, 300))


class Nested(Folder):
    def test_a_record_nested_too_deep_is_one_that_cannot_be_read(self):
        photo = self.photo('a.jpg')
        packet = sidecar.packet_for(photo, edited(.5), CatalogMark(4), adobe=False)
        record = b64encode(encode_state(edited(.5), path=photo))
        self.assertIn(record, packet)
        deep = b64encode(zlib.compress(b'{"version":1,"settings":' + b'[' * 200_000))
        (self.folder / 'a.jpg.xmp').write_bytes(packet.replace(record, deep))
        contents = sidecar.find(photo).contents
        self.assertEqual((contents.unread, contents.state, contents.rating), (True, None, 4))


if __name__ == '__main__':
    unittest.main()
