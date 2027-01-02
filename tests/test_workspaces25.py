"""Studio 2.5: two workspaces (simple / classic) and the profile and preset browser.

Owner decisions of 2026-12-21: the simple workspace is the default, the classic one stays available and the
choice is remembered; imported .xmp presets can be applied as slider values.
"""
import os
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from tone_relay.color import Color, build_cube  # noqa: E402
from tone_relay.film import BUILTINS, import_preset, preset_files  # noqa: E402
from tone_relay.imaging import Optics  # noqa: E402
from tone_relay.lr_profile import creative_profile, make_look  # noqa: E402
from tone_relay.presets import PRESET_THUMB, expand_preset, preset_preview, preset_sample  # noqa: E402
from tone_relay.workspace import ICONS, SOURCES, TOOLS, icon_path  # noqa: E402

XMP_PRESET = '''<x:xmpmeta xmlns:x="adobe:ns:meta/">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about="" xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"
   crs:PresetType="Normal" crs:Exposure2012="+0.40" crs:Contrast2012="+22" crs:Highlights2012="-35"
   crs:Shadows2012="+28" crs:Vibrance="+15" crs:SaturationAdjustmentOrange="-12"
   crs:GrainAmount="20" crs:GrainSize="35" crs:PostCropVignetteAmount="-18">
   <crs:Name><rdf:Alt><rdf:li xml:lang="x-default">Warm Contrast 01</rdf:li></rdf:Alt></crs:Name>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
'''


def write_cube(path, title='Teal Orange', n=9):
    axis = np.linspace(0, 1, n)
    lines = [f'TITLE "{title}"', f'LUT_3D_SIZE {n}']
    for b in axis:
        for g in axis:
            for r in axis:
                lines.append(f'{min(1, r * 1.08):.6f} {g * .98:.6f} {min(1, b * .9 + .04):.6f}')
    path.write_text('\n'.join(lines) + '\n')


def library(root):
    """A folder as a photographer keeps it: presets in sub-folders, other files beside them."""
    (root / 'looks' / 'film').mkdir(parents=True)
    (root / 'looks' / 'warm-contrast.xmp').write_text(XMP_PRESET)
    write_cube(root / 'looks' / 'film' / 'teal-orange.cube')
    look = make_look(build_cube(None, .65, .85, .4, replace(Color(), contrast=.3)), 'Table look')
    (root / 'looks' / 'table-profile.XMP').write_bytes(creative_profile(look))
    (root / 'looks' / 'readme.txt').write_text('not a preset')
    return root / 'looks'


class PresetFiles(unittest.TestCase):
    def test_folder_search_finds_cube_and_xmp_only(self):
        with TemporaryDirectory() as folder:
            looks = library(Path(folder))
            found = preset_files([looks, looks / 'warm-contrast.xmp', looks / 'readme.txt', looks / 'missing.cube'])
            self.assertEqual(sorted(path.name for path in found), ['table-profile.XMP', 'teal-orange.cube', 'warm-contrast.xmp'])
            self.assertEqual(len(found), len(set(found)))              # the file named twice is listed once

    def test_xmp_slider_preset_is_expandable_and_a_table_profile_is_not(self):
        with TemporaryDirectory() as folder:
            looks = library(Path(folder))
            preset = import_preset(looks / 'warm-contrast.xmp')
            self.assertTrue(preset.expandable)
            self.assertEqual(preset.title, 'Warm Contrast 01')
            self.assertAlmostEqual(preset.settings.exposure, .40)
            self.assertAlmostEqual(preset.settings.contrast, .22)
            self.assertAlmostEqual(preset.settings.highlights, -.35)
            self.assertAlmostEqual(preset.grain, .20)
            self.assertAlmostEqual(preset.vignette, .18)
            self.assertIsNotNone(preset.look)                          # still usable as one fixed look
            self.assertFalse(import_preset(looks / 'table-profile.XMP').expandable)
            self.assertFalse(import_preset(looks / 'film' / 'teal-orange.cube').expandable)
            self.assertFalse(next(iter(BUILTINS.values())).expandable)

    def test_expanding_writes_only_what_the_preset_sets(self):
        with TemporaryDirectory() as folder:
            preset = import_preset(library(Path(folder)) / 'warm-contrast.xmp')
        before = replace(Color(), tint=.3, whites=.1, exposure=-1.)
        effects = replace(Optics(), texture=.2, grain=.05)
        grade, optics = expand_preset(preset, before, effects)
        self.assertEqual((grade.tint, grade.whites), (.3, .1))          # not in the preset: kept
        self.assertAlmostEqual(grade.exposure, .40)                     # in the preset: replaced
        self.assertAlmostEqual(grade.vibrance, .15)
        self.assertAlmostEqual(grade.hsl[1][1], -.12)                   # orange saturation
        self.assertEqual(optics.texture, .2)
        self.assertAlmostEqual(optics.grain, .20)
        self.assertAlmostEqual(optics.grain_size, .35)
        self.assertAlmostEqual(optics.vignette, .18)
        cube = next(iter(BUILTINS.values()))
        self.assertEqual(expand_preset(cube, before, effects), (before, effects))

    def test_previews(self):
        from PySide6.QtGui import QImage
        rng = np.random.default_rng(5)
        photo = rng.integers(0, 65536, (300, 700, 3), dtype=np.uint16)
        sample = preset_sample(photo)
        self.assertEqual(sample.shape, (PRESET_THUMB[1], PRESET_THUMB[0], 3))
        self.assertEqual(sample.dtype, np.float32)
        chart = preset_sample(None)                                     # no photo open
        self.assertEqual(chart.shape, sample.shape)
        self.assertGreater(float(chart.std()), .05)
        with TemporaryDirectory() as folder:
            preset = import_preset(library(Path(folder)) / 'film' / 'teal-orange.cube')
        picture = preset_preview(chart, preset)
        self.assertEqual((picture.width(), picture.height(), picture.format()),
                         (*PRESET_THUMB, QImage.Format.Format_RGB888))
        plain = preset_preview(chart, replace_look_free(preset))
        self.assertNotEqual(picture, plain)                             # the look is visible in the preview


