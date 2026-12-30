"""Huewright 3.0.1: what the window does with the files of cameras newer than the decoder.

A RAW that cannot be unpacked used to be a warning window ("incomplete, damaged") and an empty stage. It is the
camera's JPEG now, with what it is and why under it, and nothing to click away. A camera without colours of its own
says whose it has. The first version of both left things that these tests hold on to: the text over the picture stayed
in the former language when that was changed, a file without a JPEG was called one, the status line did not name the
file, colours of the camera's own that were never tried were called borrowed, exporting such a photo did nothing
at all, and Ctrl+E on it made the next export go out without its dialog.
"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QSettings, QSize  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from tone_relay import cameras, desktop  # noqa: E402
from tone_relay.exports import Formats  # noqa: E402
from tone_relay.i18n import localize, set_language  # noqa: E402
from synthetic_raw301 import jpeg_of, mosaic, scene, write_raw  # noqa: E402

SCENE = scene(960, 640)
SENSOR, JPEG = mosaic(SCENE), jpeg_of(SCENE)
TITLE = '相機 JPEG，不能當 RAW 編輯'
WHY = ('「{name}」是完整的，但這一版還不能解開它的壓縮格式（Sony Compressed / Compressed HQ）。'
       '可以先用 Adobe DNG Converter 轉成 DNG 再開啟，或在相機改用無失真壓縮。')


def has_chinese(text):
    return any('\u3000' <= char <= '\u9fff' or '\uff00' <= char <= '\uffef' for char in text)


class Window(unittest.TestCase):
    prefetch = '0'

    @classmethod
    def setUpClass(cls):
        off = patch.dict(os.environ, TONERELAY_RAW_UNPACK='0')      # its files stay closed, with the helper built or not
        off.start()
        cls.addClassCleanup(off.stop)
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def wait(self, predicate, message='timeout', seconds=90):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def pump(self, ms=80):
        end = monotonic() + ms / 1000
        while monotonic() < end:
            self.app.processEvents()
            sleep(.003)

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.photos = self.root / 'photos'
        self.photos.mkdir()
        environment = patch.dict(os.environ, TONERELAY_PREFETCH=self.prefetch, XDG_DATA_HOME=folder.name, XDG_CONFIG_HOME=folder.name)
        environment.start()
        self.addCleanup(environment.stop)
        self.addCleanup(set_language, 'zh-Hant')
        settings = QSettings(str(self.root / 'preferences.ini'), QSettings.Format.IniFormat)
        self.w = desktop.MainWindow(settings=settings, data_dir=folder.name)
        self.alerts = []
        self.w._alert = lambda title, text: self.alerts.append((title, text))
        self.w.resize(1500, 950)
        self.w.show()
        self.addCleanup(self.close_window)

    def close_window(self):
        w = self.w
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'saves and thumbnails')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def folder(self, **files):
        """Files by name (without the ending), each with the settings of `write_raw`; then the folder is opened."""
        for name, settings in files.items():
            write_raw(self.photos / f'{name}.ARW', **settings)
        self.w.browse_folder(self.photos)
        self.wait(lambda: len(self.w.photos) == len(files) and self.w.gallery_open, 'folder')

    def shot(self, name):
        return next(shot for shot in self.w.photos if shot.path.stem == name)

    def select(self, name):
        if self.w.gallery_open:
            self.w._set_gallery(False)
        self.w.list.setCurrentRow(self.w.photos.index(self.shot(name)))

    def settled(self):
        w = self.w
        self.wait(lambda: not w.jobs and not w.loading and not w.preview_running and not w.quick_pending, 'idle')
        self.pump()

    def show(self, name):
        self.select(name)
        self.settled()

    def refused(self, name, title=TITLE):
        """The stage, the lines under it and the tools for a photo that cannot be unpacked."""
        w, why = self.w, WHY.format(name=f'{name}.ARW')
        self.assertIs(w.stage_stack.currentWidget(), w.quick_look)
        self.assertEqual((w.quick_look.caption, w.quick_look.note), (title, why))
        self.assertEqual((w.status.text(), w.file_status.text()), (title, f'{name}.ARW   ·   {title}'))
        self.assertEqual((w.file_status.toolTip(), self.shot(name).entry.toolTip()), (why, why))
        self.assertFalse(w.preview_activity.isVisible())
        self.assertFalse(w.export_button.isEnabled() or w.match_button.isEnabled() or any(b.isEnabled() for b in w.fine_blocks))
        self.assertTrue(w.camera_note.isHidden())
        self.assertEqual(self.alerts, [])


REFUSED = dict(model='ILCE-7M5', jpeg=JPEG)
ORDINARY = dict(model='ILCE-7M4', sensor=SENSOR, jpeg=JPEG)


class Refused(Window):
    def test_it_is_the_cameras_picture_with_the_reason_and_no_window(self):
        self.folder(a=REFUSED, b=ORDINARY, c=dict(REFUSED, orientation=8))
        w = self.w
        self.wait(lambda: all(not shot.entry.icon().isNull() for shot in w.photos), 'thumbnails')   # no broken picture
        self.assertEqual(max(self.shot('a').entry.icon().availableSizes(), key=QSize.width).toTuple(), (168, 112))
        self.assertEqual(max(self.shot('c').entry.icon().availableSizes(), key=QSize.width).toTuple(), (112, 168))
        self.show('a')
        self.refused('a')
        self.assertEqual(w.quick_look.pixmap.size().toTuple(), (960, 640))
        self.show('b')                                              # an ordinary photo, and back
        self.assertIs(w.stage_stack.currentWidget(), w.canvas)
        self.assertEqual((w.file_status.toolTip(), w.export_button.isEnabled()), ('', True))
        self.show('a')
        self.refused('a')
        w._set_gallery(True)                                        # the grid, and back
        self.pump()
        self.show('a')
        self.refused('a')
        self.show('c')
        self.refused('c')
        self.assertEqual(w.quick_look.pixmap.size().toTuple(), (640, 960))

    def test_whichever_is_ready_first(self):
        self.folder(a=REFUSED, b=ORDINARY)
        w = self.w
        self.wait(lambda: not self.shot('a').entry.icon().isNull(), 'thumbnail')
        for name in ('quick_preview', 'load_photo'):
            self.show('b')
            w.quick_looks.clear()
            go, real = Event(), getattr(desktop, name)
            with patch.object(desktop, name, side_effect=lambda *args, **options: (go.wait(60), real(*args, **options))[1]):
                self.select('a')
                if name == 'quick_preview':
                    self.wait(lambda: self.shot('a') in w.load_failed and not w.loading, 'decode')
                    self.refused('a')                               # (over the thumbnail, not over nothing)
                    self.assertEqual(w.quick_look.pixmap.width(), 168)
                else:
                    self.wait(lambda: w.quick_look.pixmap.width() == 960, 'quick look')
                    self.assertEqual((w.quick_look.caption, w.quick_look.note), ('載入中…', ''))
                go.set()
                self.settled()
            self.refused('a')
            self.assertEqual(w.quick_look.pixmap.width(), 960)

    def test_one_without_any_jpeg_is_not_called_one(self):
        self.folder(a=dict(REFUSED, jpeg=None))
        self.show('a')
        self.refused('a', '無法開啟這張照片')
        self.assertTrue(self.w.quick_look.pixmap.isNull())

    def test_the_words_follow_the_language(self):
        self.folder(a=REFUSED, b=ORDINARY)
        self.show('a')
        w = self.w
        for code, title in (('en', 'Camera JPEG, not editable as RAW'), ('zh-Hans', '相机 JPEG，不能当 RAW 编辑'), ('zh-Hant', TITLE)):
            w._select_language(code)
            self.pump(20)
            self.assertEqual((w.quick_look.caption, w.status.text()), (title, title))
            self.assertEqual(w.file_status.text(), f'a.ARW   ·   {title}')
            texts = w.quick_look.note, w.file_status.toolTip(), self.shot('a').entry.toolTip(), w.quick_look.accessibleDescription()
            for text in texts:
                self.assertIn('Adobe DNG Converter', text)
                self.assertEqual(has_chinese(text), code != 'en', text)
                self.assertNotIn('壓' if code == 'zh-Hans' else '压', text)
            w.quick_look.grab()                                     # (it draws)
        w._select_language('en')
        self.show('b')
        self.show('a')
        self.assertFalse(has_chinese(w.quick_look.caption + w.quick_look.note + w.file_status.text()))

    def test_a_damaged_file_still_says_so(self):
        self.folder(a=dict(REFUSED, cut=.95), b=dict(ORDINARY, cut=.9))
        for name in ('a', 'b'):
            self.show(name)
            (title, text), = self.alerts
            self.assertEqual(title, '無法開啟這張照片')
            self.assertIn(f'「{name}.ARW」無法讀取：檔案不完整、已損壞', text)
            self.assertIsNot(self.w.stage_stack.currentWidget(), self.w.quick_look)
            self.assertEqual(self.w.file_status.text(), '尚未載入照片')
            self.alerts.clear()

    def test_exporting_it_and_taking_its_colours(self):
        self.folder(a=REFUSED, b=ORDINARY)
        self.show('a')
        w, why = self.w, WHY.format(name='a.ARW')
        w._export()
        self.assertEqual(self.alerts, [('匯出失敗', why)])
        self.alerts.clear()
        w.settings.setValue('export/done', True)
        w._export_previous()
        self.assertEqual(self.alerts, [('匯出失敗', why)])
        self.assertFalse(w.export_quietly)                          # the next export asks again
        self.alerts.clear()
        w._load_reference(self.shot('a').path)
        self.settled()
        self.assertEqual((self.alerts, w.reference), ([('無法開啟參考照片', why)], None))
        self.alerts.clear()
        told = []

        def closed(box, *_):
            localize(box)
            told.append((box.text(), box.detailedText()) if isinstance(box, QMessageBox) else type(box).__name__)
            return 0
        (self.root / 'out').mkdir()
        w._select_language('en')
        with patch.object(desktop, 'exec_localized', closed):
            w._run_batch(w.photos, None, self.root / 'out', '_x', Formats(jpeg=True))
            self.wait(lambda: w.batch_job is None and told, 'batch')
        (text, detail), = told
        self.assertIn('1 / 2', text)
        self.assertIn('“a.ARW” is complete', detail)
        self.assertFalse(has_chinese(text + detail), detail)
        self.assertEqual([path.name[0] for path in (self.root / 'out').iterdir()], ['b'])


class Ahead(Window):
    prefetch = '1'

    def test_as_a_neighbour_read_ahead_it_says_nothing(self):
        self.folder(a=REFUSED, b=ORDINARY)
        self.select('b')
        self.wait(lambda: self.shot('a') in self.w.load_failed, 'read ahead')
        self.settled()
        self.assertEqual((self.w.current, self.alerts), (self.shot('b'), []))
        self.assertIs(self.w.stage_stack.currentWidget(), self.w.canvas)
        self.assertTrue(self.w.file_status.text().startswith('b.ARW'))
        self.show('a')
        self.refused('a')


class Borrowed(Window):
    def test_whose_colours_it_has_is_said_in_every_language_and_gone_with_the_next_photo(self):
        data = dict(cameras.data())
        sony = dict(data['cameras']['Sony'], ILCE7M8={'name': 'ILCE-7M8', 'matrix': data['averages']['Sony'], 'level': 'usable'},
                    ILCE7M7={'name': 'ILCE-7M7', 'borrow': 'ILCE-7M5', 'level': 'borrowed'})
        data['cameras'] = dict(data['cameras'], Sony=sony)
        seen = patch.object(cameras, 'data', lambda: data)
        seen.start()
        self.addCleanup(seen.stop)
        self.folder(mean=dict(ORDINARY, model='ILCE-7M9'), unseen=dict(ORDINARY, model='ILCE-7M8'),
                    lent=dict(ORDINARY, model='ILCE-7M7'), z=ORDINARY)
        w = self.w
        for button in w.findChildren(desktop.QPushButton):
            if button.isCheckable() and '細節' in button.text() and not button.isChecked():
                button.setChecked(True)                             # 編輯 › 細節, folded at first
        expected = {
            'mean': (('暫用色彩', '這台相機還沒有專用色彩，暫用 Sony 各機型的平均。'), ('暂用色彩', '这台相机还没有专用色彩，暂用 Sony 各机型的平均。'),
                     ('Borrowed colors', 'This camera has no colors of its own yet. Using the average of Sony cameras.')),
            'lent': (('暫用色彩', '這台相機還沒有專用色彩，暫用 ILCE-7M5 的。'), ('暂用色彩', '这台相机还没有专用色彩，暂用 ILCE-7M5 的。'),
                     ('Borrowed colors', 'This camera has no colors of its own yet. Using the ILCE-7M5 colors.')),
            'unseen': (('色彩未驗證', '這台相機的專用色彩還沒有用實拍檔驗證過。'), ('色彩未验证', '这台相机的专用色彩还没有用实拍文件验证过。'),
                       ('Unverified colors', 'This camera’s own colors have not been checked with a real photo yet.'))}
        for name, texts in expected.items():
            self.show(name)
            for code, (short, note) in zip(('zh-Hant', 'zh-Hans', 'en'), texts):
                w._select_language(code)
                end = monotonic() + 5                           # (the new layout takes 8 to 28 ms here, and more on a hosted Windows)
                self.pump(30)
                while w.camera_note.height() < w.camera_note.heightForWidth(w.camera_note.width()) and monotonic() < end:
                    self.pump(30)
                self.assertEqual((w.camera_note.text(), w.camera_note.isHidden()), (note, False))
                self.assertGreaterEqual(w.camera_note.height(), w.camera_note.heightForWidth(w.camera_note.width()))
                self.assertEqual(w.file_status.text(), f'{name}.ARW   ·   960 × 640   ·   ARW   ·   {short}')
                self.assertEqual(w.file_status.toolTip(), note)
            w._select_language('zh-Hant')
            self.show('z')
            self.assertEqual((w.camera_note.isHidden(), w.file_status.toolTip()), (True, ''))
            self.assertEqual(w.file_status.text(), 'z.ARW   ·   960 × 640   ·   ARW')
        self.assertEqual(self.alerts, [])


if __name__ == '__main__':
    unittest.main()
