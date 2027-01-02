"""3.3: the mask page (tone_relay/mask_page.py), driven with the mouse and the keys of a real window.

The rail button opens a page of its own with the graph on top; a new mask is made from its page; the list shows the masks
with their components; the list is pulled out over the photo and put back, and where it was is remembered; a mask of 3.2.0
(with the 聯集 / 交集 / 扣除 boxes too) is shown and drawn as it was."""
from dataclasses import replace
import json
import re
import unittest
from unittest.mock import patch
import zlib

import numpy as np
from PySide6.QtCore import QPoint, QRect, QSettings, Qt
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QLineEdit

import test_edit_qa28 as qa
from tone_relay import edit_state, mask_people
from tone_relay.color import build_cube
from tone_relay.imaging import LightMask, MaskPart, Optics, render_color
from tone_relay.mask_page import FLOAT_WIDTH, MASK_PAGE

HAN = re.compile('[\u3400-\u9fff]')
OLD = (LightMask('linear', (.2, .2), (.7, .6), exposure=.6, feather=.4, contrast=.2),
       LightMask('radial', (.5, .5), (.8, .7), exposure=-.5, operation='subtract', operand='bright_range'),
       LightMask('linear', (.8, .1), (.3, .9), exposure=.3, operation='intersection', operand='dark_range',
                 parts=(MaskPart('radial', 'subtract', (.4, .4), (.6, .6)),)))
# A record of masks as 3.2.0 writes one (the keys in its order; `edit_state._pack_optics` of release/3.2.0).
KEYS_320 = ['kind', 'start', 'end', 'exposure', 'feather', 'inverted', 'contrast', 'highlights', 'shadows', 'saturation',
            'temperature', 'tint', 'operation', 'operand', 'strokes', 'parts']


class Page(qa.Driven):
    PEOPLE = False          # whether the persons of the photo are really looked for when the page opens (test_mask_person33)

    def setUp(self):
        if not self.PEOPLE:
            # (each search loads the models of the analysis on a thread of this window: a module of thirty windows would
            # need some gigabytes for what none of its tests looks at)
            nobody = patch.object(mask_people, 'persons', lambda image, analysis=None, known=None: (analysis, ()))
            nobody.start()
            self.addCleanup(nobody.stop)
        super().setUp()
        self.page = self.w.mask_page

    def open(self):
        self.click(self.place(self.w.tool_rail.buttons['mask']))
        self.assertIs(self.w.pages.currentWidget(), self.page)

    def masks(self):
        return self.w.current.optics.masks

    def put(self, *masks, row=0):
        w = self.w
        w._change_photo('masks', optics=replace(w.current.optics, masks=masks))
        w._sync_light_masks(row)
        w._queue_preview()
        self.pump()
        self.settled()

    def rows(self):
        return self.page.list_panel.items


