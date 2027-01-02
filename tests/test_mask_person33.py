"""3.3: 人物 on the page for a new mask, and the page of one person (tone_relay/mask_page.py, mask_people.py).

The persons are looked for in the background when the page opens; nothing of 人物 shows where there is nobody. A person's
page has 整個人 ticked and shown on the photo at once, the parts that were found of him, 取消 and 建立, which makes a mask
of the kind `person@x,y/parts` (people_select.py). What the page needs of the persons it asks `mask_people` and nothing
else. The scene model and the fine network are given here (two persons: one in the left half, one in the right), as in
test_people_select33; the page, the threads and the preview are the program's own."""
from dataclasses import replace
import json
from pathlib import Path
import re
import threading
from unittest.mock import patch
import zlib

import cv2
import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QAbstractButton, QLabel

from test_mask_page33 import KEYS_320, Page
from tone_relay import ai_masks, edit_state, mask_people, people_select, scene
from tone_relay.imaging import LightMask, Optics

HAN = re.compile('[\u3400-\u9fff]')
ROWS, COLUMNS = 100, 160
LEFT, RIGHT = (15, 90, 20, 60), (15, 90, 100, 140)      # two persons: rows y0, y1, columns x0, x1 of the cells
A, B = (.24922, .34875), (.74922, .34875)               # where each is remembered: a point well inside his cells
KIND_A, KIND_B = 'person@0.24922,0.34875/', 'person@0.74922,0.34875/'


def scores():
    found = np.full((133, ROWS, COLUMNS), .02 / 132, np.float32)
    found[131] = .98                                    # a wall
    for y0, y1, x0, x1 in (LEFT, RIGHT):
        found[:, y0:y1, x0:x1] = .02 / 132
        found[0, y0:y1, x0:x1] = .98
    return found


def queries():
    """What `scene.people` answers: [(how sure, own cells, soft answer)]."""
    found = []
    for y0, y1, x0, x1 in (LEFT, RIGHT):
        own = np.zeros((ROWS * 4, COLUMNS * 4), bool)
        own[y0 * 4:y1 * 4, x0 * 4:x1 * 4] = True
        found.append((.99, own, cv2.GaussianBlur(own.astype(np.float32), (0, 0), 2.)))
    return found


def classes(image, faces, size):
    """Hair in the upper third of the frame, skin to the half, clothes below."""
    rows = np.linspace(0, 1, size[1], endpoint=False)[:, None] * np.ones((1, size[0]))
    return [(rows < .33).astype(np.float32), np.zeros(size[::-1], np.float32),
            ((rows >= .33) & (rows < .5)).astype(np.float32), (rows >= .5).astype(np.float32)]


def halves(image, known, progress=None):
    """What stands in for the way of 3.2 (`people_select.by_pose`): the same two, as coarse cells."""
    return [(1., own, own.astype(np.float32)) for _, own, _ in queries()]


class GivenModels:
    """Mixed into a window test: the scene model installed and answering with two persons; the fine network cutting
    out everything it is shown (`fine`: whether it is there; `scene_model`: whether the scene model is)."""
    fine, scene_model, slow = True, True, None

    def give_models(self):
        self.cut, self.threads = [], set()

        def cutout(crop):
            self.cut.append(crop.shape[:2])
            self.threads.add(threading.current_thread().name)
            if self.slow is not None:
                self.slow.wait(60)
            return np.ones(crop.shape[:2], np.float32)

        def analyze(image, weights=None):
            self.threads.add(threading.current_thread().name)
            return scores()
        for target, name, value in (
                (scene, 'model_file', (lambda: Path('weights')) if self.scene_model else (lambda: None)),
                (scene, 'analyze', analyze), (scene, 'people', lambda image, weights=None: queries()),
                (ai_masks, '_cutout', lambda gpu=True, again=False: cutout if self.fine else None),
                (people_select, '_faces', lambda frame: np.zeros((0, 15), np.float32)),
                (people_select, '_classes', classes),
                (people_select, 'FINDERS', (('scene', people_select.by_scene), ('pose', halves)))):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        people_select._RECENT.clear()
        self.addCleanup(people_select._RECENT.clear)


