"""Huewright 3.2, the three rooms in one window: what the deep test found there."""
import os
from pathlib import Path
import sys
from threading import Event
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6.QtCore import QEvent, Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QMenu, QWidget  # noqa: E402

import test_beside31 as beside31  # noqa: E402
import test_photoshop32 as trips  # noqa: E402
from tone_relay import desktop, model_dialog  # noqa: E402
from tone_relay.i18n import set_language, tr  # noqa: E402


class Window(beside31.Window):
    def in_menus(self, act):
        """`act(menu)` for each menu that opens from now on; then it is closed."""
        def look():
            menu = QApplication.activePopupWidget()
            if isinstance(menu, QMenu):
                act(menu)
                menu.close()
            self.looks.start(5)
        self.looks = QTimer()
        self.looks.setSingleShot(True)
        self.looks.timeout.connect(look)
        self.addCleanup(self.looks.stop)
        self.looks.start(5)

    def later(self):
        """What was put off until control is back in the event loop (`deleteLater`) happens now, as in the running program."""
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()


class TheMenuOfTheSimilarPhotos(Window):
    """相似照片 opened its menu once. The menu was deleted with it (`exec_localized` deletes what it has shown), and from then on every
    list, of a folder, of an album or after a filter, ended in an error."""

    def test_opens_again_and_the_list_goes_on(self):
        for seed, name in enumerate(('a.jpg', 'b.jpg')):
            self.photo(name, seed)
        w = self.window()
        seen = []
        self.in_menus(lambda menu: seen.append([action.text() for action in menu.actions() if action.text()]))

        def press():
            count = len(seen)
            w.groups.button.click()
            self.wait(lambda: len(seen) > count, 'the menu')
            self.later()
        for _ in range(2):
            press()
        self.assertEqual(seen, [['把相似的照片分組', '全部收合', '全部展開', '標示可能閉眼']] * 2)
        w._select_language('en')
        press()
        self.assertNotIn('把相似的照片分組', seen[-1])
        w.groups.set_on(True)
        self.assertTrue(w.groups.on_action.isChecked())
        w._show_imported()
        self.open(w)


def chinese(root):
    """What can be read in a window and is Chinese."""
    texts = [text for one in root.findChildren(QWidget) for name in ('text', 'title', 'toolTip', 'placeholderText', 'accessibleName')
             if callable(getattr(one, name, None)) and isinstance(text := getattr(one, name)(), str)]
    texts += [box.itemText(row) for box in root.findChildren(QComboBox) for row in range(box.count())]
    return [text for text in (root.windowTitle(), *texts) if any('\u3400' <= letter <= '\u9fff' for letter in text)]


class TheImportWindowInTheLanguageOfTheProgram(Window):
    """It is made when it is opened for the first time. A program that was in English by then showed it in Chinese."""

    def test_opened_first_in_english(self):
        w = self.window(folder=False)
        w._select_language('en')
        w.card_import.open()
        self.addCleanup(w.card_import.put_away)
        self.assertEqual(chinese(w.card_import.dialog), [])
        w._select_language('zh-Hant')
        self.assertEqual(w.card_import.dialog.windowTitle(), '從記憶卡匯入')


class WordsOfTheEnglishWindow(Window):
    """What a screen reader says for the parts of a choice (場景特效 花瓣) was Chinese, as was a step of the history (重設 顏色分級)."""

    def test_nothing_in_the_window_is_chinese(self):
        w = self.window(folder=False)
        w._select_language('en')
        self.assertEqual([text for text in chinese(w) if text not in ('（F6）', '繁體中文', '简体中文')], [])
        self.assertEqual(tr('重設 顏色分級'), 'Reset Color Grading')
        listed = [*model_dialog._PURPOSE.values(), *(text for model in model_dialog._BUILTINS for text in (model.label, model.purpose))]
        self.assertEqual([text for text in listed if any('\u3400' <= letter <= '\u9fff' for letter in tr(text))], [])      # (the model library)
        button = w.effects_panel.kinds.group.button(1)
        self.assertEqual(button.accessibleName(), 'Scene Effects Petals')
        w._select_language('zh-Hant')
        self.assertEqual(button.accessibleName(), '場景特效 花瓣')


