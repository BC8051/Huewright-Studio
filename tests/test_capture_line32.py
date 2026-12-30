"""The two lines under the histogram (3.2): ISO, focal length, aperture and shutter; camera, lens and exposure bias.

What matters besides the texts: no file is read on the interface thread, going through a folder leaves no queue, and the
numbers of another photo are never on screen, not for one frame."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, current_thread, main_thread
from time import monotonic, perf_counter, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PIL import Image  # noqa: E402
from PySide6.QtCore import QItemSelectionModel, QSettings  # noqa: E402
from PySide6.QtGui import QFont, QFontMetrics  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget  # noqa: E402

from test_capture_info32 import ASCII, SHORT, SHOT, jpeg_of, tiff  # noqa: E402
from tone_relay import capture_info, capture_line  # noqa: E402
from tone_relay.capture_info import EMPTY, CaptureInfo  # noqa: E402
from tone_relay.i18n import DEFAULT_LANGUAGE, LANGUAGES, localize, set_language  # noqa: E402
from tone_relay.widgets import STYLE  # noqa: E402
from tone_relay.workspace_style import WORKSPACE_STYLE  # noqa: E402

XT5 = CaptureInfo('FUJIFILM', 'X-T5', 'XF18mmF2 R', False, 125, 18., 4., 1 / 160, 0.)


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        capture_info._kept.clear()
        self.addCleanup(capture_info._kept.clear)

    def until(self, true, seconds=20):
        end = monotonic() + seconds
        while not true() and monotonic() < end:
            self.app.processEvents()
            sleep(.001)
        self.assertTrue(true())

    def shown(self, line):
        """(the first line, the second): the whole texts. What is drawn is that, or the beginning of it with the whole in the tip:
        how much fits is up to the host's fonts, which are three times as wide on one as on another."""
        first, second = line.said()
        drawn = (line.nothing,) if line.nothing.isVisibleTo(line) else line.cells
        self.assertEqual(len(drawn), len(first))
        for control, whole in (*zip(drawn, first), (line.names, second[0]), (line.bias, second[1])):
            if control.text() != whole:
                self.assertTrue(whole.startswith(control.text().removesuffix('…')) and control is not line.bias, (control.text(), whole))
                self.assertEqual(control.toolTip(), whole.replace('<', '‹'))
            else:
                self.assertEqual(control.toolTip(), '')
        return first, second


