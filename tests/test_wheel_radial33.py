"""3.3, two reports of the owner on 3.2.0 (2027-01-02 23:49): the wheel over a panel enlarged the photo, and a radial mask could not
be turned. A real window, wheel events of the window system with their phases, real mouse events."""
from dataclasses import replace
import json
import math
import unittest
import zlib

import numpy as np
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest

import test_mask_page33 as pages
from tone_relay.edit_state import EditSettings, decode_state, encode_state, feature_levels
from tone_relay.imaging import LightMask, MaskPart, Optics

PHASE = Qt.ScrollPhase
RADIAL = LightMask('radial', (.5, .5), (.75, .6), exposure=1., feather=.1)


def record(state):
    return json.loads(zlib.decompress(encode_state(state)))['settings']


class Coverage(unittest.TestCase):
    def test_a_turned_ellipse_is_the_same_ellipse_turned_in_pixels(self):
        shape = 600, 900
        upright = RADIAL.coverage(shape)
        self.assertTrue(np.array_equal(replace(RADIAL, angle=0.).coverage(shape), upright))
        turned = replace(RADIAL, angle=90.).coverage(shape)
        self.assertAlmostEqual(float(turned.sum() / upright.sum()), 1., delta=.01)          # (a quarter turn: 225 x 60 px -> 60 x 225)
        self.assertGreater(turned[300 + 200, 450], .9)
        self.assertEqual(turned[300, 450 + 100], 0.)
        slanted = replace(RADIAL, angle=30.).coverage(shape)
        at = lambda degrees, far: slanted[300 + round(far * math.sin(math.radians(degrees))), 450 + round(far * math.cos(math.radians(degrees)))]      # noqa: E731
        self.assertGreater(at(30, 190), .9)                         # clockwise on the screen
        self.assertEqual(at(-30, 190), 0.)
        rows = np.concatenate([replace(RADIAL, angle=30.).coverage(shape, y, y + 100) for y in range(0, 600, 100)])
        np.testing.assert_array_equal(rows, slanted)
        part = MaskPart('radial', 'add', RADIAL.start, RADIAL.end, .1, angle=30.)
        np.testing.assert_array_equal(part.coverage(shape, 0, 600), slanted)

    def test_it_is_written_only_when_it_is_turned(self):
        plain = Optics(masks=(replace(RADIAL, parts=(MaskPart('radial', 'add'),)),))
        mask = record(EditSettings(optics=plain))['optics']['masks'][0]
        self.assertNotIn('angle', mask)
        self.assertNotIn('angle', mask['parts'][0])
        self.assertEqual(feature_levels(EditSettings(optics=plain)).get('masks'), 2)
        for masks in ((replace(RADIAL, angle=-37.5),), (replace(RADIAL, parts=(MaskPart('radial', 'add', angle=12.),)),)):
            state = EditSettings(optics=Optics(masks=masks))
            self.assertEqual(decode_state(encode_state(state)).optics.masks, masks)
            self.assertEqual(feature_levels(state)['masks'], 4)     # (3.2.0 says that it draws it otherwise)


