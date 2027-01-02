"""Studio 3.3, the edit panel (docs/studio/EDIT-PANEL-3.3.md): driven in a real window with mouse, wheel and keys.

1. 重設所有設定 (before: 還原原始設定) is also in the menu of the large photo; one undo step brings everything back.
"""
from dataclasses import replace
import json
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt

import test_edit_qa28 as qa
from tone_relay import i18n
from tone_relay.edit_state import CatalogMark, EditSettings

RIGHT = Qt.MouseButton.RightButton
STRINGS = json.loads((Path(i18n.__file__).with_name('ui_strings.json')).read_text(encoding='utf-8'))


class ResetAllSettings(qa.Driven):
    def menu_of_the_photo(self, choose=None, at=(.4, .5)):
        """A real right click on the large photo. Gives the texts of its menu; `choose`: the entry that is taken."""
        shown = []

        def opened(menu, _position):
            shown.append([action.text() for action in menu.actions() if not action.isSeparator()])
            for action in menu.actions():
                if choose is not None and action.text().startswith(choose):
                    self.assertTrue(action.isEnabled(), choose)
                    action.trigger()

        with patch('tone_relay.eye_view.exec_localized', opened):
            self.press(self.on_photo(*at), RIGHT)
            self.release(RIGHT)
            self.wait(lambda: shown, 'the menu of the photo')
        self.pump()
        return shown[0]

    def test_the_name_in_three_languages_and_no_old_name_left(self):
        self.assertEqual(self.desktop.RESET_PHOTO_TITLE, '重設所有設定')
        self.assertEqual(self.w.reset_photo_action.text(), '重設所有設定')
        self.assertEqual(STRINGS['en']['重設所有設定'], 'Reset All Settings')
        self.assertEqual(STRINGS['zh-Hans']['重設所有設定'], '重置所有设置')
        for language in ('en', 'zh-Hans'):
            self.assertIn('重設所有設定（{count} 張）', STRINGS[language])
            self.assertIn('已重設 {count} 張照片的所有設定', STRINGS[language])
            self.assertFalse([key for key in STRINGS[language] if '還原原始設定' in key or '照片的原始設定' in key])
        for name in ('desktop.py', 'eye_view.py', 'shortcuts.py', 'tool_search.py'):
            self.assertNotIn('還原原始設定', Path(i18n.__file__).with_name(name).read_text(encoding='utf-8'), name)

    def test_the_right_click_on_the_photo_resets_everything_and_one_undo_brings_it_back(self):
        w = self.w
        shot = w.current
        w._change_photo('t', crop=(.1, .2, .8, .9), grade=replace(shot.grade, exposure=1.25, saturation=.3))
        self.key('rate4')
        self.key('pick')
        w._set_photo_mark(tag='紅')
        self.settled()
        mark = shot.catalog_mark
        self.assertEqual(mark, CatalogMark(4, '紅', 1))
        edited = EditSettings.from_edit(shot)
        steps = len(w.undo_history)

        texts = self.menu_of_the_photo('重設所有設定')
        self.assertIn('重設所有設定', texts)
        self.assertIn('眼睛在這裡', texts)                                  # (what the menu had stays)
        self.settled()
        plain = EditSettings()
        self.assertEqual(shot.crop, plain.crop)                             # the crop too
        self.assertEqual(shot.grade, plain.grade)
        self.assertTrue(EditSettings.from_edit(shot).says_the_same(plain))
        self.assertEqual(len(w.undo_history), steps + 1)                    # one step
        self.assertEqual(w.undo_history[-1].title, '重設所有設定')
        # Rating, flag and label are not settings of the picture: they stay.
        self.assertEqual(shot.catalog_mark, mark)
        self.assertIsInstance(mark, CatalogMark)

        w._undo()
        self.settled()
        self.assertEqual(shot.crop, (.1, .2, .8, .9))
        self.assertEqual((shot.grade.exposure, shot.grade.saturation), (1.25, .3))
        self.assertTrue(EditSettings.from_edit(shot).says_the_same(edited))
        self.assertEqual(shot.catalog_mark, mark)
        w._redo()
        self.settled()
        self.assertTrue(EditSettings.from_edit(shot).says_the_same(plain))

    def test_the_entry_of_the_photos_menu_names_how_many_and_the_strip_has_the_same_action(self):
        w = self.w
        w.list.selectAll()
        self.pump()
        texts = self.menu_of_the_photo()
        self.assertIn('重設所有設定（3 張）', texts)
        shown = []
        with patch('tone_relay.desktop.exec_localized', lambda menu, _where: shown.append(menu.actions())):
            w._photo_context_menu(w.list.visualItemRect(w.list.item(0)).center(), w.list)
        self.assertIn(w.reset_photo_action, shown[0])

    def test_no_menu_while_a_brush_is_held(self):
        self.key('brush')
        shown = []
        with patch('tone_relay.eye_view.exec_localized', lambda menu, _where: shown.append(menu)):
            self.press(self.on_photo(.4, .5), RIGHT)
            self.release(RIGHT)
            self.pump(10)
        self.assertEqual(shown, [])
