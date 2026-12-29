"""3.3: 紋理, 清晰度 and 顏色分級 of a mask (tone_relay/mask_grade.py).

The same look as the global sliders of the same name where the mask covers everything; a drag, a region and the whole
picture agree; a mask that has none of them is what it was, in pixels and in its record."""
from dataclasses import replace
import json
import unittest
import zlib

import numpy as np

import test_shortcuts25 as keys
from tone_relay import copy_settings, edit_state, imaging, mask_grade
from tone_relay.color import Color, GradeWheel, build_cube
from tone_relay.grade_widgets import ColorWheel
from tone_relay.imaging import LightMask, Optics, render_color, resize_photo
from tone_relay.preview import PreviewRenderer
from tone_relay.retouch import Retouch

EVERYWHERE = LightMask('brush', (0., 0.), (1., 1.), exposure=0., inverted=True)     # (no stroke, turned round)
LEFT_HALF = LightMask('linear', (.35, .5), (.65, .5), exposure=0., feather=.5)
WHEELS = (GradeWheel(220., .6, -.2), GradeWheel(30., .3, .1), GradeWheel(50., .7, .25), GradeWheel(310., .2, 0.))
ALL = dict(texture=.6, clarity=-.5, wheels=WHEELS)


def scene(seed=4, shape=(700, 1050)):
    """Soft colours from black to white with fine structure on them."""
    rng = np.random.default_rng(seed)
    small = rng.random((9, 13, 3), np.float32)
    import cv2
    frame = cv2.resize(small, shape[::-1], interpolation=cv2.INTER_CUBIC) * 1.2 - .1
    return (np.clip(frame + rng.normal(0, .02, (*shape, 1)), 0, 1) * 65535).astype(np.uint16)


def render(image, *masks, cube=None, optics=Optics(), **how):
    return render_color(image, build_cube() if cube is None else cube, replace(optics, masks=masks), use_gpu=False, **how)


def apart(a, b):
    return np.abs(a.astype(np.int32) - b.astype(np.int32))


