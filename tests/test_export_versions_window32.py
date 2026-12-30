"""The list of versions in the export window (3.2): ticking, changing and storing them, and the exports that are begun there."""
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QScrollArea  # noqa: E402

from tone_relay import desktop, export_presets, export_versions, exports  # noqa: E402
from tone_relay.export_presets import BUILT_IN, Preset  # noqa: E402
from tone_relay.export_simple import SimpleExportDialog  # noqa: E402
from tone_relay.export_versions import Photo, VersionEditor  # noqa: E402
from tone_relay.file_names import NameRule, Part  # noqa: E402
from tone_relay.i18n import DEFAULT_LANGUAGE, LANGUAGES, localize, set_language  # noqa: E402
from tone_relay.social_layout import Frame  # noqa: E402

RULE = NameRule((Part('date', form='YYMMDD'), Part('time', form='SS-MM'), Part('role'), Part('number'), Part('version')))


class Case(unittest.TestCase):
    STYLED = True               # (for the whole program, which takes long where many widgets are left: only where sizes matter)

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        if not cls.STYLED:
            return
        cls.former = cls.app.styleSheet()
        cls.app.setStyleSheet(desktop.STYLE + desktop.WORKSPACE_STYLE + desktop.WORKSPACE_MODE_STYLE)
        cls.addClassCleanup(cls.app.setStyleSheet, cls.former)

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.addCleanup(set_language, DEFAULT_LANGUAGE)
        self.folder = Path(folder.name).resolve()
        self.out, self.photos = self.folder / 'out', self.folder / 'photos'
        self.out.mkdir(), self.photos.mkdir()

    def until(self, true, what='', seconds=60):
        end = monotonic() + seconds
        while not true() and monotonic() < end:
            self.app.processEvents()
            sleep(.002)
        self.assertTrue(true(), what)


class Window(Case):
    def setUp(self):
        super().setUp()
        self.settings = QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat)
        self.settings.setValue('output_folder', str(self.out))
        self.w = desktop.MainWindow(settings=self.settings, data_dir=str(self.folder / 'data'))
        self.w.background_looks = False
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        self.w.show()
        self.addCleanup(self.close_window)
        self.said = []                          # the texts and details of the messages at the end

    def close_window(self):
        w = self.w
        w._save_catalog()
        self.until(lambda: w.closed or not (w.jobs or w.pending_saves or w.thumbnail_running), 'jobs')
        w.close()
        self.until(lambda: not w.isVisible(), 'closed')
        w.deleteLater()

    def open(self, count=1):
        for number in range(count):
            level = np.linspace(20, 200 + 10 * number, 360)[None, :, None].repeat(240, 0).repeat(3, 2)
            Image.fromarray(level.astype(np.uint8)).save(self.photos / f'IMG_{number}.jpg', quality=95)
        self.w.add_files(sorted(self.photos.iterdir()))
        self.until(lambda: len(self.w.photos) == count and self.w.current is not None and self.w.current.photo is not None and not self.w.preview_running, 'opened')

    def dialog(self, **more):
        made = SimpleExportDialog(self.w, self.w.current, self.out, None, **more)
        self.addCleanup(made.deleteLater)
        return made

    def tick(self, dialog, *rows):
        for row in range(dialog.panel.list.count()):
            dialog.panel.list.item(row).setCheckState(Qt.CheckState.Checked if row in rows else Qt.CheckState.Unchecked)

    def answering(self, prepare):
        """The export window is filled in by `prepare` and accepted; messages are noted down."""
        def run(box):
            if isinstance(box, SimpleExportDialog):
                prepare(box)
                box.check()
                return box.result()
            self.said.append((box.text(), box.informativeText(), box.detailedText()))
            return 0
        return patch.object(desktop, 'exec_localized', side_effect=run)

    def written(self):
        return sorted(path.relative_to(self.out).as_posix() for path in self.out.rglob('*') if path.is_file())