class OpenAndLeave(Page):
    def test_the_rail_opens_a_page_with_the_graph_and_the_capture_line_on_top(self):
        w, page = self.w, self.page
        home = [(getattr(w, name).parentWidget(), getattr(w, name).parentWidget().layout().indexOf(getattr(w, name)))
                for name in ('scopes', 'capture_line', 'scope_picker')]
        self.assertNotIn('mask', w.fine_folds)                      # the fold at the bottom of the edit page is gone
        self.open()
        self.assertTrue(w.nav.button(MASK_PAGE).isChecked() and w.tool_rail.buttons['mask'].isChecked())
        for name in ('scopes', 'capture_line', 'scope_picker'):
            widget = getattr(w, name)
            self.assertTrue(page.isAncestorOf(widget) and widget.isVisibleTo(w), name)
            self.assertLess(widget.mapTo(page, QPoint(0, 0)).y(), page.scroll.y() + 1, name)    # above what scrolls
        self.assertTrue(page.new_view.isVisibleTo(w))
        self.assertFalse(page.list_panel.isVisibleTo(w) or page.adjust_view.isVisibleTo(w))
        self.assertFalse(page.back_button.isVisibleTo(w))
        self.click(self.place(w.tool_rail.buttons['edit']))
        self.assertEqual(w.pages.currentIndex(), 1)
        self.assertEqual([(getattr(w, name).parentWidget(), getattr(w, name).parentWidget().layout().indexOf(getattr(w, name)))
                          for name in ('scopes', 'capture_line', 'scope_picker')], home)
        self.pump()
        self.assertTrue(w.scopes.isVisibleTo(w) and w.capture_line.isVisibleTo(w) and w.scope_picker.isVisibleTo(w))

    def test_the_graph_is_live_on_the_page(self):
        w = self.w
        self.open()
        self.key('linear')
        self.press(self.on_photo(.2, .2))
        self.move(self.on_photo(.8, .8))
        self.release()
        self.settled()
        before = w.scopes.grab().toImage()
        w.light_knobs['exposure'].slider.setValue(300)
        self.settled()
        self.pump()
        self.assertNotEqual(w.scopes.grab().toImage(), before)

    def test_esc_the_button_again_and_another_tool_leave(self):
        w = self.w
        self.open()
        self.type(Qt.Key.Key_Escape)
        self.assertEqual(w.pages.currentIndex(), 1)
        self.open()
        self.click(self.place(w.tool_rail.buttons['mask']))         # the button again
        self.assertEqual(w.pages.currentIndex(), 1)
        self.assertTrue(w.editor_panel.isVisible() and w.tool_rail.buttons['edit'].isChecked())
        self.open()
        self.click(self.place(w.tool_rail.buttons['optics']))
        self.assertEqual(w.pages.currentIndex(), 4)
        self.assertFalse(w.scopes.isVisibleTo(w))                   # (it is the edit page's again, which is not shown)
        # Esc first puts the tool in hand down, then goes from the page for a new mask to the list, then leaves.
        self.open()
        self.key('linear')
        self.press(self.on_photo(.3, .3))
        self.move(self.on_photo(.6, .6))
        self.release()
        self.settled()
        self.click(self.place(self.page.list_panel.new_button))
        self.assertTrue(self.page.new_view.isVisibleTo(w) and self.page.back_button.isVisibleTo(w))
        self.key('radial')
        self.assertEqual(self.canvas.draw_light, 'radial')
        self.type(Qt.Key.Key_Escape)
        self.assertIsNone(self.canvas.draw_light)
        self.assertTrue(self.page.new_view.isVisibleTo(w))
        self.type(Qt.Key.Key_Escape)
        self.assertTrue(self.page.adjust_view.isVisibleTo(w) and not self.page.new_view.isVisibleTo(w))
        self.type(Qt.Key.Key_Escape)
        self.assertEqual(w.pages.currentIndex(), 1)
        self.assertEqual(len(self.masks()), 1)

    def test_the_keys_open_the_page(self):
        w = self.w
        self.type(Qt.Key.Key_L)
        self.assertIs(w.pages.currentWidget(), self.page)
        self.assertEqual(self.canvas.draw_light, 'linear')
        self.click(self.place(w.tool_rail.buttons['edit']))
        self.type(Qt.Key.Key_B)
        self.assertIs(w.pages.currentWidget(), self.page)
        self.assertEqual((self.canvas.brush, [mask.kind for mask in self.masks()]), ('light', ['brush']))


class NewMask(Page):
    def test_every_kind_has_its_button_and_makes_its_mask(self):
        w, page = self.w, self.page
        self.open()
        self.assertEqual(set(page.kind_buttons) - {'colour', 'object'}, set(w.mask_labels))      # (顏色範圍, 物件 of 3.3: test_mask_colour33, test_mask_object33)            # nothing the old list offered is missing
        w.display_ai_mattes = {}
        made = []
        for kind in ('subject', 'sky', 'background'):                           # the large buttons (所有人: test_mask_person33)
            self.click(self.place(page.kind_buttons[kind]))
            made.append(kind)
            self.assertEqual([mask.kind for mask in self.masks()], made)
            mask = self.masks()[-1]
            self.assertEqual((mask.feather, mask.exposure, mask.active), (0., 0., False))
            self.assertTrue(page.adjust_view.isVisibleTo(w) and page.list_panel.isVisibleTo(w))
            self.assertTrue(w.show_light_range.isChecked())                     # what was selected is shown at once
            self.assertEqual(w.light_picker.currentRow(), len(made) - 1)
            self.click(self.place(page.list_panel.new_button))
            self.assertTrue(page.new_view.isVisibleTo(w) and not page.list_panel.isVisibleTo(w))
        self.assertFalse(page.scenery.isVisibleTo(w) or page.ranges.isVisibleTo(w))
        self.click(self.place(page.scenery_button))                             # 風景 opens its five
        self.assertTrue(page.scenery.isVisibleTo(w))
        self.click(self.place(page.kind_buttons['water']))
        self.assertEqual(self.masks()[-1].kind, 'water')
        self.click(self.place(page.list_panel.new_button))
        self.click(self.place(page.range_button))
        self.assertTrue(page.ranges.isVisibleTo(w))
        self.click(self.place(page.kind_buttons['dark_range']))
        self.assertEqual(self.masks()[-1].kind, 'dark_range')
        self.click(self.place(page.list_panel.new_button))
        self.click(self.place(page.back_button))                                # 回到清單
        self.assertTrue(page.adjust_view.isVisibleTo(w))
        self.assertEqual(len(self.masks()), 5)
        self.type(Qt.Key.Key_Z, qa.CTRL)
        self.assertEqual(len(self.masks()), 4)

    def test_gradients_and_the_brush_from_their_rows(self):
        w, page = self.w, self.page
        self.open()
        self.click(self.place(page.kind_buttons['linear']))
        self.assertEqual(self.canvas.draw_light, 'linear')
        self.assertTrue(page.new_view.isVisibleTo(w))                           # until it is drawn
        self.press(self.on_photo(.3, .3))
        self.move(self.on_photo(.5, .5))
        self.move(self.on_photo(.6, .6))
        self.release()
        self.settled()
        self.assertEqual([mask.kind for mask in self.masks()], ['linear'])
        self.assertTrue(page.adjust_view.isVisibleTo(w))
        self.click(self.place(page.list_panel.new_button))
        self.click(self.place(page.kind_buttons['radial']))
        self.press(self.on_photo(.5, .5))
        self.move(self.on_photo(.6, .6))
        self.move(self.on_photo(.7, .7))
        self.release()
        self.settled()
        self.click(self.place(page.list_panel.new_button))
        self.click(self.place(page.kind_buttons['brush']))
        self.assertEqual(self.canvas.brush, 'light')
        self.press(self.on_photo(.2, .6))
        self.move(self.on_photo(.4, .7))
        self.release()
        self.settled()
        self.assertEqual([mask.kind for mask in self.masks()], ['linear', 'radial', 'brush'])
        self.assertEqual(len(self.masks()[2].strokes), 1)
        self.assertEqual([item.name.text() for item in self.rows()], ['遮罩 1', '遮罩 2', '遮罩 3'])

    def test_no_more_than_twelve(self):
        w, page = self.w, self.page
        self.open()
        self.put(*[LightMask('radial', (.5, .5), (.6, .6))] * 12, row=11)
        self.assertFalse(page.list_panel.new_button.isEnabled())
        page.start_new()
        self.assertFalse(any(control.isEnabled() for control in page.kind_buttons.values()))
        self.assertIn('12', page.new_note.text())


