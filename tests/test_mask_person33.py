"""3.3: 人物 on the page for a new mask, and the page of one person (tone_relay/mask_page.py, mask_people.py).

The persons are looked for in the background when the page opens; nothing of 人物 shows where there is nobody. A person's
page has 整個人 ticked and shown on the photo at once, the parts that were found of him, 取消 and 建立. What the page needs
of the persons it asks `mask_people` and nothing else: here with what 3.2 has, and with a stand-in that knows parts."""
from dataclasses import replace
import json
import re
from unittest.mock import patch
import zlib

import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QAbstractButton, QLabel

import test_one_person32 as persons32
from test_mask_page33 import KEYS_320, Page
from tone_relay import edit_state, mask_people
from tone_relay.imaging import LightMask, Optics

HAN = re.compile('[\u3400-\u9fff]')


class WithPeople(Page):
    PEOPLE = True

    def found(self):
        """The photo has been analysed, and two persons were told apart: the left half is one's, the right half the other's."""
        self.w.current.analysis = persons32.two_faces()

    def open_with_people(self):
        self.found()
        self.open()
        self.wait(lambda: isinstance(self.page.people(), tuple), 'the persons are found')
        self.pump()

    def tint(self):
        """Where the photo is tinted: the share of tinted pixels in its left and in its right half."""
        image = self.canvas.grade_overlay.toImage()
        if image.isNull():
            return None
        alpha = np.array([[image.pixelColor(x, y).alpha() for x in range(0, image.width(), 40)]
                          for y in range(0, image.height(), 40)])
        middle = alpha.shape[1] // 2
        return float((alpha[:, :middle] > 40).mean()), float((alpha[:, middle:] > 40).mean())


class Nobody(Page):
    PEOPLE = True

    def test_a_line_while_they_are_looked_for_and_nothing_where_there_is_nobody(self):
        w, page = self.w, self.page
        self.open()
        self.assertIsNone(page.people())                            # looked for in the background: the page is there at once
        self.assertTrue(page.people_title.isVisibleTo(w) and page.people_note.isVisibleTo(w))
        self.assertIn('尋找', page.people_note.text())
        self.assertFalse(page.people_row.isVisibleTo(w))
        self.wait(lambda: page.people() is not None, 'looked for', 120)
        self.pump()
        self.assertEqual(page.people(), ())                         # (a photo of noise)
        self.assertFalse(page.people_title.isVisibleTo(w) or page.people_note.isVisibleTo(w) or page.people_row.isVisibleTo(w))
        self.assertIsNone(w.current.analysis)                       # the window's own analysis is not made by looking
        self.assertEqual(w.jobs, {})                                # (on a thread of its own, not among the window's jobs)
        with patch.object(mask_people, 'persons', side_effect=AssertionError('looked for twice')):
            self.click(self.place(w.tool_rail.buttons['edit']))
            self.open()
            self.pump()
            self.assertEqual(page.people(), ())                     # once per photo


