"""3.2, room 2: what the parts of photo management have between them and with the first fixes of room 1.

Found while the branches were put together: each part had passed its own tests."""
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
import tifffile  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QEventLoop, QPoint, QSettings, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from shiboken6 import isValid  # noqa: E402

from tone_relay import compare_view, creative_rays, denoise_order  # noqa: E402
from tone_relay.batch import BatchPhoto, process_batch  # noqa: E402
from tone_relay.edit_state import (CatalogMark, EditSettings, EditStore, _settings_of, decode_state, encode_state,  # noqa: E402
                                   file_signature)
from tone_relay.exports import Formats  # noqa: E402
from tone_relay.imaging import LightMask, load_photo  # noqa: E402
from tone_relay.photo_copies import path_of  # noqa: E402
from tone_relay.thumbnail_cache import ThumbnailCache  # noqa: E402

TIME = 1_700_000_000 * 10**9
SELECTED = LightMask('bright_range', (.5, .5), (.7, .5), exposure=-1.2, feather=0.)


def flat(value):
    return np.full((30, 40, 3), value * 257, np.uint16)


class Folder(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()


class Thumbnails(Folder):
    """Virtual copies (4-2) and the thumbnails of a burst by content (fix/3.1.1)."""
    def setUp(self):
        super().setUp()
        self.cache = ThumbnailCache(self.folder / 'cache')
        self.photos = []
        for index in range(2):                      # two frames of one size and time
            path = self.folder / f'{index}.bmp'
            Image.new('RGB', (64, 48), (40 + 90 * index, 80, 80)).save(path)
            os.utime(path, ns=(TIME, TIME))
            self.photos.append(path)
        self.signatures = {path: file_signature(path) for path in self.photos}

    def test_a_copy_of_a_frame_of_a_burst_has_its_own_look_and_the_picture_of_its_file(self):
        first, second = self.photos
        self.assertEqual(tuple(self.signatures[first]), tuple(self.signatures[second]))
        self.cache.listed(self.signatures)
        for value, path in ((50, first), (100, path_of(first, 1)), (150, second), (200, path_of(second, 1))):
            self.cache.put_look(path, file_signature(path), 168, flat(value), 'digest')
        self.cache.put(first, self.signatures[first], 168, flat(30))
        shown = {path: int(self.cache.get_look(path, file_signature(path), 168, 'digest').mean() / 257)
                 for path in (first, path_of(first, 1), second, path_of(second, 1))}
        self.assertEqual(list(shown.values()), [50, 100, 150, 200])
        copy = path_of(first, 1)
        self.assertEqual(int(self.cache.get(copy, file_signature(copy), 168).mean() / 257), 30)

    def test_a_frame_that_cannot_be_read_is_forgotten_without_an_error(self):
        """`moved_photos` lets the pictures of a name go; by content there is no name for a file that is gone."""
        first, _ = self.photos
        self.cache.listed(self.signatures)
        first.unlink()
        self.cache.forget(first, self.signatures[first])
        self.assertIsNone(self.cache.get(first, self.signatures[first], 168))


class Snapshots(Folder):
    """Snapshots and copies (4-5, 4-2) of an edit finished with 3.1.0, whose selections are found after the noise reduction."""
    def setUp(self):
        super().setUp()
        plain = EditSettings()
        self.former = replace(plain, optics=replace(plain.optics, denoise=.6, masks=(SELECTED,), denoise_order=1))
        self.new = replace(plain, optics=replace(self.former.optics, denoise_order=denoise_order.VERSION))
        self.photo = self.folder / 'a.jpg'
        Image.new('RGB', (64, 48), (90, 80, 80)).save(self.photo)
        self.store = EditStore(self.folder / 'photo-edits.sqlite3')
        self.signature = file_signature(self.photo)

    def test_they_keep_the_order_the_photo_was_finished_with(self):
        self.assertNotEqual(encode_state(self.former), encode_state(self.new))
        for state in (self.former, self.new):
            made = self.store.add_snapshot(self.photo, self.signature, 'x', state)
            kept, newer = self.store.snapshot_state(self.photo, made.made)
            self.assertEqual((kept.optics.denoise_order, newer), (state.optics.denoise_order, {}))
            self.assertTrue(kept.says_the_same(state))
        copy = path_of(self.photo, 1)
        self.store.save_many([(copy, self.signature, 5, self.former)], marks=[(copy, self.signature, 5, CatalogMark())])
        self.store.read_many([self.photo])
        one, = self.store.copies[self.photo]
        self.assertEqual(one.state.optics.denoise_order, 1)

    def test_a_record_of_before_says_nothing_of_it(self):
        self.assertEqual(decode_state(encode_state(self.former)).optics.denoise_order, 1)
        former, new = (_settings_of(encode_state(state)) for state in (self.former, self.new))
        self.assertNotIn('denoise_order', former['optics'])
        self.assertNotIn('selections', former.get('features', {}))
        self.assertEqual((new['optics']['denoise_order'], new['features']['selections']), (denoise_order.VERSION,) * 2)


class Signs(unittest.TestCase):
    def test_every_sign_of_a_photo_in_the_list_has_a_number_of_its_own(self):
        """Groups (4-10) and albums (4-8) had each taken the next free one: a group would have been drawn as a photo that is not there."""
        from tone_relay import photo_grid
        roles = {name: int(value) for name, value in vars(photo_grid).items() if name.endswith('_ROLE')}
        self.assertGreaterEqual(len(roles), 5)
        self.assertEqual(len(set(roles.values())), len(roles), roles)


class Beams(Folder):
    """Two photos side by side (4-6) and 創意光束 at the quality of the file (fix/3.1.1): what is seen at 100 % is what the file has."""
    def test_side_by_side_has_the_light_of_the_file(self):
        y, x = np.mgrid[:900, :1400].astype(np.float32)
        light = .15 + .75 * np.exp(-((x - 500) ** 2 + (y - 200) ** 2) / 90000)
        for centre in np.random.default_rng(1).uniform(0, 1400, 40):        # trunks before a bright sky
            light[:, int(centre):int(centre) + 15] *= .25
        path = self.folder / 'a.tif'
        tifffile.imwrite(path, np.rint(np.stack([light, light * .95, light * .8], -1) * 65535).astype(np.uint16), photometric='rgb')
        plain = EditSettings()
        state = replace(plain, optics=replace(plain.optics, rays=creative_rays.new_edit('forest', 'dramatic')))
        with patch.object(creative_rays, 'analysis_inputs', lambda image, *_, **__: (None, None)):
            creative_rays.clear_cache()
            developed = compare_view.Developed(load_photo(path), state, None, None)
            shown, skipped = compare_view._rendered(developed, developed.photo.image, path, lambda *_: None)
            creative_rays.clear_cache()
            (self.folder / 'out').mkdir()
            done, = process_batch([BatchPhoto(path, None, state.grade, state.optics, state.portrait, (), None, None, .65, .85, .4)], None,
                                  destination=self.folder / 'out', formats=Formats(tiff=True))
        self.assertEqual((done.problems, skipped), ([], False))
        np.testing.assert_array_equal(shown, load_photo(done.outputs[0]).image)


class Menus(Folder):
    """The menu of the ratings belongs to the menu bar. A menu for one right click that takes it in with `addMenu` takes it along when it
    is deleted, and every later change of the selection ends in an error (found in the list, then side by side and on the eyes)."""
    def test_the_ratings_are_there_after_a_right_click_side_by_side_and_on_the_eyes(self):
        from tone_relay import desktop
        app = QApplication.instance() or QApplication([])
        app.setQuitOnLastWindowClosed(False)
        (self.folder / 'photos').mkdir()
        for index in range(2):
            Image.new('RGB', (160, 120), (90 + 60 * index, 110, 130)).save(self.folder / 'photos' / f'{index}.jpg')
        w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                               data_dir=str(self.folder / 'data'))

        def wait(predicate):
            end = monotonic() + 60
            while not predicate():
                self.assertLess(monotonic(), end)
                app.processEvents()
                sleep(.004)
        w.show()
        w.browse_folder(self.folder / 'photos')
        wait(lambda: len(w.photos) == 2 and not w.jobs)

        def asked(menu):
            QTimer.singleShot(150, lambda: app.activePopupWidget().close())
            menu()
            loop = QEventLoop()                     # (what is to be deleted is deleted by a loop, not by processEvents)
            QTimer.singleShot(60, loop.quit)
            loop.exec()
            self.assertTrue(isValid(w.rating_menu))
            w._sync_photo_menu()
            self.assertTrue(w.rating_menu.isEnabled())
        w.compare.enter()
        wait(lambda: w.compare.on)
        for _ in range(2):
            asked(lambda: w.compare.menu(w.mapToGlobal(QPoint(200, 200))))
        w._set_gallery(True)
        w.eyes.view.shot = w.photos[1]
        for _ in range(2):
            asked(lambda: w.eyes.view_menu(None, w.mapToGlobal(QPoint(200, 200))))
        w.eyes.view.shot = None
        w.close()
        wait(lambda: not w.isVisible())


