"""3.1: the two panels that put lights on a photo (多光源 on the page 光學, 創意光束 on its own) and the new controls of Creative
Rays, in a real window. No model runs: the depth and the subject are stand-ins."""
from dataclasses import replace
import os
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
from PySide6.QtCore import QPoint, Qt

import test_edit_qa28 as qa
from test_relight2_wiring31 import LAMP, NEW, OLD, Models
from tone_relay import creative_rays as R
from tone_relay.geometry import Geometry, unit_matrix
from tone_relay.i18n import set_language, tr
from tone_relay.imaging import Optics
from tone_relay.light_gizmo import Shown
from tone_relay.model_store import DEPTH_Q4


def stage(**fields):
    return R.set_light(R.new_edit('stage'), 0, **{**dict(x=.3, y=.4, direction=60.), **fields})


class ShownNumbers(unittest.TestCase):
    def test_they_are_the_places_the_geometry_draws(self):
        for turns in range(4):
            for flip in (False, True):
                shown, m = Shown(turns, flip), unit_matrix(Geometry(turns=turns, flip=flip), 300, 200)
                size = np.array([300., 200.]) if turns % 2 == 0 else np.array([200., 300.])
                for x, y, angle in ((.38, .3, 20.), (-1., 2., 359.), (.5, .1, 270.)):
                    with self.subTest(turns=turns, flip=flip, at=(x, y)):
                        place = m @ (x, y, 1.)
                        np.testing.assert_allclose(shown.point(x, y), place[:2], atol=1e-9)
                        ahead = m @ (x + np.cos(np.radians(angle)) / 300, y + np.sin(np.radians(angle)) / 200, 1.)
                        dx, dy = (ahead - place)[:2] * size
                        off = np.degrees(np.arctan2(dy, dx)) - shown.angle(angle)
                        self.assertLess(abs((off + 180) % 360 - 180), 1e-6)
                        self.assertEqual(shown.stored_point(*shown.point(x, y)), (x, y))
                        self.assertAlmostEqual(shown.stored_angle(shown.angle(angle)), angle, places=9)

    def test_on_a_photo_that_is_not_turned_the_value_is_stored_as_it_is(self):
        self.assertEqual(Shown().moved(LAMP, 'x', .123456789), {'x': .123456789})
        self.assertEqual(Shown().moved(LAMP, 'azimuth', 400.), {'azimuth': 400.})
        self.assertEqual(Shown(1, True).moved(LAMP, 'strength', .5), {'strength': .5})