class OnePerson(WithPeople):
    def test_everybody_and_each_person_with_a_picture(self):
        w, page = self.w, self.page
        self.open_with_people()
        row = page.people_row
        self.assertTrue(page.people_title.isVisibleTo(w) and row.isVisibleTo(w) and not page.people_note.isVisibleTo(w))
        self.assertEqual([item.text() for item in (row.everyone, *row.buttons)], ['所有人', '人物 1', '人物 2'])
        for item in row.buttons:
            self.assertFalse(item.icon().isNull())
            self.assertEqual(item.focusPolicy(), Qt.FocusPolicy.NoFocus)
        people = page.people()
        self.assertEqual([person.picture.shape for person in people], [(mask_people.PICTURE, mask_people.PICTURE, 3)] * 2)
        self.assertLess(people[0].box[2], .55)
        self.assertGreater(people[1].box[0], .45)
        self.click(self.place(row.everyone))                        # 所有人: the selection of all people, as before
        self.assertEqual([mask.kind for mask in self.masks()], ['person'])
        self.assertEqual(self.masks()[0].parts, ())

    def test_the_page_of_a_person_shows_him_at_once_and_makes_his_mask(self):
        w, page = self.w, self.page
        self.open_with_people()
        self.click(self.place(page.people_row.buttons[1]))
        self.assertTrue(page.person_view.isVisibleTo(w) and not page.new_view.isVisibleTo(w))
        self.assertIs(page.person, page.people()[1])
        self.assertTrue(page.whole_box.isChecked() and page.whole_box.isVisibleTo(w))
        self.assertFalse(any(box.isVisibleTo(w) for box in page.part_boxes.values()) or page.all_box.isVisibleTo(w))
        self.assertTrue(page.person_note.isVisibleTo(w))            # (3.2 knows no parts of one person: said, not hidden)
        self.wait(lambda: self.tint() is not None, 'he is shown on the photo')
        left, right = self.tint()
        self.assertLess(left, .05)
        self.assertGreater(right, .8)
        colour = self.canvas.grade_overlay.toImage().pixelColor(self.canvas.grade_overlay.width() * 3 // 4, 300)
        self.assertGreater(colour.red(), 200)                       # in the red of 顯示遮罩
        self.assertLess(max(colour.green(), colour.blue()), 60)
        self.assertEqual(self.masks(), ())                          # nothing is made by looking
        self.click(self.place(page.person_row.buttons[0]))          # the other person, from his page
        self.assertIs(page.person, page.people()[0])
        self.wait(lambda: self.tint() is not None and self.tint()[0] > .8, 'the other one is shown')
        self.assertLess(self.tint()[1], .05)
        self.click(self.place(page.make_button))                    # 建立
        self.settled()
        mask, = self.masks()
        self.assertEqual((mask.kind, mask.name, mask.feather, mask.exposure), ('person', '人物 1', 0., 0.))
        self.assertEqual([(part.kind, part.mode) for part in mask.parts], [('radial', 'intersect')])
        part = mask.parts[0]
        self.assertLess(abs(part.start[0] - .25), .03)              # an ellipse around all of him
        self.assertGreater(part.end[0] - part.start[0], .24)
        self.assertTrue(page.adjust_view.isVisibleTo(w) and page.list_panel.isVisibleTo(w))
        self.assertEqual(page.list_panel.items[0].name.text(), '人物 1')
        self.assertTrue(w.show_light_range.isChecked())
        cover = mask.coverage((60, 100), matte=None, operand=(None, (None,)))
        self.assertEqual(float(cover.max()), 0.)                    # (without the selection of people: nothing, not the ellipse)
        from PIL import Image
        everyone = Image.fromarray(np.ones((60, 100), np.float32))
        cover = mask.coverage((60, 100), matte=everyone, operand=(None, (None,)))
        self.assertGreater(cover[:, :40].mean(), .8)
        self.assertLess(cover[:, 60:].mean(), .02)
        # Its record is one 3.2.0 reads: kinds it knows, and a name.
        data = json.loads(zlib.decompress(edit_state.encode_state(edit_state.EditSettings(optics=w.current.optics))))['settings']
        self.assertEqual(list(data['optics']['masks'][0]), [*KEYS_320, 'name'])
        self.assertEqual(data['features'], {'masks': 2})

    def test_cancel_and_esc_go_back_and_make_nothing(self):
        w, page = self.w, self.page
        self.open_with_people()
        self.click(self.place(page.people_row.buttons[0]))
        self.wait(lambda: self.tint() is not None, 'shown')
        self.click(self.place(page.cancel_button))                  # 取消
        self.assertTrue(page.new_view.isVisibleTo(w) and page.person is None)
        self.assertIsNone(self.tint())
        self.click(self.place(page.people_row.buttons[0]))
        self.wait(lambda: self.tint() is not None, 'shown again')
        self.type(Qt.Key.Key_Escape)
        self.assertTrue(page.new_view.isVisibleTo(w) and page.person is None)
        self.assertIs(w.pages.currentWidget(), page)
        self.assertEqual((self.masks(), self.tint()), ((), None))
        self.click(self.place(page.people_row.buttons[0]))
        self.show(1)                                                # another photo: the page of that person is over
        self.assertIsNone(page.person)
        self.assertFalse(page.person_view.isVisibleTo(w))

    def test_in_english(self):
        w, page = self.w, self.page
        self.addCleanup(w._select_language, 'zh-Hant')
        self.open_with_people()
        self.click(self.place(page.people_row.buttons[1]))
        w._select_language('en')
        self.pump()
        texts = {item.text() for item in page.findChildren(QAbstractButton)} | {item.text() for item in page.findChildren(QLabel)}
        self.assertEqual(sorted(text for text in texts if HAN.search(text)), [])
        self.assertTrue({'Person 1', 'Person 2', 'Everyone', 'Entire Person', 'Cancel', 'Create'} <= texts)
        self.click(self.place(page.make_button))
        self.assertEqual(self.masks()[0].name, 'Person 2')


class WithParts(WithPeople):
    """As the page is once the parts of a person are known: a stand-in for what answers `mask_people`."""

    def setUp(self):
        super().setUp()
        self.asked = []
        some = np.zeros((60, 100), np.float32)

        def persons(image, analysis=None):
            picture = np.full((mask_people.PICTURE, mask_people.PICTURE, 3), 120, np.uint8)
            return analysis, (mask_people.Found(0, (.25, .5), (.1, .1, .4, .9), picture, ('face_skin', 'hair', 'clothes')),
                              mask_people.Found(1, (.75, .5), (.6, .1, .9, .9), picture, ('hair',)))

        def matte(image, analysis, person, parts=()):
            self.asked.append((person.number, parts))
            cover = some.copy()
            cover[:, :50] = 1. if not parts else len(parts) / 4
            return cover

        def mask_for(person, parts=(), number=None):
            return LightMask('person', (.5, .5), (.75, .5), exposure=0., feather=0., name='+'.join(parts) or 'whole')
        for name, stand_in in (('persons', persons), ('matte', matte), ('mask_for', mask_for)):
            patcher = patch.object(mask_people, name, stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)

    def tick(self, box):
        self.click(self.place(box, QPoint(9, box.height() // 2)))       # (on its little square)

    def test_only_the_parts_that_were_found_and_what_ticking_does(self):
        w, page = self.w, self.page
        self.open()
        self.wait(lambda: isinstance(page.people(), tuple), 'found')
        self.pump()
        self.click(self.place(page.people_row.buttons[0]))
        boxes = page.part_boxes
        self.assertEqual([name for name, box in boxes.items() if box.isVisibleTo(w)], ['face_skin', 'hair', 'clothes'])
        self.assertEqual([boxes[name].text() for name in ('face_skin', 'hair', 'clothes')], ['臉部皮膚', '頭髮', '衣服'])
        self.assertTrue(page.all_box.isVisibleTo(w) and page.whole_box.isEnabled() and not page.person_note.isVisibleTo(w))
        self.wait(lambda: self.asked == [(0, ())], '整個人 is shown')
        self.tick(boxes['hair'])
        self.assertFalse(page.whole_box.isChecked())                # a part instead of all of him
        self.assertEqual(page.chosen_parts(), ('hair',))
        self.wait(lambda: self.asked[-1] == (0, ('hair',)), 'the hair is shown')
        self.tick(boxes['clothes'])
        self.assertEqual(page.chosen_parts(), ('hair', 'clothes'))
        self.tick(page.all_box)                        # 全選
        self.assertEqual(page.chosen_parts(), ('face_skin', 'hair', 'clothes'))
        self.assertTrue(all(boxes[name].isChecked() for name in ('face_skin', 'hair', 'clothes')))
        self.tick(boxes['face_skin'])
        self.assertFalse(page.all_box.isChecked())
        self.tick(boxes['hair'])
        self.tick(boxes['clothes'])
        self.assertTrue(page.whole_box.isChecked())                 # nothing ticked is all of him again
        self.assertEqual(page.chosen_parts(), ())
        self.tick(boxes['hair'])
        self.tick(page.whole_box)                      # 整個人 takes the ticks of the parts away
        self.assertEqual((page.chosen_parts(), boxes['hair'].isChecked()), ((), False))
        self.tick(boxes['clothes'])
        self.click(self.place(page.make_button))
        self.assertEqual([mask.name for mask in self.masks()], ['clothes'])
        # The other person has his own parts.
        self.click(self.place(page.list_panel.new_button))
        self.click(self.place(page.people_row.buttons[1]))
        self.assertEqual([name for name, box in boxes.items() if box.isVisibleTo(w)], ['hair'])
        self.assertTrue(page.whole_box.isChecked() and not boxes['hair'].isChecked())
        self.click(self.place(page.make_button))
        self.assertEqual([mask.name for mask in self.masks()], ['clothes', 'whole'])


if __name__ == '__main__':
    import unittest
    unittest.main()