class Line(Case):
    def setUp(self):
        super().setUp()
        # The style and the letters are given to a place of the line's own, not to the program: with the windows of other tests in
        # the same process the program takes a minute for each change.
        self.place = QWidget()
        self.addCleanup(self.place.deleteLater)
        self.place.setStyleSheet(STYLE + WORKSPACE_STYLE)
        self.place.resize(700, 300)
        self.place.show()
        self.addCleanup(set_language, DEFAULT_LANGUAGE)
        self.line = capture_line.CaptureLine()
        self.line.setParent(self.place)
        self.line.resize(300, self.line.sizeHint().height())
        self.line.show()

    def show_info(self, info, path='a.jpg'):
        with patch.object(capture_info, 'remembered', return_value=info), patch.object(self.line.reader, 'ask'):
            self.line.show_photo(path)
        return self.shown(self.line)

    def test_what_stands_where(self):
        self.assertEqual(self.show_info(XT5), (('ISO 125', '18 mm', 'f/4', '1/160 s'), ('FUJIFILM X-T5 · XF18mmF2 R', '')))
        bias = CaptureInfo('SONY', 'ILCE-7M5', '24-70mm F2.8', False, 100, 24., 2.8, .125, -.3)
        self.assertEqual(self.show_info(bias)[1], ('SONY ILCE-7M5 · 24-70mm F2.8', '-0.3 EV'))

    def test_what_is_missing(self):
        self.assertEqual(self.show_info(CaptureInfo('SONY', 'ILCE-7S', None, False, 800, 50., None, 1 / 60)),
                         (('ISO 800', '50 mm', '—', '1/60 s'), ('SONY ILCE-7S · —', '')))
        # a lens that does not come off is not missed, and neither is one of a camera nobody knows
        self.assertEqual(self.show_info(CaptureInfo('Canon', 'Canon PowerShot V1', None, True, 100, 25.6, 4.5, 1 / 2000))[1][0], 'Canon PowerShot V1')
        self.assertEqual(self.show_info(CaptureInfo('ACME', 'One', None, None, 100, 25.6, 4.5, 1 / 2000))[1][0], 'ACME One')
        self.assertEqual(self.show_info(EMPTY), (('沒有拍攝參數',), ('', '')))
        self.assertEqual(self.show_info(CaptureInfo('Hasselblad', 'X1D II 50C', None, False)), (('沒有拍攝參數',), ('Hasselblad X1D II 50C · —', '')))
        self.assertEqual(self.show_info(None, None), (('', '', '', ''), ('', '')))              # no photo: nothing at all

    def test_the_message_in_three_languages(self):
        for language, text in (('zh-Hant', '沒有拍攝參數'), ('zh-Hans', '没有拍摄参数'), ('en', 'No shooting data')):
            set_language(language)
            localize(self.line)
            self.line.retranslate()
            self.assertEqual(self.show_info(EMPTY)[0], (text,))
            self.assertEqual(self.line.accessibleName(), text)

    def fits(self, *what):
        """Nothing is drawn outside of its place, no place lies over another, and all are inside of the widget."""
        line = self.line
        boxes = [cell.geometry() for cell in line.cells]
        controls = (*line.cells, *(control for control in (line.names, line.bias, line.nothing) if control.isVisibleTo(line)))
        for control in controls:
            if control.text():
                self.assertGreaterEqual(control.width(), control.sizeHint().width(), (*what, control.text()))
                self.assertGreaterEqual(control.height(), control.sizeHint().height(), (*what, control.text()))
                self.assertTrue(line.rect().contains(control.geometry()), (*what, control.text(), control.geometry()))
        for left, right in zip(boxes, boxes[1:]):
            self.assertLess(left.right(), right.left(), what)
        if line.bias.text():
            self.assertLess(line.names.geometry().right(), max(line.bias.geometry().left(), 1), what)
        self.assertLess(max(control.geometry().bottom() for control in (*line.cells, line.nothing)), line.names.geometry().top(), what)

    def host(self, spacing=100, style=''):
        """Letters as another host has them: that wide (per cent of common ones, unless these are wider already: the boxes of a
        host without fonts), and with that style on top."""
        font = QFont(self.plain)
        common = max(1, min(QFontMetrics(font).averageCharWidth(), round(.6 * capture_line.pixels(font))))
        wide = max(0, common * spacing / 100 - QFontMetrics(font).averageCharWidth())
        self.place.setStyleSheet(STYLE + WORKSPACE_STYLE + style + f'QLabel {{ letter-spacing: {wide:.1f}px; }}')
        self.app.processEvents()

    def test_nothing_is_cut_but_the_names(self):
        """The longest values there are, from the narrowest panel to the widest, in three languages, with the letters of this
        host, with very wide ones (Windows without a screen: the values lay over one another), and where the message is lower or
        higher than the values (macOS: they were cut)."""
        long = CaptureInfo('NIKON CORPORATION', 'NIKON Z 6_3', 'NIKKOR Z 180-600mm f/5.6-6.3 VR with a longer name', False, 102400, 600.,
                           .95, 1 / 32000, 1 / 3)
        infos = long, XT5, CaptureInfo('A', 'B', None, None, 3276800, 1200., .95, 1 / 32000, -10 / 3), CaptureInfo(iso=100, shutter=30.), EMPTY
        self.plain = self.app.font()
        for spacing, style, step in ((100, '', 14), (130, '', 56), (180, '', 56), (300, '', 56), (100, 'QLabel#Muted { font-size: 7px; }', 98),
                                     (100, 'QLabel#Muted { font-size: 22px; }', 98), (100, 'QLabel { font-size: 21px; } QLabel#Meta { font-size: 19px; }', 98)):
            self.host(spacing, style)
            for language, _ in LANGUAGES:
                set_language(language)
                localize(self.line)
                self.line.retranslate()
                for info in infos:
                    for width in range(248, 641, step):
                        self.line.resize(width, self.line.sizeHint().height())
                        self.show_info(info)
                        self.fits(spacing, style, language, width)
                        cut = [cell.text() for cell, whole in zip(self.line.cells, self.line.values) if cell.text() != whole]
                        if cut:                                 # only when the smallest letters are too large
                            self.assertEqual(self.line.letters or 0, capture_line.SMALLEST, (spacing, style, width, cut))

    def test_the_values_get_smaller_before_they_are_cut(self):
        self.plain = self.app.font()
        self.host()
        self.show_info(XT5)
        usual = sum(self.line._fit(10 ** 4)[2]) + 3 * capture_line.CLOSEST
        seen = []
        for width in range(usual, 0, -4):                       # as narrow as it takes, whatever the font
            self.line.resize(width, self.line.sizeHint().height())
            self.fits(width)
            sizes = {capture_line.pixels(cell.font()) for cell in self.line.cells}
            self.assertEqual(len(sizes), 1)                     # (all four alike)
            seen.append((*sizes, any(cell.text() != whole for cell, whole in zip(self.line.cells, self.line.values))))
        self.assertFalse(seen[0][1])
        self.assertEqual(seen, sorted(seen, key=lambda one: (one[1], -one[0])))
        self.assertEqual({size for size, _ in seen}, set(range(capture_line.SMALLEST, seen[0][0] + 1)))
        self.assertEqual({size for size, cut in seen if cut}, {capture_line.SMALLEST})
        self.assertEqual(self.shown(self.line)[0], ('ISO 125', '18 mm', 'f/4', '1/160 s'))
        self.line.resize(usual, self.line.height())             # and back
        self.assertEqual((self.line.letters, [cell.text() for cell in self.line.cells]), (None, ['ISO 125', '18 mm', 'f/4', '1/160 s']))

    def test_the_layout_hears_of_another_height(self):
        """In a panel: the line stands as high as it wants to be after another language and another font, both ways."""
        panel = QWidget(self.place)
        layout = QVBoxLayout(panel)
        layout.addWidget(self.line)
        layout.addWidget(QLabel('below'), 1)
        panel.resize(300, 300)
        panel.show()
        self.plain = self.app.font()
        self.show_info(XT5)
        heights = set()
        for style in ('', 'QLabel#Muted { font-size: 7px; }', 'QLabel#Muted { font-size: 24px; }', 'QLabel#Meta { font-size: 20px; }', ''):
            self.host(100, style)
            for language in ('zh-Hant', 'en', 'zh-Hans', 'en', 'zh-Hant'):
                set_language(language)
                localize(self.line)
                self.line.retranslate()
                self.app.processEvents()
                self.assertEqual(self.line.height(), self.line.sizeHint().height(), (style, language))
                self.fits(style, language)
                heights.add(self.line.height())
                for info in (EMPTY, XT5):                       # (the height does not change from photo to photo)
                    self.show_info(info)
                    self.app.processEvents()
                    self.assertEqual(self.line.height(), max(self.line.height(), self.line.sizeHint().height()))
        self.assertGreater(len(heights), 1)

    def test_the_four_stand_evenly_and_still(self):
        other = CaptureInfo('FUJIFILM', 'X-T5', None, False, 6400, 200., 11., 1 / 8000)
        self.line.resize(3000, self.line.height())
        widest = 0
        for info in (XT5, other):
            self.show_info(info)
            widest = max(widest, *self.line._fit(3000)[2])
        quarter = widest + capture_line.CLOSEST
        self.line.resize(4 * quarter, self.line.height())
        self.show_info(XT5)
        middles = [cell.geometry().center().x() for cell in self.line.cells]
        self.assertTrue(all(abs(b - a - quarter) <= 1 for a, b in zip(middles, middles[1:])), middles)
        self.show_info(other)
        self.assertEqual(middles, [cell.geometry().center().x() for cell in self.line.cells])

    def test_names_that_are_too_long_are_cut_and_stand_whole_in_the_tip(self):
        info = CaptureInfo('SONY', 'ILCE-7RM5', 'E 28-200mm F2.8-5.6 <b>A071</b> with much more to say', False, 100, 28., 4., .01, 1.)
        first, (names, bias) = self.show_info(info)
        self.assertEqual(names, 'SONY ILCE-7RM5 · E 28-200mm F2.8-5.6 <b>A071</b> with much more to say')
        self.assertTrue(self.line.names.text().endswith('…'))
        self.assertEqual(bias, '+1 EV')                                                          # never the bias
        self.assertEqual(self.line.names.toolTip(), 'SONY ILCE-7RM5 · E 28-200mm F2.8-5.6 ‹b>A071‹/b> with much more to say')
        self.line.resize(4000, self.line.height())
        self.assertEqual(self.line.names.text(), names)
        self.assertEqual(self.line.names.toolTip(), '')