class EntriesOfAMenuThatDoNothingNow(unittest.TestCase):
    """They looked like the others: the style of the menus had one colour for both."""

    def test_are_darker(self):
        app = QApplication.instance() or QApplication([])
        former = app.styleSheet()
        app.setStyleSheet(desktop.STYLE)
        self.addCleanup(app.setStyleSheet, former)
        menu = QMenu()
        for able in (True, False):
            menu.addAction('拼圖 MMM').setEnabled(able)
        menu.adjustSize()
        picture = menu.grab().toImage()
        brightest = []
        for action in menu.actions():
            box = menu.actionGeometry(action)
            brightest.append(max(picture.pixelColor(x, y).lightness() for x in range(box.left(), box.right()) for y in range(box.top(), box.bottom())))
        self.assertGreater(brightest[0], brightest[1] + 60)


class TheRowUnderThePhoto(Window):
    """In the smallest window with the albums, the steps or the folders open, 原圖, 比較 and 效果 were cut on both sides in English."""

    def test_no_word_is_cut(self):
        self.addCleanup(self.app.setStyleSheet, self.app.styleSheet())
        self.app.setStyleSheet(desktop.STYLE + desktop.WORKSPACE_STYLE + desktop.WORKSPACE_MODE_STYLE)     # (as wide as in the program)
        self.photo('a.jpg')
        w = self.window()
        w.resize(w.minimumSize())
        self.select(w, 'a.jpg')
        w._show_albums()
        for language in ('en', 'zh-Hant', 'zh-Hans'):
            w._select_language(language)
            self.quiet(w)
            fits = all(button.width() + 1 >= button.sizeHint().width() for button in w.modes.buttons())
            self.assertTrue(fits or all(button.short for button in w.modes.buttons()[:2]), language)    # (with wide fonts the signs may not be enough)
            self.assertTrue(w.modes.button(1).short or fits, language)
        w._set_panel_preference('folders', False)
        w._select_language('zh-Hant')
        w.resize(1380, 865)
        self.quiet(w)
        self.assertEqual([button.short for button in w.modes.buttons()[:2]], [False, False])


class EscInTheViewOfTwoPhotos(Window):
    """With a mask tool or the white balance picker in hand, 兩張並排 kept it in hand unseen: the first Esc put that down and nothing was
    seen, unless the keyboard was with the two photos."""

    def test_goes_back_at_once(self):
        for seed, name in enumerate(('a.jpg', 'b.jpg')):
            self.photo(name, seed)
        w = self.window()
        self.select(w, 'a.jpg')
        for tool in (w._mask_brush, lambda: w._new_mask('linear'), w._white_balance_tool):
            tool()
            self.assertTrue(w.canvas.brush or w.canvas.draw_light or w.canvas.pick_color)
            w.key_actions['side_by_side'].trigger()
            self.assertTrue(w.compare.on)
            self.assertFalse(w.canvas.brush or w.canvas.draw_light or w.canvas.pick_color)
            QTest.keyClick(w, Qt.Key.Key_Escape)
            self.assertFalse(w.compare.on)
            self.quiet(w)


class ChosenInTheMenuOfAPhoto(Window):
    """在 Photoshop 編輯, 拼圖, 修圖前後對照 and 設定標籤, chosen after a right click: they were gone for Python with that menu, and from then
    on every change of the photo or of the selection ended in an error."""

    def test_every_entry_can_be_chosen_and_the_window_goes_on(self):
        for seed, name in enumerate(('a.jpg', 'b.jpg')):
            self.photo(name, seed)
        done, chosen = [], []
        for name in ('_edit_in_photoshop', '_make_collage', '_make_pair', '_tag_photos'):
            self.enterContext(patch.object(desktop.MainWindow, name, lambda _, name=name: done.append(name)))
        w = self.window()
        self.select(w, 'a.jpg', 'b.jpg')

        def choose(menu):
            action = next(action for action in menu.actions() if action.text() == chosen[-1].text())
            self.assertTrue(action.isEnabled(), action.text())
            QTest.mouseClick(menu, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, menu.actionGeometry(action).center())
        self.in_menus(choose)
        for action in (*w.social_actions, w.tag_action):
            chosen.append(action)
            count = len(done)
            w.list.customContextMenuRequested.emit(w.list.visualItemRect(w.list.item(0)).center())
            self.wait(lambda: len(done) > count, action.text())
            self.later()
            w._sync_photo_menu()
            self.assertTrue(action.isEnabled())
        self.assertEqual(done, ['_edit_in_photoshop', '_make_collage', '_make_pair', '_tag_photos'])


