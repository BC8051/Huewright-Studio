"""2.8: the folders and the settings bear the product's name; those of ToneRelay are taken over once."""
import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time_ns
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QSettings

from tone_relay import former_name as F
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, file_signature


class Data(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.old, self.new = self.root / 'ToneRelay' / '拾色 RAW · ToneRelay', self.root / 'Huewright' / 'Data'
        self.photo = self.root / 'a.jpg'
        self.photo.write_bytes(b'x' * 100)

    def fill(self):
        store = EditStore(self.old / F.CATALOG)
        signature = file_signature(self.photo)
        store.save_many([(self.photo, signature, time_ns(), EditSettings(tone=12))],
                        marks=[(self.photo, signature, time_ns(), CatalogMark(4, 'blue', 1))])
        for name in ('models/subject/x/model.onnx', 'models/subject/active.json', 'thumbnails/ab/1.webp', 'presets/my.xmp'):
            (self.old / name).parent.mkdir(parents=True, exist_ok=True)
            (self.old / name).write_bytes(name.encode())
        return store

    def files(self, folder):
        return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob('*') if p.is_file() and p.name != F.CATALOG}

    def test_everything_is_there_under_the_new_name(self):
        self.fill()
        before = self.files(self.old)
        self.assertEqual(F.take_data(self.new, self.old), self.new)
        store = EditStore(self.new / F.CATALOG)
        self.assertEqual(store.read_many([self.photo])[self.photo].tone, 12)
        self.assertEqual(store.read_marks([self.photo])[self.photo], CatalogMark(4, 'blue', 1))
        self.assertEqual(self.files(self.new), before)
        self.assertEqual(self.files(self.old), before)                          # (for going back)
        self.assertEqual(list(self.new.parent.iterdir()), [self.new])
        # the list of installed models is a file of its own: installing one here does not change the old folder
        (self.new / 'models/subject/active.json').write_text('new')
        self.assertEqual(self.files(self.old), before)

    def test_once(self):
        store = self.fill()
        F.take_data(self.new, self.old)
        store.save_many([(self.photo, file_signature(self.photo), time_ns(), EditSettings(tone=99))])
        F.take_data(self.new, self.old)
        self.assertEqual(EditStore(self.new / F.CATALOG).read_many([self.photo])[self.photo].tone, 12)

    def test_a_catalog_that_another_version_is_writing(self):
        """What is committed is taken, what is not is not, and the copy is whole."""
        self.fill()
        with closing(sqlite3.connect(self.old / F.CATALOG)) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute("INSERT INTO deleted_photos VALUES ('committed', 1)")
            db.commit()
            db.execute("INSERT INTO deleted_photos VALUES ('open', 1)")
            F.take_data(self.new, self.old)
            db.rollback()
        with closing(sqlite3.connect(self.new / F.CATALOG)) as db:
            self.assertEqual(db.execute('SELECT path FROM deleted_photos').fetchall(), [('committed',)])

    def test_nothing_to_take_over(self):
        self.assertEqual(F.take_data(self.new, self.old), self.new)
        self.assertFalse(self.new.exists())

    def test_a_full_disk_or_a_damaged_catalog_stays_with_the_old_folder(self):
        self.fill()
        with patch.object(F.shutil, 'copy2', side_effect=OSError(28, 'No space left on device')), \
                self.assertLogs(F._LOG, 'WARNING'):
            self.assertEqual(F.take_data(self.new, self.old), self.old)
        self.assertEqual(list(self.new.parent.iterdir()), [])
        self.assertEqual(F.take_data(self.new, self.old), self.new)             # the next start
        with TemporaryDirectory() as other:
            target = Path(other) / 'Huewright' / 'Data'
            (self.old / F.CATALOG).write_bytes(b'not a database' * 100)
            with self.assertLogs(F._LOG, 'WARNING'):
                self.assertEqual(F.take_data(target, self.old), self.old)       # (repaired there, see EditStore)

    def test_where_hard_links_are_not_possible(self):
        self.fill()
        with patch.object(F.os, 'link', side_effect=OSError(1, 'Operation not permitted')):
            F.take_data(self.new, self.old)
        self.assertTrue((self.new / 'models/subject/x/model.onnx').is_file())
        self.assertFalse((self.new / 'thumbnails/ab/1.webp').exists())          # (made again)

    def test_an_interrupted_start_leaves_nothing(self):
        self.fill()
        left = self.new.with_name('Data.123.partial')
        left.mkdir(parents=True)
        F.take_data(self.new, self.old)
        self.assertFalse(left.exists())


def _links():
    """Whether this account may make symbolic links (on Windows only with a privilege or developer mode)."""
    with TemporaryDirectory() as folder:
        try:
            os.symlink(folder, Path(folder) / 'link', target_is_directory=True)
        except (OSError, NotImplementedError):
            return False
    return True


if _links():                # (defined only where it can run: a skipped test counts as a failure here)
    class Links(Data):
        def test_a_broken_link_is_left_behind_and_the_rest_is_taken_over(self):
            """It failed the takeover at every start: the program stayed in the folder of the former name for good."""
            self.fill()
            os.symlink(self.root / 'gone.xmp', self.old / 'presets' / 'broken.xmp')
            self.assertEqual(F.take_data(self.new, self.old), self.new)
            self.assertEqual((self.new / 'presets/my.xmp').read_bytes(), b'presets/my.xmp')
            self.assertFalse(os.path.lexists(self.new / 'presets' / 'broken.xmp'))
            self.assertEqual(EditStore(self.new / F.CATALOG).read_many([self.photo])[self.photo].tone, 12)

        def test_models_kept_on_another_drive_are_still_found(self):
            """A linked folder was not walked into, and the new folder came up without the models."""
            self.fill()
            drive = self.root / 'drive' / 'models'
            drive.parent.mkdir()
            (self.old / 'models').rename(drive)
            os.symlink(drive, self.old / 'models', target_is_directory=True)
            self.assertEqual(F.take_data(self.new, self.old), self.new)
            self.assertEqual((self.new / 'models/subject/x/model.onnx').read_bytes(), b'models/subject/x/model.onnx')
            self.assertTrue((self.new / 'models').is_symlink())
            self.assertEqual((drive / 'subject/x/model.onnx').read_bytes(), b'models/subject/x/model.onnx')


class Settings(unittest.TestCase):
    def test_read_once(self):
        with TemporaryDirectory() as folder:
            make = lambda name: QSettings(str(Path(folder) / name), QSettings.Format.IniFormat)
            old = make('old.ini')
            old.setValue('ui_language', 'en')
            old.setValue('workspace/mode', 'classic')
            old.sync()
            new = F.take_settings(make('new.ini'), old)
            self.assertEqual((new.value('ui_language'), new.value('workspace/mode')), ('en', 'classic'))
            new.setValue('ui_language', 'zh-Hant')
            new.sync()
            self.assertEqual(F.take_settings(make('new.ini'), old).value('ui_language'), 'zh-Hant')

    def test_folders(self):
        for name in F.log_folders()[:1]:
            self.assertIn('Huewright', name.parts)
            self.assertNotIn('ToneRelay', str(name))


if __name__ == '__main__':
    unittest.main()
