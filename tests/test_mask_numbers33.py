"""3.3 (owner 2027-01-02): a mask keeps the number it was made with, as in Lightroom (tone_relay/mask_numbers.py).

遮罩 1, 遮罩 2 …; 複製 gets the next free number; deleting does not renumber. A mask says its number only where that is not
its place in the list: a record of 3.2.0 shows its masks by place as before, and a photo whose masks were made one after
the other has the same record as without this."""
from dataclasses import replace
import json
import unittest
import zlib

from PySide6.QtCore import Qt

import test_edit_qa28 as qa
from test_mask_page33 import KEYS_320, OLD, Page
from tone_relay import edit_state, mask_numbers
from tone_relay.imaging import LightMask, MaskPart, Optics

A = LightMask('linear', (.1, .1), (.5, .5))
B = LightMask('radial', (.5, .5), (.7, .6))
C = LightMask('subject', (.5, .5), (.75, .5), exposure=0., feather=0.)
D = LightMask('brush', (0., 0.), (1., 1.), feather=.5)


def numbers(masks):
    return [mask_numbers.number_of(mask, row) for row, mask in enumerate(masks)]


def stored(masks):
    return [mask.number for mask in masks]


def record(masks):
    state = edit_state.EditSettings(optics=Optics(masks=tuple(masks)))
    return edit_state.encode_state(state)


class Numbers(unittest.TestCase):
    def test_made_one_after_the_other_nothing_is_stored(self):
        masks = ()
        for new in (A, B, C):
            masks = mask_numbers.settled((*masks, new), masks)
        self.assertEqual((numbers(masks), stored(masks)), ([1, 2, 3], [0, 0, 0]))
        self.assertEqual(masks, (A, B, C))
        self.assertEqual(record(masks), record((A, B, C)))              # the same bytes as before there were numbers
        self.assertNotIn(b'number', zlib.decompress(record(masks)))
        edited = (A, replace(B, exposure=1.), C)
        self.assertIs(mask_numbers.settled(edited, masks), edited)      # an adjustment: nothing to do

    def test_deleting_does_not_renumber(self):
        masks = mask_numbers.settled((A, C), (A, B, C))                 # 遮罩 2 deleted
        self.assertEqual((numbers(masks), stored(masks)), ([1, 3], [0, 3]))
        masks = mask_numbers.settled((*masks, D), masks)                # a new one: the next free number
        self.assertEqual((numbers(masks), stored(masks)), ([1, 3, 4], [0, 3, 4]))
        masks = mask_numbers.settled(masks[1:], masks)                  # the first deleted
        self.assertEqual((numbers(masks), stored(masks)), ([3, 4], [3, 4]))
        masks = mask_numbers.settled(masks[:1], masks)                  # the last deleted …
        masks = mask_numbers.settled((*masks, B), masks)                # … and its number is free again
        self.assertEqual(numbers(masks), [3, 4])
        self.assertEqual(mask_numbers.settled((), masks), ())
        self.assertEqual(numbers(mask_numbers.settled((A,), ())), [1])  # an empty photo starts at 1
        same = (A, A, A)                                                # (three alike: still told apart by their places)
        self.assertEqual(numbers(mask_numbers.settled((A, A), same)), [1, 2])

    def test_a_copy_gets_the_next_free_number_and_the_others_keep_theirs(self):
        masks = (A, B, C)
        copied = mask_numbers.settled((A, replace(A), B, C), masks)     # 複製 puts the copy under its original
        self.assertEqual((numbers(copied), stored(copied)), ([1, 4, 2, 3], [0, 4, 2, 3]))
        again = mask_numbers.settled((*copied[:3], replace(copied[2]), copied[3]), copied)
        self.assertEqual(numbers(again), [1, 4, 2, 5, 3])
        last = mask_numbers.settled((A, B, C, replace(C)), masks)       # a copy of the last one stands at its place
        self.assertEqual((numbers(last), stored(last)), ([1, 2, 3, 4], [0, 0, 0, 0]))
        edited = mask_numbers.settled((copied[0], replace(copied[1], exposure=2., number=0), *copied[2:]), copied)
        self.assertEqual(numbers(edited), [1, 4, 2, 3])                 # (whatever comes in, what stays keeps its number)

    def test_the_record_and_what_3_2_0_sees(self):
        masks = mask_numbers.settled((A, C), (A, B, C))
        data = json.loads(zlib.decompress(record(masks)))['settings']
        self.assertEqual([list(mask) for mask in data['optics']['masks']], [KEYS_320, [*KEYS_320, 'number']])
        self.assertEqual(data['optics']['masks'][1]['number'], 3)
        self.assertNotIn('features', data)                              # an earlier version is told of nothing: it draws the same
        self.assertEqual(edit_state.decode_state(record(masks)).optics.masks, masks)
        # A record of 3.2.0 (no such field): numbered by place, and written again as it was.
        old = edit_state.decode_state(record(OLD)).optics.masks
        self.assertEqual((numbers(old), stored(old)), ([1, 2, 3], [0, 0, 0]))
        self.assertEqual(record(old), record(OLD))
        # What makes no sense is no number.
        for value in (-1, 0, 2.5, '3', True, None, 10 ** 6):
            data = json.loads(zlib.decompress(record((A,))))
            data['settings']['optics']['masks'][0]['number'] = value
            read = edit_state.decode_state(zlib.compress(json.dumps(data).encode()))
            self.assertEqual(read.optics.masks[0].number, 0, value)