class Reading(Case):
    """The thread behind the line, with a reader that can be held up."""

    def setUp(self):
        super().setUp()
        self.line = capture_line.CaptureLine()
        self.addCleanup(self.line.deleteLater)
        self.read, self.gate, self.threads = [], Event(), set()
        self.gate.set()

        def cached(path):
            self.threads.add(current_thread())
            self.read.append(path)
            self.gate.wait(20)
            info = CaptureInfo('FUJIFILM', 'X-T5', f'lens of {path}', False, 100 + int(path), 35., 2., .01)
            capture_info._kept[path] = None, info
            return info
        for name, stand_in in (('cached', cached), ('remembered', lambda path: capture_info._kept.get(path, (None, None))[1])):
            patched = patch.object(capture_info, name, stand_in)
            patched.start()
            self.addCleanup(patched.stop)
        self.addCleanup(self.idle)              # (first of all: a thread left over would answer the next test)
        self.addCleanup(self.gate.set)

    def idle(self):
        self.until(lambda: not self.line.reader.running)
        self.app.processEvents()

    def test_through_a_folder_faster_than_the_disk(self):
        """The first is being read when thirty more go by: only the last of them is read, and no wrong number is ever seen."""
        self.gate.clear()
        self.line.show_photo('0')
        self.until(lambda: self.read == ['0'])
        for number in range(1, 31):
            self.line.show_photo(str(number), [str(number + 1)])
            self.app.processEvents()
            self.assertEqual(self.shown(self.line), (('', '', '', ''), ('', '')))
        self.gate.set()
        self.idle()
        self.assertEqual(self.read, ['0', '30', '31'])
        self.assertEqual(self.shown(self.line)[0][0], 'ISO 130')

    def test_an_answer_that_comes_too_late_is_dropped(self):
        self.line.show_photo('1')
        self.idle()
        self.assertEqual(self.shown(self.line)[0][0], 'ISO 101')
        self.gate.clear()
        self.line.show_photo('2')
        self.assertEqual(self.shown(self.line)[0], ('', '', '', ''))
        self.until(lambda: self.read[-1] == '2')
        self.line.show_photo('3')
        seen = []
        self.line.reader.arrived.connect(lambda path, _info: seen.append((path, self.shown(self.line)[0][0])))
        self.gate.set()
        self.idle()
        self.assertEqual(seen, [('2', ''), ('3', 'ISO 103')])

    def test_a_neighbour_is_there_at_once(self):
        photos = [type('Shot', (), {'path': str(number)})() for number in range(5)]
        self.line.show_row(photos, 1)
        self.idle()
        self.assertEqual(sorted(self.read), ['0', '1', '2', '3'])
        self.line.show_row(photos, 2)
        self.assertEqual(self.shown(self.line)[0][0], 'ISO 102')                    # without a turn of the event loop
        self.line.show_row(photos, 9)
        self.assertEqual(self.shown(self.line)[0], ('', '', '', ''))

    def test_never_on_the_interface_thread_and_no_thread_is_left(self):
        told = set()
        self.line.changed.connect(lambda: told.add(current_thread()))
        for number in range(8):
            self.line.show_photo(str(number))
            self.idle()
        self.assertNotIn(main_thread(), self.threads)
        self.assertEqual(told, {main_thread()})
        self.assertFalse([thread for thread in self.threads if thread.is_alive() and not thread.join(5) and thread.is_alive()])

    def test_the_line_goes_away_while_a_file_is_read(self):
        self.gate.clear()
        line = capture_line.CaptureLine()
        line.show_photo('7')
        self.until(lambda: '7' in self.read)
        reader = line.reader
        import shiboken6
        shiboken6.delete(line)
        failed = []
        with patch('threading.excepthook', failed.append):
            self.gate.set()
            self.until(lambda: not reader.running)
        self.assertEqual(failed, [])


