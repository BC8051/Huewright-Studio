"""Studio 2.5 (2026-12-24): Lightroom's keys and the commands behind them (`shortcuts`).

Owner: "many important shortcuts are missing, for example Delete to delete a photo; I want the Lightroom shortcuts
we commonly use to work in our software", "follow what Lightroom already does", and for Delete: "do it exactly
as Lightroom does". One table of commands; flags (Z, X, U); Delete with its confirmation and the Deleted list;
full screen; the photo's information; Auto; Preferences; export with the previous settings.
"""
from dataclasses import replace
import json
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from time import monotonic, sleep, time_ns
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QEvent, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QKeySequence  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

from tone_relay import shortcuts  # noqa: E402
from tone_relay.edit_state import CatalogMark, EditStore, file_signature  # noqa: E402


def photo(path, level=120, exif=True):
    image = Image.fromarray(np.random.default_rng(3).integers(max(0, level - 40), level + 40, (600, 800, 3), dtype=np.uint8))
    if exif:
        data = Image.Exif()
        data[0x010F], data[0x0110] = 'FUJIFILM', 'X-T5'
        detail = data.get_ifd(0x8769)
        detail[0xA434], detail[0x920A], detail[0x829D], detail[0x829A], detail[0x8827] = 'XF 33mm F1.4', 33.0, 1.8, 1 / 30, 1250
        detail[0x9003] = '2026:12:15 21:17:56'
        image.save(path, exif=data)
    else:
        image.save(path)
    return path