class Batch3(Folder):
    """Albums (4-8), rules for photos that are opened first (4-9), groups (4-10) and the page for a client (4-11)."""
    def setUp(self):
        from test_photo_groups32 import scene, taken
        from tone_relay import desktop
        super().setUp()
        self.app = QApplication.instance() or QApplication([])
        self.app.setQuitOnLastWindowClosed(False)
        self.photos = self.folder / 'photos'
        self.photos.mkdir()
        burst, alone = scene(1), scene(2)
        for name, image, second in (*((f'a{at + 1}.jpg', taken(burst, dx=4 * at, seed=at), at) for at in range(4)), ('b.jpg', taken(alone), 40)):
            exif = Image.Exif()
            exif.get_ifd(0x8769)[36867] = f'2026:12:15 10:00:{second:02}'
            Image.fromarray(image).save(self.photos / name, quality=92, exif=exif)
        settings = QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat)
        settings.setValue('beside/on', False)
        self.w = w = desktop.MainWindow(settings=settings, data_dir=self.folder / 'data')
        w.background_looks = False
        self.addCleanup(self.close)
        w.show()
        w.browse_folder(self.photos)
        self.wait(lambda: len(w.photos) == 5 and not w.jobs and not w.thumbnail_running, 'the folder')
        w._new_album('婚禮', list(w.photos))
        self.wait(lambda: w.album_list and not w.jobs, 'the album')

    def wait(self, predicate, what=''):
        end = monotonic() + 60
        while not predicate():
            self.assertLess(monotonic(), end, what)
            self.app.processEvents()
            sleep(.004)

    def close(self):
        self.w.close()
        self.wait(lambda: self.w.closed, 'closed')
        self.w.deleteLater()

    def open(self):
        w = self.w
        w._open_album(w.album_list[0])
        self.wait(lambda: w.album is not None and len(w.display_paths) == 5 and not w.jobs, 'the album is open')

    def grouped(self):
        w = self.w
        w.groups.set_on(True)
        self.wait(lambda: not w.groups.timer.isActive() and w.groups.job is None and not w.jobs and not w.thumbnail_running, 'the groups')
        return [[file.name for file in group] for group in w.groups.found]

    def test_a_photo_that_is_not_there_is_not_read_for_the_groups_and_joins_when_it_is_back(self):
        """Without its thumbnail the file was asked for. A disk that does not answer would have held the groups up, and the photo had no
        look for the rest of the session."""
        from tone_relay import group_view
        w, third, away = self.w, self.photos / 'a3.jpg', self.folder / 'away.jpg'
        third.rename(away)
        w.thumb_cache.forget(third, w.photo_index[third].signature)
        self.open()
        self.assertEqual(w.missing, {third})
        read, really = [], group_view.thumbnail_photo
        with patch.object(w.thumb_cache, 'get', lambda *_: None), \
                patch.object(group_view, 'thumbnail_photo', lambda file, *more: (read.append(file.name), really(file, *more))[1]):
            self.assertEqual(self.grouped(), [['a1.jpg', 'a2.jpg', 'a4.jpg']])
            self.assertEqual(sorted(read), ['a1.jpg', 'a2.jpg', 'a4.jpg', 'b.jpg'])
        away.rename(third)
        self.open()
        self.wait(lambda: not w.missing, 'it is back')
        self.assertEqual(self.grouped(), [['a1.jpg', 'a2.jpg', 'a3.jpg', 'a4.jpg']])

    def test_an_album_with_a_folded_group_and_a_photo_that_is_not_there_goes_to_a_client(self):
        from tone_relay import client_proof_dialog, desktop, group_view, photo_grid
        from tone_relay.film import BUILTINS
        from tone_relay.i18n import localize
        from tone_relay.open_rules import Rule
        w, photos, out = self.w, self.photos, self.folder / 'out'
        out.mkdir()
        monochrome = next(key for key, preset in BUILTINS.items() if preset.category == '黑白')
        w._set_rules([(None, Rule('黑白', preset=monochrome))], False)
        self.wait(lambda: not w.jobs, 'the rule')
        (photos / 'b.jpg').rename(self.folder / 'elsewhere.jpg')
        self.open()
        self.grouped()
        w.groups.fold_action.trigger()

        self.assertEqual([shot.title for shot in w.photos], ['a1.jpg', 'b.jpg'])
        first, gone = w.photos
        self.assertGreater(np.ptp(np.asarray(Image.open(first.file)).astype(int), axis=2).mean(), 10)
        self.assertEqual(first.entry.data(photo_grid.GROUP_ROLE), (1, 4, True))
        self.assertFalse(first.entry.data(photo_grid.MISSING_ROLE))
        self.assertIsNone(gone.entry.data(photo_grid.GROUP_ROLE))
        self.assertTrue(gone.entry.data(photo_grid.MISSING_ROLE))
        self.assertIn('婚禮', w.strip_status.text())
        self.assertIn('收合 3 張', w.strip_status.text())

        asked, titles, boxes = [], [], []

        def every(box):
            localize(box)
            asked.append(box.text())
            next(button for button in box.buttons() if '全部' in button.text()).click()

        def page(dialog):
            localize(dialog)
            if isinstance(dialog, desktop.QMessageBox):
                boxes.append(dialog.text())
                return 0
            titles.append(dialog.title.text())
            dialog.folder.setText(str(out))
            dialog.stamp.setChecked(False)
            dialog.sync()
            return dialog.DialogCode.Accepted
        with patch.object(group_view, 'exec_localized', every), patch.object(client_proof_dialog, 'exec_localized', page):
            w.client_proof.make()
            self.wait(lambda: w.batch_job is None and not w.jobs, 'the page')
        self.assertEqual((len(asked), titles), (1, ['婚禮']))
        self.assertIn('1 張沒有做出圖片', boxes[-1])
        made = out / '婚禮'
        self.assertEqual(sorted(path.name for path in (made / 'photos').iterdir()), ['001.jpg', '002.jpg', '003.jpg', '004.jpg'])
        for picture in (made / 'photos').iterdir():         # (none of them was ever opened: the rule was asked)
            pixels = np.asarray(Image.open(picture).convert('RGB')).astype(int)
            self.assertLess(np.ptp(pixels, axis=2).mean(), 3)
        self.assertFalse(any(shot.edited for shot in w.photo_index.values()))

        def answer(dialog):
            dialog.text.setPlainText(f'{w.client_proof.store.all()[0].code}: 1, 3 (2)')
            self.wait(lambda: not dialog.timer.isActive() and dialog.places is not None, 'the numbers')
            return dialog.DialogCode.Accepted
        with patch.object(client_proof_dialog, 'exec_localized', answer):
            w.client_proof.take()
        self.wait(lambda: not w.jobs, 'the flags')
        self.assertEqual({path.name: shot.catalog_mark.flag for path, shot in w.photo_index.items() if shot.catalog_mark.flag},
                         {'a1.jpg': 1, 'a3.jpg': 1})        # (one of them is folded away)
        w._undo()
        self.assertFalse(any(shot.catalog_mark.flag for shot in w.photo_index.values()))


if __name__ == '__main__':
    unittest.main()
