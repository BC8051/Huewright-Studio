"""3.1: the two panels that put lights on a photo (多光源 on the page 光學, 創意光束 on its own) and the new controls of Creative
Rays, in a real window. No model runs: the depth and the subject are stand-ins."""
from dataclasses import replace
import json
import os
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, Qt

import test_edit_qa28 as qa
from test_relight2_wiring31 import LAMP, NEW, OLD, Models
from tone_relay import bright_spots, creative_rays as R
from tone_relay.creative_rays.core import light8, params8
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


def room(h=480, w=720, seed=3):
    """A dim room: a window with bars at the upper left, a red lamp at the right, dark posts. 16 bit sRGB."""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[:h, :w].astype(np.float32)
    img = np.stack([52 + 20 * np.sin(x / 90), 48 + 16 * np.cos(y / 70), 44 + 12 * np.sin((x + y) / 150)], -1)
    for post in range(280, w, 130):
        img[:, post:post + 14] *= .4
    img[60:200, 100:220] = 250
    img[60:200, 156:163] = 60                               # the bars between the panes
    img[126:131, 100:220] = 60
    img[(x - 610) ** 2 + (y - 120) ** 2 < 16 ** 2] = (255, 30, 20)
    return (np.clip(img + rng.normal(0, 1.5, img.shape), 0, 255) * 257).astype(np.uint16)


ROOM = room()
FAR = np.zeros(ROOM.shape[:2], np.float32)
HIKER = FAR.copy()
HIKER[330:372, 420:434] = 1.                                # .17 % of the picture


def render(scene, subject=FAR, image=ROOM, quality='preview'):
    return light8.Engine8().render(image, scene, light8.Aux8(depth=FAR, subject=subject), quality, 'rgb16')['image']


def added(scene, subject=FAR, where=None):
    """Mean light the scene adds, linear; `where`: only there."""
    light = (light8.to_linear(render(scene, subject, quality='drag')) - light8.to_linear(ROOM)).mean(-1)
    return float(light.mean() if where is None else light[where].mean())


