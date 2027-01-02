"""Studio 2.5 (2026-12-23): the simple export sheet beside the classic export dialog.

Owner: the classic dialog is hard to use; make one like Lightroom's export sheet and let the user choose. Also
his export took 5 to 6 seconds a photo: the photo on screen is no longer developed a second time when its
full-size frame is there already (or under way).

The source here is a picture written by the test itself, so nothing is skipped on a host without RAW fixtures.
"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QPushButton  # noqa: E402

from tone_relay import batch, exports  # noqa: E402
from tone_relay.exports import Formats, OUTPUT_SUFFIXES, output_tail, output_tails  # noqa: E402
from tone_relay.export_simple import SimpleExportDialog, automatic_workers, free_stem, interface  # noqa: E402


def picture(path, size=(360, 240), seed=3):
    rng = np.random.default_rng(seed)
    ramp = np.linspace(20, 230, size[0])[None, :, None].repeat(size[1], 0).repeat(3, 2)
    Image.fromarray(np.clip(ramp + rng.normal(0, 6, ramp.shape), 0, 255).astype(np.uint8)).save(path, quality=95)
    return path


class Names(unittest.TestCase):
    def test_plain_names_drop_the_rendered_part_and_nothing_else(self):
        plain, usual = Formats(jpeg=True, plain_names=True), Formats(jpeg=True)
        self.assertEqual([output_tail(tail, usual) for tail in OUTPUT_SUFFIXES], list(OUTPUT_SUFFIXES))
        self.assertEqual(output_tail('_Rendered.jpg', plain), '.jpg')
        self.assertEqual(output_tail('_Rendered.tif', plain), '.tif')
        for kept in ('_RAW.dng', '_Profile.xmp', '_Editable.dng', '.cube'):
            self.assertEqual(output_tail(kept, plain), kept)
        self.assertEqual(len(set(output_tails(plain))), len(OUTPUT_SUFFIXES))    # still one file each
        self.assertEqual(output_tails(usual), OUTPUT_SUFFIXES)

    def test_a_taken_name_gets_a_number(self):
        with TemporaryDirectory() as folder:
            (Path(folder) / 'DSCF0001.JPG').write_bytes(b'x')         # the check ignores case
            (Path(folder) / 'DSCF0001_02.jpg').write_bytes(b'x')
            self.assertEqual(free_stem(folder, 'DSCF0001', ('.jpg',)), 'DSCF0001_03')
            self.assertEqual(free_stem(folder, 'DSCF0001', ('.tif',)), 'DSCF0001')
            self.assertEqual(free_stem(folder, 'DSCF0002', ('_RAW.dng', '_Profile.xmp')), 'DSCF0002')

    def test_a_batch_claims_plain_names_without_collisions(self):
        photo = type('P', (), {'source': Path('/x/DSCF0001.RAF')})()
        reserved = {'dscf0001.jpg'}
        tails = output_tails(Formats(jpeg=True, plain_names=True))
        self.assertEqual(batch._claim_stem(photo, '', reserved, tails), 'DSCF0001_02')
        self.assertEqual(batch._claim_stem(photo, '', reserved, tails), 'DSCF0001_03')
        self.assertEqual(batch._claim_stem(photo, '_Huewright', {'dscf0001.jpg'}), 'DSCF0001_Huewright')

    def test_a_batch_names_a_photo_as_the_export_of_one_photo_does(self):
        """3.0: several photos exported under their own names into their own folder. A file of another type is not
        in the way of "scan 01.jpg" (it was "scan 01_02.jpg", though the same export of one photo wrote "scan 01.jpg");
        a file of the same name still is, and the photo it is exported from is never written over."""
        from tone_relay.color import Color
        from tone_relay.imaging import Optics
        from tone_relay.retouch import Retouch
        with TemporaryDirectory() as folder:
            folder = Path(folder).resolve()
            names = 'scan 01.png', 'scan 02.tif', 'DSCF0003.jpg', 'pair.png', 'pair.JPG'
            for name in names:
                Image.fromarray(np.full((40, 60, 3), 120, np.uint8)).save(folder / name)
            before = {name: (folder / name).read_bytes() for name in names}
            photos = [batch.BatchPhoto(folder / name, None, Color(), Optics(), Retouch(), (), None, None, .65, .85, .4)
                      for name in names]
            formats = Formats(jpeg=True, plain_names=True)
            results = batch.process_batch(photos, destination=folder, suffix='', formats=formats)
            self.assertEqual([result.problems for result in results], [[]] * 5)
            written = [output.name for result in results for output in result.outputs]
            self.assertEqual(written, ['scan 01.jpg', 'scan 02.jpg', 'DSCF0003_02.jpg', 'pair_02.jpg', 'pair_03.jpg'])
            self.assertEqual({name: (folder / name).read_bytes() for name in names}, before)
            # two kinds at once (the classic dialog): one name for both files of a photo, free for both endings
            (folder / 'scan 01_Huewright_Rendered.tif').write_bytes(b'x')
            results = batch.process_batch(photos[:1], destination=folder, formats=Formats(jpeg=True, tiff=True))
            self.assertEqual(sorted(output.name for output in results[0].outputs),
                             ['scan 01_Huewright_02_Rendered.jpg', 'scan 01_Huewright_02_Rendered.tif'])

    def test_workers_follow_processors_and_memory(self):
        with patch('tone_relay.export_simple.os.cpu_count', return_value=10), \
                patch('tone_relay.export_simple.recent_bytes', return_value=32 * 2**30):
            self.assertEqual(automatic_workers(), 3)
        with patch('tone_relay.export_simple.os.cpu_count', return_value=10), \
                patch('tone_relay.export_simple.recent_bytes', return_value=5 * 2**30):
            self.assertEqual(automatic_workers(), 1)
        with patch('tone_relay.export_simple.os.cpu_count', return_value=4), \
                patch('tone_relay.export_simple.recent_bytes', return_value=None):
            self.assertEqual(automatic_workers(), 1)


class Pipeline(unittest.TestCase):
    """`export_photo` with plain names and with a frame that is developed already."""

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.source = picture(self.folder / 'IMG_0007.jpg')
        from tone_relay.color import build_cube
        from tone_relay.edit_state import EditSettings
        self.state = EditSettings()
        self.cube = build_cube(None, 1., 1., 0., self.state.grade, film=self.state.film)
        self.out = self.folder / 'out'
        self.out.mkdir()

    def test_plain_and_usual_names(self):
        plain = exports.export_photo(self.source, self.out, 'IMG_0007', Formats(jpeg=True, tiff=True, plain_names=True),
                                     self.cube, state=self.state)
        self.assertEqual(sorted(p.name for p in plain), ['IMG_0007.jpg', 'IMG_0007.tif'])
        usual = exports.export_photo(self.source, self.out, 'IMG_0007', Formats(jpeg=True), self.cube, state=self.state)
        self.assertEqual([p.name for p in usual], ['IMG_0007_Rendered.jpg'])
        with self.assertRaises(FileExistsError):            # a taken name is never written over
            exports.export_photo(self.source, self.out, 'IMG_0007', Formats(jpeg=True, plain_names=True), self.cube,
                                 state=self.state)
        with Image.open(self.source) as source:
            self.assertEqual(source.size, (360, 240))                   # and the source is as it was

    def test_a_developed_frame_is_used_and_only_read(self):
        frame = exports.load_photo(self.source).image
        before = frame.copy()
        asked = []
        with patch.object(exports, 'load_photo', side_effect=AssertionError('developed a second time')):
            for formats in (Formats(jpeg=True, plain_names=True),
                            Formats(png=True, plain_names=True, long_edge=200,
                                    sharpening=exports.Sharpening('screen', .6))):
                exports.export_photo(self.source, self.out, 'a' + str(len(asked)), formats, self.cube, state=self.state,
                                     developed=lambda: asked.append(1) or frame)
        self.assertEqual(len(asked), 2)
        np.testing.assert_array_equal(frame, before)
        self.assertTrue(frame.flags.writeable)                          # the lock was on a view of it
        plain = exports.export_photo(self.source, self.out, 'b', Formats(jpeg=True, plain_names=True), self.cube,
                                     state=self.state)
        with Image.open(self.out / 'a0.jpg') as one, Image.open(plain[0]) as other:
            np.testing.assert_array_equal(np.asarray(one), np.asarray(other))   # the same pixels as developing here

    def test_a_frame_that_fails_falls_back_to_developing_here(self):
        def broken():
            raise MemoryError('no frame')
        out = exports.export_photo(self.source, self.out, 'c', Formats(jpeg=True, plain_names=True), self.cube,
                                   state=self.state, developed=broken)
        self.assertEqual([p.name for p in out], ['c.jpg'])


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def wait(self, predicate, message, seconds=120):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def setUp(self):
        import tone_relay.desktop as desktop
        self.desktop = desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                    data_dir=folder.name)
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        self.w.show()
        self.addCleanup(self.close_window)
        self.photos = self.folder / 'photos'
        self.photos.mkdir()
        self.out = self.folder / 'out'
        self.out.mkdir()
        self.w.settings.setValue('output_folder', str(self.out))

    def close_window(self):
        w = self.w
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def open(self, *names):
        self.w.add_files([str(picture(self.photos / name, seed=index)) for index, name in enumerate(names)])
        w = self.w
        self.wait(lambda: (len(w.photos) == len(names) and w.current is not None and w.current.photo is not None
                           and w.preview_pixels is not None and not w.preview_running
                           and w.last_preview == w.preview_revision), 'photo shown')

    def sheet(self, **more):
        dialog = SimpleExportDialog(self.w, self.w.current, self.out, None, **more)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_the_simple_sheet_is_the_default_and_the_choice_is_kept(self):
        self.assertEqual(interface(self.w.settings), 'simple')
        self.w.settings.setValue('export/interface', 'nonsense')
        self.assertEqual(interface(self.w.settings), 'simple')
        self.open('IMG_0001.jpg')
        shown = []

        def run(dialog):
            shown.append(type(dialog).__name__)
            if len(shown) == 1:
                dialog._to_classic()            # the simple sheet's link to the classic dialog
            elif len(shown) == 2:
                dialog.to_simple()              # and back
            return QDialog.DialogCode.Rejected
        with patch.object(self.desktop, 'exec_localized', side_effect=run):
            self.w._export()
        self.assertEqual(shown, ['SimpleExportDialog', 'ExportDialog', 'SimpleExportDialog'])
        self.assertEqual(self.w.settings.value('export/interface'), 'simple')
        self.w.settings.setValue('export/interface', 'classic')
        shown.clear()
        with patch.object(self.desktop, 'exec_localized',
                          side_effect=lambda dialog: shown.append(type(dialog).__name__) or QDialog.DialogCode.Rejected):
            self.w._export()
        self.assertEqual(shown, ['ExportDialog'])
        self.assertIsNone(self.w.export_job)

    def test_defaults_and_what_the_settings_come_to(self):
        self.open('IMG_0001.jpg')
        dialog = self.sheet()
        self.assertEqual(dialog.kind.currentData(), 'jpeg')
        self.assertEqual([dialog.kind.itemData(i) for i in range(dialog.kind.count())],
                         ['jpeg', 'tiff', 'png', 'webp', 'psd'])           # no RAW source: no RAW-preserving DNG
        self.assertEqual((dialog.long_edge(), dialog.quality.value(), dialog.name_suffix()), (0, 95, ''))
        self.assertEqual(dialog.example.text().split()[-1], 'IMG_0001.jpg')
        self.assertIn('360 × 240 px', dialog.facts.text())
        dialog.check()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        formats = dialog.formats
        self.assertTrue(formats.jpeg and formats.plain_names and not (formats.tiff or formats.raw_dng))
        self.assertEqual((formats.long_edge, formats.watermark, formats.sharpening.active), (0, None, False))
        self.assertEqual((formats.encoding.jpeg_quality, formats.encoding.jpeg_subsampling,
                          formats.encoding.preserve_metadata), (95, 0, True))
        self.assertEqual((dialog.filename.text(), dialog.folder.text(), dialog.take_reference), ('IMG_0001', str(self.out), None))
        self.assertGreaterEqual(dialog.workers, 1)

        again = self.sheet()
        again.kind.setCurrentIndex(again.kind.findData('tiff'))
        again.dimensions.setCurrentIndex(again.dimensions.findData(-1))
        again.edge.setValue(200)
        again.naming.setCurrentIndex(1)
        again.suffix.setText('_web')
        again.sharpen.setCurrentIndex(again.sharpen.findData('screen'))
        again.quality.setValue(70)
        self.assertFalse(again.quality.isEnabled())                       # a TIFF has no quality
        self.assertEqual(again.example.text().split()[-1], 'IMG_0001_web.tif')
        self.assertIn('200 × 133 px', again.facts.text())
        again.check()
        self.assertTrue(again.formats.tiff and not again.formats.jpeg)
        self.assertEqual((again.formats.long_edge, again.formats.sharpening.medium, again.filename.text()),
                         (200, 'screen', 'IMG_0001_web'))
        third = self.sheet()                                              # the choices are kept for the next export
        self.assertEqual((third.kind.currentData(), third.long_edge(), third.name_suffix(), third.sharpen.currentData()),
                         ('tiff', 200, '_web', 'screen'))
        third.kind.setCurrentIndex(third.kind.findData('jpeg'))
        third.quality.setValue(70)
        third.check()
        self.assertEqual((third.formats.encoding.jpeg_quality, third.formats.encoding.jpeg_subsampling), (70, 2))

    def test_the_folder_is_asked_for_when_export_is_pressed(self):
        """3.3 (owner, 2027-01-02): he exported into the folder of last time by mistake, because it was chosen before 匯出 and not after."""
        from tone_relay import file_dialogs
        from tone_relay.desktop import ExportDialog
        self.open('IMG_0001.jpg')
        other = self.out / 'other'
        other.mkdir()
        for make in (self.sheet, lambda: ExportDialog(self.w, self.w.current, self.out, None)):
            dialog, asked = make(), []
            dialog.show()
            self.assertFalse(dialog.folder.isVisible())             # nothing to overlook: no folder stands there beforehand
            answers = ['', str(other)]

            def ask(parent, title, start='', asked=asked, answers=answers):
                asked.append(start)
                return answers.pop(0)
            go = dialog.go if hasattr(dialog, 'go') else next(
                button for button in dialog.findChildren(QPushButton) if button.text() == '開始匯出')
            with patch.object(file_dialogs, 'getExistingDirectory', ask):
                go.click()
                self.assertTrue(dialog.isVisible())                 # no folder was chosen: the window stays, nothing is exported
                self.assertEqual((dialog.result(), dialog.folder.text()), (0, str(self.out)))
                go.click()
            self.assertEqual(asked, [str(self.out)] * 2)            # (it opens at the one of last time)
            self.assertEqual((dialog.result(), dialog.folder.text()), (1, str(other)))
            dialog.deleteLater()

    def test_a_missing_folder_or_an_empty_watermark_stops_it(self):
        self.open('IMG_0001.jpg')
        dialog = self.sheet()
        dialog.folder.setText(str(self.folder / 'nowhere'))
        with patch('tone_relay.export_simple.QMessageBox.warning') as warned:
            dialog.check()
            self.assertEqual(warned.call_count, 1)
            self.assertIsNone(dialog.formats)
            dialog.folder.setText(str(self.out))
            dialog.finish.text.setText('')
            dialog.mark.setChecked(True)
            dialog.check()
            self.assertEqual(warned.call_count, 2)
            self.assertIsNone(dialog.formats)
        dialog.finish.text.setText('© test')
        dialog.check()
        self.assertIsNotNone(dialog.formats.watermark)
        self.assertEqual(self.w.settings.value('watermark_text'), '© test')

    def test_one_photo_is_exported_under_its_own_name_and_never_over_a_file(self):
        self.open('IMG_0001.jpg')
        done = []
        with patch.object(self.desktop, 'exec_localized',
                          side_effect=lambda dialog: (dialog.check() or dialog.result()) if isinstance(
                              dialog, SimpleExportDialog) else done.append(dialog) or 0):
            self.w._export()
            self.wait(lambda: self.w.export_job is None and done, 'export')
            self.assertEqual(sorted(p.name for p in self.out.iterdir()), ['IMG_0001.jpg'])
            with Image.open(self.out / 'IMG_0001.jpg') as written:
                self.assertEqual(written.size, (360, 240))
            first = (self.out / 'IMG_0001.jpg').read_bytes()
            done.clear()
            self.w._export()
            self.wait(lambda: self.w.export_job is None and done, 'second export')
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ['IMG_0001.jpg', 'IMG_0001_02.jpg'])
        self.assertEqual((self.out / 'IMG_0001.jpg').read_bytes(), first)

    def test_the_frame_of_the_zoomed_view_is_not_developed_again(self):
        self.open('IMG_0001.jpg')
        w, shot = self.w, self.w.current
        w.warm_full = True
        frame = w._full_frame(shot, (shot.raw, shot.negative))
        frame.get()                                     # as after a zoom or the warm-up
        self.assertIsNotNone(frame.pixels)
        done = []
        with patch.object(exports, 'load_photo', side_effect=AssertionError('developed a second time')), \
                patch.object(self.desktop, 'exec_localized',
                             side_effect=lambda dialog: (dialog.check() or dialog.result()) if isinstance(
                                 dialog, SimpleExportDialog) else done.append(dialog) or 0):
            w._export()
            self.wait(lambda: w.export_job is None and done, 'export from the frame')
        self.assertEqual([p.name for p in self.out.iterdir()], ['IMG_0001.jpg'])
        self.assertTrue(frame.pixels.flags.writeable)

    def test_a_batch_takes_names_from_the_photos(self):
        self.open('IMG_0001.jpg', 'IMG_0002.jpg')
        dialog = self.sheet(batch=tuple(self.w.photos), reference_ready=False)
        self.assertIn('2', dialog.go.text())
        self.assertFalse(dialog.take_reference.isChecked() or dialog.take_portrait.isChecked())
        dialog.check()
        self.assertEqual(dialog.filename.text(), '')                    # the batch's suffix: none
        with patch.object(self.desktop, 'exec_localized',
                          side_effect=lambda d: (d.check() or d.result()) if isinstance(d, SimpleExportDialog) else 0):
            self.w._export_batch()
            self.wait(lambda: self.w.batch_job is None, 'batch')
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ['IMG_0001.jpg', 'IMG_0002.jpg'])


if __name__ == '__main__':
    unittest.main()