class Table(unittest.TestCase):
    def test_names_and_keys_are_unique(self):
        names = [command[0] for command in shortcuts.COMMANDS]
        self.assertEqual(len(names), len(set(names)))
        keys = [QKeySequence(key).toString() for command in shortcuts.COMMANDS for key in command[3]]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertTrue(all(command[1] in shortcuts.GROUPS for command in shortcuts.COMMANDS))

    def test_lightrooms_keys(self):
        keys = {command[0]: command[3] for command in shortcuts.COMMANDS}
        for name, key in (('grid', 'G'), ('detail', 'D'), ('edit_panel', 'E'), ('original', '\\'), ('zoom_toggle', 'Space'),
                          ('full_screen', 'F'), ('info', 'I'), ('clipping', 'J'), ('white_balance', 'W'), ('heal', 'H'),
                          ('brush', 'B'), ('linear', 'L'), ('radial', 'R'), ('pick', 'Z'), ('reject', 'X'), ('unflag', 'U'),
                          ('delete', 'Delete'), ('auto', 'Shift+A'), ('presets', 'Shift+P'), ('preferences', 'Ctrl+,'),
                          ('filmstrip', '/'), ('photos_panel', 'P'), ('select_none', 'Ctrl+D'), ('rate3', '3'), ('rate0', '0')):
            self.assertIn(key, keys[name], name)

    def test_every_title_is_translated(self):
        catalog = json.loads(Path(shortcuts.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        for _, group, title, _, _ in shortcuts.COMMANDS:
            for language in ('en', 'zh-Hans'):
                self.assertIn(title, catalog[language], (title, language))
                self.assertIn(group, catalog[language], (group, language))


class Information(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()

    def test_a_jpeg(self):
        info = shortcuts.photo_info(photo(self.folder / 'a.jpg'))
        self.assertEqual(info['camera'], 'FUJIFILM X-T5')
        self.assertEqual((info['lens'], info['focal'], info['aperture'], info['shutter'], info['iso']),
                         ('XF 33mm F1.4', '33 mm', 'f/1.8', '1/30 s', 'ISO 1250'))
        text = shortcuts.info_text(self.folder / 'a.jpg', (7752, 5178))
        self.assertIn('7752 × 5178', text)
        self.assertTrue(text.endswith('a.jpg'))

    def test_a_raf_is_read_from_its_embedded_jpeg(self):
        jpeg = photo(self.folder / 'inner.jpg').read_bytes()
        raf = self.folder / 'b.RAF'
        raf.write_bytes(b'FUJIFILMCCD-RAW 0201FF159501X-T5'.ljust(84, b'\0') + struct.pack('>2I', 160, len(jpeg)).ljust(76, b'\0') + jpeg)
        self.assertEqual(shortcuts.photo_info(raf)['iso'], 'ISO 1250')

    def test_files_without_information_give_none(self):
        self.assertEqual(shortcuts.photo_info(photo(self.folder / 'plain.jpg', exif=False)), {})
        (self.folder / 'bad.RAF').write_bytes(b'nothing useful')
        self.assertEqual(shortcuts.photo_info(self.folder / 'bad.RAF'), {})
        self.assertEqual(shortcuts.photo_info(self.folder / 'missing.jpg'), {})
        self.assertEqual(shortcuts.info_text(self.folder / 'missing.jpg'), 'missing.jpg')


class Auto(unittest.TestCase):
    @staticmethod
    def frame(level, spread=.08):
        rng = np.random.default_rng(1)
        return (np.clip(rng.normal(level, spread, (300, 400, 3)), 0, 1) * 65535).astype(np.uint16)

    def test_a_dark_photo_is_lifted_and_a_bright_one_lowered(self):
        dark, bright, middle = (shortcuts.auto_tone(self.frame(level)) for level in (.12, .85, .46))
        self.assertGreater(dark['exposure'], .5)
        self.assertLess(bright['exposure'], -.3)
        self.assertLess(abs(middle['exposure']), .15)
        self.assertLessEqual(bright['highlights'], 0)
        self.assertNotIn('-0.0', repr(list(middle.values())))

    def test_shadows_near_black_are_opened_when_the_middle_is_already_right(self):
        frame = self.frame(.46)
        frame[:120] = self.frame(.02, .01)[:120]                # 40 % of the frame near black
        values = shortcuts.auto_tone(frame)
        self.assertGreater(values['shadows'], .1)
        self.assertLess(values['exposure'], 1.)

    def test_the_values_stay_inside_the_sliders(self):
        for level, spread in ((0., .0), (1., .0), (.5, .4), (.02, .01), (.98, .01)):
            values = shortcuts.auto_tone(self.frame(level, spread))
            self.assertEqual(sorted(values), ['blacks', 'contrast', 'exposure', 'highlights', 'shadows', 'whites'])
            self.assertTrue(-1.5 <= values['exposure'] <= 1.5, values)
            self.assertTrue(all(-1 <= values[name] <= 1 for name in values if name != 'exposure'), values)
            self.assertTrue(all(np.isfinite(value) for value in values.values()))


class Catalog(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.store = EditStore(self.folder / 'c.sqlite3')
        self.path = photo(self.folder / 'a.jpg', exif=False)

    def test_a_flag_is_kept_beside_rating_and_tag(self):
        signature = file_signature(self.path)
        self.store.save_many((), marks=[(self.path, signature, time_ns(), CatalogMark(3, 'keep', 1))])
        self.assertEqual(self.store.read_marks([self.path]), {self.path: CatalogMark(3, 'keep', 1)})
        self.store.save_many((), marks=[(self.path, signature, time_ns(), CatalogMark(3, 'keep', -1))])
        self.assertEqual(self.store.read_marks([self.path])[self.path].flag, -1)
        self.store.save_many((), marks=[(self.path, signature, time_ns(), CatalogMark(3, 'keep', 0))])
        self.assertEqual(self.store.read_marks([self.path])[self.path], CatalogMark(3, 'keep', 0))

    def test_a_flag_alone_is_read(self):
        self.store.save_many((), marks=[(self.path, file_signature(self.path), time_ns(), CatalogMark(flag=1))])
        self.assertEqual(self.store.read_marks([self.path])[self.path].flag, 1)

    def test_matching(self):
        self.assertTrue(CatalogMark(3, 'a', 1).matches(2, '', 1))
        self.assertFalse(CatalogMark(3, 'a', 1).matches(2, '', -1))
        self.assertFalse(CatalogMark(3, 'a', 0).matches(2, '', 1))
        self.assertTrue(CatalogMark(3, 'a', 0).matches(2, '', 0))
        self.assertTrue(CatalogMark(3, 'a', -1).matches(2, ''))            # no flag asked for: as before

    def test_the_deleted_list(self):
        other = self.folder / 'b.jpg'
        self.assertEqual(self.store.deleted(), {})
        self.store.set_deleted([self.path, other], 5)
        self.assertEqual(self.store.deleted(), {self.path: 5, other: 5})
        self.store.set_deleted([other], None)
        self.assertEqual(self.store.deleted(), {self.path: 5})
        self.assertTrue(self.path.exists())                                 # the store never touches a file

    def test_a_catalog_of_an_earlier_version_gets_the_new_tables(self):
        from contextlib import closing
        import sqlite3
        old = self.folder / 'old.sqlite3'
        # closing(): sqlite3's own `with` only commits, and Windows cannot remove a file that is still open.
        with closing(sqlite3.connect(old)) as db, db:
            db.execute('CREATE TABLE edits (path TEXT PRIMARY KEY, size INTEGER, modified INTEGER, revision INTEGER, state BLOB)')
            db.execute('CREATE TABLE photo_marks (path TEXT PRIMARY KEY, size INTEGER, modified INTEGER, revision INTEGER, '
                       'rating INTEGER CHECK(rating BETWEEN 0 AND 5), tag TEXT)')
            db.execute('INSERT INTO photo_marks VALUES (?, ?, ?, ?, ?, ?)', (str(self.path), *file_signature(self.path), 1, 4, 't'))
        store = EditStore(old)
        self.assertEqual(store.read_marks([self.path]), {self.path: CatalogMark(4, 't', 0)})
        self.assertEqual(store.deleted(), {})


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def wait(self, predicate, message, seconds=240):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def settled(self):
        w = self.w
        self.wait(lambda: (w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                           and not w.preview_running and w.last_preview == w.preview_revision), 'settled preview')

    def setUp(self):
        import tone_relay.desktop as desktop
        self.desktop = desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                    data_dir=folder.name)
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        self.w.show()
        self.addCleanup(self.close_window)
        self.paths = [photo(self.folder / f'photo{index}.jpg', level=(50, 120, 190)[index]) for index in range(3)]
        self.w.add_files([str(path) for path in self.paths])
        self.settled()

    def close_window(self):
        w = self.w
        if w.isFullScreen():
            w.showNormal()
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: w.closed, 'close')             # (hidden is not closed: the last edit is stored after that)
        w.deleteLater()

    def key(self, name):
        self.w.key_actions[name].trigger()
        self.app.processEvents()

    def show(self, row):
        self.w.list.setCurrentRow(row)
        self.wait(lambda: self.w.current is self.w.photos[row], 'photo shown')
        self.settled()

    def test_no_key_is_given_to_two_actions(self):
        self.assertEqual(shortcuts.clashes(self.w), [])
        self.assertEqual(set(self.w.key_actions), {command[0] for command in shortcuts.COMMANDS})

    def test_the_overview_lists_the_table_and_the_menus_keys(self):
        rows = shortcuts.listed(self.w)
        titles = [title for _, title, _ in rows]
        self.assertGreaterEqual(len(rows), len(shortcuts.COMMANDS) + 10)
        for title in ('格狀檢視', '刪除照片', '複製設定…', '以上次的設定匯出', '匯出…'):
            self.assertIn(title, titles)
        dialog = shortcuts.ShortcutsDialog(self.w)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.table.rowCount(), len(rows))

    def test_views_and_moving_between_photos(self):
        w = self.w
        self.show(0)
        self.key('grid')
        self.assertTrue(w.gallery_open)
        self.key('detail')
        self.assertFalse(w.gallery_open)
        self.key('next')
        self.wait(lambda: w.current is w.photos[1], 'next photo')
        self.key('next')
        self.key('next')                                                    # stops at the last
        self.wait(lambda: w.current is w.photos[2], 'last photo')
        self.key('previous')
        self.wait(lambda: w.current is w.photos[1], 'previous photo')
        self.settled()
        self.key('original')
        self.assertEqual(w.canvas.mode, 'before')
        self.key('original')
        self.assertEqual(w.canvas.mode, 'after')
        self.key('zoom_toggle')
        self.assertTrue(w.canvas.one_to_one)
        self.key('zoom_toggle')
        self.assertEqual((w.canvas.zoom, w.canvas.one_to_one), (1., False))
        self.key('zoom_in')
        self.assertGreater(w.canvas.zoom, 1.)
        self.key('edit_panel')
        self.assertTrue(w.editor_action.isChecked())

    def test_ratings_and_flags(self):
        w = self.w
        self.show(1)
        shot = w.current
        self.key('rate4')
        self.key('pick')
        self.assertEqual(shot.catalog_mark, CatalogMark(4, '', 1))
        self.assertTrue(shot.entry.text().startswith('⚑ ★4'))
        self.key('reject')
        self.assertEqual(shot.catalog_mark.flag, -1)
        self.assertTrue(shot.entry.text().startswith('✕ '))
        w.flag_filter.setCurrentIndex(w.flag_filter.findData(-1))
        self.app.processEvents()
        self.assertEqual([item.path for item in w.photos], [shot.path])
        w.flag_filter.setCurrentIndex(0)
        self.app.processEvents()
        self.assertEqual(len(w.photos), 3)
        self.show(1)
        self.key('unflag')
        self.key('rate0')
        self.assertEqual(w.current.catalog_mark, CatalogMark())
        self.assertEqual(w.current.entry.text(), w.current.path.name)

    def test_delete_asks_first_and_cancelling_keeps_the_photo(self):
        self.show(1)
        with patch.object(QMessageBox, 'exec', lambda box: 0) as _:
            self.key('delete')
        self.assertEqual(len(self.w.photos), 3)
        self.assertEqual(self.w.catalog.deleted(), {})

    def test_delete_moves_the_photo_to_the_deleted_list_and_it_can_be_restored(self):
        w = self.w
        w.settings.setValue('delete/confirm', False)
        self.show(1)
        path = w.current.path
        self.key('delete')
        self.wait(lambda: len(w.photos) == 2, 'photo left the list')
        self.assertNotIn(path, [shot.path for shot in w.photos])
        self.assertEqual(list(w.catalog.deleted()), [path])
        self.assertIn(path, w._deleted_paths())
        self.assertTrue(path.exists())                                      # the file is not touched
        w._restore_deleted([path])
        self.wait(lambda: len(w.photos) == 3, 'photo back')
        self.assertEqual(w.catalog.deleted(), {})
        self.assertNotIn(path, w._deleted_paths())

    def test_deleting_for_good_moves_the_file_to_the_trash_after_a_second_question(self):
        w = self.w
        w.settings.setValue('delete/confirm', False)
        self.show(2)
        path = w.current.path
        self.key('delete')
        self.wait(lambda: len(w.photos) == 2, 'photo left the list')
        moved = []
        with patch.object(QMessageBox, 'question', lambda *a, **k: QMessageBox.StandardButton.Cancel), \
                patch.object(shortcuts.QFile, 'moveToTrash', lambda name: moved.append(name) or True):
            w._trash_deleted([path])
        self.assertEqual(moved, [])
        self.assertEqual(list(w.catalog.deleted()), [path])
        with patch.object(QMessageBox, 'question', lambda *a, **k: QMessageBox.StandardButton.Yes), \
                patch.object(shortcuts.QFile, 'moveToTrash', lambda name: moved.append(name) or True):
            w._trash_deleted([path])
        self.assertEqual(moved, [str(path)])
        self.assertEqual(w.catalog.deleted(), {})

    def test_the_deleted_dialog_lists_them(self):
        dialog = shortcuts.DeletedDialog(self.w, {self.paths[0]: 2, self.paths[1]: 9, self.folder / 'gone.jpg': 5})
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.list.count(), 3)
        self.assertTrue(dialog.list.item(0).text().startswith('photo1.jpg'))          # the latest first
        self.assertFalse(dialog.restore_button.isEnabled())
        dialog.list.item(0).setSelected(True)
        self.assertTrue(dialog.trash_button.isEnabled())
        self.assertEqual(dialog.paths(), [self.paths[1]])

    def test_information_auto_and_full_screen(self):
        w = self.w
        self.show(0)                                                        # the dark one
        self.key('info')
        self.assertTrue(w.info_label.isVisible())
        self.assertIn('X-T5', w.info_label.text())
        self.assertIn('photo0.jpg', w.info_label.text())
        self.key('next')
        self.wait(lambda: 'photo1.jpg' in w.info_label.text(), 'information follows the photo')
        self.key('info')
        self.assertTrue(w.info_label.isHidden())
        self.show(0)
        self.key('auto')
        self.settled()
        self.assertGreater(w.current.grade.exposure, .3)
        w.undo_action.trigger()
        self.assertEqual(w.current.grade.exposure, 0.)
        self.key('full_screen')
        self.assertTrue(w.isFullScreen())
        self.assertTrue(w.focus_mode)
        self.key('full_screen')
        self.assertFalse(w.isFullScreen())
        self.assertFalse(w.focus_mode)

    def test_brush_size_mask_feather_and_the_mask_overlay(self):
        w = self.w
        self.show(0)
        self.key('heal')
        radius = w.removal.radius
        before = radius.value
        self.key('brush_larger')
        self.assertGreater(radius.value, before)
        self.key('brush_smaller')
        self.assertEqual(radius.value, before)
        self.key('feather_more')                                    # the healing brush has no feather: nothing moves
        self.assertEqual(radius.value, before)
        self.key('linear')
        self.key('feather_less')                                    # no mask drawn yet: the control is off
        self.key('mask_overlay')
        self.assertFalse(w.show_light_range.isChecked())
        w._drawn_light_mask(((.2, .2), (.7, .7)))
        self.app.processEvents()
        self.assertEqual(len(w.current.optics.masks), 1)
        soft, shown = w.light_feather.value, w.show_light_range.isChecked()
        self.key('feather_less')
        self.assertEqual(w.light_feather.value, soft - 5)
        self.key('feather_more')
        self.key('feather_more')
        self.assertEqual(w.light_feather.value, soft + 5)
        self.assertAlmostEqual(w.current.optics.masks[0].feather, (soft + 5) / 100)
        self.key('mask_overlay')
        self.assertEqual(w.show_light_range.isChecked(), not shown)
        self.key('mask_overlay')
        self.assertEqual(w.show_light_range.isChecked(), shown)

    def test_preferences(self):
        w, desktop = self.w, self.desktop

        def answer(dialog):
            self.assertIsInstance(dialog, shortcuts.PreferencesDialog)
            dialog.confirm.setChecked(False)
            dialog.export.setCurrentIndex(dialog.export.findData('classic'))
            return QDialog.DialogCode.Accepted
        with patch.object(shortcuts, 'exec_localized', answer):
            self.key('preferences')
        self.assertFalse(w.settings.value('delete/confirm', True, type=bool))
        self.assertEqual(w.settings.value('export/interface'), 'classic')

    def test_ctrl_e_exports_with_the_previous_settings_once_there_are_some(self):
        w, seen = self.w, []
        with patch.object(w, '_export', lambda: seen.append(w.export_quietly)):
            w._export_previous()
            w.settings.setValue('export/done', True)
            w._export_previous()
        self.assertEqual(seen, [False, True])

    def test_the_quiet_export_gives_the_dialogs_answer_without_showing_it(self):
        w = self.w
        self.show(0)
        for kind, name in (('simple', 'SimpleExportDialog'), ('classic', 'ExportDialog')):
            w.settings.setValue('export/interface', kind)
            w.export_quietly = True
            with patch.object(self.desktop, 'exec_localized', lambda dialog: self.fail('the dialog was shown')):
                dialog = w._ask_export(w.current, str(self.folder), None)
            self.assertEqual(type(dialog).__name__, name)
            self.assertIsNotNone(dialog.formats, kind)                  # set by the dialog's own confirm step
            if kind == 'simple':
                self.assertTrue(dialog.formats.rendered or dialog.formats.raw_dng)
            self.assertEqual(dialog.folder.text(), str(self.folder))
            self.assertFalse(w.export_quietly)                      # for this export only

    def test_a_text_field_keeps_single_keys_for_typing(self):
        field = next(iter(self.w.grade_knobs.values())).box.lineEdit()
        for key, text in ((Qt.Key.Key_G, 'g'), (Qt.Key.Key_3, '3'), (Qt.Key.Key_Delete, ''), (Qt.Key.Key_Backspace, ''),
                          (Qt.Key.Key_Left, '')):
            event = QKeyEvent(QEvent.Type.ShortcutOverride, key, Qt.KeyboardModifier.NoModifier, text)
            event.ignore()
            QApplication.sendEvent(field, event)
            self.assertTrue(event.isAccepted(), key)


if __name__ == '__main__':
    unittest.main()