class Look(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image = scene()

    def test_everywhere_it_is_the_global_slider(self):
        for name in mask_grade.DETAILS:
            for value in (-1., -.4, .5, 1.):
                with self.subTest(name, value=value):
                    whole = render(self.image, optics=Optics(**{name: value}))
                    self.assertGreater(apart(whole, self.image).max(), 300)
                    self.assertLessEqual(apart(render(self.image, replace(EVERYWHERE, **{name: value})), whole).max(), 1)

    def test_the_wheels_are_the_global_ones(self):
        # The global ones are in the colour table, which is straight between its 33 steps: compared with a fine table, on
        # colours that stay within the display's range (at its edge the table is off by up to several levels).
        grey = self.image.mean(axis=2, keepdims=True)
        image = np.rint(9000 + .7 * (grey + .3 * (self.image - grey))).astype(np.uint16)
        for wheels in (WHEELS, (GradeWheel(),) * 3 + (GradeWheel(200., .4, 0.),), (GradeWheel(0., 0., .6),) + (GradeWheel(),) * 3):
            fine = build_cube(fine=Color(wheels=wheels), size=129)
            whole = render(image, cube=fine)
            self.assertGreater(apart(whole, image).max(), 2000)
            mine = render(image, replace(EVERYWHERE, wheels=wheels))
            inside = np.minimum(np.minimum(whole, 65535 - whole), np.minimum(mine, 65535 - mine)).min(axis=2) > 3000
            self.assertGreater(inside.mean(), .8)
            self.assertLess(apart(mine, whole)[inside].max(), 257)

    def test_half_covered_and_not_covered(self):
        plain, full = render(self.image), render(self.image, replace(EVERYWHERE, **ALL))
        part = render(self.image, replace(LEFT_HALF, **ALL))
        np.testing.assert_array_equal(part[:, 850:], plain[:, 850:])
        np.testing.assert_array_equal(part[:, :200], full[:, :200])
        flat = np.full((60, 900, 3), (30000, 24000, 20000), np.uint16)      # the edge is a slope without a step
        line = render(flat, replace(LEFT_HALF, wheels=WHEELS))[30].astype(int)
        self.assertLess(np.abs(np.diff(line, axis=0)).max(), 60)

    def test_several_masks_add_up_and_stop(self):
        def look(*amounts, **optics):
            return render(self.image, *(replace(EVERYWHERE, texture=v, clarity=v) for v in amounts), optics=Optics(**optics))
        self.assertLessEqual(apart(look(.3, .4), look(.7)).max(), 1)
        self.assertLessEqual(apart(look(-.6, -.6), look(-1.)).max(), 1)         # (no more than all of the detail gone)
        self.assertLessEqual(apart(look(-1., texture=-1., clarity=-1.), look(-1.)).max(), 1)
        self.assertLessEqual(apart(look(1., 1.), look(1., 1., 1., 1.)).max(), 1)
        one = replace(EVERYWHERE, wheels=(GradeWheel(200., .4, .1),) * 4)
        half = replace(one, wheels=(GradeWheel(200., .2, .05),) * 4)
        self.assertLessEqual(apart(render(self.image, half, half), render(self.image, one)).max(), 257)
        strong = replace(EVERYWHERE, wheels=(GradeWheel(200., 1., 1.),) * 4)
        np.testing.assert_allclose(render(self.image, *[strong] * 5), render(self.image, strong), atol=257)

    def test_light_above_white_and_black_stay(self):
        linear = np.array([[[1.6, 1.4, 1.5], [3., .2, .1], [0., 0., 0.], [1., 1., 1.], [.5, .4, .3], [9., 9., 9.]]], np.float32)
        before = linear.copy()
        mask = replace(EVERYWHERE, wheels=(GradeWheel(200., 1., .5),) * 4)
        out = mask_grade.grade(linear.copy(), (mask,), (np.ones((1, 6), np.float32),))
        self.assertTrue(np.isfinite(out).all())
        np.testing.assert_allclose(out[0, [0, 2, 3, 5]], before[0, [0, 2, 3, 5]], rtol=2e-3, atol=1e-5)
        self.assertGreater(out[0, 1].max(), 1.)
        self.assertGreater(np.abs(out[0, 4] - before[0, 4]).max(), .05)
        ramp = np.repeat(np.linspace(0, 1, 4000, dtype=np.float32)[None, :, None], 3, axis=2)
        shaded = mask_grade.grade(ramp.copy(), (mask,), (np.ones((1, 4000), np.float32),))
        self.assertLess(np.abs(np.diff(shaded, axis=1)).max(), .01)             # no step anywhere on a ramp

    def test_nothing_more_is_worked_out_when_unused(self):
        optics = Optics(masks=(replace(LEFT_HALF, exposure=.5), replace(EVERYWHERE, wheels=(GradeWheel(90., 0., 0.),) * 4)))
        self.assertFalse(optics.masks[1].active)                    # (a hue without a strength changes nothing)
        self.assertEqual(imaging._spatial_maps(self.image, build_cube(), optics, None, None, None), (None,) * 7)
        self.assertTrue(replace(EVERYWHERE, texture=.1).active and not replace(EVERYWHERE, texture=.1).lights)


class Agreement(unittest.TestCase):
    MASKS = (replace(LEFT_HALF, texture=.8, clarity=.5, wheels=WHEELS), replace(EVERYWHERE, clarity=-.3, exposure=.2),
             LightMask('radial', (.6, .5), (.8, .8), exposure=0., texture=-.7, wheels=(GradeWheel(40., .5, .2),) * 4))

    def test_a_region_and_the_drag_are_the_whole_render(self):
        from tone_relay.color_gpu import accelerator
        self.addCleanup(accelerator.set_enabled, accelerator.enabled)
        accelerator.set_enabled(False)          # (compared with a render on the CPU: the graphics device is a code of 16 bits off)
        image = scene(9, (900, 1350))
        colour = (None, .65, .85, .4, Color(exposure=.4, contrast=.2), None)
        for masks in (self.MASKS, *((mask,) for mask in self.MASKS)):
            optics = Optics(masks=masks)
            settled = PreviewRenderer(scopes=False)
            pixels, *_ = settled.render(image, colour, optics, Retouch(), (), None)
            whole = render_color(image, build_cube(*colour[:5]), optics, use_gpu=False, workers=2)
            self.assertLessEqual(apart(whole, pixels).max(), 1)
            live = PreviewRenderer(live=True)
            for x0, y0, x1, y1 in ((200, 100, 900, 640), (0, 0, 1350, 900), (1001, 333, 1350, 900)):
                frame, *_ = live.render(image, colour, optics, Retouch(), (), None, base=settled.base,
                                        region=(x0, y0, x1, y1), workers=2)
                self.assertLessEqual(apart(frame, pixels[y0:y1, x0:x1]).max(), 1)
                part = render_color(image, build_cube(*colour[:5]), optics, use_gpu=False, region=(x0, y0, x1, y1),
                                    maps_source=resize_photo(image, 1100))
                self.assertLessEqual(apart(part, pixels[y0:y1, x0:x1]).max(), 1)


class Records(unittest.TestCase):
    @staticmethod
    def stored(*masks):
        return edit_state.encode_state(edit_state.EditSettings(optics=Optics(masks=masks)))

    @staticmethod
    def broken(record, **values):
        data = json.loads(zlib.decompress(record))
        data['settings']['optics']['masks'][0].update(values)
        return edit_state.decode_state(zlib.compress(json.dumps(data).encode())).optics.masks[0]

    def test_a_mask_without_them_has_the_record_it_had(self):
        mask = LightMask('radial', (.4, .4), (.7, .7), .5)
        data = json.loads(zlib.decompress(self.stored(mask)))['settings']
        self.assertEqual(list(data['optics']['masks'][0]),
                         ['kind', 'start', 'end', 'exposure', 'feather', 'inverted', 'contrast', 'highlights', 'shadows',
                          'saturation', 'temperature', 'tint', 'operation', 'operand', 'strokes', 'parts'])
        self.assertNotIn('features', data)
        self.assertEqual(edit_state.decode_state(self.stored(mask)).optics.masks, (mask,))

    def test_they_are_stored_and_an_earlier_build_is_told(self):
        mask = replace(LEFT_HALF, **ALL)
        notes = {}
        state = edit_state.decode_state(self.stored(mask), notes)
        self.assertEqual((state.optics.masks, notes), ((mask,), {}))
        self.assertEqual(edit_state.feature_levels(state), {'masks': 3})
        for one in (dict(texture=.1), dict(clarity=-.1), dict(wheels=WHEELS)):
            self.assertEqual(edit_state.feature_levels(edit_state.EditSettings(optics=Optics(masks=(
                replace(LEFT_HALF, **one),)))), {'masks': 3})

    def test_what_makes_no_sense_is_read_as_the_default_or_the_limit(self):
        record = self.stored(LEFT_HALF)
        for value in ('x', None, True, [1], {}, float('inf'), float('nan')):
            self.assertEqual(self.broken(record, texture=value, clarity=value), LEFT_HALF)
        for wheels in ('x', None, 3, [], [{}] * 3, [1, 2, 3, 4], {'hue': 3}, [{'hue': 'a', 'saturation': None}] * 4):
            self.assertEqual(self.broken(record, wheels=wheels), LEFT_HALF)
        far = self.broken(record, texture=7, clarity=-9, wheels=[{'hue': 900, 'saturation': 5, 'luminance': -8}] * 4)
        self.assertEqual((far.texture, far.clarity, far.wheels), (1., -1., (GradeWheel(359., 1., -1.),) * 4))
        render(scene(3, (90, 120)), far)

    def test_copied_with_the_masks(self):
        source = edit_state.EditSettings(optics=Optics(masks=(replace(LEFT_HALF, **ALL),)))
        self.assertEqual(copy_settings.modified(source), {'masks'})
        got = copy_settings.chosen(source, edit_state.EditSettings(), {'masks'})
        self.assertEqual(got['optics'].masks, source.optics.masks)


class Panel(unittest.TestCase):
    setUpClass = classmethod(keys.Window.setUpClass.__func__)
    settled, show, key, close_window = keys.Window.settled, keys.Window.show, keys.Window.key, keys.Window.close_window

    def wait(self, predicate, message, seconds=60):
        keys.Window.wait(self, predicate, message, seconds)

    def setUp(self):
        keys.Window.setUp(self)
        self.show(0)
        self.settled()

    def test_sliders_wheel_reset_and_undo(self):
        w = self.w
        self.assertFalse(w.light_knobs['texture'].isEnabled() or w.light_grading.isEnabled())       # no mask yet
        w._change_photo('遮罩', optics=replace(w.current.optics, masks=(LEFT_HALF, EVERYWHERE)))
        w._sync_light_masks(0)

        def mask():
            return w.current.optics.masks[0]
        self.assertTrue(w.light_knobs['texture'].isEnabled() and w.light_grading.isEnabled())
        w.light_knobs['texture'].slider.setValue(40)
        w.light_knobs['clarity'].slider.setValue(-30)
        self.assertEqual((mask().texture, mask().clarity), (.4, -.3))
        history = len(w.undo_history)
        self.assertIsInstance(w.light_wheel, ColorWheel)
        w.light_wheel_range.group.button(2).click()             # 亮部
        w.light_wheel.dragging = True                           # a drag of the wheel is one entry in the history
        for hue in (10., 40., 80.):
            w.light_wheel.set_color(hue, .5)
            w.light_wheel.changed.emit(hue, .5)
        self.assertEqual(len(w.undo_history), history)
        w.light_wheel.dragging = False
        w.light_wheel.finished.emit()
        self.assertEqual((len(w.undo_history), w.undo_history[-1].title), (history + 1, '遮罩顏色分級'))
        w.light_wheel_knobs['luminance'].slider.setValue(20)
        self.assertEqual(mask().wheels, (GradeWheel(), GradeWheel(), GradeWheel(80., .5, .2), GradeWheel()))
        self.assertEqual(w.current.optics.masks[1], EVERYWHERE)
        self.assertEqual(w.current.grade, Color())
        self.settled()
        w.light_wheel_range.group.button(0).click()             # each range has its own values
        self.assertEqual([k.value for k in w.light_wheel_knobs.values()], [0, 0, 0])
        w.light_wheel_range.group.button(2).click()
        self.assertEqual([k.value for k in w.light_wheel_knobs.values()], [80, 50, 20])
        self.assertEqual((w.light_wheel.hue, w.light_wheel.saturation), (80., .5))
        w.light_picker.setCurrentRow(1)                         # and each mask
        self.assertEqual((w.light_knobs['texture'].value, w.light_wheel.saturation), (0, 0.))
        w.light_picker.setCurrentRow(0)
        w.light_wheel_knobs['luminance'].slider.setValue(0)
        w._undo()
        self.assertEqual((mask().wheels[2].luminance, w.light_wheel_knobs['luminance'].value), (.2, 20))
        w.light_grading.reset()                                 # (a double click on its title)
        self.assertEqual(mask(), replace(LEFT_HALF, texture=.4, clarity=-.3))
        self.assertEqual(w.light_wheel.saturation, 0.)
        w._undo()
        self.assertEqual(mask().wheels[2], GradeWheel(80., .5, .2))
        w._reset_grade_group('mask')
        self.assertEqual(w.current.optics.masks, ())
        self.assertFalse(w.light_grading.isEnabled())


if __name__ == '__main__':
    unittest.main()
