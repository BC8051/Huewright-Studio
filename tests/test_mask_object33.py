"""3.3: 物件 on the mask page (mask_object.py): a stroke or a rectangle on the photo makes a mask of the thing, in a real window
with real mouse and key events. The model is stood in for (test_object_select33)."""
from dataclasses import replace
import ast
import json
from pathlib import Path
import re
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QLabel

import test_mask_page33 as pages
from test_object_select33 import Decoder, Encoder, FILES
from tone_relay import i18n, mask_object, object_select as O
from tone_relay.imaging import LightMask

HAN = re.compile('[\u4e00-\u9fff]')


class Tool(pages.Page):
    INSTALLED = True

    def setUp(self):
        self.encoder, self.decoder = Encoder(), Decoder()
        for name, value in (('model_files', lambda: FILES if self.INSTALLED else None),
                            ('_open', lambda files: (self.encoder, self.decoder))):
            patcher = patch.object(O, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        super().setUp()
        self.entry = getattr(self.page, 'object_entry', None) or mask_object.install(self.page)
        self.addCleanup(self.entry.put_down)

    def take_up(self):
        if not self.page.shown():
            self.open()
        if not self.entry.button.isVisibleTo(self.w):
            self.click(self.place(self.page.list_panel.new_button))
        self.click(self.place(self.entry.button))
        self.wait(lambda: not self.page.errand.waiting, 'whether the model is there')
        self.pump()

    def drag(self, *places):
        self.press(self.on_photo(*places[0]))
        for place in places[1:]:
            self.move(self.on_photo(*place))
        self.release()
        self.pump()


class OnThePage(Tool):
    def test_the_row_stands_under_the_drawn_kinds_with_its_key(self):
        page = self.page
        self.open()
        button = self.entry.button
        self.assertTrue(button.isVisibleTo(self.w))
        self.assertEqual(button.text(), '物件')
        self.assertIs(page.kind_buttons['object'], button)
        self.assertGreater(button.mapTo(page, button.rect().topLeft()).y(),
                           page.kind_buttons['radial'].mapTo(page, page.kind_buttons['radial'].rect().topLeft()).y())
        self.assertLess(button.mapTo(page, button.rect().topLeft()).y(),
                        page.range_button.mapTo(page, page.range_button.rect().topLeft()).y())
        self.assertFalse(self.entry.strip.isVisibleTo(self.w))
        self.assertFalse(self.entry.in_hand)

    def test_a_stroke_over_a_thing_makes_a_mask_of_it(self):
        w = self.w
        self.take_up()
        self.assertTrue(self.entry.in_hand)
        self.assertTrue(self.entry.strip.isVisibleTo(w))
        self.assertEqual(self.entry.note.text(), mask_object.HINT)
        self.assertEqual(self.masks(), ())                              # (nothing until it is drawn)
        self.drag((.3, .4), (.4, .5), (.5, .6))
        self.settled()
        (mask,) = self.masks()
        how, places = O.parse(mask.kind)
        self.assertEqual(how, 'pts')
        self.assertAlmostEqual(places[0][0], .3, delta=.02)
        self.assertAlmostEqual(places[-1][1], .6, delta=.02)
        self.assertEqual((mask.feather, mask.exposure), (0., 0.))
        self.assertFalse(self.entry.in_hand)                            # (one thing, and the tool is put down)
        self.assertTrue(self.page.adjust_view.isVisibleTo(w))
        self.assertTrue(w.show_light_range.isChecked())
        self.wait(lambda: w.display_ai_mattes.get(mask.kind) is not None, 'the selection of the thing')
        matte = w.display_ai_mattes[mask.kind]
        self.assertGreater(float(matte[int(.5 * matte.shape[0]), int(.4 * matte.shape[1])]), .9)
        self.assertEqual(float(matte[2, 2]), 0.)
        self.assertEqual(len(self.encoder.asked), 1)
        w.undo_action.trigger()
        self.pump()
        self.assertEqual(self.masks(), ())                              # (one step of the history)

    def test_a_rectangle_round_a_thing(self):
        self.take_up()
        self.click(self.place(self.entry.mode_buttons['box']))
        self.assertEqual(self.entry.mode(), 'box')
        self.assertTrue(self.entry.in_hand)
        self.drag((.2, .2), (.3, .3), (.6, .7))
        self.settled()
        (mask,) = self.masks()
        how, (x0, y0, x1, y1) = O.parse(mask.kind)
        self.assertEqual(how, 'box')
        for found, meant in zip((x0, y0, x1, y1), (.2, .2, .6, .7)):
            self.assertAlmostEqual(found, meant, delta=.02)

    def test_a_slip_of_the_hand_is_no_rectangle_and_a_click_is_a_point(self):
        self.take_up()
        self.click(self.place(self.entry.mode_buttons['box']))
        self.click(self.on_photo(.5, .5))
        self.assertEqual(self.masks(), ())
        self.assertTrue(self.entry.in_hand)                             # (still in hand: drawn again)
        self.click(self.place(self.entry.mode_buttons['brush']))
        self.click(self.on_photo(.5, .5))
        self.settled()
        self.assertEqual(O.parse(self.masks()[0].kind)[0], 'pts')
        self.assertEqual(len(O.parse(self.masks()[0].kind)[1]), 1)

    def test_esc_another_tool_and_leaving_the_page_put_it_down(self):
        w, page = self.w, self.page
        self.take_up()
        self.press(self.on_photo(.3, .3))                               # (the sheet has the keys after a press on the photo)
        self.release()
        self.settled()
        w.undo_action.trigger()
        self.pump()
        self.take_up()
        self.move(self.on_photo(.5, .5))
        QTest.keyClick(self.entry.sheet, Qt.Key.Key_Escape)
        self.pump()
        self.assertFalse(self.entry.in_hand)
        self.assertEqual(self.masks(), ())
        self.take_up()
        self.assertTrue(self.entry.put_down())                          # (what `MaskPage.escape` asks first)
        self.assertFalse(self.entry.put_down())
        self.take_up()
        self.click(self.place(page.kind_buttons['linear']))             # another tool
        self.pump()
        self.canvas.repaint()
        self.pump()
        self.assertFalse(self.entry.in_hand)
        self.assertEqual(self.canvas.draw_light, 'linear')
        w._cancel_grade_tool()
        self.take_up()
        w._change_page(1)                                               # the edit page
        self.pump()
        self.assertFalse(self.entry.in_hand)

    def test_added_to_and_subtracted_from_the_chosen_mask(self):
        w = self.w
        self.open()
        self.put(LightMask('linear', (.2, .2), (.7, .6), exposure=.5))
        actions = {mode: [a for a in w.part_buttons[mode].menu().actions() if a.objectName() == 'ObjectPart'] for mode in ('add', 'subtract')}
        self.assertEqual([len(found) for found in actions.values()], [1, 1])
        self.assertEqual(actions['add'][0].text(), '物件')
        actions['subtract'][0].trigger()
        self.wait(lambda: not self.page.errand.waiting, 'whether the model is there')
        self.pump()
        self.assertTrue(self.entry.in_hand)
        self.drag((.4, .4), (.5, .5))
        self.settled()
        (mask,) = self.masks()
        self.assertEqual(mask.kind, 'linear')
        (part,) = mask.parts
        self.assertEqual((part.mode, O.parse(part.kind)[0], part.feather), ('subtract', 'pts', 0.))
        self.assertEqual(w.light_parts.currentIndex(), 1)               # (the new component is the chosen one)
        actions['add'][0].trigger()
        self.wait(lambda: not self.page.errand.waiting, 'whether the model is there')
        self.pump()
        self.click(self.place(self.entry.mode_buttons['box'])) if self.entry.mode_buttons['box'].isVisibleTo(w) else self.entry.set_mode('box')
        self.drag((.1, .1), (.2, .2), (.3, .4))
        self.settled()
        self.assertEqual([(part.mode, O.parse(part.kind)[0]) for part in self.masks()[0].parts], [('subtract', 'pts'), ('add', 'box')])

    def test_the_key_takes_it_up_and_puts_it_down(self):
        self.entry.key()
        self.wait(lambda: not self.page.errand.waiting, 'whether the model is there')
        self.pump()
        self.assertIs(self.w.pages.currentWidget(), self.page)
        self.assertTrue(self.entry.in_hand)
        self.entry.key()
        self.assertFalse(self.entry.in_hand)

    def test_no_more_than_twelve(self):
        self.open()
        self.put(*[LightMask('linear', (.2, .2), (.7, .6))] * 12)
        self.entry.take_up()
        self.pump()
        self.assertFalse(self.entry.in_hand)
        self.assertEqual(len(self.masks()), 12)


class WithoutTheModel(Tool):
    INSTALLED = False

    def test_the_page_says_what_to_install(self):
        w = self.w
        self.take_up()
        self.assertFalse(self.entry.in_hand)
        self.assertTrue(self.entry.strip.isVisibleTo(w))
        self.assertEqual(self.entry.note.text(), O.NEEDS)
        self.assertTrue(self.entry.library.isVisibleTo(w))
        self.assertEqual(self.masks(), ())
        with patch.object(w, '_model_center') as library:
            self.click(self.place(self.entry.library))
        library.assert_called_once()

    def test_a_photo_that_has_such_a_mask_is_shown_without_it_and_says_why(self):
        w = self.w
        self.open()
        kind = O.box_kind((.2, .2), (.6, .6))
        self.put(replace(O.mask_for(kind), exposure=.8), LightMask('linear', (.2, .2), (.7, .6), exposure=.5))
        self.wait(lambda: kind in w.display_ai_mattes.get('_failed', {}), 'why the selection is not there')
        self.assertEqual(w.display_ai_mattes['_failed'][kind], O.NEEDS)
        self.assertEqual(len(self.masks()), 2)                          # (the mask stays in the record)


class Languages(Tool):
    def test_no_chinese_is_left_in_english(self):
        w = self.w
        self.addCleanup(w._select_language, 'zh-Hant')
        self.take_up()
        w._select_language('en')
        self.entry.retranslate()
        self.pump()
        texts = [item.text() for item in (self.entry.button, *self.entry.mode_buttons.values(), self.entry.note, self.entry.library)]
        self.assertEqual([text for text in texts if HAN.search(text)], [])
        self.assertEqual(self.entry.button.text(), 'Object')
        w._select_language('zh-Hans')
        self.entry.retranslate()
        self.assertEqual(self.entry.mode_buttons['box'].text(), '框选')

    def test_every_text_is_in_the_table(self):
        catalog = json.loads(Path(i18n.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        for module in (mask_object, O):
            tree = ast.parse(Path(module.__file__).read_text(encoding='utf-8'))
            docs = {id(node.body[0].value) for node in ast.walk(tree)
                    if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef)) and node.body
                    and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)}
            texts = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)
                     and id(node) not in docs and HAN.search(node.value)}
            self.assertGreater(len(texts), 2)
            for language in ('en', 'zh-Hans'):
                self.assertEqual(sorted(text for text in texts if text not in catalog[language]), [], (module.__name__, language))


if __name__ == '__main__':
    import unittest
    unittest.main()