class TheList(Page):
    def test_masks_components_and_what_the_sliders_belong_to(self):
        w, page = self.w, self.page
        self.open()
        self.put(LightMask('linear', (.2, .2), (.7, .6), feather=.4),
                 LightMask('radial', (.5, .5), (.8, .7), exposure=-.5, parts=(MaskPart('brush', 'subtract'),
                                                                               MaskPart('linear', 'add', feather=.2))))
        self.assertEqual(len(self.rows()), 2)
        self.assertEqual(len(self.rows()[0].parts), 1)                          # the chosen mask shows what it is made of
        self.assertEqual(self.rows()[1].parts, [])
        self.click(self.place(self.rows()[1].name))
        self.assertEqual(w.light_picker.currentRow(), 1)
        self.assertEqual([item.text() for item in self.rows()[1].parts], ['放射漸層', '－ 筆刷', '＋ 線性漸層'])
        self.assertEqual(page.mask_title.text(), '遮罩 2')
        self.assertEqual((page.part_title.text(), w.light_feather.value, w.light_knobs['exposure'].value), ('放射漸層', 70, -50))
        self.assertFalse(w.light_brush_button.isVisibleTo(w))
        self.click(self.place(self.rows()[1].parts[2]))
        self.assertEqual((w.light_parts.currentIndex(), page.part_title.text(), w.light_feather.value), (2, '線性漸層', 20))
        self.assertTrue(self.rows()[1].parts[2].isChecked() and not self.rows()[1].parts[0].isChecked())
        self.click(self.place(self.rows()[1].parts[1]))
        self.assertTrue(w.light_brush_button.isVisibleTo(w) and w.light_brush_size.isVisibleTo(w))
        self.click(self.place(w.light_brush_button))                            # 塗抹
        self.assertEqual(self.canvas.brush, 'light')
        self.type(Qt.Key.Key_Escape)
        self.click(self.place(w.invert_light))
        self.assertTrue(self.masks()[1].parts[0].inverted and not self.masks()[1].inverted)
        self.click(self.place(w.remove_part_button))
        self.assertEqual([part.kind for part in self.masks()[1].parts], ['linear'])
        self.assertEqual(len(self.rows()[1].parts), 2)
        self.click(self.place(self.rows()[0].thumb))                            # the picture chooses too
        self.assertEqual(w.light_picker.currentRow(), 0)
        picture = self.rows()[0].thumb.pixmap().toImage()
        self.assertTrue(picture.pixelColor(2, 2).red() != picture.pixelColor(picture.width() - 3, picture.height() - 3).red())
        self.assertEqual(picture.pixelColor(5, 5).red(), picture.pixelColor(5, 5).blue())       # white on black

    def test_add_and_subtract_under_the_open_mask(self):
        w, page = self.w, self.page
        self.open()
        self.put(LightMask('linear', (.2, .2), (.7, .6)))
        row = self.rows()[0]
        self.assertTrue(row.add.isVisibleTo(w) and row.subtract.isVisibleTo(w))
        titles = [action.text() for action in row.subtract.menu().actions()]
        self.assertEqual(titles[:3], ['線性漸層', '放射漸層', '筆刷'])
        next(action for action in row.subtract.menu().actions() if action.text() == '筆刷').trigger()
        self.pump()
        self.assertEqual([(part.kind, part.mode) for part in self.masks()[0].parts], [('brush', 'subtract')])
        self.assertEqual((w.light_parts.currentIndex(), self.canvas.brush), (1, 'light'))
        self.assertTrue(self.rows()[0].parts[1].isChecked())
        self.press(self.on_photo(.3, .3))
        self.move(self.on_photo(.5, .4))
        self.release()
        self.type(Qt.Key.Key_Escape)
        next(action for action in self.rows()[0].add.menu().actions() if action.text() == '放射漸層').trigger()
        self.press(self.on_photo(.6, .6))
        self.move(self.on_photo(.7, .7))
        self.move(self.on_photo(.8, .8))
        self.release()
        self.settled()
        self.assertEqual([(part.kind, part.mode) for part in self.masks()[0].parts], [('brush', 'subtract'), ('radial', 'add')])
        self.assertEqual([item.text() for item in self.rows()[0].parts], ['線性漸層', '－ 筆刷', '＋ 放射漸層'])
        self.put(replace(self.masks()[0], parts=(MaskPart('radial', 'add'),) * 16))
        self.assertFalse(self.rows()[0].add.isEnabled() or self.rows()[0].subtract.isEnabled())

    def test_delete_takes_the_component_then_the_mask_and_never_the_photo(self):
        w = self.w
        self.open()
        self.put(LightMask('linear', (.2, .2), (.7, .6), parts=(MaskPart('radial', 'add'),)), LightMask('radial', (.5, .5), (.8, .7)))
        self.click(self.place(self.rows()[0].parts[1]))
        self.type(Qt.Key.Key_Delete)
        self.assertEqual([len(mask.parts) for mask in self.masks()], [0, 0])
        self.type(Qt.Key.Key_Delete)
        self.assertEqual([mask.kind for mask in self.masks()], ['radial'])
        self.type(Qt.Key.Key_Delete)
        self.assertEqual((self.masks(), len(w.photos)), ((), 3))
        self.assertTrue(self.page.new_view.isVisibleTo(w))

    def test_the_sliders_of_the_mask_in_their_folds_and_reset(self):
        w, page = self.w, self.page
        self.open()
        self.put(LightMask('linear', (.2, .2), (.7, .6)))
        for key, names in (('light', ('exposure', 'contrast', 'highlights', 'shadows')),
                           ('color', ('temperature', 'tint', 'saturation')), ('effects', ('texture', 'clarity'))):
            page.folds[key].set_expanded(True)
            for name in names:
                self.assertTrue(page.folds[key].isAncestorOf(w.light_knobs[name]), name)
                w.light_knobs[name].slider.setValue(30)
        self.assertTrue(page.folds['color'].isAncestorOf(w.light_grading))
        mask = self.masks()[0]
        self.assertEqual([getattr(mask, name) for name in ('exposure', 'contrast', 'highlights', 'shadows', 'temperature', 'tint',
                                                           'saturation', 'texture', 'clarity')], [.3] * 9)
        self.click(self.place(page.folds['color'].reset_button))
        mask = self.masks()[0]
        self.assertEqual((mask.temperature, mask.tint, mask.saturation, mask.exposure, mask.texture), (0., 0., 0., .3, .3))
        self.assertEqual(w.light_knobs['tint'].value, 0)
        self.type(Qt.Key.Key_Z, qa.CTRL)
        self.assertEqual(self.masks()[0].tint, .3)
        self.assertEqual(w.light_knobs['tint'].value, 30)

    def test_the_tint_is_red_and_can_be_another_colour(self):
        w, page = self.w, self.page
        self.open()
        self.put(LightMask('radial', (.5, .5), (.8, .8)))
        w.show_light_range.setChecked(True)
        self.pump()

        def tint():
            image = self.canvas.grade_overlay.toImage()
            colour = image.pixelColor(image.width() // 2, image.height() // 2)
            return colour.red(), colour.green(), colour.blue()
        self.assertEqual(w.mask_tint, (216, 50, 42))
        self.assertGreater(tint()[0], tint()[1] * 2)
        next(action for action in page.swatch.menu().actions() if action.text() == '藍').trigger()
        self.assertGreater(tint()[2], tint()[0])
        self.assertEqual(self.w.settings.value('mask_page/tint'), '64,132,255')
        self.type(Qt.Key.Key_O)
        self.assertFalse(w.show_light_range.isChecked())
        self.assertTrue(self.canvas.grade_overlay.isNull())


class PinsOnThePhoto(Page):
    def shown(self):
        self.pump()
        return [item for item in self.page.pins.items if item.isVisible()]

    def test_a_press_on_a_pin_chooses_its_mask(self):
        w, page = self.w, self.page
        self.open()
        w.display_ai_mattes = {}
        self.put(LightMask('linear', (.2, .2), (.4, .6)), LightMask('radial', (.7, .3), (.8, .4)),
                 LightMask('brush', (0., 0.), (1., 1.), strokes=((.05, False, ((.3, .8), (.5, .8))),)),
                 LightMask('brush', (0., 0.), (1., 1.)), row=0)
        pins = self.shown()
        self.assertEqual([item.text() for item in pins], ['2', '3'])          # not the chosen one, not one without a place
        self.assertLessEqual((pins[0].geometry().center() - self.canvas.mapFrom(w, self.on_photo(.7, .3))).manhattanLength(), 2)
        for item in pins:
            self.assertEqual(item.focusPolicy(), Qt.FocusPolicy.NoFocus)
        self.click(pins[0].mapTo(w, pins[0].rect().center()))
        self.assertEqual(w.light_picker.currentRow(), 1)
        self.assertEqual([item.text() for item in self.shown()], ['1', '3'])
        self.assertEqual(len(self.masks()), 4)                                  # a press on a pin draws nothing
        self.click(self.shown()[1].mapTo(w, QPoint(11, 11)))
        self.assertEqual(w.light_picker.currentRow(), 2)
        # They follow the photo, and stand back for a tool, the page for a new mask and another page.
        before = self.shown()[0].pos()
        self.key('zoom_in')
        self.assertNotEqual(self.shown()[0].pos(), before)
        self.key('zoom_toggle')
        self.key('zoom_toggle')
        self.key('linear')
        self.assertEqual(self.shown(), [])
        self.type(Qt.Key.Key_Escape)
        self.assertEqual(len(self.shown()), 2)
        self.click(self.place(page.list_panel.new_button))
        self.assertEqual(self.shown(), [])
        self.type(Qt.Key.Key_Escape)
        self.assertEqual(len(self.shown()), 2)
        self.click(self.place(w.tool_rail.buttons['edit']))
        self.assertEqual(self.shown(), [])

    def test_the_pin_of_an_ai_selection_stands_on_what_it_found(self):
        from tone_relay.mask_page import pin_place
        matte = np.zeros((300, 400), np.float32)
        matte[40:120, 240:360] = 1.
        matte[200:280, 240:360] = 1.
        matte[40:280, 240:260] = 1.                                             # a "C": its middle is not on it
        x, y = pin_place(LightMask('subject', (.5, .5), (.75, .5)), {'subject': matte})
        self.assertGreater(matte[int(y * 300), int(x * 400)], .5)
        self.assertIsNone(pin_place(LightMask('sky', (.5, .5), (.75, .5)), {}))
        self.assertIsNone(pin_place(LightMask('sky', (.5, .5), (.75, .5)), {'sky': np.zeros((30, 40), np.float32)}))


class Before33(Page):
    """A mask made with 3.2.0 or before."""

    @staticmethod
    def record_320(masks):
        """The record 3.2.0 wrote for these masks."""
        data = json.loads(zlib.decompress(edit_state.encode_state(edit_state.EditSettings(optics=Optics(masks=masks)))))
        for mask in data['settings']['optics']['masks']:
            assert list(mask) == KEYS_320, list(mask)
        return zlib.compress(json.dumps(data).encode())

    def test_its_record_is_read_and_written_as_it_was_and_drawn_the_same(self):
        record = self.record_320(OLD)
        state = edit_state.decode_state(record)
        self.assertEqual(state.optics.masks, OLD)
        again = json.loads(zlib.decompress(edit_state.encode_state(state)))
        self.assertEqual(again, json.loads(zlib.decompress(record)))
        self.assertEqual([list(mask) for mask in again['settings']['optics']['masks']], [KEYS_320] * 3)

    def test_the_old_boxes_show_only_for_a_mask_that_uses_them(self):
        w, page = self.w, self.page
        self.open()
        before = self.w.preview_pixels.copy()
        self.put(*OLD)
        self.assertFalse(w.light_operation.isVisibleTo(w) or w.light_operand.isVisibleTo(w))
        self.click(self.place(self.rows()[1].name))
        self.assertTrue(w.light_operation.isVisibleTo(w) and w.light_operand.isVisibleTo(w))
        self.assertEqual((w.light_operation.currentData(), w.light_operand.currentData()), ('subtract', 'bright_range'))
        self.click(self.place(self.rows()[2].name))
        self.assertEqual((w.light_operation.currentData(), w.light_operand.currentData()), ('intersection', 'dark_range'))
        self.assertEqual(len(self.rows()[2].parts), 2)
        self.assertEqual(self.masks(), OLD)                                     # looking at them changed nothing
        self.assertFalse(np.array_equal(self.w.preview_pixels, before))
        # A new mask never offers them.
        self.click(self.place(page.list_panel.new_button))
        self.click(self.place(page.range_button))
        self.click(self.place(page.kind_buttons['bright_range']))
        self.assertFalse(w.light_operation.isVisibleTo(w) or w.light_operand.isVisibleTo(w))
        self.assertEqual(self.masks()[3].operation, 'none')

    def test_the_render_of_old_masks_is_the_one_of_the_numbers_they_always_had(self):
        # (What 3.2.0 itself draws from this record is compared outside the repository, with its source: see
        # docs/studio/MASK-PAGE-3.3.md. Here: the fields 3.3 added change nothing while they have their defaults.)
        rng = np.random.default_rng(5)
        image = (rng.random((240, 360, 3)) * 65535).astype(np.uint16)
        mattes = {'bright_range': rng.random((120, 180)).astype(np.float32), 'dark_range': rng.random((120, 180)).astype(np.float32)}
        state = edit_state.decode_state(self.record_320(OLD))
        one = render_color(image, build_cube(), state.optics, use_gpu=False, ai_mattes=mattes)
        other = render_color(image, build_cube(), Optics(masks=OLD), use_gpu=False, ai_mattes=mattes)
        np.testing.assert_array_equal(one, other)
        self.assertFalse(np.array_equal(one, image))


class Languages(Page):
    def test_no_chinese_is_left_in_english_and_the_names_follow(self):
        w, page = self.w, self.page
        self.addCleanup(w._select_language, 'zh-Hant')
        self.open()
        self.put(LightMask('linear', (.2, .2), (.7, .6), parts=(MaskPart('brush', 'subtract'),)), OLD[1])
        for view in ('list', 'new'):
            if view == 'new':
                self.click(self.place(page.list_panel.new_button))
                page.scenery_button.setChecked(True)
                page.range_button.setChecked(True)
            w._select_language('en')
            self.pump()
            texts = {item.text() for item in page.findChildren(QAbstractButton)} | {item.text() for item in page.findChildren(QLabel)}
            texts |= {action.text() for item in page.findChildren(QAbstractButton) if getattr(item, 'menu', None) and item.menu()
                      for action in item.menu().actions()}
            self.assertEqual(sorted(text for text in texts if HAN.search(text)), [], view)
            self.assertIn('Mask 1', texts)
            w._select_language('zh-Hans')
            self.pump()
            self.assertIn('放回右侧' if page.list_panel.floating else '拉出来', {b.text() for b in page.findChildren(QAbstractButton)})
            w._select_language('zh-Hant')
            page.show_list()

    def test_every_text_of_the_page_is_in_the_table(self):
        import ast
        from pathlib import Path
        from tone_relay import i18n, mask_page
        catalog = json.loads(Path(i18n.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        tree = ast.parse(Path(mask_page.__file__).read_text(encoding='utf-8'))
        docs = {id(node.body[0].value) for node in ast.walk(tree)
                if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef)) and node.body
                and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)}
        texts = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)
                 and id(node) not in docs and HAN.search(node.value)}
        self.assertGreater(len(texts), 20)
        for language in ('en', 'zh-Hans'):
            self.assertEqual(sorted(text for text in texts if text not in catalog[language]), [], language)


