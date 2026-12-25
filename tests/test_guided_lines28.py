"""Studio 2.8 (2026-12-24): the lines of Guided Upright can be moved and removed one at a time.

Until now a drag drew a line and the lines could only be cleared all at once (Reset Geometry, Upright Off). Now:
an end of a line can be taken hold of and moved; a click on a line selects it (the line just drawn is selected),
and Delete or Backspace removes the selected line; a right-click on a line removes it at once. While the lines are
being drawn, Delete and Backspace never delete the photo (they are the window's keys for that). Every change puts
what the remaining lines say on the sliders (`upright.from_guides`; fewer than two lines say nothing: 0) and is
one step of the history.
"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QPoint, QPointF, QSettings, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import upright  # noqa: E402
from tone_relay.geometry import Geometry  # noqa: E402

# Lines along things that lean (fractions of the frame): two that should be vertical, one more, one horizontal.
LEFT, RIGHT, MIDDLE, FLOOR = (((.20, .20), (.185, .80)), ((.80, .20), (.82, .80)), ((.50, .15), (.505, .85)),
                              ((.15, .90), (.85, .885)))
LEFT_BUTTON, NO_KEY = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def wait(self, predicate, message, seconds=120):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def setUp(self):
        import tone_relay.desktop as desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.w = w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                        data_dir=folder.name)
        self.messages = []
        w._alert = lambda title, error: self.fail(f'{title}: {error}')
        message = w._message
        w._message = lambda text, *rest: (self.messages.append(text), message(text, *rest))[1]
        w.resize(1300, 850)
        w.show()
        self.addCleanup(self.close_window)
        Image.fromarray(np.random.default_rng(2).integers(40, 200, (800, 1200, 3), dtype=np.uint8)).save(self.folder / 'p.png')
        w.add_files([str(self.folder / 'p.png')])
        self.wait(lambda: (w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                           and not w.preview_running and w.last_preview == w.preview_revision), 'settled preview')
        self.shot, self.canvas = w.current, w.canvas
        w.key_actions['crop'].trigger()
        self.app.processEvents()
        w.guided_button.click()
        self.assertTrue(self.canvas.guide_draw)

    def close_window(self):
        w = self.w
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def place(self, point):
        """The widget position at which a position of the frame is drawn now (through the geometry)."""
        spot = self.canvas._guide_pos(point)
        return QPoint(round(spot.x()), round(spot.y()))

    def drag(self, start, end):
        """Press at a widget position, move, let go at another."""
        canvas = self.canvas
        QTest.mousePress(canvas, LEFT_BUTTON, NO_KEY, start)
        QTest.mouseMove(canvas, (start + end) / 2)
        QTest.mouseMove(canvas, end)
        QTest.mouseRelease(canvas, LEFT_BUTTON, NO_KEY, end)
        self.app.processEvents()

    def draw(self, *lines):
        for line in lines:
            self.drag(self.place(line[0]), self.place(line[1]))

    def sliders(self, guides):
        found = upright.from_guides(guides, 1200, 800) if len(guides) >= 2 else None
        return {name: (found or {}).get(name, 0.) for name in ('angle', 'vertical', 'horizontal', 'rotate')}

    def assert_follows(self, count):
        """The photo has `count` lines and its sliders say what those lines say."""
        g = self.shot.geometry
        self.assertEqual(len(g.guides), count)
        self.assertEqual({name: getattr(g, name) for name in ('angle', 'vertical', 'horizontal', 'rotate')},
                         self.sliders(g.guides))
        self.assertEqual(g.upright, 'guided' if count else 'off')
        self.assertEqual(self.canvas.guides, g.guides)
        self.assertEqual(self.w.geometry_knobs['vertical'].value, round(g.vertical))

    def assert_line(self, line, wanted, pixels=2.5):
        for (x, y), (wx, wy) in zip(line, wanted):
            self.assertAlmostEqual(x * 1200, wx * 1200, delta=pixels * 1200 / self.canvas.photo_rect().width())
            self.assertAlmostEqual(y * 800, wy * 800, delta=pixels * 800 / self.canvas.photo_rect().height())

    def test_an_end_of_a_line_is_moved_and_the_sliders_follow(self):
        w, shot, canvas = self.w, self.shot, self.canvas
        self.draw(LEFT, RIGHT)
        self.assert_follows(2)
        before = shot.geometry
        self.assertNotEqual(before.vertical, 0.)
        self.assertFalse(canvas.geometry.plain)                     # the lines are drawn (and hit) through it
        self.assertEqual(canvas.guide_selected, 1)                  # the line drawn last
        steps = len(w.undo_history)
        first, second = before.guides
        target = (.17, .78)                                         # the lower end of the first line goes here
        self.drag(self.place(first[1]), self.place(target))
        g = shot.geometry
        self.assert_follows(2)
        self.assert_line(g.guides[0], (first[0], target))
        self.assertEqual(g.guides[0][0], first[0])                  # the other end did not move at all,
        self.assertEqual(g.guides[1], second)                       # nor the other line
        self.assertNotEqual(g.vertical, before.vertical)
        self.assertEqual(len(w.undo_history), steps + 1)            # one step
        self.assertEqual(w.undo_history[-1].title, '移動引導線')
        self.assertEqual(canvas.guide_selected, 0)
        self.assertIsNone(canvas.guide_grab)
        # The upper end too, held a few pixels beside it.
        moved = g.guides[0]
        self.drag(self.place(moved[0]) + QPoint(7, -6), self.place((.21, .12)))
        self.assert_follows(2)
        self.assert_line(shot.geometry.guides[0], ((.21, .12), moved[1]), pixels=12)
        self.assertEqual(shot.geometry.guides[0][1], moved[1])
        w._undo()
        w._undo()
        self.assertEqual(shot.geometry, before)
        self.wait(lambda: canvas.guide_draw and canvas.crop_edit is not None, 'still drawing lines after undo')
        self.assertEqual(canvas.guides, before.guides)

    def test_an_end_pulled_onto_the_other_end_leaves_the_line_as_it_was(self):
        w, shot = self.w, self.shot
        self.draw(LEFT, RIGHT)
        before, steps = shot.geometry, len(w.undo_history)
        first = before.guides[0]
        self.drag(self.place(first[1]), self.place(first[0]) + QPoint(3, 3))
        self.assertEqual((shot.geometry, len(w.undo_history)), (before, steps))
        self.assertIsNone(self.canvas.guide_line)

    def test_a_click_selects_a_line_and_delete_removes_it_and_never_the_photo(self):
        w, shot, canvas = self.w, self.shot, self.canvas
        self.draw(LEFT, RIGHT, MIDDLE)
        self.assert_follows(3)
        left, right, middle = shot.geometry.guides
        steps = len(w.undo_history)
        with patch.object(w, '_delete_photos', side_effect=AssertionError('the photo')):
            # A click on the line between its ends selects it and changes nothing.
            along = QPointF(self.place(right[0]) + self.place(right[1])) / 2
            QTest.mouseClick(canvas, LEFT_BUTTON, NO_KEY, along.toPoint())
            self.assertEqual((canvas.guide_selected, len(w.undo_history), shot.geometry.guides), (1, steps, (left, right, middle)))
            QTest.keyClick(canvas, Qt.Key.Key_Delete)
            self.app.processEvents()
            self.assert_follows(2)
            self.assertEqual(shot.geometry.guides, (left, middle))
            self.assertEqual((len(w.undo_history), w.undo_history[-1].title), (steps + 1, '移除引導線'))
            self.assertIsNone(canvas.guide_selected)
            # Nothing selected: the key does nothing (and says how), whether the canvas or a panel has the focus.
            QTest.keyClick(canvas, Qt.Key.Key_Backspace)
            w.key_actions['delete'].trigger()
            self.app.processEvents()
            self.assertEqual(len(shot.geometry.guides), 2)
            self.assertTrue(any('引導線' in text for text in self.messages))
            # The window's action (focus in a panel) removes the selected line as well.
            QTest.mouseClick(canvas, LEFT_BUTTON, NO_KEY, (QPointF(self.place(left[0]) + self.place(left[1])) / 2).toPoint())
            self.assertEqual(canvas.guide_selected, 0)
            w.key_actions['delete'].trigger()
            self.app.processEvents()
            self.assert_follows(1)                                  # one line says nothing: the sliders are at 0
            self.assertEqual(shot.geometry.guides, (middle,))
            self.assertEqual((shot.geometry.vertical, shot.geometry.rotate), (0., 0.))
            QTest.mouseClick(canvas, LEFT_BUTTON, NO_KEY, (QPointF(self.place(middle[0]) + self.place(middle[1])) / 2).toPoint())
            QTest.keyClick(canvas, Qt.Key.Key_Backspace)
            self.app.processEvents()
            self.assert_follows(0)
            self.assertEqual(shot.geometry, Geometry())
            self.assertTrue(canvas.guide_draw)                      # still drawing lines
        self.assertEqual(len(w.photos), 1)
        # Taken back one at a time.
        w._undo()
        self.assertEqual(shot.geometry.guides, (middle,))
        w._undo()
        self.assertEqual(shot.geometry.guides, (left, middle))
        self.assertNotEqual(shot.geometry.vertical, 0.)
        self.wait(lambda: canvas.guide_draw and canvas.crop_edit is not None, 'still drawing lines after undo')
        # Outside Guided Upright the key is the photo's again.
        w.guided_button.click()
        self.assertFalse(canvas.guide_draw)
        with patch.object(w, '_delete_photos') as delete:
            w.key_actions['delete'].trigger()
        delete.assert_called_once_with()

    def test_a_right_click_on_a_line_removes_it(self):
        w, shot, canvas = self.w, self.shot, self.canvas
        self.draw(LEFT, RIGHT, FLOOR)
        left, right, floor = shot.geometry.guides
        steps = len(w.undo_history)
        QTest.mouseClick(canvas, Qt.MouseButton.RightButton, NO_KEY, self.place((.5, .5)))      # beside every line
        self.assertEqual((len(shot.geometry.guides), len(w.undo_history)), (3, steps))
        QTest.mouseClick(canvas, Qt.MouseButton.RightButton, NO_KEY, self.place(floor[0]) + QPoint(4, -3))  # at an end
        self.app.processEvents()
        self.assert_follows(2)
        self.assertEqual(shot.geometry.guides, (left, right))
        QTest.mouseClick(canvas, Qt.MouseButton.RightButton, NO_KEY,
                         (QPointF(self.place(left[0]) + self.place(left[1])) / 2).toPoint())                # on the line
        self.app.processEvents()
        self.assert_follows(1)
        self.assertEqual((shot.geometry.guides, len(w.undo_history)), ((right,), steps + 2))

    def test_an_end_is_easy_to_hit_and_a_press_elsewhere_still_draws(self):
        shot, canvas = self.shot, self.canvas
        self.draw(LEFT, RIGHT)
        left, right = shot.geometry.guides
        end = QPointF(self.place(left[1]))
        self.assertEqual(canvas.guide_at(end), (0, 1))
        self.assertEqual(canvas.guide_at(end + QPointF(8, 8)), (0, 1))          # within 12 px of the end
        self.assertEqual(canvas.guide_at(QPointF(self.place(right[0])) + QPointF(-10, 0)), (1, 0))
        middle = (QPointF(self.place(left[0])) + end) / 2
        self.assertEqual(canvas.guide_at(middle + QPointF(4, 0)), (0, None))    # on the line: selects
        self.assertIsNone(canvas.guide_at(middle + QPointF(30, 0)))
        self.assertIsNone(canvas.guide_at(end + QPointF(0, 30)))
        # A press away from every line draws a new one, as before.
        self.draw(MIDDLE)
        self.assert_follows(3)
        self.assertEqual(canvas.guide_selected, 2)
        # It is painted with the selected line and its handles (no error on the way).
        self.assertFalse(canvas.grab().isNull())
        # Leaving Guided Upright forgets the selection.
        self.w.guided_button.click()
        self.assertEqual((canvas.guide_draw, canvas.guide_selected), (False, None))
        self.assertFalse(canvas.remove_guide(0))                    # nothing is removed outside it

    def test_what_it_says_is_there_in_the_other_languages(self):
        from tone_relay import i18n
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        note = self.w.guided_note.text()
        self.assertIn('Delete', note)
        for language in ('en', 'zh-Hans'):
            i18n.set_language(language)
            for text in (note, '移動引導線', '移除引導線', '先點選一條引導線，再按 Delete 移除。', '復原「移除引導線」'):
                self.assertNotEqual(i18n.tr(text), text, (language, text))


if __name__ == '__main__':
    unittest.main()
