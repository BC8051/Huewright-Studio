"""QA 2026-12-25, export: a taken name is said before the export is computed, limits of the formats, names Windows
reserves, a finished export stays one."""
import errno
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget  # noqa: E402

from tone_relay import exports  # noqa: E402
from tone_relay.batch import BatchPhoto, process_batch  # noqa: E402
from tone_relay.color import Color, build_cube  # noqa: E402
from tone_relay.crop import crop_pixels, cropped_size  # noqa: E402
from tone_relay.desktop import ExportDialog  # noqa: E402
from tone_relay.export_simple import SimpleExportDialog  # noqa: E402
from tone_relay.exports import Formats, export_photo, output_tails, planned_tails, safe_stem  # noqa: E402
from tone_relay.geometry import Geometry  # noqa: E402
from tone_relay.imaging import Optics  # noqa: E402
from tone_relay.retouch import Retouch  # noqa: E402
from tone_relay.thumbnail_cache import ThumbnailCache  # noqa: E402

CUBE = build_cube(None, .65, .85, .4, Color())


class Folder(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.out = self.folder / 'out'
        self.out.mkdir()
        self.photo = self.folder / 'a.png'
        Image.fromarray(np.full((40, 60, 3), 120, np.uint8)).save(self.photo)


class Export(Folder):
    def test_planned_names_are_the_files_that_are_written(self):
        for formats in (Formats(tiff=True, jpeg=True, cube=True, linear_dng=True), Formats(jpeg=True, webp=True, plain_names=True),
                        Formats(png=True, psd=True, editable_dng=True)):
            written = export_photo(self.photo, self.out, 'x', formats, CUBE)
            self.assertEqual({path.name for path in written}, {'x' + tail for tail in planned_tails(formats)})
            self.assertLessEqual(set(planned_tails(formats)), set(output_tails(formats)))
            for path in written:
                path.unlink()

    def test_a_folder_that_cannot_be_cleaned_up_does_not_fail_the_export(self):
        real = shutil.rmtree

        def held(path, *args, onexc=None, **kwargs):            # Windows: another program looks into the folder
            onexc(os.rmdir, path, PermissionError(errno.EACCES, 'in use', str(path)))

        with patch('tempfile._shutil.rmtree', held):
            written = export_photo(self.photo, self.out, 'x', Formats(jpeg=True), CUBE)
        self.assertTrue(written[0].stat().st_size)
        for left in self.out.glob('.tonerelay-*'):
            real(left)

    def test_an_image_larger_than_the_format_allows_says_so(self):
        Image.fromarray(np.full((4, 16500, 3), 120, np.uint8)).save(self.photo)
        photo = BatchPhoto(self.photo, None, Color(), Optics(), Retouch(), (), None, None, .65, .85, .4)
        result, = process_batch([photo], destination=self.out, formats=Formats(webp=True))
        self.assertEqual(result.problems, ['顯影匯出 · WebP 的長邊上限是 16383 px，這張是 16500 px。請縮小輸出尺寸，或改用 TIFF。'])
        self.assertEqual(list(self.out.iterdir()), [])
        result, = process_batch([photo], destination=self.out, formats=Formats(webp=True, long_edge=4000))
        self.assertEqual(result.problems, [])

    def test_the_reason_of_a_failed_export(self):
        photo = BatchPhoto(self.photo, None, Color(), Optics(), Retouch(), (), None, None, .65, .85, .4)
        with patch.object(exports, 'write_rendered_tiff', side_effect=OSError('131328 requested and 976 written')):
            result, = process_batch([photo], destination=self.out, formats=Formats(tiff=True))
        self.assertIn('磁碟空間不足', result.problems[0])
        self.photo.unlink()
        result, = process_batch([photo], destination=self.out, formats=Formats(tiff=True))
        self.assertIn('找不到「a.png」', result.problems[0])
        self.assertEqual(list(self.out.iterdir()), [])

    def test_an_output_folder_that_is_gone_is_named(self):
        photo = BatchPhoto(self.photo, None, Color(), Optics(), Retouch(), (), None, None, .65, .85, .4)
        real = exports.write_rendered_tiff

        def pulled(*args, **options):
            real(*args, **options)
            shutil.rmtree(self.out)
        with patch.object(exports, 'write_rendered_tiff', pulled):
            result, = process_batch([photo], destination=self.out, formats=Formats(tiff=True))
        self.assertEqual(result.problems, ['顯影匯出 · 找不到輸出資料夾「out」。它可能已被移動或刪除，或所在的磁碟沒有連接。'])

    def test_a_photo_without_a_name_does_not_end_the_batch(self):
        names = ' .jpg', '..jpg', 'a.jpg'
        photos = []
        for name in names:
            Image.new('RGB', (30, 20)).save(self.folder / name, 'JPEG')
            photos.append(BatchPhoto(self.folder / name, None, Color(), Optics(), Retouch(), (), None, None, .65, .85, .4))
        results = process_batch(photos, destination=self.out, suffix='', formats=Formats(jpeg=True, plain_names=True))
        self.assertEqual([result.problems for result in results], [[], [], []])
        self.assertEqual(sorted(path.name for path in self.out.iterdir()), ['a.jpg', 'photo.jpg', 'photo_02.jpg'])

    def test_a_crop_of_a_photo_a_few_pixels_high(self):
        for size in ((900, 1), (1, 900), (7, 7), (16, 3)):
            pixels = np.zeros((size[1], size[0], 3), np.uint16)
            for crop in ((.6, .6, 1., 1.), (.97, .97, 1., 1.), (0., 0., .03, .03), (.4, .5, .5, .6)):
                cut = crop_pixels(pixels, crop)
                self.assertGreater(cut.size, 0, (size, crop))
                self.assertEqual((cut.shape[1], cut.shape[0]), cropped_size(size, crop))

    def test_names_windows_reserves(self):
        for name in ('con', 'NUL.x', 'aux .x', 'com1', 'COM¹', 'conin$'):
            self.assertEqual(safe_stem(name), '_' + name)
        for name in ('console', 'com10', 'auxiliary.x'):
            self.assertEqual(safe_stem(name), name)

    def test_a_long_name_in_chinese_fits_the_file_system(self):
        # 96 characters were allowed whatever their size: 288 bytes in Chinese, more than macOS and Linux take (255).
        for name in ('長' * 100, '😀' * 90, 'é' * 200, 'a' * 200):
            stem = safe_stem(name)
            self.assertLessEqual(len((stem + '_Rendered.webp').encode()), 255)
            self.assertLessEqual(len(stem), 96)
            self.assertEqual(stem, name[:len(stem)])
        self.assertEqual(len(safe_stem('a' * 200)), 96)
        self.assertEqual(self.export_long(), [])

    def export_long(self):
        source = self.folder / ('長' * 70 + '.png')
        Image.new('RGB', (30, 20)).save(source)
        photo = BatchPhoto(source, None, Color(), Optics(), Retouch(), (), None, None, .65, .85, .4)
        return process_batch([photo, photo], destination=self.out, formats=Formats(webp=True))[1].problems

    def test_stored_preferences_that_are_no_text(self):
        from tone_relay.desktop import usable_folder
        for value in (None, '', {'a': 1}, .5, True, ['a'], '/no/such/folder', 'a\0b'):
            self.assertEqual(usable_folder(value, self.folder), str(self.folder))
        self.assertEqual(usable_folder(str(self.out), self.folder), str(self.out))
        from tone_relay.output_dialog import stored
        settings = QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat)
        for value in ('nan', 2**40, '1e99', 2.**70):
            settings.setValue('k', value)
            self.assertEqual((stored(settings, 'k', 22), 'deflate'),
                             (22, 'deflate'), value)
        settings.setValue('k', '35')
        self.assertEqual(stored(settings, 'k', 22), 35)