def replace_look_free(preset):
    """The same preset with an identity table, to compare a preview against."""
    from tone_relay.film import _cube
    n = 5
    axis = np.linspace(0, 1, n, dtype=np.float32)
    identity = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), axis=-1)[..., ::-1].copy()
    return replace(preset, look=_cube('identity', identity))


class Rails(unittest.TestCase):
    def test_every_rail_item_has_an_icon_and_a_page(self):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        for key, text, page in TOOLS:
            self.assertIn(key, ICONS)
            self.assertFalse(icon_path(key).isEmpty())
            self.assertIn(page, range(10))
            self.assertTrue(text)
        self.assertEqual(sorted({page for _, _, page in TOOLS}), list(range(10)))   # every page is reachable
        for key, _ in SOURCES:
            self.assertFalse(icon_path(key).isEmpty())


class Editor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def wait(self, predicate, message, limit=90):
        from time import monotonic, sleep
        end = monotonic() + limit
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.003)
        raise AssertionError(message)

    def window(self, folder, name='p.ini'):
        from PySide6.QtCore import QSettings
        from tone_relay.desktop import MainWindow
        win = MainWindow(settings=QSettings(str(Path(folder) / name), QSettings.Format.IniFormat), data_dir=folder)
        win._alert = lambda title, error: self.fail(f'{title}: {error}')
        win.resize(1500, 950)
        win.show()
        return win

    def close(self, win):
        win._save_catalog()
        self.wait(lambda: not win.pending_saves and not win.jobs, 'saves')
        win.close()
        self.wait(lambda: not win.isVisible(), 'close')

    def settled(self, win):
        return lambda: (win.current is not None and win.preview_pixels is not None and not win.preview_running
                        and win.last_preview == win.preview_revision)

    def photo(self, folder):
        from PIL import Image
        rng = np.random.default_rng(9)
        path = Path(folder) / 'photo.png'
        Image.fromarray(rng.integers(40, 215, (400, 600, 3), dtype=np.uint8)).save(path)
        return path

    def test_the_one_workspace_and_a_stored_choice_of_the_classic_one(self):
        with TemporaryDirectory() as folder:
            os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder
            win = self.window(folder)
            self.assertTrue(win.tool_rail.isVisible() and win.left_rail.isVisible() and win.view_switch.isVisible())
            self.assertFalse(win.workspace_tabs.isVisible())
            self.assertFalse(win.folder_panel.isVisible())               # put away until asked for
            self.assertEqual(win.pages.currentIndex(), 1)                # opens on the edit tools
            self.assertTrue(win.tool_rail.buttons['edit'].isChecked())
            # Every page has its tool in the rail.
            self.assertEqual({page for _, _, page in TOOLS}, set(range(win.pages.count())))
            for key, _, page in TOOLS:
                win.tool_rail.buttons[key].click()
                self.assertEqual(win.pages.currentIndex(), page, key)
                self.assertTrue(win.tool_rail.buttons[key].isChecked(), key)
                self.assertTrue(win.nav.button(page).isChecked(), key)
            # 3.3: the masks have a page of their own; its button again leaves it for the edit page, as in Lightroom.
            win.tool_rail.buttons['mask'].click()
            self.assertIs(win.pages.currentWidget(), win.mask_page)
            win.tool_rail.buttons['mask'].click()
            self.assertEqual(win.pages.currentIndex(), 1)
            self.assertTrue(win.tool_rail.buttons['edit'].isChecked() and win.editor_panel.isVisible())
            # The open tool's button puts the panel away and brings it back.
            win.tool_rail.buttons['optics'].click()
            win.tool_rail.buttons['optics'].click()
            self.assertFalse(win.editor_panel.isVisible())
            win.tool_rail.buttons['optics'].click()
            self.assertTrue(win.editor_panel.isVisible())
            win.left_rail.buttons['folders'].click()
            self.assertTrue(win.folder_panel.isVisible())
            win.left_rail.buttons['folders'].click()
            self.assertFalse(win.folder_panel.isVisible())

            # The classic workspace went in 2.8 (owner, 2026-12-26): no switch, no menu, no keys.
            self.assertFalse(hasattr(win, 'mode_switch') or hasattr(win, 'mode_actions'))
            titles = [action.text() for menu in win.menuBar().actions() for action in menu.menu().actions()]
            self.assertFalse({'工作區', 'Workspace', '工作区'} & set(titles))
            self.assertFalse([a for a in win.findChildren(__import__('PySide6.QtGui').QtGui.QAction) if a.shortcut().toString() in ('Ctrl+Alt+1', 'Ctrl+Alt+2')])
            win.settings.setValue('workspace/mode', 'classic')            # what 2.5 to 2.8 stored for it
            self.close(win)

            again = self.window(folder)
            self.assertTrue(again.tool_rail.isVisible() and again.left_rail.isVisible())
            self.assertFalse(again.workspace_tabs.isVisible())
            self.assertEqual(again.pages.currentIndex(), 1)
            self.close(again)

    def test_who_used_the_classic_workspace_keeps_the_folders_as_they_were(self):
        from PySide6.QtCore import QSettings
        for name, stored, shown in (('a.ini', {'workspace/mode': 'classic'}, True),          # 2.5 to 2.8, never touched
                                    ('b.ini', {'workspace/mode': 'classic', 'workspace/classic/folders': False}, False),
                                    ('c.ini', {'workspace/mode': 'classic', 'workspace/folders': False}, False),
                                    ('d.ini', {'workspace/mode': 'classic', 'workspace/simple/folders': False}, False),
                                    ('e.ini', {'workspace/mode': 'simple'}, False), ('f.ini', {}, False)):
            with self.subTest(stored=stored), TemporaryDirectory() as folder:
                os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder
                settings = QSettings(str(Path(folder) / name), QSettings.Format.IniFormat)
                for key, value in stored.items():
                    settings.setValue(key, value)
                settings.sync()
                win = self.window(folder, name)
                self.assertEqual(win.folder_panel.isVisible(), shown)
                win.left_rail.buttons['folders'].click()                  # and the user's own choice holds from then on
                self.close(win)
                again = self.window(folder, name)
                self.assertEqual(again.folder_panel.isVisible(), not shown)
                self.close(again)

    def test_the_tool_search_names_the_tools_of_the_rail(self):
        from tone_relay.i18n import listed, set_language, tr
        from tone_relay.tool_search import TOOLS as FOUND, matching_tools
        rail = {text for _, text, _ in TOOLS}
        elsewhere = {'檔案', '照片', '運算', '說明', '步驟', '相簿'}              # the menus; 3.2: a button at the left edge
        self.assertEqual({tool.location for tool in FOUND} - rail, elsewhere)
        self.assertEqual({tool.key: tool.location for tool in FOUND if tool.key in ('curve', 'skin', 'people', 'mask')},
                         {'curve': '編輯', 'skin': '人像', 'people': '移除', 'mask': '遮罩'})
        for old in ('細部調色', '人像修飾', '移除與修復'):                  # who knows the earlier names still finds them
            self.assertTrue(matching_tools(old), old)
        self.addCleanup(set_language, 'zh-Hant')
        self.assertEqual(listed(['a', 'b']), 'a、b')
        set_language('en')
        self.assertEqual((listed(['a', 'b']), tr('編輯')), ('a, b', 'Edit'))

    def test_minimum_window_fits_in_three_languages(self):
        """Also with much wider button text than here: fonts differ by platform (Windows' English is wider)."""
        from PySide6.QtGui import QFontMetrics
        from tone_relay.desktop import STYLE, WORKSPACE_STYLE
        from tone_relay.workspace import WORKSPACE_MODE_STYLE
        style = STYLE + WORKSPACE_STYLE + WORKSPACE_MODE_STYLE                # as the application starts
        before = self.app.styleSheet()
        wide = ('QPushButton, QPushButton#Quiet, QPushButton#Primary, QPushButton#ToolSearchButton, '
                'QPushButton#ViewSegment { font-size: 26px; }')
        # Windows (runs 50658833670, 50660007739): the search button's text is wider than its style's minimum
        # width, and a layout lets a widget with a minimum width shrink to it whatever its text needs.
        tight = 'QPushButton#ToolSearchButton { min-width: 30px; font-size: 20px; }'
        for wider in ('', wide, tight):
            with TemporaryDirectory() as folder:
                os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder
                self.app.setStyleSheet(style + wider)
                win = self.window(folder)
                try:
                    dropped, proportional = set(), set()
                    for mode in ('simple',):
                        for language in ('zh-Hant', 'zh-Hans', 'en'):
                            win._select_language(language)
                            win.resize(win.minimumSize())
                            for _ in range(6):
                                self.app.processEvents()
                            where = (mode, language, bool(wider))
                            self.assertEqual((win.width(), win.height()),
                                             (win.minimumWidth(), win.minimumHeight()), where)
                            for item in win.header.children():
                                if item.isWidgetType() and item.isVisible():
                                    name = (*where, item.objectName(), getattr(item, 'text', str)())
                                    self.assertGreaterEqual(item.x(), 0, name)
                                    self.assertLess(item.geometry().right(), win.header.width(), name)
                                    self.assertGreaterEqual(item.width(), item.minimumSizeHint().width(), name)
                            # What has no other home always stays.
                            self.assertTrue(win.export_button.isVisible(), where)
                            self.assertTrue(win.view_switch.isVisible(), where)
                            dropped |= {item for item in (win.brand_label, win.toolbar_undo,
                                                          win.batch_export_button) if not item.isVisible()}
                            if mode == 'simple' and not wider:
                                for rail in (win.tool_rail, win.left_rail):
                                    for item in rail.buttons.values():
                                        self.assertLess(item.geometry().bottom(), rail.height(), (*where, item.key))
                                        font, text = item.caption()
                                        self.assertLessEqual(QFontMetrics(font).horizontalAdvance(text),
                                                             item.width() - 2, (*where, item.text()))
                                        # Whole names at 11 px with a proportional font. A test machine without
                                        # one (Windows' offscreen renderer: every letter as wide as an M) cannot
                                        # show that, and is not counted as having shown it.
                                        probe = QFontMetrics(font)
                                        if probe.horizontalAdvance('iiii') < probe.horizontalAdvance('MMMM'):
                                            self.assertEqual((text, font.pixelSize()), (item.text(), 11), where)
                                            proportional.add(language)
                    if not wider:
                        print(f'rail names checked at full size in: {sorted(proportional) or "no language (no proportional font)"}')
                    if wider == wide:
                        self.assertIn(win.toolbar_undo, dropped)      # the later stages are exercised too
                    # Room again: everything comes back. (Far wider than any screen needs: this is about the
                    # items returning, and the Windows runner's letters are each as wide as an M.)
                    win.resize(3600, 950)
                    for _ in range(8):
                        self.app.processEvents()
                    back = (win.brand_label, win.toolbar_undo, win.toolbar_redo,
                            win.batch_export_button, win.search_button)
                    hidden = [item.objectName() or item.text() for item in back if not item.isVisible()]
                    self.assertEqual(hidden, [], (wider[:24], win.width(), win.header.layout().minimumSize().width()))
                finally:
                    win._select_language('zh-Hant')
                    self.close(win)
                    self.app.setStyleSheet(before)

    def test_header_view_switch_follows_and_drives_the_views(self):
        with TemporaryDirectory() as folder:
            os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder
            win = self.window(folder)
            self.assertFalse(win.view_group.button(1).isEnabled())        # nothing open yet
            win.add_files([str(self.photo(folder))])
            self.wait(self.settled(win), 'preview')
            win.view_group.button(2).click()                              # compare
            self.assertEqual(win.canvas.mode, 'split')
            win.view_group.button(1).click()                              # one photo, edited
            self.assertEqual(win.canvas.mode, 'after')
            win.view_group.button(0).click()                              # grid
            self.assertTrue(win.gallery_open and win.left_rail.buttons['photos'].isChecked())
            win.left_rail.buttons['photos'].click()
            self.assertFalse(win.gallery_open)
            self.assertTrue(win.view_group.button(1).isChecked())
            win.modes.button(1).click()                                   # the footer buttons stay in step
            self.assertTrue(win.view_group.button(2).isChecked())
            self.assertFalse(win.catalog_bar.isVisible())                 # filters are behind the rail button
            win.left_rail.buttons['filter'].click()
            self.assertTrue(win.catalog_bar.isVisible())
            self.close(win)

    def test_preset_browser_imports_a_folder_previews_and_expands_to_sliders(self):
        from PySide6.QtCore import QMimeData, QUrl
        with TemporaryDirectory() as folder:
            os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder
            looks = library(Path(folder))
            win = self.window(folder)
            win.add_files([str(self.photo(folder))])
            self.wait(self.settled(win), 'preview')
            win.tool_rail.buttons['presets'].click()
            self.assertEqual(win.pages.currentIndex(), 3)

            class Drop:                                                   # a folder dropped on the page
                def __init__(self, paths):
                    self.data = QMimeData()
                    self.data.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
                    self.accepted = False

                def mimeData(self):
                    return self.data

                def acceptProposedAction(self):
                    self.accepted = True
            drop = Drop([looks])
            win._preset_drag(drop)
            self.assertTrue(drop.accepted)
            win._preset_drop(drop)
            self.wait(lambda: len(win.user_films) == 3, 'three presets imported')
            self.assertEqual(win.film_source.checkedId(), 2)              # "my imports" is shown
            self.assertEqual(win.film_list.count(), 3)
            keys = [win.film_list.item(row).data(0x100).key for row in range(3)]
            self.wait(lambda: win.film_thumb_job is None and all(key in win.film_thumbs for key in keys), 'previews')
            blank = win._blank_preset_icon().pixmap(*PRESET_THUMB).toImage()
            for row in range(3):
                self.assertNotEqual(win.film_list.item(row).icon().pixmap(*PRESET_THUMB).toImage(), blank)
            win.film_source.button(1).click()                             # built-in only
            self.assertEqual(win.film_list.count(), len(BUILTINS))
            win.film_source.button(2).click()

            def choose(title):
                for row in range(win.film_list.count()):
                    if win.film_list.item(row).data(0x100).title == title:
                        win.film_list.setCurrentRow(row)
                        return
                self.fail(title)
            choose('Teal Orange')
            self.assertFalse(win.film_expand.isEnabled())                 # a LUT is one fixed look
            choose('Warm Contrast 01')
            self.assertTrue(win.film_expand.isEnabled())
            before = win.current.grade
            win.film_expand.click()
            self.wait(self.settled(win), 'preview with the preset as sliders')
            grade = win.current.grade
            self.assertAlmostEqual(grade.exposure, .40)
            self.assertAlmostEqual(grade.contrast, .22)
            self.assertEqual(win.grade_knobs['contrast'].value, 22)       # the slider shows it and can go on from it
            self.assertAlmostEqual(win.current.optics.grain, .20)
            self.assertIsNone(win.current.film.preset)                    # not also applied as a look
            win._undo()                                                   # one step
            self.wait(self.settled(win), 'undo')
            self.assertEqual(win.current.grade, before)
            self.assertEqual(win.current.optics.grain, 0.)
            # Applied as a fixed look first, expanding takes the look off so it does not count twice.
            win.film_apply.click()
            self.wait(self.settled(win), 'look applied')
            self.assertEqual(win.current.film.preset.title, 'Warm Contrast 01')
            win.film_expand.click()
            self.wait(self.settled(win), 'expanded')
            self.assertIsNone(win.current.film.preset)
            self.assertAlmostEqual(win.current.grade.exposure, .40)
            self.close(win)


if __name__ == '__main__':
    unittest.main()