class WhatABatchSays(unittest.TestCase):
    """The small window of a batch (匯出, 追色, 依每張的臉微調, 客戶選片) was Chinese in every language."""

    def test_in_english(self):
        self.app = QApplication.instance() or QApplication([])
        self.addCleanup(set_language, 'zh-Hant')
        set_language('en')
        window = desktop.BatchActivity(None, '依每張的臉微調', 3, Event())
        self.addCleanup(window.deleteLater)
        self.assertEqual(chinese(window), [])


class APhotoThatDoesNotGetToPhotoshop(trips.Trip):
    """Which one and why stand in one text; the reason was not translated because of the name before it."""
    locals().update(dict.fromkeys(name for name in dir(trips.Trip) if name.startswith('test')))         # (its tests are run where they stand)

    def test_why_is_said_in_english(self):
        self.open(1)
        w, told = self.w, []
        w._select_language('en')
        w._alert = lambda title, text: told.append(text)

        def fails(*_):
            raise ValueError('換天空需要場景模型 EoMT Small。請在模型庫下載。')
        w._tiff_for = fails
        w.photoshop_action.trigger()
        self.until(lambda: told, 'the message')
        name, why = told[0].split('\n')
        self.assertEqual(name, 'IMG_0.jpg')
        self.assertIn('EoMT Small', why)
        self.assertFalse([letter for letter in why if '\u3400' <= letter <= '\u9fff'], why)


class TheSamplePhotoInPhotoshop(trips.Trip):
    """Its TIFF was written into the folder of the program itself, where the sample lies."""
    locals().update(dict.fromkeys(name for name in dir(trips.Trip) if name.startswith('test')))

    def test_another_folder_is_asked_for(self):
        self.open(1)
        w, asked = self.w, []
        w._ask_elsewhere = lambda folder: asked.append(folder)
        w._hand_over = lambda *_: asked.append('written beside it')
        with patch.object(desktop.MainWindow._edit_in_photoshop.__globals__['photoshop'], 'writable', lambda _: True), \
                patch.dict(desktop.MainWindow._edit_in_photoshop.__globals__, ASSETS=w.photos[0].path.parent):
            w.photoshop_action.trigger()
            self.until(lambda: asked, 'the question')
        self.assertEqual(asked, [w.photos[0].path.parent])



class PersonsAfterTheVignettingChanged(Window):
    """The window kept the persons it had found on the frame of before when the manual vignetting changed (a change that keeps the
    canvas), while a photo opened with that vignetting, and the file of one nobody opened, look on the frame with it: the same edit gave
    another file from a batch than from the window it was made in (0.04 of 255 in in_window.py 2,7 of seed 3207)."""

    def test_they_are_looked_for_on_the_frame_that_is_shown(self):
        from dataclasses import replace
        import cv2
        import test_match_region33 as people
        if not people.PERSON.is_file():
            self.skipTest('no portrait')
        cv2.imwrite(str(self.folder / 'a.jpg'), cv2.resize(cv2.imread(str(people.PERSON)), (640, 640)), [cv2.IMWRITE_JPEG_QUALITY, 95])
        w = self.window()
        shot = self.select(w, 'a.jpg')
        asked = []
        whole = desktop.analyze
        with patch.object(desktop, 'analyze', lambda image: asked.append(image) or whole(image)):
            desktop.PhotoChange.apply(shot, portrait=replace(shot.portrait, smooth=.5))
            w._request_detection()
            self.wait(lambda: shot.analysis is not None and shot not in w.detecting, 'persons', 120)
            first, frame = shot.analysis, shot.photo.image
            self.assertIs(asked[-1], frame)
            w.lens_knobs['vignetting'].slider.setValue(60)
            self.wait(lambda: shot.photo is not None and shot.photo.image is not frame and shot.analysis is not first
                      and shot not in w.detecting, 'persons of the shaded frame', 120)
            self.assertEqual(shot.raw.vignetting, 60.)
            self.assertIs(asked[-1], shot.photo.image)
            again, shaded = shot.analysis, shot.photo.image
            w.lens_knobs['vignetting'].slider.setValue(60)
            self.app.processEvents()
            self.assertIs(shot.analysis, again)
            self.assertIs(shot.photo.image, shaded)
        self.quiet(w)


if __name__ == '__main__':
    unittest.main()