class SmallWindow(Page):
    def test_nothing_is_cut_off_at_the_smallest_window(self):
        w, page = self.w, self.page
        w.resize(1030, 670)
        self.pump()
        self.open()
        for language in ('zh-Hant', 'en'):
            w._select_language(language)
            self.addCleanup(w._select_language, 'zh-Hant')
            self.pump()
            letters = page.fontMetrics()
            if language == 'en' and letters.horizontalAdvance('iiii') == letters.horizontalAdvance('MMMM'):
                continue        # (a host without fonts, every letter a box as wide as an M: English is wider than the narrowest
                                # panel there on every page, as in 3.2.0; nothing to measure — docs/studio/SUITE-3.3.md)
            self.assertEqual(page.scroll.horizontalScrollBar().maximum(), 0, language)
            for control in page.new_view.findChildren(QAbstractButton):
                if control.isVisibleTo(w) and control.text():
                    self.assertGreaterEqual(control.width(), control.fontMetrics().horizontalAdvance(control.text()), control.text())
        w._select_language('zh-Hant')
        self.put(LightMask('linear', (.2, .2), (.7, .6), parts=(MaskPart('brush', 'subtract'),)))
        for language in ('zh-Hant', 'en'):
            w._select_language(language)
            self.pump()
            if language == 'en' and letters.horizontalAdvance('iiii') == letters.horizontalAdvance('MMMM'):
                continue        # (as above)
            self.assertEqual(page.scroll.horizontalScrollBar().maximum(), 0, language)
            panel = page.list_panel
            for control in panel.findChildren(QAbstractButton):
                if control.isVisibleTo(w) and control.text() and control.objectName() != 'MaskName':
                    self.assertGreaterEqual(control.width(), control.fontMetrics().horizontalAdvance(control.text()), control.text())