class Window(pages.Page):
    def wheel(self, at, delta, phase=PHASE.NoScrollPhase):
        pixels = QPoint() if phase == PHASE.NoScrollPhase else QPoint(0, delta // 4 or 1)
        QTest.wheelEvent(self.w.windowHandle(), QPointF(at), QPoint(0, delta), pixels, Qt.KeyboardModifier.NoModifier, phase)
        self.pump()

    def beside(self):
        """A place on the panel at the right."""
        area = self.w.pages
        return area.mapTo(self.w, QPoint(area.width() // 2, area.height() // 2))

    def let_go(self):
        self.wheel(self.beside(), 2, PHASE.ScrollBegin)
        self.wheel(self.beside(), 2, PHASE.ScrollEnd)

    def test_the_wheel_over_a_panel_never_enlarges_or_moves_the_photo(self):
        canvas = self.canvas
        self.open()
        self.key('radial')
        self.press(self.on_photo(.4, .4))
        self.move(self.on_photo(.6, .6))
        self.release()
        self.settled()
        begin, update, momentum, none = PHASE.ScrollBegin, PHASE.ScrollUpdate, PHASE.ScrollMomentum, PHASE.NoScrollPhase
        for first in ((), (begin,), (begin, update), (begin, update, momentum)):     # a scroll over the photo whose end is never told
            for after in (none, update, momentum):
                with self.subTest(first=[one.name for one in first], after=after.name):
                    canvas.zoom_to(2.)
                    for phase in first:
                        self.wheel(self.on_photo(.5, .5), -120, phase)
                    zoom, pan = canvas.zoom, QPointF(canvas.pan)
                    for delta in (120, -120, 120):
                        self.wheel(self.beside(), delta, after)
                    self.assertEqual((canvas.zoom, canvas.pan), (zoom, pan))
                    self.let_go()

    def test_the_wheel_over_the_photo_is_the_photos_after_a_panel_was_scrolled(self):
        canvas = self.canvas
        self.w._change_page(1)
        self.pump(10)
        self.wheel(self.beside(), -120, PHASE.ScrollBegin)
        self.wheel(self.beside(), -120, PHASE.ScrollUpdate)
        zoom = canvas.zoom
        self.wheel(self.on_photo(.5, .5), 120)
        self.assertGreater(canvas.zoom, zoom)
        self.let_go()

    def knob(self):
        canvas, mask = self.canvas, self.canvas.light_outline
        box = canvas.photo_rect()
        origin, stop = canvas._view_point(mask.start, box), canvas._view_point(mask.end, box)
        rx, ry = canvas._light_radii(origin, stop, box)
        return origin, origin + canvas._light_turned(canvas._light_knob(origin, rx, ry, mask.angle), mask.angle)

    def drag(self, start, stop):
        place = lambda point: self.canvas.mapTo(self.w, point.toPoint())        # noqa: E731
        self.press(place(start))
        held = self.canvas.light_grab and self.canvas.light_grab[0]
        self.move(place((start + stop) / 2))
        self.move(place(stop))
        self.release()
        self.settled()
        return held

    def test_the_handle_outside_turns_it_and_the_others_follow(self):
        w, canvas = self.w, self.canvas
        self.open()
        self.put(RADIAL)
        self.click(self.place(self.rows()[0].name))
        self.settled()
        self.assertFalse(canvas.grab().isNull())
        steps = len(w.undo_history)
        origin, knob = self.knob()
        reach = knob - origin
        quarter = origin + canvas._light_turned(reach, 40.)
        self.assertEqual(self.drag(knob, quarter), 'turn')
        mask, = self.masks()
        self.assertAlmostEqual(mask.angle, 40., delta=2.)
        self.assertEqual((mask.start, mask.end), (RADIAL.start, RADIAL.end))    # turned, no larger and not moved
        self.assertEqual(len(w.undo_history), steps + 1)
        self.assertIsNone(w.drag_edit)
        self.assertFalse(canvas.grab().isNull())
        # A side handle lies on the turned outline and changes that radius alone, in the turned ellipse's own direction.
        origin, _ = self.knob()
        box = canvas.photo_rect()
        rx = abs(mask.end[0] - mask.start[0]) * box.width()
        side = origin + canvas._light_turned(QPointF(rx, 0), mask.angle)
        further = origin + canvas._light_turned(QPointF(rx * 1.3, 0), mask.angle)
        self.assertEqual(self.drag(side, further), 'rx')
        wider, = self.masks()
        self.assertAlmostEqual((wider.end[0] - wider.start[0]) / (mask.end[0] - mask.start[0]), 1.3, delta=.03)
        self.assertEqual((wider.end[1], wider.angle, wider.start), (mask.end[1], mask.angle, mask.start))
        # Its middle moves it, and it stays turned; undo brings each step back.
        self.assertEqual(self.drag(origin, origin + QPointF(20, 10)), 'move')
        self.assertEqual(self.masks()[0].angle, mask.angle)
        for expected in (wider, mask, RADIAL):
            self.type(Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
            self.settled()
            self.assertEqual(self.masks(), (expected,))

    def test_the_picture_follows_while_it_is_turned_and_a_component_can_be_turned(self):
        w, canvas = self.w, self.canvas
        self.open()
        self.put(LightMask('linear', (.1, .1), (.2, .2), exposure=1., parts=(MaskPart('radial', 'add', (.5, .5), (.7, .55)),)))
        w.light_parts.setCurrentIndex(1)
        self.settled()
        before = canvas.grab().toImage()
        origin, knob = self.knob()
        self.assertEqual(self.drag(knob, origin + canvas._light_turned(knob - origin, -60.)), 'turn')
        self.assertAlmostEqual(self.masks()[0].parts[0].angle, -60., delta=2.)
        self.assertEqual(self.masks()[0].angle, 0.)
        self.assertNotEqual(canvas.grab().toImage(), before)


if __name__ == '__main__':
    unittest.main()