class List(Window):
    def test_with_none_ticked_the_window_is_what_it_was(self):
        self.open()
        dialog = self.dialog()
        dialog.show()
        self.assertTrue(dialog.one.isVisible() and not dialog.several.isVisible())
        self.assertEqual(dialog.panel.keys(), set())
        dialog.check()
        self.assertEqual((dialog.result(), dialog.versions, dialog.filename.text()), (QDialog.DialogCode.Accepted, (), 'IMG_0'))
        self.assertTrue(dialog.formats.jpeg)
        self.assertEqual(dialog.formats.encoding.jpeg_quality, 95)

    def test_ticked_versions_are_summed_up_and_come_back(self):
        self.open()
        dialog = self.dialog()
        dialog.show()
        self.tick(dialog, 0, 1)
        self.assertTrue(dialog.several.isVisible() and not dialog.one.isVisible())
        self.assertEqual(dialog.go.text(), '匯出 2 個版本')
        shown = [found.text() for found in dialog.summary.widget().findChildren(type(dialog.facts))]
        self.assertIn('原尺寸 TIFF', shown)
        self.assertIn('IMG_0_web.jpg', shown)
        self.assertFalse(self.dialog().panel.ticked())                  # (as the other settings: kept with an export)
        dialog.check()
        self.assertEqual([version.name for version in dialog.versions], ['原尺寸 TIFF', '社群 JPEG 2048'])
        self.assertEqual({version.folder for version in dialog.versions}, {self.out})
        self.assertEqual([preset.key for preset in self.dialog().panel.ticked()], ['full-tiff', 'social-2048'])
        self.tick(dialog)
        self.assertTrue(dialog.one.isVisibleTo(dialog))
        self.assertEqual(dialog.go.text(), '匯出 1 張照片')

    def test_the_list_is_changed_and_stored(self):
        self.open()
        dialog = self.dialog()
        panel, names = dialog.panel, lambda: [preset.name for preset in export_presets.load(self.settings)[0]]
        dialog.kind.setCurrentIndex(dialog.kind.findData('png'))
        dialog.naming.setCurrentIndex(1)
        with patch.object(export_versions, 'exec_localized', side_effect=lambda editor: editor.name.setText('我的') or editor.check() or editor.result()):
            panel.add.click()
        self.assertEqual(names(), ['原尺寸 TIFF', '社群 JPEG 2048', '客戶小圖', '我的'])
        mine = panel.presets[3]
        self.assertEqual((mine.kind, panel.current(), panel.ticked()), ('png', mine, (mine,)))
        self.assertEqual(export_presets.example(mine, self.w.current.path), 'IMG_0_Huewright.png')
        panel._shift(-1), panel._shift(-1)
        self.assertEqual(names(), ['原尺寸 TIFF', '我的', '社群 JPEG 2048', '客戶小圖'])
        panel._copy()
        self.assertEqual(names()[1:3], ['我的', '我的 複本'])
        panel.list.currentItem().setText('  另一個  名字 ')
        self.assertEqual(names()[2], '另一個 名字')
        panel.list.currentItem().setText('   ')
        self.assertEqual(panel.list.currentItem().text(), '另一個 名字')
        for button, count in (('取消', 5), ('刪除', 4)):
            with patch.object(export_versions, 'exec_localized', side_effect=lambda box: next(one for one in box.buttons() if one.text() == button).click()):
                panel._delete()
            self.assertEqual(len(names()), count)
        with patch.object(export_versions, 'exec_localized', return_value=0):
            panel.edit.click(), panel.add.click()                       # both cancelled
        self.assertEqual(names(), ['原尺寸 TIFF', '我的', '社群 JPEG 2048', '客戶小圖'])
        self.assertTrue(panel.list.model().moveRow(panel.list.rootIndex(), 0, panel.list.rootIndex(), 4))      # (dragged)
        self.assertEqual(names(), ['我的', '社群 JPEG 2048', '客戶小圖', '原尺寸 TIFF'])
        panel._put(panel.presets[:1], 0)
        panel._examples()
        self.assertEqual(sorted(names()), sorted(['我的', *(preset.name for preset in BUILT_IN)]))

    def test_a_version_from_a_later_program_and_damaged_settings(self):
        self.open()
        self.settings.setValue(export_presets.LIST, json.dumps({'presets': [{'key': 'x', 'name': '新格式', 'kind': 'avif', 'depth': 10}, BUILT_IN[0].to_data()]}))
        self.settings.setValue(export_presets.TICKED, '["x"]')
        panel = self.dialog().panel
        self.assertEqual((panel.list.count(), panel.ticked(), panel.edit.isEnabled()), (2, (), False))
        panel._shift(1)
        self.assertEqual(json.loads(self.settings.value(export_presets.LIST))['presets'][1]['depth'], 10)
        self.settings.setValue(export_presets.LIST, '{"presets": [')
        self.assertEqual(self.dialog().panel.presets, BUILT_IN)
        self.assertEqual(self.settings.value(export_presets.ASIDE), '{"presets": [')

    def test_the_classic_window_leads_there_once(self):
        self.open()
        self.settings.setValue('export/interface', 'classic')
        shown = []

        def run(dialog):
            shown.append(type(dialog).__name__)
            if len(shown) == 1:
                dialog.to_versions()
            return QDialog.DialogCode.Rejected
        with patch.object(desktop, 'exec_localized', side_effect=run):
            self.w._export()
        self.assertEqual(shown, ['ExportDialog', 'SimpleExportDialog'])
        self.assertEqual(self.settings.value('export/interface'), 'classic')

    def test_it_fits_the_smallest_window_in_every_language(self):
        self.open()
        for language, _ in LANGUAGES:
            self.w._select_language(language)
            dialog = self.dialog()
            self.tick(dialog, 0, 1, 2)
            localize(dialog)
            dialog.resize(1030, 670)
            dialog.show()
            self.app.processEvents()
            if dialog.panel.width() == export_versions.PANEL:       # (letters of the usual width: the hosts have very wide ones, too)
                self.assertEqual((dialog.width(), dialog.height()), (1030, 670), language)
            for button in (dialog.panel.add, dialog.panel.edit, dialog.panel.others, dialog.go):
                self.assertGreaterEqual(button.width(), button.minimumSizeHint().width(), (language, button.text()))

    def test_what_is_wrong_with_a_version_is_said_before(self):
        self.open()
        for wrong in (replace(BUILT_IN[1], watermark={'watermark_text': ''}), replace(BUILT_IN[1], folder=str(self.folder / 'gone'))):
            export_presets.store(self.settings, (wrong,))
            dialog = self.dialog()
            self.tick(dialog, 0)
            with patch('tone_relay.export_simple.QMessageBox.warning') as warned:
                dialog.check()
            self.assertIn('社群 JPEG 2048', warned.call_args[0][2])
            self.assertEqual((dialog.versions, dialog.result()), ((), 0))