class PulledOut(Page):
    """The list over the photo (owner 2027-01-02)."""

    def setUp(self):
        super().setUp()
        self.panel = self.page.list_panel
        self.open()
        self.put(LightMask('linear', (.2, .2), (.7, .6), exposure=.5), LightMask('radial', (.5, .5), (.8, .7)))

    def inside(self):
        host = self.w.centralWidget()
        return host.rect().contains(self.panel.geometry())

    def test_the_button_takes_it_out_and_puts_it_back(self):
        w, panel = self.w, self.panel
        self.assertFalse(panel.floating)
        self.assertTrue(self.page.scroll.widget().isAncestorOf(panel))
        self.assertEqual(panel.float_button.text(), '拉出來')
        self.click(self.place(panel.float_button))
        self.assertTrue(panel.floating and panel.isVisibleTo(w))
        self.assertIs(panel.parentWidget(), w.centralWidget())
        self.assertFalse(panel.isWindow())                          # a part of the window: never above a dialog or outside it
        self.assertEqual((panel.width(), panel.float_button.text()), (FLOAT_WIDTH, '放回右側'))
        self.assertTrue(self.inside())
        photo = QRect(self.canvas.mapTo(w.centralWidget(), QPoint(0, 0)), self.canvas.size())
        self.assertTrue(photo.contains(panel.geometry()))           # over the photo
        self.assertEqual(len(panel.items), 2)
        self.assertTrue(panel.items[0].name.isVisibleTo(w) and panel.items[1].name.isVisibleTo(w))
        self.assertTrue(w.show_light_range.isVisibleTo(w))
        # It is there on the page for a new mask too, and chooses a mask from there.
        self.click(self.place(panel.new_button))
        self.assertTrue(self.page.new_view.isVisibleTo(w) and panel.isVisibleTo(w))
        self.click(self.place(panel.items[1].name))
        self.assertTrue(self.page.adjust_view.isVisibleTo(w) and w.light_picker.currentRow() == 1)
        self.click(self.place(panel.float_button))
        self.assertFalse(panel.floating)
        self.assertTrue(self.page.scroll.widget().isAncestorOf(panel) and panel.isVisibleTo(w))
        self.assertLessEqual(panel.width(), self.page.scroll.viewport().width())

    def test_dragged_by_its_title_bar(self):
        w, panel = self.w, self.panel
        start = self.place(panel.bar, QPoint(60, 8))
        self.press(start)
        self.move(start + QPoint(-4, 3))
        self.assertFalse(panel.floating)                            # (a press that moved a little is not a drag)
        self.move(start + QPoint(-300, 60))
        self.assertTrue(panel.floating)
        self.move(start + QPoint(-420, 120))
        self.release()
        self.assertTrue(panel.floating and self.inside())
        place = panel.pos()
        self.assertEqual(w.settings.value('mask_page/list_place'), f'{place.x()},{place.y()}')
        self.assertTrue(w.settings.value('mask_page/list_floating', type=bool))
        grab = self.place(panel.bar, QPoint(60, 8))
        self.press(grab)
        self.move(grab + QPoint(-50, 40))
        self.release()
        self.assertEqual(panel.pos(), place + QPoint(-50, 40))
        # It cannot be pushed out of the window.
        grab = self.place(panel.bar, QPoint(60, 8))
        self.press(grab)
        self.move(grab + QPoint(-3000, -3000))
        self.assertEqual(panel.pos(), QPoint(0, 0))
        self.move(grab + QPoint(3000, 3000))
        self.release()
        self.assertTrue(self.inside())
        # Let go over the panel at the right, it is put back; the panel says so while it is held there.
        grab = self.place(panel.bar, QPoint(60, 8))
        self.press(grab)
        self.move(self.on_photo(.4, .3))
        self.assertFalse(self.page.dock_mark.isVisible())
        over = w.editor_panel.mapTo(w, QPoint(80, 200))
        self.move(over)
        self.assertTrue(self.page.dock_mark.isVisible())
        self.release()
        self.assertFalse(panel.floating or self.page.dock_mark.isVisible())
        self.assertFalse(w.settings.value('mask_page/list_floating', type=bool))
        self.assertTrue(self.page.scroll.widget().isAncestorOf(panel))

    def test_it_does_not_take_the_keys(self):
        w, panel = self.w, self.panel
        self.click(self.place(panel.float_button))
        for control in panel.findChildren(QAbstractButton):
            self.assertEqual(control.focusPolicy(), Qt.FocusPolicy.NoFocus, control.text())
        self.click(self.place(panel.items[0].name))
        self.assertNotIsInstance(QApplication.focusWidget(), QLineEdit)
        self.type(Qt.Key.Key_O)
        self.assertTrue(w.show_light_range.isChecked())
        self.type(Qt.Key.Key_O)
        self.assertFalse(w.show_light_range.isChecked())
        self.type(Qt.Key.Key_L)
        self.assertEqual(self.canvas.draw_light, 'linear')
        self.type(Qt.Key.Key_Escape)
        self.assertIsNone(self.canvas.draw_light)
        self.type(Qt.Key.Key_R)
        self.assertEqual(self.canvas.draw_light, 'radial')
        self.type(Qt.Key.Key_Escape)
        self.type(Qt.Key.Key_B)
        self.assertEqual((self.canvas.brush, len(self.masks())), ('light', 3))
        size = w.light_brush_size.value
        self.type(Qt.Key.Key_BracketRight)
        self.assertGreater(w.light_brush_size.value, size)
        self.type(Qt.Key.Key_BracketLeft)
        self.type(Qt.Key.Key_Escape)
        self.assertIsNone(self.canvas.brush)
        self.click(self.place(panel.items[0].name))
        self.type(Qt.Key.Key_Delete)                                # after a press on the list: the mask, not the photo
        self.assertEqual(([mask.kind for mask in self.masks()], len(w.photos)), (['radial', 'brush'], 3))
        self.assertTrue(panel.floating and panel.isVisibleTo(w))
        self.type(Qt.Key.Key_Escape)                                # with no tool in hand: leaves the page
        self.assertEqual(w.pages.currentIndex(), 1)

    def test_a_press_on_it_is_not_a_press_on_the_photo(self):
        w, panel = self.w, self.panel
        self.click(self.place(panel.float_button))
        before = self.masks()
        self.key('linear')
        at = panel.mapTo(w, QPoint(panel.width() // 2, panel.height() - 4))
        self.press(at)
        self.move(at + QPoint(0, 90))
        self.release()
        self.assertEqual(self.masks(), before)

    def test_seen_only_with_the_page_and_the_photo(self):
        w, panel = self.w, self.panel
        self.click(self.place(panel.float_button))
        self.click(self.place(w.tool_rail.buttons['edit']))
        self.assertFalse(panel.isVisible())
        self.open()
        self.assertTrue(panel.isVisible())
        self.key('grid')
        self.assertFalse(panel.isVisible())
        self.key('detail')
        self.wait(lambda: not w.gallery_open, 'the photo again')
        self.pump()
        self.assertTrue(panel.isVisible())
        self.show(1)                                                # a photo without masks has no list
        self.assertFalse(panel.isVisible())
        self.assertTrue(self.page.new_view.isVisibleTo(w))
        self.show(0)
        self.assertTrue(panel.isVisible() and len(panel.items) == 2)

    def test_remembered_for_the_next_start_and_brought_back_into_a_smaller_window(self):
        w, panel = self.w, self.panel
        self.click(self.place(panel.float_button))
        w.resize(1500, 950)
        self.pump()
        grab = self.place(panel.bar, QPoint(60, 8))
        self.press(grab)
        self.move(grab + QPoint(-20, 500))
        self.release()
        place = panel.pos()
        self.assertGreater(place.y(), 400)
        w.resize(1030, 670)                                         # the window is made smaller
        self.pump()
        self.assertTrue(self.inside())
        self.assertLess(panel.pos().y(), place.y())
        w.resize(1500, 950)
        self.pump()
        grab = self.place(panel.bar, QPoint(60, 8))
        self.press(grab)
        self.move(grab + QPoint(300, 400))
        self.release()
        stored = w.settings.value('mask_page/list_place')
        w.settings.sync()
        # The next start, on a smaller screen.
        other = self.desktop.MainWindow(settings=QSettings(w.settings.fileName(), QSettings.Format.IniFormat),
                                        data_dir=self.folder / 'other')
        other._alert = lambda title, error: self.fail(f'{title}: {error}')
        other.resize(1030, 670)
        other.show()
        self.addCleanup(lambda: (other.close(), self.wait(lambda: other.closed, 'closed'), other.deleteLater()))
        self.pump()
        self.assertTrue(other.mask_page.list_panel.floating)
        self.assertFalse(other.mask_page.list_panel.isVisible())            # (no photo, and not its page)
        other.add_files([str(self.paths[0])])
        self.wait(lambda: other.current is not None and other.current.photo is not None, 'photo')
        other._change_photo('masks', optics=replace(other.current.optics, masks=(LightMask('radial', (.5, .5), (.8, .7)),)))
        other._open_fine('mask')
        self.pump()
        panel = other.mask_page.list_panel
        self.assertTrue(panel.isVisible() and panel.floating)
        self.assertTrue(other.centralWidget().rect().contains(panel.geometry()))
        self.assertNotEqual(f'{panel.x()},{panel.y()}', stored)             # (where it was is outside this window)


if __name__ == '__main__':
    unittest.main()