class WithPeople(GivenModels, Page):
    PEOPLE = True

    def setUp(self):
        self.give_models()
        super().setUp()

    def open_with_people(self):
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

    def record(self):
        return json.loads(zlib.decompress(edit_state.encode_state(edit_state.EditSettings(optics=self.w.current.optics))))['settings']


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
        self.assertEqual(page.people(), ())                         # (a photo of noise, and the program's own models)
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
        self.assertEqual([type(person) for person in people], [people_select.Person] * 2)
        self.assertEqual([person.picture.shape for person in people], [(mask_people.PICTURE, mask_people.PICTURE, 3)] * 2)
        self.assertEqual([person.place for person in people], [A, B])
        self.assertEqual([person.parts for person in people], [('body_skin', 'hair', 'clothes')] * 2)
        self.assertLess(people[0].box[2], .55)
        self.assertGreater(people[1].box[0], .45)
        self.assertNotIn('MainThread', self.threads)                # the scene model: never on the interface thread
        self.assertEqual(self.cut, [])                              # and the fine network not before somebody is chosen

    def test_they_are_found_on_the_frame_of_the_preview_and_not_twice(self):
        w, page = self.w, self.page
        self.settled()
        renderer = w.preview_renderer
        frame, known = mask_people.frame_of(w, w.current)
        self.assertIs(frame, renderer.adjusted)                     # what the preview finds its selections on
        self.assertIs(known, renderer.ai_cache)
        with patch.object(mask_people, 'persons', wraps=mask_people.persons) as asked:
            self.open_with_people()
        self.assertIs(asked.call_args.args[0], renderer.adjusted)
        self.assertIs(asked.call_args.args[2], renderer.ai_cache)
        self.click(self.place(page.people_row.buttons[0]))
        self.wait(lambda: self.tint() is not None, 'he is shown')
        cut = list(self.cut)
        self.assertGreaterEqual(len(cut), 1)                        # (the fine network ran for the page)
        shown = page._person_tint[1]
        with patch.object(scene, 'analyze', side_effect=AssertionError('the scene model ran again')), \
                patch.object(scene, 'people', side_effect=AssertionError('the persons were found again')):
            self.click(self.place(page.make_button))
            self.settled()
            self.wait(lambda: w.display_ai_mattes.get(self.masks()[0].kind) is not None, 'the mask has its selection')
        self.assertEqual(self.cut, cut)                             # the fine network did not run again for the mask
        self.assertIs(w.display_ai_mattes[self.masks()[0].kind], shown)      # the tint of the page was the mask's own selection
        self.assertIs(renderer.ai_cache['_people'], people_select._cache_of(renderer.adjusted)['_people'])

    def test_the_page_of_a_person_shows_him_at_once_and_makes_his_mask(self):
        w, page = self.w, self.page
        self.open_with_people()
        self.click(self.place(page.people_row.buttons[1]))
        self.assertTrue(page.person_view.isVisibleTo(w) and not page.new_view.isVisibleTo(w))
        self.assertIs(page.person, page.people()[1])
        self.assertTrue(page.whole_box.isChecked() and page.whole_box.isVisibleTo(w))
        self.assertEqual([name for name, box in page.part_boxes.items() if box.isVisibleTo(w)], ['body_skin', 'hair', 'clothes'])
        self.assertTrue(page.all_box.isVisibleTo(w))
        self.wait(lambda: self.tint() is not None, 'he is shown on the photo')
        self.assertFalse(page.person_note.isVisibleTo(w) or page.person_wait.text())    # (the fine outline: nothing to say)
        left, right = self.tint()
        self.assertLess(left, .02)
        self.assertGreater(right, .3)
        box = self.canvas.grade_overlay
        colour = box.toImage().pixelColor(box.width() * 3 // 4, box.height() // 2)
        self.assertGreater(colour.red(), 200)                       # in the red of 顯示遮罩
        self.assertLess(max(colour.green(), colour.blue()), 60)
        self.assertEqual(self.masks(), ())                          # nothing is made by looking
        self.click(self.place(page.person_row.buttons[0]))          # the other person, from his page
        self.assertIs(page.person, page.people()[0])
        self.wait(lambda: self.tint() is not None and self.tint()[0] > .3, 'the other one is shown')
        self.assertLess(self.tint()[1], .02)
        self.click(self.place(page.make_button))                    # 建立
        self.settled()
        mask, = self.masks()
        self.assertEqual((mask.kind, mask.name, mask.feather, mask.exposure, mask.parts),
                         (KIND_A + 'whole', '', 0., 0., ()))
        self.assertTrue(page.adjust_view.isVisibleTo(w) and page.list_panel.isVisibleTo(w))
        row = page.list_panel.items[0]
        self.assertEqual(row.name.text(), '遮罩 1')
        self.assertEqual([item.text() for item in row.parts], ['人物 1 · 整個人'])
        self.assertEqual(page.part_title.text(), '人物 1 · 整個人')
        self.assertTrue(w.show_light_range.isChecked())
        self.wait(lambda: w.display_ai_mattes.get(mask.kind) is not None, 'the preview has his selection')
        self.pump()
        self.wait(lambda: self.tint() is not None and self.tint()[0] > .3, 'the mask is shown in red')
        self.assertLess(self.tint()[1], .02)
        self.assertEqual(w.light_status.text(), '')
        # The old list of 2.8 (out of sight, it says which mask is chosen) names it too, and so does its list of components.
        self.assertEqual(w.light_picker.item(0).text(), 'AI 人物 · 單人 1')
        self.assertEqual(w.light_parts.itemText(0), 'AI 人物 · 單人')
        # Its record: nothing but the kind is new; 3.2.0 leaves a mask of a kind it does not know out.
        data = self.record()
        self.assertEqual(list(data['optics']['masks'][0]), KEYS_320)
        self.assertEqual(data['optics']['masks'][0]['kind'], KIND_A + 'whole')
        self.assertEqual(data['features'], {'masks': 4})
        # His parts, ticked on the page, are one mask of those parts.
        self.click(self.place(page.list_panel.new_button))
        self.click(self.place(page.people_row.buttons[1]))
        for name in ('hair', 'clothes'):
            box = page.part_boxes[name]
            self.click(self.place(box, QPoint(9, box.height() // 2)))
        self.assertFalse(page.whole_box.isChecked())
        self.wait(lambda: page._person_tint is not None and page._person_tint[0][2] == ('hair', 'clothes'), 'his hair and clothes are shown')
        self.click(self.place(page.make_button))
        self.settled()
        self.assertEqual([mask.kind for mask in self.masks()], [KIND_A + 'whole', KIND_B + 'hair+clothes'])
        self.assertEqual([item.text() for item in page.list_panel.items[1].parts], ['人物 2 · 頭髮、衣服'])
        self.wait(lambda: w.display_ai_mattes.get(self.masks()[1].kind) is not None, 'the preview has the parts')
        self.pump()
        cover = w.display_ai_mattes[self.masks()[1].kind]
        h = cover.shape[0]
        self.assertLess(float(cover[int(.36 * h):int(.47 * h)].max()), .05)          # (not his skin)
        self.assertGreater(float(cover[int(.6 * h):int(.8 * h), cover.shape[1] * 5 // 8:cover.shape[1] * 7 // 8].mean()), .9)

    def test_a_line_while_the_first_selection_is_made_and_the_window_goes_on(self):
        w, page = self.w, self.page
        self.slow = threading.Event()                               # the fine network takes its time
        self.addCleanup(self.slow.set)
        self.open_with_people()
        self.click(self.place(page.people_row.buttons[0]))
        self.wait(lambda: bool(self.cut), 'the fine network is at work')
        self.assertTrue(page.person_wait.isVisibleTo(w))
        self.assertIn('正在選取', page.person_wait.text())
        waiting = page.person_wait.text()
        self.assertIsNone(self.tint())
        self.assertNotIn('MainThread', self.threads)                # not on the interface thread
        # Meanwhile the window answers: a part is ticked, the other person is looked at, the page is left and opened again.
        box = page.part_boxes['hair']
        self.click(self.place(box, QPoint(9, box.height() // 2)))
        self.assertEqual(page.chosen_parts(), ('hair',))
        self.assertEqual(page.person_wait.text(), waiting)
        self.click(self.place(page.cancel_button))
        self.assertTrue(page.new_view.isVisibleTo(w))
        self.click(self.place(page.people_row.buttons[1]))
        self.assertEqual(page.person_wait.text(), waiting)
        self.slow.set()
        self.wait(lambda: self.tint() is not None and self.tint()[1] > .3, 'he is shown when it is done')
        self.assertEqual(page.person_wait.text(), '')

    def test_a_selection_that_cannot_be_made_is_said(self):
        w, page = self.w, self.page
        self.open_with_people()
        with patch.object(mask_people, 'matte', side_effect=MemoryError('not enough memory')):
            self.click(self.place(page.people_row.buttons[0]))
            self.wait(lambda: '無法選取' in page.person_wait.text(), 'said')
        self.assertTrue(page.person_wait.isVisibleTo(w))
        self.assertIn('not enough memory', page.person_wait.text())
        self.assertIsNone(self.tint())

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
        self.assertTrue({'Person 1', 'Person 2', 'Everyone', 'Entire Person', 'Body Skin', 'Hair', 'Clothes', 'Select All',
                         'Cancel', 'Create'} <= texts)
        box = page.part_boxes['hair']
        self.click(self.place(box, QPoint(9, box.height() // 2)))
        self.click(self.place(page.make_button))
        self.settled()
        self.assertEqual(page.list_panel.items[0].name.text(), 'Mask 1')
        self.assertEqual([item.text() for item in page.list_panel.items[0].parts], ['Person 2 · Hair'])
        for language, words in (('zh-Hans', '人物 2 · 头发'), ('zh-Hant', '人物 2 · 頭髮')):
            w._select_language(language)
            self.pump()
            self.assertEqual([item.text() for item in page.list_panel.items[0].parts], [words])


class AsComponents(WithPeople):
    def menu(self, button, *path):
        actions = button.menu().actions()
        for step in path[:-1]:
            actions = next(item for item in actions if item.text() == step).menu().actions()
        return next(item for item in actions if item.text() == path[-1])

    def test_a_person_or_his_parts_are_added_and_subtracted(self):
        w, page = self.w, self.page
        self.open_with_people()
        self.click(self.place(page.kind_buttons['subject']))        # a mask of the subject
        self.settled()
        row = self.rows()[0]
        self.assertEqual([item.text() for item in row.subtract.menu().actions() if item.menu()], ['人物 1', '人物 2'])
        self.assertEqual([item.text() for item in self.menu(row.subtract, '人物 2', '整個人').parent().actions()],
                         ['整個人', '身體皮膚', '頭髮', '衣服'])
        self.menu(row.subtract, '人物 2', '整個人').trigger()     # 減去 the person at the right
        self.settled()
        mask, = self.masks()
        self.assertEqual([(part.kind, part.mode, part.feather) for part in mask.parts], [(KIND_B + 'whole', 'subtract', 0.)])
        self.assertEqual([item.text() for item in self.rows()[0].parts], ['AI 主體', '－ 人物 2 · 整個人'])
        self.assertEqual(w.light_parts.currentIndex(), 1)           # the new component is the chosen one
        self.menu(self.rows()[0].add, '人物 1', '頭髮').trigger()
        self.settled()
        self.assertEqual([(part.kind, part.mode) for part in self.masks()[0].parts],
                         [(KIND_B + 'whole', 'subtract'), (KIND_A + 'hair', 'add')])
        self.wait(lambda: all(w.display_ai_mattes.get(kind) is not None for kind in self.masks()[0].ai_kinds), 'selected')
        self.pump()
        self.wait(lambda: self.tint() is not None, 'shown')
        self.assertEqual(self.raised, [])
        # 相交於… of the row's menu offers them too.
        self.menu(self.rows()[0].more, '相交於…', '人物 1', '衣服').trigger()
        self.settled()
        self.assertEqual(self.masks()[0].parts[-1].mode, 'intersect')
        self.assertEqual(self.masks()[0].parts[-1].kind, KIND_A + 'clothes')
        self.type(Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.settled()
        self.assertEqual(len(self.masks()[0].parts), 2)             # one step of the history each


class Everybody(WithPeople):
    def test_everybody_is_one_mask_and_each_person_a_component_that_can_be_taken_out(self):
        w, page = self.w, self.page
        self.open_with_people()
        self.click(self.place(page.people_row.everyone))            # 所有人
        self.settled()
        mask, = self.masks()                                        # ONE mask
        self.assertEqual((mask.kind, mask.feather, mask.exposure, mask.name), (KIND_A + 'whole', 0., 0., ''))
        self.assertEqual([(part.kind, part.mode, part.feather) for part in mask.parts], [(KIND_B + 'whole', 'add', 0.)])
        self.assertEqual([item.text() for item in self.rows()[0].parts], ['人物 1 · 整個人', '＋ 人物 2 · 整個人'])
        self.assertTrue(w.show_light_range.isChecked())
        self.wait(lambda: all(w.display_ai_mattes.get(kind) is not None for kind in mask.ai_kinds), 'both are selected')
        self.pump()
        self.wait(lambda: self.tint() is not None and min(self.tint()) > .3, 'both are shown')
        # One of them is taken out afterwards: the second …
        self.click(self.place(self.rows()[0].parts[1]))
        self.assertTrue(w.remove_part_button.isEnabled())
        self.click(self.place(w.remove_part_button))
        self.settled()
        self.assertEqual((self.masks()[0].kind, self.masks()[0].parts), (KIND_A + 'whole', ()))
        self.type(Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.settled()
        self.assertEqual(len(self.masks()[0].parts), 1)
        # … or the first, whose place the next one takes.
        self.click(self.place(self.rows()[0].parts[0]))
        self.assertTrue(w.remove_part_button.isEnabled())
        self.click(self.place(w.remove_part_button))
        self.settled()
        self.assertEqual((self.masks()[0].kind, self.masks()[0].parts), (KIND_B + 'whole', ()))
        self.assertEqual([item.text() for item in self.rows()[0].parts], ['人物 2 · 整個人'])
        self.assertFalse(w.remove_part_button.isEnabled())          # (a mask is always of something)
        self.wait(lambda: self.tint() is not None and self.tint()[1] > .3 and self.tint()[0] < .02, 'only the second is shown')
        # What a mask does to the photo stays with it.
        self.assertEqual(page.without_own(replace(mask, exposure=.4, hue=.2)).exposure, .4)
        self.assertIsNone(page.without_own(LightMask('subject', (.5, .5), (.7, .5))))
        self.assertIsNone(page.without_own(replace(mask, parts=(replace(mask.parts[0], mode='subtract'),))))

    def test_nobody_found_offers_no_everybody(self):
        page = self.page
        with patch.object(scene, 'people', lambda image, weights=None: []), patch.object(people_select, 'FINDERS', (('scene', people_select.by_scene),)):
            self.open()
            self.wait(lambda: isinstance(page.people(), tuple), 'looked for')
            self.pump()
        self.assertEqual(page.people(), ())
        self.assertFalse(page.people_row.isVisibleTo(self.w))
        page.make_everybody()
        self.assertEqual(self.masks(), ())


class Coarser(WithPeople):
    """Without the fine subject network (not installed, or the Lite quality): the page works, and says so."""
    fine = False

    def test_the_page_says_the_outline_is_coarser_and_where_the_fine_one_comes_from(self):
        w, page = self.w, self.page
        self.open_with_people()
        self.assertEqual(len(page.people()), 2)
        self.click(self.place(page.people_row.buttons[0]))
        self.assertTrue(page.person_note.isVisibleTo(w))
        self.assertEqual(page.person_note.text(), mask_people.COARSE)
        self.assertIn('模型庫', page.person_note.text())
        self.assertIn('BiRefNet Lite', page.person_note.text())
        self.wait(lambda: self.tint() is not None, 'he is shown all the same')
        self.assertGreater(self.tint()[0], .3)
        self.assertLess(self.tint()[1], .02)
        self.assertEqual(self.cut, [])
        self.click(self.place(page.make_button))
        self.settled()
        self.assertEqual(self.masks()[0].kind, KIND_A + 'whole')
        self.wait(lambda: w.display_ai_mattes.get(self.masks()[0].kind) is not None, 'the mask has its selection')
        w._select_language('en')
        self.addCleanup(w._select_language, 'zh-Hant')
        self.click(self.place(page.list_panel.new_button))
        self.click(self.place(page.people_row.buttons[0]))
        self.assertIn('Model Library', page.person_note.text())
        self.assertIsNone(HAN.search(page.person_note.text()))


class Plain(WithPeople):
    """Without the scene model: the persons are told apart as 3.2 did (here: as given), and the page says so."""
    scene_model, fine = False, False

    def test_the_page_is_usable_without_the_scene_model(self):
        w, page = self.w, self.page
        self.open_with_people()
        self.assertEqual(len(page.people()), 2)
        self.assertEqual(people_select._cache_of(mask_people.frame_of(w, w.current)[0])['_people'].finder, 'pose')
        self.click(self.place(page.people_row.buttons[1]))
        self.assertEqual(page.person_note.text(), mask_people.PLAIN)
        self.assertTrue(page.person_note.isVisibleTo(w))
        self.assertIn('模型庫', page.person_note.text())
        self.wait(lambda: self.tint() is not None, 'he is shown')
        self.assertGreater(self.tint()[1], .3)
        self.click(self.place(page.make_button))
        self.settled()
        self.wait(lambda: w.display_ai_mattes.get(self.masks()[0].kind) is not None, 'the mask has its selection')
        self.assertEqual(self.raised, [])


class WithParts(Page):
    PEOPLE = True

    """As the page is once the parts of a person are known: a stand-in for what answers `mask_people`."""

    def setUp(self):
        super().setUp()
        self.asked = []
        some = np.zeros((60, 100), np.float32)

        picture = np.full((mask_people.PICTURE, mask_people.PICTURE, 3), 120, np.uint8)
        found = (people_select.Person((.25, .5), (.1, .1, .4, .9), None, picture=picture, parts=('face_skin', 'hair', 'clothes')),
                 people_select.Person((.75, .5), (.6, .1, .9, .9), None, picture=picture, parts=('hair',)))

        def persons(image, analysis=None, known=None):
            return analysis, found

        def matte(image, analysis, person, parts=(), known=None):
            self.asked.append((found.index(person), parts))
            cover = some.copy()
            cover[:, :50] = 1. if not parts else len(parts) / 4
            return cover

        def mask_for(person, parts=()):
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
        self.assertTrue(page.all_box.isVisibleTo(w) and page.whole_box.isEnabled())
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
