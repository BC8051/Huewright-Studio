"""Studio 2.8: a mask is put together from components, and there is a mask brush (owner 2026-12-24 23:11).

"As in Lightroom: I add a mask and can use other masks to subtract from it, for example brush away what is too much.
I select the person, it is not selected well, so I take the brush and remove the parts I do not want. Every mask can be
added to and subtracted from." A LightMask is its own shape and then its parts (MaskPart), each added, subtracted or
intersected: a brush, a gradient or an AI selection.
"""
from dataclasses import replace
import unittest

import numpy as np
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest

import test_shortcuts25 as keys
from tone_relay import edit_state
from tone_relay.color import build_cube
from tone_relay.imaging import (BRUSH_SIDE, LightMask, MaskPart, Optics, brush_matte, render_color,
                                render_mask_requests)

LEFT, PLAIN = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
SHAPE = (300, 450)


def covered(mask, mattes=None):
    primary, operand = mask.matte_inputs(mattes or {})
    return mask.coverage(SHAPE, matte=primary, operand=operand)


class Shapes(unittest.TestCase):
    across = (.1, False, ((.1, .5), (.9, .5)))              # a band through the middle, 30 px either side
    down = (.1, False, ((.5, .1), (.5, .9)))

    def test_a_brush_covers_where_it_was_painted_and_erasing_takes_it_away(self):
        mask = LightMask('brush', (0., 0.), (1., 1.), feather=0., strokes=(self.across,))
        area = covered(mask)
        self.assertEqual(area.shape, SHAPE)
        self.assertGreater(area[150, 225], .99)
        self.assertGreater(area[150 - 24, 60], .99)
        self.assertEqual(area[150 - 40, 225], 0.)
        self.assertEqual(area[150, 5], 0.)                  # before the stroke began (.1 less its round end)
        erased = replace(mask, strokes=(self.across, (.1, True, ((.5, .5),))))
        self.assertLess(covered(erased)[150, 225], .01)     # a dab of the eraser in the middle
        self.assertGreater(covered(erased)[150, 100], .99)
        self.assertEqual(covered(replace(mask, strokes=())).max(), 0.)
        soft = covered(replace(mask, feather=1.))           # feathered: the edge is a slope, the middle stays
        self.assertGreater(soft[150, 225], .8)
        self.assertTrue(.2 < soft[150 - 30, 225] < .8)

    def test_the_order_of_strokes_counts_and_a_longer_brush_reuses_the_painted_one(self):
        a = LightMask('brush', (0., 0.), (1., 1.), feather=0., strokes=(self.across, (.1, True, ((.5, .5),)), self.down))
        self.assertGreater(covered(a)[150, 225], .99)       # painted again after the eraser
        first = brush_matte((self.across,), .3, SHAPE)
        self.assertIs(brush_matte((self.across,), .3, SHAPE), first)
        self.assertEqual(max(first.shape), BRUSH_SIDE)
        self.assertIs(brush_matte((self.across,), .3, (3000, 4500)), first)     # the same picture at another size
        longer = brush_matte((self.across, self.down), .3, SHAPE)
        self.assertFalse(first.flags.writeable or longer.flags.writeable)
        self.assertGreater(longer[BRUSH_SIDE // 6, BRUSH_SIDE // 2], .99)       # (and the first is as it was)
        self.assertEqual(first[BRUSH_SIDE // 6, BRUSH_SIDE // 2], 0.)

    def test_parts_are_added_subtracted_and_intersected_in_order(self):
        top = LightMask('linear', (.5, .3), (.5, .7), feather=.1)              # the upper half
        self.assertGreater(covered(top)[30, 225], .99)
        self.assertLess(covered(top)[270, 225], .01)
        cut = replace(top, parts=(MaskPart('brush', 'subtract', feather=0., strokes=(self.down,)),))
        self.assertLess(covered(cut)[30, 225], .01)         # brushed away down the middle
        self.assertGreater(covered(cut)[30, 60], .99)
        more = replace(top, parts=(MaskPart('radial', 'add', (.5, .9), (.6, 1.), feather=.1),))
        self.assertGreater(covered(more)[270, 225], .99)    # a spot added in the lower half
        self.assertLess(covered(more)[270, 60], .01)
        both = replace(top, parts=(MaskPart('linear', 'intersect', (.3, .5), (.7, .5), feather=.1),))
        self.assertGreater(covered(both)[30, 60], .99)      # only where both are: upper left
        self.assertLess(covered(both)[30, 400], .01)
        self.assertLess(covered(both)[270, 60], .01)
        back = replace(cut, parts=(*cut.parts, MaskPart('brush', 'add', feather=0., strokes=(self.down,))))
        self.assertGreater(covered(back)[30, 225], .99)     # subtracted, then added again
        gone = replace(back, parts=back.parts[::-1])
        self.assertLess(covered(gone)[30, 225], .01)        # added, then subtracted
        flipped = replace(top, parts=(MaskPart('brush', 'subtract', feather=0., inverted=True, strokes=(self.down,)),))
        self.assertGreater(covered(flipped)[30, 225], .99)  # all but the stroke is taken away
        self.assertLess(covered(flipped)[30, 60], .01)

    def test_an_ai_selection_as_a_part_and_a_part_of_an_ai_selection(self):
        person = np.zeros((120, 180), np.float32)
        person[:, 60:120] = 1.                              # the middle third
        mattes = {'subject': person}
        wide = LightMask('subject', (.5, .5), (.75, .5), exposure=.5, feather=0.,
                         parts=(MaskPart('brush', 'subtract', feather=0., strokes=(self.across,)),))
        area = covered(wide, mattes)
        self.assertGreater(area[30, 225], .99)              # the person
        self.assertLess(area[150, 225], .01)                # less what was brushed away
        self.assertEqual(area[30, 30], 0.)
        sky = LightMask('linear', (.5, .3), (.5, .7), feather=.1, parts=(MaskPart('subject', 'subtract', feather=0.),))
        self.assertEqual(sky.ai_kinds, ('subject',))
        self.assertLess(covered(sky, mattes)[30, 225], .01)
        self.assertGreater(covered(sky, mattes)[30, 30], .99)
        self.assertGreater(covered(sky)[30, 225], .99)      # no selection yet: nothing is taken away
        kinds = [mask.kind for mask in render_mask_requests(Optics(masks=(sky,)))]
        self.assertEqual(kinds, ['linear', 'subject'])      # the render asks for the selection the part needs

    def test_rows_and_columns_of_a_band_are_those_of_the_whole(self):
        mask = LightMask('radial', (.4, .5), (.7, .8), parts=(
            MaskPart('brush', 'subtract', feather=.4, strokes=(self.across,)), MaskPart('linear', 'add', (.9, .1), (.6, .3))))
        whole = covered(mask)
        primary, operand = mask.matte_inputs({})
        band = mask.coverage(SHAPE, 90, 200, matte=primary, operand=operand)
        self.assertLess(np.abs(band - whole[90:200]).max(), 1e-5)
        part = mask.coverage(SHAPE, 90, 200, matte=primary, operand=operand, cols=slice(100, 300))
        self.assertLess(np.abs(part - whole[90:200, 100:300]).max(), 1e-5)

    def test_the_render_follows_the_parts(self):
        frame = np.full((*SHAPE, 3), 20000, np.uint16)
        top = LightMask('linear', (.5, .3), (.5, .7), exposure=1., feather=.1)
        cut = replace(top, parts=(MaskPart('brush', 'subtract', feather=0., strokes=(self.down,)),))
        plain, lifted, brushed = (render_color(frame, build_cube(), Optics(masks=masks), use_gpu=False)
                                  for masks in ((), (top,), (cut,)))
        self.assertGreater(int(lifted[30, 225, 1]), int(plain[30, 225, 1]) + 3000)
        self.assertEqual(brushed[30, 225].tolist(), plain[30, 225].tolist())    # brushed away: as without the mask
        self.assertEqual(brushed[30, 60].tolist(), lifted[30, 60].tolist())

    def test_settings_keep_the_parts_and_an_earlier_mask_reads_as_before(self):
        mask = LightMask('subject', (.5, .5), (.75, .5), exposure=.3, parts=(
            MaskPart('brush', 'subtract', feather=.3, strokes=(self.across, (.02, True, ((.4, .4),)))),
            MaskPart('linear', 'intersect', (-.2, .1), (1.3, .9), inverted=True)))
        brush = LightMask('brush', (0., 0.), (1., 1.), strokes=(self.down,))
        state = edit_state.EditSettings()
        state = replace(state, optics=replace(state.optics, masks=(mask, brush)))
        notes = {}
        back = edit_state.decode_state(edit_state.encode_state(state), notes)
        self.assertEqual(back.optics.masks, (mask, brush))
        self.assertEqual(notes, {})
        self.assertEqual(edit_state.feature_levels(state), {'masks': 2})        # an earlier build is told
        old = replace(state, optics=replace(state.optics, masks=(LightMask('linear', (.2, .2), (.7, .7)),)))
        self.assertEqual(edit_state.feature_levels(old), {})
        self.assertEqual(edit_state.decode_state(edit_state.encode_state(old)).optics.masks[0].parts, ())


class Panel(unittest.TestCase):
    setUpClass = classmethod(keys.Window.setUpClass.__func__)
    settled, show, key, close_window = keys.Window.settled, keys.Window.show, keys.Window.key, keys.Window.close_window

    def wait(self, predicate, message, seconds=60):
        keys.Window.wait(self, predicate, message, seconds)

    def setUp(self):
        keys.Window.setUp(self)
        self.show(0)
        self.settled()
        self.canvas = self.w.canvas

    def at(self, x, y):
        box = self.canvas.photo_rect()
        return QPoint(round(box.x() + x * box.width()), round(box.y() + y * box.height()))

    def mask(self):
        (mask,) = self.w.current.optics.masks
        return mask

    def paint(self, *places, alt=False, release=True):
        modifier = Qt.KeyboardModifier.AltModifier if alt else PLAIN
        QTest.mousePress(self.canvas, LEFT, modifier, self.at(*places[0]))
        for place in places[1:]:
            QTest.mouseMove(self.canvas, self.at(*place))
            self.app.processEvents()
        if release:
            QTest.mouseRelease(self.canvas, LEFT, modifier, self.at(*places[-1]))
            self.app.processEvents()

    def gradient(self):
        self.key('linear')
        QTest.mousePress(self.canvas, LEFT, PLAIN, self.at(.5, .3))
        QTest.mouseMove(self.canvas, self.at(.5, .7))
        QTest.mouseRelease(self.canvas, LEFT, PLAIN, self.at(.5, .7))
        self.app.processEvents()
        self.settled()

    def choose(self, mode, kind):
        """加入 / 減去 / 相交 › kind, as the menu of that button does."""
        w = self.w
        menu = w.part_buttons[mode].menu()
        action = next(a for a, k in zip(menu.actions(), __import__('tone_relay.desktop', fromlist=['x']).LOCAL_MASK_LABELS)
                      if k == kind)
        action.trigger()
        self.app.processEvents()

    def test_a_gradient_with_a_part_brushed_away(self):
        w, canvas = self.w, self.canvas
        self.gradient()
        self.assertEqual([w.light_parts.itemText(i) for i in range(w.light_parts.count())], ['線性漸層'])
        self.assertFalse(w.remove_part_button.isEnabled())
        self.assertFalse(w.light_brush_button.isVisibleTo(w))
        history = len(w.undo_history)
        self.choose('subtract', 'brush')
        self.assertEqual(self.mask().parts, (MaskPart('brush', 'subtract'),))   # there at once, empty
        self.assertEqual(len(w.undo_history), history + 1)
        self.assertEqual([w.light_parts.itemText(i) for i in range(2)], ['線性漸層', '－ 筆刷'])
        self.assertEqual(w.light_parts.currentIndex(), 1)
        self.assertEqual(canvas.brush, 'light')             # ready to paint, and what is covered is shown
        self.assertTrue(w.light_brush_button.isChecked() and w.show_light_range.isChecked())
        self.assertIsNone(canvas.light_outline)             # (the gradient's handles are not this component's)
        self.assertAlmostEqual(canvas.radius, w.light_brush_size.value / 1000)
        self.paint((.2, .15), (.5, .15), (.8, .15), release=False)
        (part,) = self.mask().parts                         # with the button still down
        self.assertEqual(len(part.strokes), 1)
        self.assertEqual(len(w.undo_history), history + 1)
        tint = canvas.grade_overlay.toImage()
        self.assertEqual(tint.pixelColor(tint.width() // 2, round(tint.height() * .15)).alpha(), 0)     # brushed away
        self.assertGreater(tint.pixelColor(tint.width() // 2, 2).alpha(), 100)                          # beside it: still
        QTest.mouseRelease(canvas, LEFT, PLAIN, self.at(.8, .15))
        self.app.processEvents()
        self.assertEqual(len(w.undo_history), history + 2)  # one entry a stroke
        self.assertEqual(w.undo_history[-1].title, '遮罩筆刷')
        (stroke,) = self.mask().parts[0].strokes
        self.assertEqual(stroke[:2], (round(canvas.radius, 5), False))
        self.assertAlmostEqual(stroke[2][0][0], .2, places=2)
        self.assertAlmostEqual(stroke[2][-1][0], .8, places=2)
        self.assertEqual(canvas.brush, 'light')             # the brush stays for the next stroke
        self.paint((.5, .15), (.55, .15), alt=True)         # Alt: the eraser
        self.assertEqual([s[1] for s in self.mask().parts[0].strokes], [False, True])
        w.light_brush_erase.setChecked(True)
        self.paint((.3, .15), (.35, .15))
        self.paint((.3, .15), (.35, .15), alt=True)         # with 擦除 ticked, Alt paints
        self.assertEqual([s[1] for s in self.mask().parts[0].strokes], [False, True, True, False])
        self.settled()
        full = canvas.grade_overlay.toImage()               # let go: the tint at the photo's size (顯示遮罩 is on)
        self.assertGreater(full.width(), w.LIGHT_OVERLAY_SIDE)
        self.assertEqual(full.pixelColor(round(full.width() * .7), round(full.height() * .15)).alpha(), 0)
        w._undo()
        self.app.processEvents()
        self.assertEqual(len(self.mask().parts[0].strokes), 3)

    def test_feather_and_invert_belong_to_the_chosen_component_and_handles_too(self):
        w, canvas = self.w, self.canvas
        self.gradient()
        own = self.mask()
        self.choose('add', 'radial')                        # drawn on the photo, seen while it is drawn
        self.assertEqual((canvas.draw_light, w.light_part_mode), ('radial', 'add'))
        QTest.mousePress(canvas, LEFT, PLAIN, self.at(.5, .85))
        QTest.mouseMove(canvas, self.at(.6, .95))
        self.app.processEvents()
        self.assertEqual(len(self.mask().parts), 1)
        self.assertIs(canvas.light_outline, self.mask().parts[0])
        self.assertFalse(canvas.grade_overlay.isNull())
        QTest.mouseRelease(canvas, LEFT, PLAIN, self.at(.6, .95))
        self.app.processEvents()
        self.settled()
        self.assertEqual(w.undo_history[-1].title, '遮罩組成')
        (part,) = self.mask().parts
        self.assertEqual((part.kind, part.mode), ('radial', 'add'))
        self.assertAlmostEqual(part.start[1], canvas.image_point(QPointF(self.at(.5, .85)))[1], places=3)
        self.assertEqual((w.light_parts.currentIndex(), w.light_parts.itemText(1)), (1, '＋ 放射漸層'))
        self.assertIs(canvas.light_outline, part)           # its handles are on the photo
        self.assertFalse(w.redraw_light_button.isEnabled())
        self.assertEqual(w.light_feather.value, 50)
        w.light_feather.slider.setValue(20)
        w.invert_light.setChecked(True)
        self.app.processEvents()
        (part,) = self.mask().parts
        self.assertEqual((part.feather, part.inverted), (.2, True))
        self.assertEqual((self.mask().feather, self.mask().inverted), (own.feather, own.inverted))     # not the mask's own
        QTest.mousePress(canvas, LEFT, PLAIN, self.at(*part.start))             # its centre, moved
        QTest.mouseMove(canvas, self.at(part.start[0] - .1, part.start[1]))
        QTest.mouseRelease(canvas, LEFT, PLAIN, self.at(part.start[0] - .1, part.start[1]))
        self.app.processEvents()
        moved = self.mask().parts[0]
        self.assertAlmostEqual(moved.start[0], part.start[0] - .1, places=2)
        self.assertEqual((self.mask().start, self.mask().end), (own.start, own.end))
        w.light_parts.setCurrentIndex(0)                    # the mask's own gradient again
        self.app.processEvents()
        self.assertIs(canvas.light_outline, self.mask())
        self.assertEqual((w.light_feather.value, w.invert_light.isChecked()), (round(own.feather * 100), False))
        self.assertTrue(w.redraw_light_button.isEnabled())
        w.light_parts.setCurrentIndex(1)
        w.remove_part_button.click()
        self.app.processEvents()
        self.assertEqual(self.mask().parts, ())
        self.assertEqual(w.undo_history[-1].title, '移除遮罩組成')
        self.assertEqual(w.light_parts.count(), 1)

    def test_a_mask_of_its_own_that_is_painted(self):
        w, canvas = self.w, self.canvas
        w.light_kind.setCurrentIndex(w.light_kind.findData('brush'))
        w.add_light_button.click()
        self.app.processEvents()
        mask = self.mask()
        self.assertEqual((mask.kind, mask.strokes), ('brush', ()))
        self.assertEqual(canvas.brush, 'light')
        self.assertFalse(w.add_light_button.isChecked())
        self.paint((.3, .5), (.7, .5))
        self.assertEqual(len(self.mask().strokes), 1)
        before = canvas.radius
        self.key('brush_larger')                            # ] and [ are the mask brush's while it is in use
        self.assertGreater(canvas.radius, before)
        self.key('brush_smaller')
        self.assertAlmostEqual(canvas.radius, before)
        QTest.keyClick(canvas, Qt.Key.Key_Escape)
        self.app.processEvents()
        w._cancel_grade_tool()
        self.assertIsNone(canvas.brush)
        self.assertFalse(w.light_brush_button.isChecked())
        self.paint((.3, .2), (.7, .2))                      # the brush put down: nothing is painted
        self.assertEqual(len(self.mask().strokes), 1)
        w.light_brush_button.click()                        # 塗抹 takes it up again
        self.app.processEvents()
        self.assertEqual(canvas.brush, 'light')
        self.settled()
        self.assertEqual(self.mask().strokes[0][2][0][0], round(canvas.image_point(QPointF(self.at(.3, .5)))[0], 5))


if __name__ == '__main__':
    unittest.main()
