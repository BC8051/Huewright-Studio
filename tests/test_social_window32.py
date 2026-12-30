"""The windows for a collage and for before and after (3.2): `social_window`, from the menu to the file."""
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
from threading import Barrier, Event, current_thread, main_thread
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QEvent, QModelIndex, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QImage, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QPushButton, QScrollArea  # noqa: E402
import tifffile  # noqa: E402

import test_export_versions_window32 as versions32  # noqa: E402
from tone_relay import desktop, exports, imaging, social_export, social_layout, social_window  # noqa: E402
from tone_relay.color import Color  # noqa: E402
from tone_relay.edit_state import EditSettings, encode_state  # noqa: E402
from tone_relay.i18n import LANGUAGES, localize, tr  # noqa: E402
from tone_relay.social_layout import Cell, Collage, Pair  # noqa: E402
from tone_relay.social_window import CollageWindow, PairWindow  # noqa: E402


def seen(widget):
    """The widget as RGB numbers."""
    image = widget.grab().toImage().convertToFormat(QImage.Format.Format_RGB888)
    rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    return rows[:, :image.width() * 3].reshape(image.height(), image.width(), 3).astype(int)


class Window(versions32.Window):
    def open(self, count=1, select=True):
        """Photos of different shapes, each with a colour of its own and a bright right end."""
        for number in range(count):
            size = ((360, 240), (240, 360), (300, 300))[number % 3]
            ramp = np.linspace(.3, 1., size[0])[None, :, None] * np.array(((220, 60, 40), (50, 200, 70), (60, 80, 230))[number % 3])
            Image.fromarray(np.broadcast_to(ramp, (size[1], size[0], 3)).astype(np.uint8)).save(self.photos / f'IMG_{number}.jpg', quality=98)
        self.w.add_files(sorted(self.photos.iterdir()))
        self.until(lambda: len(self.w.photos) == count and self.w.current is not None and self.w.current.photo is not None and not self.w.preview_running, 'opened')
        if select:
            self.w.list.selectAll()
            self.w._sync_photo_menu()

    def made(self, kind, wait=True, prepare=lambda dialog: None):
        shots = self.w._selected_photos() if kind is CollageWindow else [self.w.current]
        dialog = kind(self.w, self.w._sheet_entries(shots), self.out, self.settings)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.reject)
        prepare(dialog)
        dialog.show()
        if wait:
            self.computed(dialog)
        return dialog

    def computed(self, dialog):
        self.until(lambda: len(dialog.found) == len(dialog.reader.tasks), 'the preview')

    def answering(self, prepare, kind=(CollageWindow, PairWindow)):
        def run(box):
            if isinstance(box, kind):
                self.computed(box)
                prepare(box)
                box.check()
                return box.result()
            self.said.append((box.text(), box.informativeText(), box.detailedText()))
            return 0
        return patch.object(social_window, 'exec_localized', side_effect=run)

    def tiff(self, dialog, edge=600):
        dialog.kind.setCurrentIndex(dialog.kind.findData('tiff'))
        dialog.dimensions.setCurrentIndex(dialog.dimensions.findData(-1))
        dialog.edge.setValue(edge)

    def ended(self):
        self.until(lambda: self.said and self.w.export_job is None, 'the message')

    @staticmethod
    def mouse(widget, kind, point):
        held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
        button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
        event = QMouseEvent(kind, point, widget.mapToGlobal(point), button, held, Qt.KeyboardModifier.NoModifier)
        {QEvent.Type.MouseButtonPress: widget.mousePressEvent, QEvent.Type.MouseMove: widget.mouseMoveEvent,
         QEvent.Type.MouseButtonRelease: widget.mouseReleaseEvent}[kind](event)

    def pull(self, sheet, place, by):
        left, top, scale = sheet._area()
        box = sheet.places[place]
        start = QPointF(left + (box[0] + box[2] / 2) * scale, top + (box[1] + box[3] / 2) * scale)
        self.mouse(sheet, QEvent.Type.MouseButtonPress, start)
        self.mouse(sheet, QEvent.Type.MouseMove, start + QPointF(by[0] * scale / 2, by[1] * scale / 2))
        self.mouse(sheet, QEvent.Type.MouseMove, start + QPointF(by[0] * scale, by[1] * scale))
        self.mouse(sheet, QEvent.Type.MouseButtonRelease, start + QPointF(by[0] * scale, by[1] * scale))