class Editor(Case):
    def editor(self, preset, language=DEFAULT_LANGUAGE):
        set_language(language)
        made = VersionEditor(None, preset, Photo(self.photos / 'IMG_0.jpg', np.full((200, 300, 3), 30000, np.uint16), (3000, 2000)), self.out, 'Miku')
        self.addCleanup(made.deleteLater)
        localize(made)
        made.show()
        self.app.processEvents()
        return made

    def test_everything_comes_out_as_it_went_in(self):
        whole = Preset('k', '客戶', 'webp', 1234, 70, False, 'matte', 45, {'watermark_text': '© 林', 'watermark_opacity': 40, 'watermark_later': [1]}, 'web/large',
                       replace(RULE, separator='~', undated='?', use_changed=True, more={'later': 1}), {'shadow': {'width': 3}},
                       Frame(.0333, '4:5', '#203040', {'corner': 2}))
        for preset, languages in ((whole, LANGUAGES), *((one, LANGUAGES[-1:]) for one in (
                *BUILT_IN, replace(whole, kind='raw_dng', watermark=None, folder=str(self.folder), rule=None),
                replace(whole, rule=NameRule((Part('later', more={'x': 1}), Part('number', start=0, digits=6))), frame=Frame(.1, '5:7')),
                replace(whole, frame=Frame(colour='#000000'))))):
            for language, _ in languages:
                found = self.editor(preset, language).result_preset()
                if preset.watermark is not None:
                    self.assertEqual({key: found.watermark[key] for key in ('watermark_text', 'watermark_opacity')}, {'watermark_text': '© 林', 'watermark_opacity': 40})
                    found = replace(found, watermark=preset.watermark)
                self.assertEqual(found, preset, language)

    def test_nothing_is_cut_in_any_language(self):
        for language, _ in LANGUAGES:
            editor = self.editor(replace(BUILT_IN[1], rule=RULE, folder='web', long_edge=1234), language)
            editor.resize(editor.minimumSize())
            self.app.processEvents()
            scroll = editor.findChildren(QScrollArea)[0]
            self.assertLessEqual(scroll.widget().minimumSizeHint().width(), scroll.viewport().width(), language)
            for button in (editor.done_button, editor.mark_settings, editor.rule.more):
                self.assertGreaterEqual(button.width(), button.sizeHint().width(), (language, button.text()))

    def test_a_border_and_a_wider_sheet(self):
        editor = self.editor(replace(BUILT_IN[1], long_edge=2000))
        self.assertFalse(editor.paper.isEnabled())
        self.assertIsNone(editor.result_preset().frame)
        editor.ratio.setCurrentIndex(editor.ratio.findData('4:5'))
        editor.border.slider.setValue(10)
        editor.paper.picker.setCurrentIndex(1)
        self.assertTrue(editor.paper.isEnabled())
        found = editor.result_preset()
        self.assertEqual(found.frame, Frame(.05, '4:5', '#000000'))
        self.assertEqual(found.formats().frame, found.frame)
        editor._preview()
        self.assertEqual(editor.facts.text(), '1600 × 2000 px · 3.2 MP')
        shown = editor.picture.source.toImage()
        self.assertAlmostEqual(shown.width() / shown.height(), .8, delta=.01)
        middle, corner = shown.pixelColor(shown.width() // 2, shown.height() // 2), shown.pixelColor(2, 2)
        self.assertEqual((middle.name(), corner.name()), ('#757575', '#000000'))
        self.assertIn('4:5 直式', export_versions.in_words(found))
        self.assertIn('邊框 5%', export_versions.in_words(found))
        editor.kind.setCurrentIndex(editor.kind.findData('raw_dng'))
        self.assertEqual([control.isEnabled() for control in (editor.border, editor.ratio, editor.paper)], [False] * 3)

    def test_a_name_put_together(self):
        editor = self.editor(BUILT_IN[0])
        self.assertIsNone(editor.rule.rule())
        editor.rule.way.setCurrentIndex(1)
        rows = editor.rule._all()
        rows[0].kind.setCurrentIndex(rows[0].kind.findData('role'))
        editor.rule._add(Part('number', start=5, digits=2))
        editor.rule._move(editor.rule._all()[2], -1)
        editor.rule._drop(editor.rule._all()[2])
        editor._preview()
        self.assertEqual(editor.example.text(), 'Miku_05.tif')
        editor.rule._drop(editor.rule._all()[0]), editor.rule._drop(editor.rule._all()[0])
        self.assertEqual(len(editor.rule.rule().parts), 1)              # (one part is left, always)

    def test_a_folder_that_leads_nowhere_is_not_taken(self):
        editor = self.editor(BUILT_IN[0])
        editor.where.setCurrentIndex(editor.where.findData('inside'))
        for text, warnings in (('', 1), ('..', 1), (str(self.folder), 1), ('web', 0)):
            editor.folder.setText(text)
            with patch('tone_relay.export_versions.QMessageBox.warning') as warned:
                editor.check()
            self.assertEqual(warned.call_count, warnings, text)
        self.assertEqual(editor.preset.folder, 'web')


class Exports(Window):
    def test_one_photo(self):
        self.open()
        export_presets.store(self.settings, (*BUILT_IN, Preset('n', '編號', 'jpeg', 100, folder='small', rule=NameRule((Part('role'), Part('number'))))))
        calls = []
        real = exports.render_color
        with self.answering(lambda dialog: (self.tick(dialog, 0, 1, 2, 3), dialog.role.setText('初音'))), \
                patch.object(exports, 'render_color', lambda *a, **k: calls.append(1) or real(*a, **k)):
            self.w._export()
            self.assertTrue(self.w._exporting())
            self.until(lambda: self.said, 'the message')
        self.assertEqual(self.written(), ['IMG_0.tif', 'IMG_0_small.jpg', 'IMG_0_web.jpg', 'small/初音_001.jpg'])
        self.assertEqual(calls, [1])
        self.assertEqual(self.said[0][1:], ('', ''))
        self.assertEqual(self.settings.value('export_versions/role'), '初音')

    def test_a_batch_with_photos_that_were_not_opened(self):
        self.open(3)
        self.w.list.selectAll()
        with self.answering(lambda dialog: (self.tick(dialog, 1, 2), self.said.append(dialog.go.text()))):
            self.w._export()
            self.until(lambda: len(self.said) == 2, 'the message')
        self.assertEqual(self.said[0], '匯出 3 張 × 2 個版本')
        self.assertIn('共匯出 6 個檔案', self.said[1][0])
        self.assertEqual(self.written(), sorted(f'IMG_{number}_{name}.jpg' for number in range(3) for name in ('web', 'small')))

    def test_one_version_that_fails_is_named_at_the_end(self):
        self.open()
        with self.answering(lambda dialog: self.tick(dialog, 0, 1)), patch.object(exports, 'write_rendered_tiff', side_effect=OSError(28, 'full')):
            self.w._export()
            self.until(lambda: self.said, 'the message')
        names, more, details = self.said[0]
        self.assertEqual((names, more), ('IMG_0_web.jpg', '1 個版本沒有完成，詳情可展開查看。'))
        self.assertTrue(details.startswith('版本「原尺寸 TIFF」· '), details)

    def test_stopped_by_the_button_and_by_closing(self):
        self.open()
        for closing in (False, True):
            gate, begun, real = Event(), Event(), exports.write_rendered_tiff

            def slow(*arguments, **options):
                begun.set()
                gate.wait(20)
                return real(*arguments, **options)
            self.said.clear()
            with self.answering(lambda dialog: self.tick(dialog, 0, 1, 2)), patch.object(exports, 'write_rendered_tiff', slow):
                self.w._export()
                self.until(begun.is_set, 'begun')
                self.assertEqual((self.w.lens_export_stop.text(), self.w.lens_export_stop.isHidden()), ('停止匯出', False))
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
            self.assertEqual([path for path in self.out.rglob('*') if '.tonerelay' in path.name], [])
            self.assertFalse([name for name in self.written() if name.endswith('.jpg')])        # (nothing after the stop)


if __name__ == '__main__':
    unittest.main()
