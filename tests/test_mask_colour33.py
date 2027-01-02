"""3.3: 顏色範圍 on the mask page (mask_page.py, colour_range.py): under 範圍 on the page for a new mask the user picks a
colour on the photo; the component has a slider 範圍; it is a component of 加入 / 減去 / 相交 too. Real window, mouse, keys."""
from dataclasses import replace
import json
import re
import zlib

import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QAbstractButton, QLabel

from test_mask_page33 import Page
from tone_relay import ai_masks, colour_range, edit_state, mask_people
from tone_relay.imaging import LightMask

HAN = re.compile('[\u3400-\u9fff]')


class Colour(Page):
    def new(self, at=(.3, .3)):
        page = self.page
        if self.w.pages.currentWidget() is not page:
            self.open()
        if not page.new_view.isVisibleTo(self.w):
            self.click(self.place(page.list_panel.new_button))
        if not page.ranges.isVisibleTo(self.w):
            self.click(self.place(page.range_button))
        self.click(self.place(page.colour_button))
        self.assertEqual(self.canvas.pick_color, 'range')
        self.click(self.on_photo(*at))
        self.settled()

    def menu(self, button, *path):
        actions = button.menu().actions()
        for step in path[:-1]:
            actions = next(item for item in actions if item.text() == step).menu().actions()
        return next(item for item in actions if item.text() == path[-1])

    def test_a_colour_picked_on_the_photo_is_a_mask_with_a_range(self):
        w, page = self.w, self.page
        self.settled()
        self.open()
        self.click(self.place(page.range_button))
        self.assertTrue(page.colour_button.isVisibleTo(w))
        self.assertEqual(page.colour_button.text(), '顏色範圍')
        self.click(self.place(page.colour_button))
        self.assertEqual((self.canvas.pick_color, self.masks()), ('range', ()))
        self.assertIn('點一下', w.status.text())
        self.type(Qt.Key.Key_Escape)                                # Esc puts the picker down
        self.assertFalse(self.canvas.pick_color)
        self.assertIs(w.pages.currentWidget(), page)
        self.click(self.on_photo(.3, .3))
        self.assertEqual(self.masks(), ())
        self.new((.3, .4))
        self.assertFalse(self.canvas.pick_color)
        mask, = self.masks()
        frame = mask_people.frame_of(w, w.current)[0]
        self.assertIs(frame, w.preview_renderer.adjusted)           # the colour of the frame the selections are found on
        colour, amount = colour_range.parse(mask.kind)
        self.assertEqual(amount, .35)
        np.testing.assert_allclose(colour, colour_range.sample(frame, (.3, .4)), atol=.03)      # (the place to a pixel)
        self.assertEqual((mask.feather, mask.exposure, mask.parts, mask.name), (0., 0., (), ''))
        self.assertTrue(mask.is_ai)
        row = self.rows()[0]
        self.assertEqual((row.name.text(), [item.text() for item in row.parts]), ('遮罩 1', ['顏色範圍']))
        self.assertEqual(page.part_title.text(), '顏色範圍')
        self.assertTrue(page.range_knob.isVisibleTo(w) and w.show_light_range.isChecked())
        self.assertEqual(page.range_knob.value, 35)
        self.wait(lambda: w.display_ai_mattes.get(mask.kind) is not None, 'selected')
        self.pump()
        found = w.display_ai_mattes[mask.kind]
        np.testing.assert_array_equal(found, colour_range.matte(frame, mask.kind))
        self.assertFalse(self.canvas.grade_overlay.isNull())        # shown in red
        self.assertEqual(w.light_status.text(), '')
        # The slider: more of what is like it; the tint and the photo follow at once, the settled preview finds the same.
        page.range_knob.slider.setValue(80)
        wide = self.masks()[0].kind
        self.assertEqual(colour_range.parse(wide), (colour_range.parse(mask.kind)[0], .8))
        self.assertIsNotNone(w.display_ai_mattes.get(wide))         # (at once: not after the preview)
        self.assertNotIn(mask.kind, w.display_ai_mattes)
        self.assertGreater(float(w.display_ai_mattes[wide].sum()), float(found.sum()))
        at_once = w.display_ai_mattes[wide].copy()
        self.settled()
        self.pump()
        np.testing.assert_array_equal(w.display_ai_mattes[wide], at_once)
        self.assertEqual(self.raised, [])
        # Another mask has no such slider.
        self.click(self.place(page.list_panel.new_button))
        self.click(self.place(page.kind_buttons['subject']))
        self.settled()
        self.assertFalse(page.range_knob.isVisibleTo(w))
        self.click(self.place(self.rows()[0].name))
        self.assertTrue(page.range_knob.isVisibleTo(w))
        self.assertEqual(page.range_knob.value, 80)

    def test_a_drag_of_the_range_is_one_step_and_its_record_is_read_again(self):
        w, page = self.w, self.page
        self.settled()
        self.new()
        first = self.masks()[0].kind
        self.press(self.handle(page.range_knob.slider))
        for step in (10, 20, 30):
            self.move(self.pointer + QPoint(10, 0))
        self.assertGreater(colour_range.parse(self.masks()[0].kind)[1], .35)
        self.release()
        self.settled()
        dragged = self.masks()[0].kind
        self.assertNotEqual(dragged, first)
        state = edit_state.EditSettings(optics=w.current.optics)
        data = json.loads(zlib.decompress(edit_state.encode_state(state)))['settings']
        self.assertEqual(data['features'], {'masks': 4})
        self.assertEqual(data['optics']['masks'][0]['kind'], dragged)
        self.assertEqual(edit_state.decode_state(edit_state.encode_state(state)).optics.masks, self.masks())
        self.type(Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.settled()
        self.assertEqual(self.masks()[0].kind, first)               # the whole drag is one step
        self.assertEqual(page.range_knob.value, 35)
        self.type(Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.settled()
        self.assertEqual(self.masks(), ())

    def test_a_colour_as_a_component(self):
        w, page = self.w, self.page
        self.settled()
        self.open()
        self.gradient()
        self.menu(self.rows()[0].subtract, '顏色範圍').trigger()         # 減去
        self.assertEqual(self.canvas.pick_color, 'range')
        self.click(self.on_photo(.6, .5))
        self.settled()
        mask, = self.masks()
        frame = mask_people.frame_of(w, w.current)[0]
        self.assertEqual([(part.mode, part.feather, colour_range.parse(part.kind)[1]) for part in mask.parts], [('subtract', 0., .35)])
        np.testing.assert_allclose(colour_range.parse(mask.parts[0].kind)[0], colour_range.sample(frame, (.6, .5)), atol=.03)
        self.assertEqual([item.text() for item in self.rows()[0].parts], ['線性漸層', '－ 顏色範圍'])
        self.assertEqual(w.light_parts.currentIndex(), 1)
        self.assertTrue(page.range_knob.isVisibleTo(w))
        page.range_knob.slider.setValue(10)                         # the range of the component
        self.assertEqual(colour_range.parse(self.masks()[0].parts[0].kind)[1], .1)
        self.assertEqual(self.masks()[0].kind, 'linear')
        self.click(self.place(self.rows()[0].parts[0]))             # the gradient itself has none
        self.assertFalse(page.range_knob.isVisibleTo(w))
        self.menu(self.rows()[0].add, '顏色範圍').trigger()              # 加入
        self.click(self.on_photo(.2, .2))
        self.settled()
        self.menu(self.rows()[0].more, '相交於…', '顏色範圍').trigger()   # 相交
        self.click(self.on_photo(.8, .8))
        self.settled()
        self.assertEqual([part.mode for part in self.masks()[0].parts], ['subtract', 'add', 'intersect'])
        self.assertTrue(all(colour_range.is_kind(part.kind) for part in self.masks()[0].parts))
        self.wait(lambda: all(w.display_ai_mattes.get(kind) is not None for kind in self.masks()[0].ai_kinds), 'selected')
        self.pump()
        self.assertEqual(self.raised, [])

    def test_in_three_languages(self):
        w, page = self.w, self.page
        self.addCleanup(w._select_language, 'zh-Hant')
        self.settled()
        self.new()
        for language, chip, name, knob in (('en', 'Color Range', 'Color Range', 'Range'), ('zh-Hans', '颜色范围', '颜色范围', '范围'),
                                           ('zh-Hant', '顏色範圍', '顏色範圍', '範圍')):
            w._select_language(language)
            self.pump()
            self.assertEqual(page.colour_button.text(), chip)
            self.assertEqual([item.text() for item in self.rows()[0].parts], [name])
            self.assertIn(knob, {item.text() for item in page.range_knob.findChildren(QLabel)})
            self.assertIn(chip, [item.text() for item in self.rows()[0].add.menu().actions()])
            if language == 'en':
                texts = {item.text() for item in page.findChildren(QAbstractButton)} | {item.text() for item in page.findChildren(QLabel)}
                self.assertEqual(sorted(text for text in texts if HAN.search(text)), [])
                self.assertIsNone(HAN.search(page.colour_button.toolTip() + page.range_knob.toolTip()))

    def test_the_selections_of_former_ranges_are_not_kept(self):
        image = np.random.default_rng(3).integers(0, 65535, (120, 180, 3), dtype=np.uint16)
        cache = {}
        for step in range(30):
            kind = colour_range.kind_of((.5, .2, .2), step / 100)
            other = colour_range.kind_of((.1, .8, .2), .3)
            mattes = ai_masks.resolve_ai_mattes(image, (LightMask(kind, (0, 0), (1, 1)), LightMask(other, (0, 0), (1, 1))), cache)
            self.assertEqual({name for name in mattes if colour_range.is_kind(name)}, {kind, other})
        self.assertEqual({name for name in cache if colour_range.is_kind(name)}, {kind, other})


if __name__ == '__main__':
    import unittest
    unittest.main()