class Menu(Window):
    def test_when_the_two_commands_can_be_used(self):
        w = self.w
        w._sync_photo_menu()
        self.assertEqual((w.collage_action.isEnabled(), w.pair_action.isEnabled()), (False, False))
        self.open(10, select=False)
        for count, enabled in ((1, False), (2, True), (9, True), (10, False)):
            w.list.clearSelection()
            for row in range(count):
                w.list.item(row).setSelected(True)
            w._sync_photo_menu()
            self.assertEqual(w.collage_action.isEnabled(), enabled, count)
            self.assertEqual(w.collage_action.text(), '拼圖…' if enabled else '拼圖…（先選取 2～9 張照片）')
            self.assertTrue(w.pair_action.isEnabled())
            if not enabled:
                with patch.object(w, '_ask_sheet', side_effect=AssertionError('asked')):
                    w._make_collage()
        w.list.item(5).setSelected(False)
        w.export_job = -1
        try:
            w._sync_photo_menu()
            self.assertEqual((w.collage_action.isEnabled(), w.pair_action.isEnabled()), (False, False))
            with patch.object(w, '_ask_sheet', side_effect=AssertionError('asked')):
                w._make_collage(), w._make_pair()
        finally:
            w.export_job = None


class Collages(Window):
    def test_from_the_menu_to_the_file(self):
        self.open(3)
        w = self.w
        for number, shot in enumerate(w.photos):
            w._read_external_settings(shot)
            shot.grade = Color(exposure=.2 * number)
        before = [(encode_state(EditSettings.from_edit(shot)), shot.path.read_bytes()) for shot in w.photos]
        history = len(w.undo_history)

        def fill_in(dialog):
            self.assertEqual(dialog.name.text(), 'IMG_0_collage')
            self.tiff(dialog)
            dialog.rows.setCurrentIndex(social_layout.ARRANGEMENTS[3].index((2, 1)))
            dialog.gap.slider.setValue(6), dialog.margin.slider.setValue(10)
            dialog.paper.picker.setCurrentIndex(1)
            dialog.strip.model().moveRow(QModelIndex(), 0, QModelIndex(), 3)        # the first photo to the end
            dialog.choose(1)
            dialog.fill.setCurrentIndex(1)
        with self.answering(fill_in):
            w.collage_action.trigger()
            self.assertTrue(w._exporting())
            self.assertEqual((w.lens_export_stop.text(), w.lens_export_stop.isHidden()), ('停止匯出', False))
            self.ended()
        self.assertEqual(self.said, [('IMG_0_collage.tif', '', '')])
        self.assertTrue(w.lens_export_stop.isHidden())
        layout = Collage((2, 1), (Cell(), Cell(False), Cell()), '4:5', .03, .05, '#000000')
        order = [w._snapshot(w.photos[number]) for number in (1, 2, 0)]
        path, = social_export.collage(order, layout, 600, exports.Target(self.out, 'again', exports.Formats(tiff=True, plain_names=True)))
        np.testing.assert_array_equal(tifffile.imread(self.out / 'IMG_0_collage.tif'), tifffile.imread(path))
        self.assertEqual([(encode_state(EditSettings.from_edit(shot)), shot.path.read_bytes()) for shot in w.photos], before)
        self.assertEqual(len(w.undo_history), history)
        # the settings come back, the next file does not take the place of the first
        kept = json.loads(self.settings.value('social/collage'))
        self.assertEqual({name: kept[name] for name in ('rows', 'ratio', 'gap', 'margin', 'colour', 'kind', 'edge')},
                         {'rows': [2, 1], 'ratio': '4:5', 'gap': .03, 'margin': .05, 'colour': '#000000', 'kind': 'tiff', 'edge': 600})
        self.said.clear()
        with self.answering(lambda dialog: self.assertEqual((dialog.rows.currentData(), dialog.gap.share(), dialog.paper.name(), dialog.long_edge),
                                                            ((2, 1), .03, '#000000', 600))):
            w._make_collage()
            self.ended()
        self.assertEqual(self.written(), ['IMG_0_collage.tif', 'IMG_0_collage_02.tif', 'again.tif'])

    def test_the_preview_is_what_is_written(self):
        self.open(3)
        dialog = self.made(CollageWindow)
        self.tiff(dialog)
        self.pull(dialog.sheet, 0, (0, 4000))                   # its upper end (the place is wider than the photo)
        dialog.choose(1)
        dialog.fill.setCurrentIndex(1)
        dialog.sheet.chosen = -1                                # (the frame round the chosen one is not part of the picture)
        picture = seen(dialog.sheet)
        order, layout = dialog.layout_()
        self.assertEqual(layout.cells[0], Cell(True, .5, 0.))
        photos = [dialog.entries[number].photo for number in order]
        path, = social_export.collage(photos, layout, 600, exports.Target(self.out, 'sheet', exports.Formats(tiff=True, plain_names=True)))
        written = tifffile.imread(path)
        left, top, scale = dialog.sheet._area()
        ratio = picture.shape[1] / dialog.sheet.width()
        rows, columns = np.meshgrid(np.arange(20, 580, 7), np.arange(20, 460, 7), indexing='ij')
        shown = picture[((top + (rows + .5) * scale) * ratio).astype(int), ((left + (columns + .5) * scale) * ratio).astype(int)]
        apart = np.abs(shown - written[rows, columns] / 257).max(2)
        self.assertLess(np.median(apart), 3)
        self.assertGreater((apart < 12).mean(), .96)            # (all but the edges, where a pixel may lie beside)

    def test_a_photo_is_pulled_in_its_place(self):
        self.open(2)
        dialog = self.made(CollageWindow)                       # (both tall and narrow; the first photo is wide)
        sheet = dialog.sheet
        self.pull(sheet, 0, (30, 25))
        cell = dialog.cells[0]
        self.assertTrue(0 < cell.x < .5)
        self.assertEqual((cell.y, dialog.chosen, dialog.cells[1]), (.5, 0, Cell()))
        self.assertTrue(dialog.centre.isEnabled())
        dialog.centre.click()
        self.assertEqual(dialog.cells[0], Cell())
        self.pull(sheet, 0, (-9999, 0))
        self.assertEqual(dialog.cells[0], Cell(True, 1., .5))
        dialog.fill.setCurrentIndex(1)
        self.pull(sheet, 0, (30, 0))
        self.assertEqual(dialog.cells[0], Cell(False, 1., .5))  # (a whole photo has nowhere to go)
        self.mouse(sheet, QEvent.Type.MouseButtonPress, QPointF(1, 1))      # beside the sheet
        self.assertIsNone(sheet.held)
        self.pull(sheet, 1, (0, 0))
        self.assertEqual((dialog.chosen, dialog.strip.currentRow(), dialog.which.text()), (1, 1, '2. IMG_1.jpg'))

    def test_the_part_that_is_shown_goes_with_the_photo(self):
        self.open(4)
        dialog = self.made(CollageWindow)
        dialog._put(0, Cell(True, .1, .5))
        dialog.choose(0)
        self.assertEqual((dialog.earlier.isEnabled(), dialog.later.isEnabled()), (False, True))
        dialog.later.click(), dialog.later.click()
        self.assertEqual((dialog.order, dialog.chosen, dialog.which.text()), ([1, 2, 0, 3], 2, '3. IMG_0.jpg'))
        dialog.earlier.click()
        self.assertEqual(dialog.order, [1, 0, 2, 3])
        dialog.choose(3)
        self.assertEqual((dialog.earlier.isEnabled(), dialog.later.isEnabled()), (True, False))
        dialog.strip.insertItem(0, dialog.strip.takeItem(3))    # (what Qt does where it cannot move a row)
        order, layout = dialog.layout_()
        self.assertEqual((order, layout.cells), ((3, 1, 0, 2), (Cell(), Cell(), Cell(True, .1, .5), Cell())))

    def test_the_window_answers_while_the_photos_are_computed(self):
        self.open(3)
        gate, threads, real = Event(), [], social_export.shown
        self.addCleanup(gate.set)

        def slow(*arguments, **options):
            threads.append(current_thread())
            gate.wait(20)
            return real(*arguments, **options)
        with patch.object(social_export, 'shown', slow):
            dialog = self.made(CollageWindow, wait=False)
            self.until(lambda: threads, 'begun')
            self.assertEqual([dialog.words_for(number) for number in range(3)], ['計算中…'] * 3)
            seen(dialog.sheet)
            dialog.gap.slider.setValue(12)
            dialog.later.click()
            self.pull(dialog.sheet, 1, (20, 0))                 # (nothing to pull yet)
            self.assertEqual(dialog.cells, [Cell()] * 3)
            self.assertTrue(dialog.go.isEnabled())
            dialog.reject()                                     # the first ends, the others are not begun
            gate.set()
            threads[0].join(20)
            self.app.processEvents()
            self.assertEqual((len(threads), threads[0].is_alive(), dialog.found), (1, False, {}))
        self.assertIsNot(threads[0], main_thread())

    def test_the_window_and_the_sheet_open_photos_at_the_same_time(self):
        """Both are in the decoder at once (each waits there for the other), and both get their photo: neither may hold something
        the other one needs."""
        self.open(2)
        real, meeting, met = imaging.load_photo, Barrier(2), []

        def together(*arguments, **options):
            if len(met) < 2:
                met.append(current_thread().name)
                meeting.wait(20)
            return real(*arguments, **options)
        other = self.w.photos[1]
        self.until(lambda: other.photo is not None and not self.w.loading, 'the photo beside it')
        entries = [replace(entry, photo=replace(entry.photo, preview=None)) for entry in self.w._sheet_entries(self.w._selected_photos())]
        with patch.object(imaging, 'load_photo', together), patch.object(desktop, 'load_photo', together):
            other.photo = None
            dialog = CollageWindow(self.w, entries, self.out, self.settings)
            self.addCleanup(dialog.deleteLater)
            self.addCleanup(dialog.reject)
            self.w._load_source(other)
            self.until(lambda: len(dialog.found) == 2 and other.photo is not None, 'both')
        self.assertEqual((len(set(met)), meeting.broken, all(dialog.found.values())), (2, False, True))

    def test_a_photo_that_cannot_be_read(self):
        self.open(3)
        (self.photos / 'IMG_2.jpg').write_bytes(b'\xff\xd8 nothing')
        failed = []
        self.w._alert = lambda title, error: failed.append((title, error))

        def look(dialog):
            self.assertEqual([number for number in range(3) if dialog.found[number] is None], [2])
            self.assertTrue(dialog.words_for(2))
            self.assertNotEqual(dialog.words_for(2), '計算中…')
            seen(dialog.sheet)
        with self.answering(look):
            self.w._make_collage()
            self.until(lambda: failed, 'the message')
        self.assertEqual(failed[0][0], '匯出失敗')
        self.assertIn('IMG_2.jpg', failed[0][1])
        self.assertEqual((self.written(), self.w.export_job, self.said), ([], None, []))

    def test_stopped_by_the_button_and_by_closing(self):
        self.open(2)
        for closing in (False, True):
            gate, begun, real = Event(), Event(), social_export.finished
            self.addCleanup(gate.set)

            def slow(*arguments, **options):
                begun.set()
                gate.wait(20)
                return real(*arguments, **options)
            with self.answering(lambda dialog: None), patch.object(social_export, 'finished', slow):
                self.w._make_collage()
                self.until(begun.is_set, 'begun')
                if closing:
                    with patch.object(self.w, '_stop_export_to_close', side_effect=lambda: self.w._stop_exports() or True) as asked:
                        self.w.close()
                    self.assertEqual(asked.call_count, 1)
                else:
                    self.w.lens_export_stop.click()
                gate.set()
                self.until(lambda: self.w.export_job is None or self.w.closed, 'ended')
                if closing:
                    self.until(lambda: self.w.closed, 'closed')
                else:
                    self.assertEqual(self.w.status.text(), tr('已停止匯出'))
            self.assertEqual((self.written(), self.said), ([], []))

    def test_what_the_window_does_not_take(self):
        self.open(2)
        dialog = self.made(CollageWindow)
        with patch('tone_relay.social_window.QMessageBox.warning') as warned:
            for text in ('', str(self.folder / 'gone')):
                dialog.folder.setText(text)
                dialog.check()
        self.assertEqual((warned.call_count, dialog.target), (2, None))
        dialog.folder.setText(str(self.out))
        dialog.name.setText('  ')
        self.assertFalse(dialog.go.isEnabled())
        dialog.name.setText('a/b: c')
        dialog.check()
        self.assertEqual((dialog.target.destination, dialog.result()), (self.out, 1))
        self.assertFalse(set('/\\:') & set(dialog.target.stem))

    def test_damaged_settings(self):
        self.open(2)
        for text in ('{', '[1]', '7', json.dumps({'rows': 'x', 'ratio': 3, 'gap': 'y', 'margin': 1e9, 'colour': 5, 'kind': [], 'edge': True, 'quality': {}}),
                     json.dumps({'rows': [9], 'ratio': '7:1', 'gap': -4, 'margin': None, 'colour': 'red', 'kind': 'raw_dng', 'edge': 10 ** 9, 'quality': 1e4})):
            self.settings.setValue('social/collage', text)
            dialog = self.made(CollageWindow, wait=False)
            order, layout = dialog.layout_()
            self.assertEqual((order, layout.rows, layout.ratio, dialog.kind.currentData()), ((0, 1), (2,), '4:5', 'jpeg'), text)
            self.assertTrue(200 <= dialog.long_edge <= social_window.LARGEST)
            dialog.check()
            self.assertIsNotNone(dialog.target)