class Window(Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        import tone_relay.desktop as desktop
        cls.home = TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(cls.home.cleanup)
        settings = QSettings(str(Path(cls.home.name) / 'p.ini'), QSettings.Format.IniFormat)
        cls.w = w = desktop.MainWindow(settings=settings, data_dir=cls.home.name)
        w.background_looks = False
        w.show()
        cls.photos = Path(cls.home.name).resolve() / 'photos'
        cls.photos.mkdir()
        for number in range(6):
            exif = {**SHOT, 34855: (SHORT, 100 * (number + 1)), 42036: (ASCII, f'Lens {number}')}
            Image.new('RGB', (90, 60), (40 * number, 90, 60)).save(cls.photos / f'p{number}.jpg', exif=b'Exif\0\0' + tiff('SONY', 'ILCE-1', exif))
        w.add_files(sorted(cls.photos.iterdir()))

    @classmethod
    def tearDownClass(cls):
        w = cls.w
        w._save_catalog()
        end = monotonic() + 60
        while (w.jobs or w.pending_saves) and monotonic() < end:
            cls.app.processEvents()
            sleep(.002)
        w.close()

    def setUp(self):
        super().setUp()
        self.w._set_gallery(False)
        self.w.list.setCurrentRow(0)
        self.settled(0)

    def settled(self, row):
        w = self.w
        self.until(lambda: w.current is w.photos[row] and w.capture_line.info is not None)
        self.assertEqual(self.shown(w.capture_line)[0][0], f'ISO {100 * (row + 1)}')
        self.assertEqual(self.shown(w.capture_line)[1][0], f'SONY ILCE-1 · Lens {row}')

    def test_between_the_histogram_and_the_clipping_warning(self):
        w = self.w
        layout = w.scopes.parentWidget().layout()
        self.assertEqual(layout.indexOf(w.capture_line), layout.indexOf(w.scopes) + 1)
        self.assertGreater(w.clipping_toggle.mapTo(w, w.clipping_toggle.rect().topLeft()).y(),
                           w.capture_line.mapTo(w, w.capture_line.rect().bottomLeft()).y())

    def test_no_file_is_read_on_the_interface_thread(self):
        """The arrow keys, the grid, the information of the photo: it was read there, up to 0.85 s for a RAW."""
        w, threads, look = self.w, [], capture_info._look

        def watched(path):
            threads.append(current_thread())
            return look(path)
        capture_info._kept.clear()
        with patch.object(capture_info, '_look', watched):
            w._toggle_info()
            self.addCleanup(w._toggle_info)
            for row in (1, 2, 3, 4, 5, 2):
                w._step_photo(row - w.list.currentRow())
                self.settled(row)
                self.assertIn(f'ISO {100 * (row + 1)}', w.info_label.text())
                self.assertIn(f'p{row}.jpg', w.info_label.text())
            w._set_gallery(True)
            w.list.setCurrentRow(4)
            self.settled(4)
        self.assertTrue(threads)
        self.assertNotIn(main_thread(), threads)

    def test_the_information_never_shows_another_photos_numbers(self):
        w = self.w
        w._toggle_info()
        self.addCleanup(w._toggle_info)
        capture_info._kept.clear()
        with patch.object(w.capture_line.reader, 'ask'):                # (the disk does not answer)
            w.list.setCurrentRow(3)
            self.assertTrue(w.info_label.text().endswith('p3.jpg'))
            self.assertNotRegex(w.info_label.text(), 'ISO|SONY|mm|Lens')
            self.assertEqual(self.shown(w.capture_line)[0], ('', '', '', ''))
        w.capture_line.show_row(w.photos, 3)
        self.settled(3)
        self.assertIn('ISO 400', w.info_label.text())

    def test_the_arrow_keys(self):
        w = self.w
        seen = []
        w.capture_line.changed.connect(lambda: seen.append((w.capture_line.path, self.shown(w.capture_line)[0][0])))
        for step in (1, 1, 1, 1, 1, -1, -1, 1, 1):
            w._step_photo(step)
            self.app.processEvents()
        self.settled(5)
        for path, shown in seen:
            self.assertIn(shown, ('', f'ISO {100 * (int(path.stem[1]) + 1)}'))

    def test_the_grid_shows_the_chosen_photo(self):
        w = self.w
        w._set_gallery(True)
        for row in (3, 1):
            w.list.setCurrentRow(row, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            self.settled(row)
        w.list.setCurrentRow(4, QItemSelectionModel.SelectionFlag.Select)     # one more: the last one chosen
        self.settled(4)
        self.assertTrue(w.capture_line.isVisibleTo(w.scopes.parentWidget()))

    def test_stays_with_the_waveform_and_goes_with_the_histogram(self):
        w = self.w
        w.scope_picker.setCurrentIndex(w.scope_picker.findData('waveform'))
        self.addCleanup(w.scope_picker.setCurrentIndex, 0)
        self.assertFalse(w.capture_line.isHidden())
        w._toggle_histogram()
        self.assertTrue(w.capture_line.isHidden() and w.scopes.isHidden())
        w._toggle_histogram()
        self.assertFalse(w.capture_line.isHidden() or w.scopes.isHidden())
        self.settled(0)

    def test_a_photo_taken_from_the_list_takes_its_numbers_along(self):
        w = self.w
        extra = self.photos.parent / 'extra.jpg'
        extra.write_bytes(jpeg_of(tiff('SONY', 'ILCE-1', {**SHOT, 34855: (SHORT, 25600)})))
        w.add_files([extra])
        row = next(index for index, shot in enumerate(w.photos) if shot.path == extra)
        w.list.setCurrentRow(row, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        self.until(lambda: self.shown(w.capture_line)[0][0] == 'ISO 25600')
        w._remove_selected()
        self.until(lambda: extra not in {shot.path for shot in w.photos})
        self.until(lambda: w.capture_line.path == w.current.path and w.capture_line.info is not None)
        self.assertNotEqual(self.shown(w.capture_line)[0][0], 'ISO 25600')

    def test_the_smallest_window_in_every_language(self):
        w = self.w
        size = w.size()
        self.addCleanup(w.resize, size)
        self.addCleanup(w._select_language, DEFAULT_LANGUAGE)
        w._show_edit_panel()
        w.resize(1030, 670)
        for language in ('zh-Hant', 'en', 'zh-Hans', 'zh-Hant'):         # (to letters that are higher, and to lower ones)
            w._select_language(language)
            self.app.processEvents()
            line = w.capture_line
            self.assertGreaterEqual(line.width(), 248, language)                    # (the widths `Line` goes through)
            # (as wide as the histogram; with letters three times as wide the whole panel is wider than its place)
            self.assertLessEqual(line.geometry().right(), w.scopes.geometry().right(), language)
            self.assertGreaterEqual(line.height(), line.sizeHint().height())


CLOSING = '''
import os, sys, time
from pathlib import Path
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication
from tone_relay import capture_info, desktop
home = Path(sys.argv[1])
app = QApplication([])
def stuck(path):
    print('reading', flush=True)
    time.sleep(600)
capture_info.cached = stuck
w = desktop.MainWindow(settings=QSettings(str(home / 'p.ini'), QSettings.Format.IniFormat), data_dir=str(home / 'data'))
w.show()
w.capture_line.show_photo(home / 'a.jpg')
QTimer.singleShot(300, w.close)
app.exec()
print('closed', w.closed, flush=True)
'''


class Closing(unittest.TestCase):
    def test_a_drive_that_does_not_answer_holds_nothing_up(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            began = perf_counter()
            ended = subprocess.run([sys.executable, '-c', CLOSING, folder], capture_output=True, text=True, timeout=120,
                                   cwd=Path(__file__).resolve().parents[1])
            self.assertEqual((ended.returncode, ended.stdout.split()), (0, ['reading', 'closed', 'True']), ended.stderr[-2000:])
            self.assertLess(perf_counter() - began, 60)


if __name__ == '__main__':
    unittest.main()