class InTheWindow(Page):
    def names(self):
        return [item.name.text() for item in self.rows()]

    def menu(self, row, title):
        next(item for item in self.rows()[row].more.menu().actions() if item.text() == title).trigger()
        self.pump()
        self.settled()

    def test_masks_keep_their_numbers_through_delete_copy_and_undo(self):
        w, page = self.w, self.page
        self.open()
        self.gradient((.2, .2), (.5, .5))                              # 遮罩 1, drawn
        self.click(self.place(page.list_panel.new_button))
        self.click(self.place(page.kind_buttons['subject']))           # 遮罩 2
        self.settled()
        self.click(self.place(page.list_panel.new_button))
        self.key('radial')
        self.press(self.on_photo(.5, .5))
        self.move(self.on_photo(.6, .6))
        self.move(self.on_photo(.7, .65))
        self.release()                                                 # 遮罩 3, drawn in several steps
        self.settled()
        self.assertEqual((self.names(), stored(self.masks())), (['遮罩 1', '遮罩 2', '遮罩 3'], [0, 0, 0]))
        self.assertNotIn(b'number', zlib.decompress(edit_state.encode_state(edit_state.EditSettings(optics=w.current.optics))))
        self.menu(1, '刪除')
        self.assertEqual(self.names(), ['遮罩 1', '遮罩 3'])             # not renumbered
        self.assertEqual(page.mask_title.text(), self.names()[w.light_picker.currentRow()])
        self.click(self.place(page.list_panel.new_button))
        self.key('linear')
        self.press(self.on_photo(.3, .6))
        self.move(self.on_photo(.4, .7))
        self.move(self.on_photo(.5, .8))
        self.release()
        self.settled()
        self.assertEqual(self.names(), ['遮罩 1', '遮罩 3', '遮罩 4'])    # drawn step by step, it is 4 from the first step on
        self.menu(0, '複製')
        self.assertEqual(self.names(), ['遮罩 1', '遮罩 5', '遮罩 3', '遮罩 4'])
        self.assertEqual(self.masks()[1], replace(self.masks()[0], number=5))
        self.assertEqual(w.light_picker.currentRow(), 1)
        w.light_knobs['exposure'].slider.setValue(120)                 # an adjustment changes no number
        self.settled()
        self.assertEqual(self.names(), ['遮罩 1', '遮罩 5', '遮罩 3', '遮罩 4'])
        self.menu(1, '複製並反轉')
        self.assertEqual(self.names(), ['遮罩 1', '遮罩 5', '遮罩 6', '遮罩 3', '遮罩 4'])
        # The pins on the photo carry the same numbers.
        self.click(self.place(self.rows()[0].name))
        self.pump()
        shown = sorted(int(pin.text()) for pin in page.pins.items if pin.isVisible())
        self.assertTrue(set(shown) <= {5, 6, 3, 4} and shown, shown)
        # A name is a name; taken away, the number is back.
        page.set_name(3, 'sky')
        self.assertEqual(self.names()[3], 'sky')
        page.set_name(3, '遮罩 3')
        self.assertEqual((self.names()[3], self.masks()[3].name, self.masks()[3].number), ('遮罩 3', '', 3))
        self.menu(3, '複製')                                            # the copy of a named mask says whose it is
        page.set_name(3, 'sky')
        self.menu(3, '複製')
        self.assertEqual(self.names()[3:5], ['sky', 'sky 複本'])
        # Undo and redo bring back the masks as they were, numbers and all; the record is read back the same.
        before = self.masks()
        read = edit_state.decode_state(edit_state.encode_state(edit_state.EditSettings(optics=w.current.optics))).optics.masks
        self.assertEqual(read, before)
        self.type(Qt.Key.Key_Z, qa.CTRL)
        self.settled()
        self.assertEqual(len(self.masks()), len(before) - 1)
        self.type(Qt.Key.Key_Z, qa.CTRL | Qt.KeyboardModifier.ShiftModifier)
        self.settled()
        self.assertEqual(self.masks(), before)
        # Another photo starts at 1.
        self.show(1)
        self.open() if w.pages.currentWidget() is not page else None
        self.gradient()
        self.assertEqual(self.names(), ['遮罩 1'])

    def test_a_record_of_3_2_0_is_shown_by_place_and_in_english(self):
        w, page = self.w, self.page
        self.addCleanup(w._select_language, 'zh-Hant')
        self.open()
        w.current.optics = replace(w.current.optics, masks=OLD)         # (as read from a catalogue of 3.2.0)
        w._sync_light_masks(0)
        self.pump()
        self.assertEqual(self.names(), ['遮罩 1', '遮罩 2', '遮罩 3'])
        self.menu(0, '刪除')
        w._select_language('en')
        self.pump()
        self.assertEqual(self.names(), ['Mask 2', 'Mask 3'])
        self.assertEqual(stored(self.masks()), [2, 3])


if __name__ == '__main__':
    unittest.main()