class SmallSubjects(unittest.TestCase):
    """`Scene.subject_rule`: 1 is the rule of P8 (a matte below 2 % of the picture is dropped), 2 what new rays get."""

    def scene(self, rule, mode='smoke', **fields):
        return R.default_scene(mode).with_light(0, **{**dict(x=.75, y=.3), **fields}).with_(subject_rule=rule)

    def test_a_person_far_away_gets_less_light_than_what_is_around(self):
        on = HIKER > .5
        near = np.zeros_like(on)
        near[322:380, 405:449] = True
        near &= ~on
        for mode in ('smoke', 'backlight', 'stage'):
            fields = dict(direction=130., spread=60.) if mode == 'stage' else {}
            one, two = (added(self.scene(rule, mode, **fields), HIKER, on) / added(self.scene(rule, mode, **fields), HIKER, near)
                        for rule in (1, 2))
            self.assertGreater(one, .7, mode)
            self.assertLess(two, .6 * one, mode)

    def test_what_is_no_subject_leaves_no_hole_in_the_light(self):
        faint, speck, lamp = HIKER * .6, FAR.copy(), FAR.copy()
        speck[200:206, 400:406] = 1.                        # .01 %
        lamp[104:137, 594:627] = 1.                         # the letters of a sign are found as a subject too
        shining = ROOM.copy()
        shining[104:137, 594:627] = 64000
        for name, matte, image in (('nothing', FAR, ROOM), ('faint', faint, ROOM), ('speck', speck, ROOM), ('sign', lamp, shining)):
            with self.subTest(name):
                np.testing.assert_array_equal(render(self.scene(2), matte, image), render(self.scene(1), matte, image))

    def test_a_subject_of_more_than_2_percent_as_before(self):
        person = FAR.copy()
        person[200:460, 420:500] = 1.
        np.testing.assert_array_equal(render(self.scene(2), person), render(self.scene(1), person))

    def test_a_window_found_as_the_subject_does_not_block_its_own_light(self):
        window = FAR.copy()
        window[56:204, 96:224] = 1.
        scene = [self.scene(rule, 'window', x=.22, y=.27) for rule in (1, 2)]
        beam = np.s_[180:240, 235:330]
        plain = added(scene[1], FAR, beam)
        self.assertLess(added(scene[0], window, beam), .7 * plain)      # (what is left comes from the lamp)
        self.assertLess(abs(added(scene[1], window, beam) - plain), .1 * plain)

    def test_the_same_parts_at_every_quality_and_a_smooth_start(self):
        lin = light8.to_linear(ROOM)
        keep = []
        for long_ in (512, 720):
            keep.append(light8._inputs(ROOM, light8.Aux8(subject=HIKER), long_, 2)['keep'].max())
        self.assertLess(abs(keep[0] - keep[1]), .02)
        steps = []
        for side in range(4, 26, 2):                        # it fades in: no size at which a person appears at once
            matte = FAR.copy()
            matte[300:300 + side, 400:400 + side] = 1.
            part = light8.subject_parts(matte, lin)
            steps.append(0. if part is None else float(part.max()))
        self.assertEqual(steps[0], 0.)
        self.assertGreater(steps[-1], .6)
        self.assertTrue(all(b >= a - .03 for a, b in zip(steps, steps[1:])), steps)

    def test_new_rays_have_it_and_a_released_version_can_still_read_them(self):
        for mode in R.MODES:
            edit = R.new_edit(mode)
            self.assertEqual(edit.parsed().subject_rule, 2)
            self.assertEqual(R.decode_rays(R.encode_rays(edit)), edit)
            # What 3.0.1 does with a record: json, then `raw.get('scene', raw)`; it refuses a field it does not know.
            raw = json.loads(edit.scene)
            self.assertEqual(json.dumps(raw['scene'], sort_keys=True, separators=(',', ':')), R.default_scene(mode).to_json())
        old = R.default_scene('stage').to_json()
        self.assertNotIn('more', json.loads(old))
        self.assertEqual(R.decode_rays({'enabled': True, 'scene': old}).parsed().subject_rule, 1)
        for damaged in ('x', [], {'subject_rule': 7, 'lights': 3}, {'lights': [{'auto_surface': 'x'}]}, {'lights': [3]}):
            text = json.dumps({'scene': json.loads(old), 'more': damaged})
            rays = R.decode_rays({'enabled': True, 'scene': text})
            self.assertTrue(rays == R.RaysEdit() or rays.parsed().with_(subject_rule=1).to_json() == old, damaged)
        later = json.dumps({'scene': json.loads(old), 'more': {'subject_rule': 2, 'mist': 1, 'lights': [{'depth': 3}]}})
        self.assertEqual(R.decode_rays({'enabled': True, 'scene': later}).parsed().subject_rule, 2)


class SlidersThatAct(unittest.TestCase):
    NEW = {'density_var': (0., .35, .7, 1.), 'surface': (0., .7, 1.4, 2.), 'threshold': (.4, .6, .9, 1.)}

    def frozen(self, light, key):
        return {light8.FROZEN[key]: getattr(light, key)}

    def test_the_automatic_strength_does_not_take_back_what_they_do(self):
        for mode in ('window', 'backlight', 'smoke', 'ambient', 'stage'):
            for look in R.LOOKS:
                scene = R.default_scene(mode, look).with_light(0, x=.22, y=.27)
                light = scene.lights[0]
                for key in ('surface', 'threshold'):
                    if key in R.idle_controls(light):
                        continue
                    with self.subTest(mode=mode, look=look, slider=key):
                        lights = [added(scene.with_light(0, **{key: value}, **self.frozen(light, key))) for value in self.NEW[key]]
                        order = lights if key == 'surface' else lights[::-1]
                        self.assertTrue(all(a < b * 1.001 for a, b in zip(order, order[1:])), lights)
                        self.assertGreater(order[-1], order[0] * 1.01)
                with self.subTest(mode=mode, look=look, slider='density_var'):
                    kept = [added(scene.with_light(0, density_var=value, **self.frozen(light, 'density_var')))
                            for value in self.NEW['density_var']]
                    self.assertLess(max(kept) / min(kept), 1.7)     # more uneven, not darker (it was up to 5)
                    self.assertFalse(np.array_equal(render(scene.with_light(0, density_var=0., **self.frozen(light, 'density_var'))),
                                                    render(scene.with_light(0, density_var=1., **self.frozen(light, 'density_var')))))

    def test_moving_one_makes_no_jump_and_the_record_stays_that_of_3_0_1_until_then(self):
        scene = R.default_scene('smoke').with_light(0, x=.3, y=.3)
        light = scene.lights[0]
        for before in ({}, dict(density=2.5, haze=3., auto_density=light.density, auto_haze=light.haze)):
            start = scene.with_light(0, **before)
            shown = render(start)
            for key in self.NEW:
                moved = start.with_light(0, **self.frozen(light, key))          # held, and not moved yet
                np.testing.assert_array_equal(render(moved), shown, key)
        self.assertEqual(set(light8.FROZEN.values()) - {'auto_density', 'auto_haze'}, set(params8.MORE_LIGHT) - {'beam_rule'})
        self.assertNotIn('auto_surface', scene.to_json())

    def test_the_strength_does_not_depend_on_the_order_of_the_edits(self):
        scene = R.default_scene('smoke').with_light(0, x=.3, y=.3)
        light, engine = scene.lights[0], light8.Engine8()
        aux = light8.Aux8(depth=FAR, subject=FAR)
        for value in (.5, 1., .9):
            last = engine.field(ROOM, scene.with_light(0, threshold=value, **self.frozen(light, 'threshold')), aux, 'preview')
        fresh = light8.Engine8().field(ROOM, scene.with_light(0, threshold=.9, **self.frozen(light, 'threshold')), aux, 'preview')
        np.testing.assert_array_equal(last.K, fresh.K)

    def test_what_is_hidden_changes_nothing_and_what_is_shown_does(self):
        ends = dict(source_size=(0., .5), threshold=(.4, 1.), beam_count=(0, 96), beam_width=(0., 1.), direction=(-170., 100.))
        for mode in R.MODES:
            for look in R.LOOKS:
                for x in (.22, -.15) if mode == 'window' else (.22,):       # beside the frame it has another source
                    scene = R.default_scene(mode, look).with_light(0, x=x, y=.27)
                    light = scene.lights[0]
                    shown, idle = render(scene, quality='drag'), R.idle_controls(light)
                    for key, values in ends.items():
                        same = all(np.array_equal(render(scene.with_light(0, **{key: value}), quality='drag'), shown) for value in values)
                        self.assertEqual(same, key in idle, (mode, look, x, key))