class Pairs(Window):
    def test_from_the_menu_to_the_file(self):
        self.open()
        self.w.current.grade = Color(exposure=-1.5)
        kept = {}

        def fill_in(dialog):
            self.assertEqual((dialog.name.text(), dialog.layout_().beside), ('IMG_0_before-after', False))         # (a wide photo)
            self.tiff(dialog)
            dialog.beside.setCurrentIndex(0)
            dialog.margin.slider.setValue(4)
            kept.update(marks=dialog.marks(), sheet=seen(dialog.sheet), area=dialog.sheet._area(), places=dialog.sheet.places,
                        ratio=dialog.sheet.devicePixelRatioF())
        with self.answering(fill_in):
            self.w.pair_action.trigger()
            self.ended()
        photo = self.w._snapshot(self.w.current)
        path, = social_export.before_after(photo, Pair(True, margin=.02), 600, exports.Target(self.out, 'again', exports.Formats(tiff=True, plain_names=True)),
                                           marks=kept['marks'])
        written = tifffile.imread(self.out / 'IMG_0_before-after.tif')
        np.testing.assert_array_equal(written, tifffile.imread(path))
        left, top, scale = kept['area']
        for place, (x, y, wide, high) in enumerate(kept['places']):             # before is the lighter one, in the window and in the file
            at = int((top + (y + high * .7) * scale) * kept['ratio']), int((left + (x + wide * .5) * scale) * kept['ratio'])
            np.testing.assert_allclose(kept['sheet'][at], written[int(y + high * .7), int(x + wide * .5)] / 257, atol=4)
            kept[place] = kept['sheet'][at].sum()
        self.assertGreater(kept[0], 1.5 * kept[1])

    def test_the_labels(self):
        self.open()
        for language, words in (('zh-Hant', 'zh-Hant'), ('en', 'en'), ('zh-Hans', 'zh-Hans')):
            self.w._select_language(language)
            self.settings.remove('social/pair')
            dialog = self.made(PairWindow)
            localize(dialog)
            self.assertEqual(dialog.labels.currentData(), words)
            self.assertEqual([dialog.labels.itemText(row) for row in range(1, 4)], ['修圖前／修圖後', '修图前／修图后', 'Before / After'])
        marks = dialog.marks()
        self.assertEqual({mark.anchor for mark in marks}, {'top-left'})
        plain = dialog.found[0][0]
        labelled = social_layout.apply_watermark(plain, marks[0])
        changed = np.argwhere((labelled != plain).any(2))
        height, width = plain.shape[:2]
        self.assertLess(changed[:, 0].max(), .13 * height)
        self.assertLess(changed[:, 1].max(), .5 * width)
        self.assertIsNot(dialog._picture(0, marks), dialog.found[0][1])
        self.assertIs(dialog._picture(0, marks), dialog._picture(0, marks))             # (drawn once)
        dialog.labels.setCurrentIndex(0)
        self.assertEqual(dialog.marks(), (None, None))
        self.assertIs(dialog._picture(0, dialog.marks()), dialog.found[0][1])
        dialog.check()
        self.assertEqual(self.made(PairWindow, wait=False).labels.currentData(), 'none')

    def test_a_label_stays_small_on_every_shape(self):
        for size in ((3000, 2000), (2000, 3000), (9000, 1000), (500, 9000)):
            for word in social_window.LABELS['en'] + social_window.LABELS['zh-Hant']:
                mark = social_window.label_mark(word, size)
                pixels = np.full((size[1] // 10, size[0] // 10, 3), 40000, np.uint16)
                rows, columns = np.nonzero((social_layout.apply_watermark(pixels, mark) != pixels).any(2))
                self.assertLess(columns.max(), .5 * pixels.shape[1], (size, word))
                self.assertLess(rows.max() - rows.min(), .09 * min(pixels.shape[:2]), (size, word))


class Both(Window):
    def test_nothing_is_cut_in_any_language(self):
        self.open(2)
        for language, _ in LANGUAGES:
            self.w._select_language(language)
            for kind in (CollageWindow, PairWindow):
                dialog = self.made(kind, wait=False, prepare=localize)      # (as `exec_localized` does it: then it is shown)
                dialog.resize(dialog.minimumSize())
                self.app.processEvents()
                scroll = dialog.findChildren(QScrollArea)[0]
                self.assertLessEqual(scroll.widget().minimumSizeHint().width(), scroll.viewport().width(), (language, kind))
                for button in dialog.findChildren(QPushButton):
                    if button.isVisible() and button.text():
                        self.assertGreaterEqual(button.width(), button.sizeHint().width(), (language, button.text()))
                dialog.reject()

    def test_part_of_the_edit_cannot_be_drawn(self):
        self.open()
        with patch.object(social_export, 'shown', side_effect=lambda photo, side: (np.full((20, 30, 3), 30000, np.uint16), photo.grade == Color())):
            self.w.current.grade = replace(self.w.current.grade, exposure=.5)
            dialog = self.made(PairWindow)
        self.assertEqual(dialog.note.text(), '部分編輯沒有顯示在預覽中，匯出時會套用。')
        self.assertFalse(dialog.note.isHidden())

    def test_the_photos_are_read_where_the_snapshot_says(self):
        """A photo of the list may have a path of its own that is no file (a virtual copy): only `BatchPhoto.source` is opened."""
        self.open(2)
        entries = self.w._sheet_entries(self.w._selected_photos())
        self.assertEqual([entry.name for entry in entries], ['IMG_0.jpg', 'IMG_1.jpg'])
        copied = [social_window.Entry(entry.photo, f'copy {number}', entry.size) for number, entry in enumerate(entries)]
        dialog = CollageWindow(self.w, copied, self.out, self.settings)
        self.addCleanup(dialog.deleteLater)
        self.computed(dialog)
        self.assertEqual((dialog.which.text(), all(dialog.found.values())), ('1. copy 0', True))


if __name__ == '__main__':
    unittest.main()