class TwoPanels(qa.Driven):
    def setUp(self):
        self.models = Models(self)
        super().setUp()
        active = self.w.models.active
        self.w.models.active = lambda family: DEPTH_Q4 if family == 'depth' else active(family)
        self.w.models_checked = True
        self.w._sync()
        self.lamps, self.rays, self.gizmo = self.w.studio_controls, self.w.rays_panel, self.canvas.light_gizmo

    def set(self, optics=None, **more):
        if optics is not None:
            more['optics'] = optics
        self.w._change_photo('set', **more)
        self.w._sync()
        self.w._queue_preview()
        self.settled()

    def shown(self):
        """Whose handles are on the photo: (those of the lamps, those of the rays)."""
        self.pump()
        return bool(self.gizmo.handles()), self.rays._active()

    def test_only_the_open_panel_has_handles_on_the_photo(self):
        """Both lights at the same place: a press there moves the one whose page is open."""
        self.set(replace(NEW, studio_lights=(replace(LAMP, x=.3, y=.4),), rays=stage()))
        for tool, seen in (('lamps', (True, False)), ('rays', (False, True)), ('optical', (True, False)), ('lens', (False, False))):
            self.w._open_tool(tool)
            self.assertEqual(self.shown(), seen, tool)
        for tool, moved in (('lamps', '拖曳光源'), ('rays', '移動光源')):
            self.w._open_tool(tool)
            before = self.w.current.optics
            self.press(self.on_photo(.3, .4))
            self.move(self.pointer + QPoint(20, 12))
            self.move(self.pointer + QPoint(20, 12))
            self.release()
            after = self.w.current.optics
            self.assertEqual((before.studio_lights != after.studio_lights, before.rays != after.rays),
                             (tool == 'lamps', tool == 'rays'))
            self.assertEqual(self.w.undo_history[-1].title, moved)
            self.w._undo()
            self.assertEqual(self.w.current.optics, before)
            self.settled()

    def test_put_away_with_its_panel_the_photo_is_seen_without_handles(self):
        self.set(replace(NEW, rays=stage()))
        self.w._open_tool('lamps')
        self.w.lamp_fold.set_expanded(False)
        self.assertEqual(self.shown(), (False, False))
        self.w.lamp_fold.set_expanded(True)
        self.assertEqual(self.shown(), (True, False))
        self.type(Qt.Key.Key_F8)
        self.assertEqual(self.shown(), (False, False))
        self.type(Qt.Key.Key_F8)
        self.w._open_tool('rays')
        for button, seen in ((0, False), (1, True), (2, True)):         # original, compare, edited
            self.w.modes.button(button).click()
            self.assertEqual(self.shown(), (False, seen))
        self.canvas.pick_color = 'neutral'                              # (a press picks a colour now)
        self.assertEqual(self.shown(), (False, False))
        self.canvas.pick_color = False

    def test_esc_takes_back_a_light_that_is_held(self):
        self.set(Optics(rays=stage()))
        self.w._open_tool('rays')
        before, steps = self.w.current.optics, len(self.w.undo_history)
        self.press(self.on_photo(.3, .4))
        self.move(self.pointer + QPoint(50, 20))
        self.assertNotEqual(self.w.current.optics, before)
        self.type(Qt.Key.Key_Escape)
        self.assertEqual(self.w.current.optics, before)
        self.move(self.pointer + QPoint(40, 0))
        self.release()
        self.assertEqual((self.w.current.optics, len(self.w.undo_history)), (before, steps))
        self.assertAlmostEqual(self.rays.knobs['x'].value / 100, .3)

    def test_the_numbers_follow_a_turned_photo(self):
        lamp = replace(LAMP, x=.2, y=.3, azimuth=180., kind='directional')
        self.set(replace(NEW, studio_lights=(lamp,), rays=stage()))
        knobs = self.lamps.light_knobs

        def numbers():
            return ([knobs[key][0].value for key in ('x', 'y', 'azimuth')],
                    [self.rays.knobs[key].value for key in ('x', 'y', 'direction')])
        self.assertEqual(numbers(), ([20, 30, 180], [30, 40, 60]))
        self.w._open_tool('crop')
        self.w._turn_photo(1)                                 # to the right; the page of the lamps is not open
        self.assertEqual(numbers(), ([70, 20, 270], [60, 30, 150]))
        self.w._open_tool('rays')
        self.rays.knobs['x'].slider.setValue(55)
        light = self.w.current.optics.rays.parsed().lights[0]
        self.assertEqual((light.x, light.y, light.direction), (.3, .45, 60.))
        self.rays.knobs['direction'].slider.setValue(90)        # down, as it is seen
        self.assertEqual(self.w.current.optics.rays.parsed().lights[0].direction, 0.)
        self.w._open_tool('lamps')
        knobs['y'][0].slider.setValue(35)
        knobs['azimuth'][0].slider.setValue(0)                  # from the right, as it is seen
        lamp = self.w.current.optics.studio_lights[0]
        self.assertEqual((lamp.x, lamp.y, lamp.azimuth), (.35, .3, 270.))
        self.assertEqual(numbers(), ([70, 35, 0], [55, 30, 90]))
        self.w._undo()
        self.w._undo()
        self.assertEqual(numbers()[0], [70, 20, 270])

    def test_new_lights_on_a_turned_photo_stand_where_they_are_seen(self):
        self.set(geometry=Geometry(turns=1, flip=True))
        self.w._open_tool('rays')
        self.rays.apply.click()
        self.assertEqual([self.rays.knobs[key].value for key in ('x', 'y', 'direction')], [10, 20, 30])
        self.assertEqual([self.rays.knobs[key].default for key in ('x', 'y', 'direction')], [10, 20, 30])
        self.rays.add_button.click()
        self.assertEqual([self.rays.knobs[key].value for key in ('x', 'y', 'direction')], [30, 20, 30])
        self.w._open_tool('lamps')
        self.lamps.add_light.click()
        self.assertEqual([self.lamps.light_knobs[key][0].value for key in ('x', 'y')], [38, 30])
        self.settled()

    def test_a_lamp_added_right_after_the_start_has_its_depth(self):
        """The models are checked 5 s after the start; until then a new lamp lost its relief and its shadow for good."""
        w = self.w
        w.models_checked = False
        w._sync()
        self.assertFalse(self.lamps.depth_available)
        w._open_tool('lamps')
        self.click(self.place(self.lamps.add_light))
        self.assertTrue(w.current.optics.studio_lights[0].use_depth)
        w._sync()
        self.assertTrue(self.gizmo.handles() and self.lamps.light_depth.isEnabled())
        self.settled()
        w.models.active = lambda family: None                   # and where there is none, it is a flat lamp
        w.depth_asked = False
        self.show(1)
        self.click(self.place(self.lamps.add_light))
        self.assertFalse(w.current.optics.studio_lights[0].use_depth)
        self.assertTrue(self.gizmo.handles() and w.lamp_model_hint.isVisible())

    def test_the_section_is_reset_in_one_step(self):
        plain = self.w.current.optics
        for optics in (NEW, OLD):
            self.set(replace(optics, bloom=.3))
            self.w._open_tool('lamps')
            steps = len(self.w.undo_history)
            self.click(self.place(self.w.lamp_fold.reset_button))
            self.assertEqual(self.w.current.optics, replace(plain, bloom=.3))
            self.assertEqual(len(self.w.undo_history), steps + 1)
            self.click(self.place(self.w.lamp_fold.reset_button))       # nothing left: no empty step
            self.assertEqual(len(self.w.undo_history), steps + 1)
            self.w._undo()
            self.assertEqual(self.w.current.optics, replace(optics, bloom=.3))
        self.addCleanup(set_language, 'zh-Hant')
        for code, name in (('en', 'Reset Multiple Lights'), ('zh-Hans', '重设多光源')):
            set_language(code)
            self.assertEqual(tr('重設多光源'), name)


if __name__ == '__main__':
    unittest.main()