class Dialog(Folder):
    def test_a_taken_name_is_said_in_the_dialog(self):
        app = QApplication.instance() or QApplication([])
        window = QWidget()
        self.addCleanup(app.processEvents)
        self.addCleanup(window.deleteLater)
        window.settings = QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat)
        window.current = window.preview_pixels = None
        shot = SimpleNamespace(path=self.photo, file=self.photo, photo=None, portrait=Retouch(), strokes=(), optics=Optics(),
                               geometry=Geometry(), crop=(0., 0., 1., 1.))
        dialog = ExportDialog(window, shot, self.out, None)
        for box in (dialog.raw, dialog.editable, dialog.linear, dialog.tiff, dialog.png, dialog.webp, dialog.psd):
            box.setChecked(False)
        dialog.jpeg.setChecked(True)
        (self.out / 'a_Huewright_Rendered.jpg').write_bytes(b'before')
        said = []
        with patch.object(QMessageBox, 'warning', lambda *a: said.append(a[2])):
            dialog.check()
            self.assertIn('同名檔案已存在', said[-1])
            self.assertNotEqual(dialog.result(), ExportDialog.DialogCode.Accepted)
            dialog.filename.setText('b')
            dialog.check()
        self.assertEqual((len(said), dialog.result()), (1, ExportDialog.DialogCode.Accepted))


    def test_the_dialogs_show_the_photo_as_it_is_cropped_and_turned(self):
        QApplication.instance() or QApplication([])
        window = QWidget()
        self.addCleanup(window.deleteLater)
        window.settings = QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat)
        frame = np.zeros((400, 600, 3), np.uint16)
        frame[:200, :300] = 60000                       # the crop below holds this quarter alone
        photo = SimpleNamespace(image=frame, size=(6000, 4000), is_raw=False)
        for geometry, crop, size in ((Geometry(), (0., 0., .5, .5), (3000, 2000)),
                                     (Geometry(turns=1), (.5, 0., 1., .5), (2000, 3000)),
                                     (Geometry(turns=1), (0., 0., 1., 1.), (4000, 6000))):
            shot = SimpleNamespace(path=self.photo, file=self.photo, photo=photo, portrait=Retouch(), strokes=(), optics=Optics(),
                                   geometry=geometry, crop=crop)
            window.current, window.preview_pixels = shot, frame
            simple, classic = SimpleExportDialog(window, shot, self.out, None), ExportDialog(window, shot, self.out, None)
            self.assertEqual(simple.output_size(), size)
            for sample in (simple.sample, classic.finish.sample):
                self.assertAlmostEqual(sample.shape[1] / sample.shape[0], size[0] / size[1], 1)
                if crop[2] - crop[0] < 1:
                    self.assertGreater(sample.min(), 50000)


class Cache(unittest.TestCase):
    def test_a_full_disk_leaves_no_pieces(self):
        with TemporaryDirectory() as folder:
            cache = ThumbnailCache(folder)

            def full(image, path, *args, **kwargs):
                Path(path).write_bytes(b'part')
                raise OSError(errno.ENOSPC, 'No space left on device')

            with patch.object(Image.Image, 'save', full):
                cache.put(Path(folder) / 'a.jpg', (1, 2), 168, np.zeros((4, 4, 3), np.uint8))
            self.assertEqual([path for path in Path(folder).rglob('*') if path.is_file()], [])


if __name__ == '__main__':
    unittest.main()