class BrightSpots(unittest.TestCase):
    def test_the_middle_of_the_nearest_source(self):
        for at in ((.05, .1), (.2, .2), (.35, .6)):
            x, y = bright_spots.nearest(ROOM, at)
            self.assertLess(max(abs(x - 160 / 720), abs(y - 130 / 480)), .02, at)       # the window, over its bars
        for at in ((.7, .3), (1.2, .1)):
            x, y = bright_spots.nearest(ROOM, at)                                       # the red lamp: one full channel
            self.assertLess(max(abs(x - 610 / 720), abs(y - 120 / 480)), .02, at)
        np.testing.assert_allclose(bright_spots.nearest((ROOM >> 8).astype(np.uint8), (.2, .2)), bright_spots.nearest(ROOM, (.2, .2)),
                                   atol=.002)

    def test_what_is_bright_and_no_source(self):
        dim = np.minimum(ROOM, 45000)
        dim[(ROOM[..., 0] > 60000) & (ROOM[..., 1] < 20000)] = 20000
        dim[60:200, 100:220] = 14000
        self.assertIsNone(bright_spots.nearest(dim, (.2, .2)))                          # nothing is
        shirt = dim.copy()
        shirt[250:400, 300:420] = 65535                                                 # white clothes, cut out as the subject
        person = np.zeros(dim.shape[:2], np.float32)
        person[150:480, 280:440] = 1.
        self.assertIsNotNone(bright_spots.nearest(shirt, (.5, .5)))
        self.assertIsNone(bright_spots.nearest(shirt, (.5, .5), subject=person))
        floor = np.tile(np.linspace(0, 1, 480, dtype=np.float32)[:, None], (1, 720))    # a sunlit floor
        self.assertIsNone(bright_spots.nearest(shirt, (.5, .5), depth=floor))
        cloth = np.full_like(dim, 63000)                                                # white on white
        cloth[100:300, 100:400] = 65535
        self.assertIsNone(bright_spots.nearest(cloth, (.3, .3)))

    def test_only_what_is_in_the_picture(self):
        size = 720, 480
        for geometry in (Geometry(), Geometry(turns=1), Geometry(turns=2, flip=True), Geometry(angle=4.)):
            m = unit_matrix(geometry, *size)
            u, v, d = m @ (610 / 720, 120 / 480, 1.)
            u, v = u / d, v / d
            crop = max(0., u - .15), max(0., v - .15), min(1., u + .15), min(1., v + .15)
            x, y = bright_spots.nearest(ROOM, (.1, .1), geometry=geometry, crop=crop)
            self.assertLess(max(abs(x - 610 / 720), abs(y - 120 / 480)), .02, geometry)
        self.assertIsNone(bright_spots.nearest(ROOM, (.1, .1), geometry=Geometry(), crop=(0., .6, 1., 1.)))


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
            lit = self.w.current.optics         # (its glow has a version of its own, glow2.py: resetting the lamps leaves it)
            self.w._open_tool('lamps')
            steps = len(self.w.undo_history)
            self.click(self.place(self.w.lamp_fold.reset_button))
            self.assertEqual(self.w.current.optics, replace(plain, bloom=.3, glow_model=lit.glow_model))
            self.assertEqual(len(self.w.undo_history), steps + 1)
            self.click(self.place(self.w.lamp_fold.reset_button))       # nothing left: no empty step
            self.assertEqual(len(self.w.undo_history), steps + 1)
            self.w._undo()
            self.assertEqual(self.w.current.optics, lit)
            self.assertEqual(replace(lit, glow_model=1), replace(optics, bloom=.3))
        self.addCleanup(set_language, 'zh-Hant')
        for code, name in (('en', 'Reset Multiple Lights'), ('zh-Hans', '重设多光源')):
            set_language(code)
            self.assertEqual(tr('重設多光源'), name)


    def lit(self):
        """A photo of the room on screen, with rays."""
        Image.fromarray((ROOM >> 8).astype(np.uint8)).save(self.folder / 'room.png')
        self.w.add_files([str(self.folder / 'room.png')])
        self.wait(lambda: len(self.w.photos) == 4, 'the photo in the list')
        self.show(3)
        self.w._open_tool('rays')
        self.rays.apply.click()
        self.settled()

    def light(self):
        return self.w.current.optics.rays.parsed().lights[self.rays.index]

    def test_the_new_sliders_act_and_leave_no_trace_when_put_back(self):
        self.lit()
        self.assertEqual(self.light().emitter, 'auto')
        for key in ('threshold', 'surface', 'density_var'):
            knob, before, shown = self.rays.knobs[key], self.w.current.optics.rays, self.w.preview_pixels.copy()
            self.assertEqual(knob.value, knob.default)
            steps = len(self.w.undo_history)
            self.press(self.handle(knob.slider))
            self.move(self.pointer + QPoint(18, 0))
            self.move(self.pointer + QPoint(18, 0))
            self.release()
            self.settled()
            self.assertEqual(len(self.w.undo_history), steps + 1)
            self.assertEqual(getattr(self.light(), 'auto_' + key), getattr(before.parsed().lights[0], key))
            self.assertFalse(np.array_equal(self.w.preview_pixels, shown), key)
            knob.slider.reset_requested.emit()
            self.settled()
            self.assertEqual(self.w.current.optics.rays, before)
            np.testing.assert_array_equal(self.w.preview_pixels, shown)

    def test_without_rays_the_panel_shows_what_they_would_start_with(self):
        self.w._open_tool('rays')
        self.rays.apply.click()
        started = {key: knob.value for key, knob in (*self.rays.knobs.items(), *self.rays.scene_knobs.items())}
        self.rays.knobs['haze'].slider.setValue(300)
        self.rays.scene_knobs['opacity'].slider.setValue(20)
        self.show(1)
        self.assertFalse(self.rays.apply.isChecked() or self.rays.snap.isEnabled())
        self.assertEqual({key: knob.value for key, knob in (*self.rays.knobs.items(), *self.rays.scene_knobs.items())}, started)
        self.assertEqual(self.w.current.optics.rays, R.RaysEdit())

    def test_a_slider_that_does_nothing_is_not_shown_and_keeps_its_value(self):
        self.lit()
        panel, mode = self.rays, self.rays.mode

        def shown(*names):
            return [panel.knobs[name].isVisible() for name in names]
        five = 'threshold', 'source_size', 'beam_count', 'beam_width', 'direction'
        self.assertEqual(shown(*five), [True, False, False, False, True])               # 窗戶斜射光, light in the frame
        panel.knobs['x'].slider.setValue(-20)
        self.assertEqual(shown(*five), [False, True, False, False, True])               # and beside it
        panel.knobs['source_size'].slider.setValue(20)
        panel.knobs['x'].slider.setValue(20)
        self.assertFalse(panel.knobs['source_size'].isVisible())
        self.assertEqual(self.light().source_size, .2)
        for index, seen in ((2, [True, True, False, False, False]), (3, [False, True, True, True, True])):
            mode.setCurrentIndex(index)
            mode.activated.emit(index)
            self.assertEqual(shown(*five), seen)
        mode.setCurrentIndex(2)
        mode.activated.emit(2)
        self.settled()
        box = self.canvas.photo_rect()
        _, light, origin, tip, _ = panel._handles(box)[0]
        self.assertIsNone(panel._hit(tip, box))                                         # (no arrow to take hold of)
        self.assertEqual(panel._hit(origin, box), (0, 'origin'))
        panel.knobs['spread'].slider.setValue(120)
        self.assertTrue(panel.knobs['direction'].isVisible())
        self.assertEqual(panel._hit(panel._handles(box)[0][3], box), (0, 'direction'))

    def test_snap_moves_the_light_in_one_step_and_keeps_its_direction(self):
        self.lit()
        self.rays.knobs['direction'].slider.setValue(70)
        for geometry, crop in ((Geometry(), (0., 0., 1., 1.)), (Geometry(turns=1, flip=True), (0., 0., 1., 1.)),
                               (Geometry(), (0., 0., .5, .6))):
            self.set(geometry=geometry, crop=crop)
            before, steps = self.w.current.optics, len(self.w.undo_history)
            self.click(self.place(self.rays.snap))
            light = self.light()
            self.assertLess(max(abs(light.x - 160 / 720), abs(light.y - 130 / 480)), .02)
            self.assertEqual(replace(light, x=0., y=0.), replace(before.rays.parsed().lights[0], x=0., y=0.))
            self.assertEqual((len(self.w.undo_history), self.w.undo_history[-1].title), (steps + 1, '吸附到最近的亮處'))
            self.w._undo()
            self.assertEqual(self.w.current.optics, before)
        self.set(crop=(0., .6, 1., 1.))                     # no source is in the picture
        before, steps = self.w.current.optics, len(self.w.undo_history)
        self.click(self.place(self.rays.snap))
        self.assertEqual((self.w.current.optics, len(self.w.undo_history)), (before, steps))
        self.assertIn('找不到像光源的亮處', self.w.status.text())

    def test_a_lamp_can_be_snapped_too(self):
        self.lit()
        self.set(Optics(studio_lights=(LAMP, replace(LAMP, kind='directional')), light_model=2))
        self.w._open_tool('lamps')
        steps, known, nearest = len(self.w.undo_history), {}, bright_spots.nearest
        with patch.object(bright_spots, 'nearest', lambda *a, **k: known.update(k) or nearest(*a, **k)):
            self.click(self.place(self.lamps.snap))
        self.assertTrue(known['depth'] is not None and known['subject'] is not None)    # (the maps the lamps use)
        lamp = self.w.current.optics.studio_lights[0]
        self.assertLess(max(abs(lamp.x - 160 / 720), abs(lamp.y - 130 / 480)), .02)
        self.assertEqual(replace(lamp, x=LAMP.x, y=LAMP.y), LAMP)
        self.assertEqual(len(self.w.undo_history), steps + 1)
        self.lamps.light_selection.setCurrentIndex(1)       # (a directional light has no place)
        self.assertFalse(self.lamps.snap.isVisible())

    def test_rays_added_before_get_the_new_rule_from_a_button(self):
        self.lit()
        self.assertFalse(self.rays.small_note.isVisible() or self.rays.small_button.isVisible())
        old = R.set_scene(self.w.current.optics.rays, subject_rule=1)
        self.set(Optics(rays=old))
        self.assertFalse(self.rays.small_button.isVisible())        # (this photo has no small subject: nothing would change)
        self.w.display_ai_mattes['_rays_aux'] = FAR, HIKER
        self.rays.show_small_subject()
        self.assertTrue(self.rays.small_note.isVisible() and self.rays.small_button.isVisible())
        steps = len(self.w.undo_history)
        self.click(self.place(self.rays.small_button))
        self.assertEqual(self.w.current.optics.rays, R.set_scene(old, subject_rule=2))
        self.assertFalse(self.rays.small_button.isVisible())
        self.assertEqual(len(self.w.undo_history), steps + 1)
        self.w._undo()
        self.assertEqual(self.w.current.optics.rays, old)


if __name__ == '__main__':
    unittest.main()
