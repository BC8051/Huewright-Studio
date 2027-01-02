"""3.3: what the list of the mask page does to a mask (the eye, a name, a copy, turned round, intersected, deleted; the
switch that hides what all masks do), 總量, 白色 and 黑色 of a mask, and the records of all of it.

A mask that has none of it renders bit for bit as it did and has the record it had; the preview, the 100 % view and the
export agree; 3.2.0 opens a record that has them (see also docs/studio/MASK-PAGE-3.3.md for the run against its source)."""
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import zlib

import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit

import test_edit_qa28 as qa
from test_mask_items33 import EVERYWHERE, LEFT_HALF, apart, render, scene
from test_mask_page33 import KEYS_320, Page
from tone_relay import copy_settings, edit_state
from tone_relay.color import Color, build_cube
from tone_relay.imaging import LightMask, MaskPart, Optics, load_photo, render_color, resize_photo
from tone_relay.preview import PreviewRenderer
from tone_relay.retouch import Retouch

RADIAL = LightMask('radial', (.5, .5), (.8, .7), exposure=.8)


class Amount(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image = scene()

    def test_at_100_it_is_the_mask_it_was_and_the_fields_cost_nothing(self):
        mask = replace(LEFT_HALF, exposure=.7, contrast=.3, saturation=-.4, texture=.5)
        self.assertEqual(mask.amount, 1.)
        cover = np.random.default_rng(1).random((5, 7)).astype(np.float32)
        self.assertIs(mask.strength(cover), cover)                  # not a copy, not a product: the coverage itself
        np.testing.assert_array_equal(render(self.image, mask), render(self.image, replace(mask, name='左邊', amount=1.)))

    def test_it_scales_every_adjustment(self):
        wheels = test_items.WHEELS
        for fields in (dict(exposure=.6), dict(contrast=.5), dict(highlights=-.6), dict(shadows=.7), dict(saturation=.5),
                       dict(temperature=.6, tint=-.3), dict(texture=.4), dict(clarity=.4), dict(whites=.5, blacks=-.4), dict(hue=.4),
                       dict(wheels=tuple(replace(wheel, saturation=wheel.saturation / 2, luminance=wheel.luminance / 2)
                                         for wheel in wheels))):
            with self.subTest(fields=list(fields)):
                mask = replace(EVERYWHERE, **fields)
                once = render(self.image, mask)
                self.assertGreater(apart(once, self.image).max(), 200)
                np.testing.assert_array_equal(render(self.image, replace(mask, amount=0.)), render(self.image))
                double = {key: value * 2 if not isinstance(value, tuple) else tuple(
                    replace(wheel, saturation=wheel.saturation * 2, luminance=wheel.luminance * 2) for wheel in value)
                    for key, value in fields.items()}
                # (the wheels' shift is not in proportion to their numbers: twice the shift is near twice the numbers)
                self.assertLessEqual(apart(render(self.image, replace(mask, amount=2.)),
                                           render(self.image, replace(EVERYWHERE, **double))).max(),
                                     400 if 'wheels' in fields else 2)
                half = render(self.image, replace(mask, amount=.5))
                self.assertGreater(apart(half, self.image).max(), 60)
                self.assertGreater(apart(half, once).max(), 60)

    def test_zero_of_one_mask_leaves_the_others(self):
        other = replace(RADIAL, saturation=.5)
        np.testing.assert_array_equal(render(self.image, replace(LEFT_HALF, exposure=1., amount=0.), other),
                                      render(self.image, other))


class WhitesAndBlacks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image = scene()

    def test_everywhere_they_are_the_sliders_of_the_whole_photo(self):
        # As the wheels of a mask are compared with the global ones (test_mask_items33): with a fine table, on colours
        # within the display's range.
        grey = self.image.mean(axis=2, keepdims=True)
        image = np.rint(5000 + .85 * (grey + .3 * (self.image - grey))).astype(np.uint16)
        for values in (dict(whites=.8), dict(whites=-.8), dict(blacks=.8), dict(blacks=-.8), dict(whites=.5, blacks=-.6)):
            with self.subTest(**values):
                whole = render(image, cube=build_cube(fine=Color(**values), size=129))
                self.assertGreater(apart(whole, image).max(), 1500)
                mine = render(image, replace(EVERYWHERE, **values))
                inside = np.minimum(np.minimum(whole, 65535 - whole), np.minimum(mine, 65535 - mine)).min(axis=2) > 2000
                self.assertGreater(inside.mean(), .6)
                self.assertLess(apart(mine, whole)[inside].max(), 300)

    def test_where_they_act(self):
        ramp = np.repeat(np.linspace(0, 65535, 2000).astype(np.uint16)[None, :, None], 3, axis=2).repeat(8, axis=0)
        plain = render(ramp).astype(int)[4, :, 1]
        whites = render(ramp, replace(EVERYWHERE, whites=1.)).astype(int)[4, :, 1]
        blacks = render(ramp, replace(EVERYWHERE, blacks=1.)).astype(int)[4, :, 1]
        self.assertGreater((whites - plain)[1500:1950].min(), 500)          # the bright end goes up
        self.assertLessEqual(np.abs(whites - plain)[:600].max(), 1)         # the dark half stays
        self.assertGreater((blacks - plain)[:250].min(), 500)               # the dark end goes up
        self.assertLessEqual(np.abs(blacks - plain)[1300:].max(), 1)
        for line in (whites, blacks, render(ramp, replace(EVERYWHERE, whites=-1., blacks=-1.)).astype(int)[4, :, 1]):
            self.assertGreaterEqual(np.diff(line).min(), -1)                # still a ramp: nothing turns over
            self.assertLess(np.abs(np.diff(line[10:])).max(), 200)          # and without a step (lightness is steep at black itself)

    def test_half_covered_not_covered_and_above_white(self):
        from tone_relay import mask_grade
        mask = replace(LEFT_HALF, whites=.7, blacks=.6)
        plain, part, full = render(self.image), render(self.image, mask), render(self.image, replace(EVERYWHERE, whites=.7, blacks=.6))
        np.testing.assert_array_equal(part[:, 850:], plain[:, 850:])
        np.testing.assert_array_equal(part[:, :200], full[:, :200])
        linear = np.array([[[1.6, 1.4, 1.5], [0., 0., 0.], [1., 1., 1.], [.5, .4, .3], [.01, .02, .015]]], np.float32)
        out = mask_grade.tone(linear.copy(), (replace(EVERYWHERE, whites=1., blacks=-1.),), (np.ones((1, 5), np.float32),))
        self.assertTrue(np.isfinite(out).all() and out.min() >= 0.)
        np.testing.assert_allclose(out[0, 0], linear[0, 0], rtol=2e-3)      # light above white stays what it is
        np.testing.assert_allclose(out[0, 2], linear[0, 2], rtol=2e-3)      # white cannot get whiter
        self.assertLess(out[0, 4].max(), linear[0, 4].max())
        untouched = linear.copy()
        self.assertIs(mask_grade.tone(untouched, (LEFT_HALF,), (np.ones((1, 5), np.float32),)), untouched)

    def test_nothing_is_worked_out_when_unused(self):
        self.assertFalse(replace(EVERYWHERE, exposure=0.).active)
        self.assertTrue(replace(EVERYWHERE, whites=.1).lights and replace(EVERYWHERE, blacks=-.1).active)


class Hue(unittest.TestCase):
    def test_colours_go_round_the_circle_and_keep_their_lightness(self):
        from tone_relay.color import linear_to_lab, srgb_to_linear, as_float
        grey = scene().mean(axis=2, keepdims=True)
        image = np.rint(16000 + .5 * (grey + .25 * (scene() - grey))).astype(np.uint16)     # soft colours, well inside the range

        def lab(pixels):
            return linear_to_lab(srgb_to_linear(as_float(pixels)).reshape(-1, 3))
        before = lab(image)
        for degrees in (-180, -90, 35, 120, 180):
            turned = lab(render(image, replace(EVERYWHERE, hue=degrees / 100)))
            self.assertLess(np.abs(turned[:, 0] - before[:, 0]).max(), .004)
            strong = np.hypot(before[:, 1], before[:, 2]) > .02
            self.assertLess(np.abs(np.hypot(turned[:, 1], turned[:, 2]) - np.hypot(before[:, 1], before[:, 2]))[strong].max(), .004)
            moved = np.degrees(np.arctan2(turned[:, 2], turned[:, 1]) - np.arctan2(before[:, 2], before[:, 1]))[strong]
            self.assertLess(np.abs((moved - degrees + 180) % 360 - 180).max(), 3., degrees)
        twice = render(image, replace(EVERYWHERE, hue=1.8), replace(EVERYWHERE, hue=1.8))     # all the way round
        self.assertLess(apart(twice, image).max(), 40)
        np.testing.assert_array_equal(render(image, replace(EVERYWHERE, hue=0., exposure=.3)),
                                      render(image, replace(EVERYWHERE, exposure=.3)))
        half = render(image, replace(LEFT_HALF, hue=.9))
        np.testing.assert_array_equal(half[:, 850:], render(image)[:, 850:])
        line = render(np.full((40, 900, 3), (30000, 24000, 20000), np.uint16), replace(LEFT_HALF, hue=1.2))[20].astype(int)
        self.assertLess(np.abs(np.diff(line, axis=0)).max(), 300)           # the edge is a slope, not a step

    def test_grey_stays_grey_and_light_above_white_stays(self):
        from tone_relay import mask_grade
        linear = np.array([[[.2, .2, .2], [1.7, 1.5, 1.6], [0., 0., 0.], [1., 1., 1.], [.6, .2, .1]]], np.float32)
        out = mask_grade.turn(linear.copy(), (replace(EVERYWHERE, hue=1.2),), (np.ones((1, 5), np.float32),))
        self.assertTrue(np.isfinite(out).all())
        np.testing.assert_allclose(out[0, [0, 2, 3]], linear[0, [0, 2, 3]], atol=2e-3)
        self.assertGreater(out[0, 1].max(), 1.)
        self.assertGreater(np.abs(out[0, 4] - linear[0, 4]).max(), .1)
        self.assertGreaterEqual(out.min(), -1e-4)


class Hidden(unittest.TestCase):
    def test_a_hidden_mask_does_nothing_and_asks_for_no_selection(self):
        from tone_relay.imaging import render_mask_requests
        image = scene()
        mask = LightMask('subject', (.5, .5), (.75, .5), exposure=1., feather=0., hidden=True)
        self.assertFalse(mask.active)
        np.testing.assert_array_equal(render(image, mask, replace(LEFT_HALF, exposure=.5), ai_mattes={}),
                                      render(image, replace(LEFT_HALF, exposure=.5), ai_mattes={}))
        self.assertEqual(render_mask_requests(Optics(masks=(mask,))), ())
        self.assertEqual([m.kind for m in render_mask_requests(Optics(masks=(mask,)), include_overlays=True)], ['subject'])
        self.assertFalse(Optics(masks=(mask,)).active)

    def test_turned_round_as_a_whole(self):
        mask = replace(LEFT_HALF, parts=(MaskPart('radial', 'subtract', (.2, .5), (.3, .7)),))
        cover = mask.coverage((60, 90))
        np.testing.assert_allclose(replace(mask, flipped=True).coverage((60, 90)), 1 - cover, atol=1e-6)
        np.testing.assert_array_equal(replace(mask, flipped=True).coverage((60, 90), 10, 30, cols=slice(5, 40)),
                                      (1 - cover)[10:30, 5:40])
        self.assertFalse(np.allclose(replace(mask, inverted=True).coverage((60, 90)), 1 - cover, atol=.05))


class Agreement(unittest.TestCase):
    """The preview, the 100 % view (a region, and the drag of one) and the export."""
    MASKS = (replace(LEFT_HALF, exposure=.5, whites=.6, blacks=-.5, amount=1.6, name='左', hue=.7),
             replace(EVERYWHERE, whites=-.4, contrast=.2, amount=.4),
             replace(RADIAL, blacks=.7, texture=.5, amount=2., flipped=True, parts=(MaskPart('linear', 'subtract', (.1, .1), (.6, .7)),)),
             replace(RADIAL, exposure=2., hidden=True))

    def test_a_region_and_the_drag_are_the_whole_render(self):
        from tone_relay.color_gpu import accelerator
        self.addCleanup(accelerator.set_enabled, accelerator.enabled)
        accelerator.set_enabled(False)
        image = scene(9, (900, 1350))
        colour = (None, .65, .85, .4, Color(exposure=.4, contrast=.2), None)
        for masks in (self.MASKS, *((mask,) for mask in self.MASKS[:3])):
            optics = Optics(masks=masks)
            settled = PreviewRenderer(scopes=False)
            pixels, *_ = settled.render(image, colour, optics, Retouch(), (), None)
            whole = render_color(image, build_cube(*colour[:5]), optics, use_gpu=False, workers=2)
            self.assertLessEqual(apart(whole, pixels).max(), 1)
            self.assertGreater(apart(whole, render_color(image, build_cube(*colour[:5]), use_gpu=False)).max(), 500)
            live = PreviewRenderer(live=True)
            for x0, y0, x1, y1 in ((200, 100, 900, 640), (0, 0, 1350, 900), (1001, 333, 1350, 900)):
                frame, *_ = live.render(image, colour, optics, Retouch(), (), None, base=settled.base,
                                        region=(x0, y0, x1, y1), workers=2)
                self.assertLessEqual(apart(frame, pixels[y0:y1, x0:x1]).max(), 1)
                part = render_color(image, build_cube(*colour[:5]), optics, use_gpu=False, region=(x0, y0, x1, y1),
                                    maps_source=resize_photo(image, 1100))
                self.assertLessEqual(apart(part, pixels[y0:y1, x0:x1]).max(), 1)

    def test_the_export_is_the_preview(self):
        from tone_relay.color_gpu import accelerator
        from tone_relay.exports import Formats, export_photo
        self.addCleanup(accelerator.set_enabled, accelerator.enabled)
        accelerator.set_enabled(False)
        with TemporaryDirectory() as folder:
            folder = Path(folder)
            Image.fromarray((scene(11, (600, 900)) >> 8).astype(np.uint8)).save(folder / 'a.png')
            image = load_photo(folder / 'a.png').image
            optics = Optics(masks=self.MASKS)
            state = edit_state.EditSettings(optics=optics)
            files = export_photo(folder / 'a.png', folder, 'out', Formats(tiff=True), build_cube(), optics, state=state)
            import tifffile
            written = tifffile.imread(files[0])
            self.assertEqual((written.dtype, written.shape), (np.uint16, image.shape))
            pixels, *_ = PreviewRenderer(scopes=False).render(image, (None, 1., 1., 0., Color(), None), optics, Retouch(), (), None)
            self.assertLessEqual(apart(written, pixels).max(), 1)
            self.assertGreater(apart(written, image).max(), 2000)


class Records(unittest.TestCase):
    @staticmethod
    def stored(*masks):
        return edit_state.encode_state(edit_state.EditSettings(optics=Optics(masks=masks)))

    @staticmethod
    def data(record):
        return json.loads(zlib.decompress(record))['settings']

    def test_a_mask_without_them_has_the_record_it_had(self):
        data = self.data(self.stored(RADIAL, replace(LEFT_HALF, operation='union', operand='sky')))
        self.assertEqual([list(mask) for mask in data['optics']['masks']], [KEYS_320] * 2)
        self.assertNotIn('features', data)

    def test_they_are_stored_read_and_an_earlier_build_is_told(self):
        mask = replace(LEFT_HALF, name='天空 暗一點', hidden=True, amount=1.5, whites=.3, blacks=-.2, flipped=True)
        data = self.data(self.stored(mask))
        self.assertEqual(list(data['optics']['masks'][0])[len(KEYS_320):], ['name', 'hidden', 'amount', 'whites', 'blacks', 'flipped'])
        self.assertEqual(data['features'], {'masks': 4})
        notes = {}
        self.assertEqual(edit_state.decode_state(self.stored(mask), notes).optics.masks, (mask,))
        self.assertEqual(notes, {})
        for one, level in ((dict(name='x'), None), (dict(hidden=True), 4), (dict(amount=.9), 4), (dict(whites=.1), 4),
                           (dict(blacks=.1), 4), (dict(flipped=True), 4), (dict(hue=-.3), 4)):
            data = self.data(self.stored(replace(LEFT_HALF, **one)))
            self.assertEqual(list(data['optics']['masks'][0])[len(KEYS_320):], list(one))
            self.assertEqual(data.get('features'), {'masks': level} if level else None, one)

    def test_what_320_reads_of_it(self):
        """3.2.0 takes a stored mask by the names it knows (`edit_state.decode_state` of release/3.2.0: m['kind'],
        m.get(...)) and says that the edit is of a later version: here the same reading, done by its rules."""
        mask = replace(LEFT_HALF, exposure=.4, name='x', hidden=True, amount=1.5, whites=.3, blacks=-.2)
        stored = self.data(self.stored(mask))['optics']['masks'][0]
        known = {key: stored[key] for key in KEYS_320}
        self.assertEqual(known, self.data(self.stored(replace(LEFT_HALF, exposure=.4)))['optics']['masks'][0])

    def test_what_makes_no_sense_is_read_as_the_default_or_the_limit(self):
        record = self.stored(LEFT_HALF)

        def broken(**values):
            data = json.loads(zlib.decompress(record))
            data['settings']['optics']['masks'][0].update(values)
            return edit_state.decode_state(zlib.compress(json.dumps(data).encode())).optics.masks[0]
        for value in ('x', None, [1], {}, float('inf'), float('nan')):
            self.assertEqual(broken(amount=value, whites=value, blacks=value, hidden=value, flipped=value,
                                    name=value if not isinstance(value, str) else ''), LEFT_HALF)
        far = broken(amount=9, whites=-7, blacks=7, name='長' * 200, hidden=1, flipped='yes')
        self.assertEqual((far.amount, far.whites, far.blacks, len(far.name), far.hidden, far.flipped), (2., -1., 1., 60, False, False))
        self.assertEqual(broken(amount=-3).amount, 0.)
        self.assertEqual((broken(hue=9).hue, broken(hue=-9).hue, broken(hue='x').hue), (1.8, -1.8, 0.))
        self.assertEqual(broken(amount=True).amount, 1.)
        render(scene(3, (90, 120)), far)

    def test_copied_with_the_masks(self):
        source = edit_state.EditSettings(optics=Optics(masks=(replace(LEFT_HALF, name='a', amount=.5, whites=.2, hidden=True),)))
        self.assertEqual(copy_settings.modified(source), {'masks'})
        self.assertEqual(copy_settings.chosen(source, edit_state.EditSettings(), {'masks'})['optics'].masks, source.optics.masks)


class ListOperations(Page):
    def setUp(self):
        super().setUp()
        self.open()
        self.put(replace(LEFT_HALF, exposure=1.), RADIAL)

    def menu(self, row, title, sub=None):
        menu = self.rows()[row].more.menu()
        action = next(action for action in menu.actions() if action.text() == title)
        if sub is not None:
            action = next(item for item in action.menu().actions() if item.text() == sub)
        self.assertTrue(action.isEnabled(), title)
        action.trigger()
        self.pump()

    def names(self):
        return [item.name.text() for item in self.rows()]

    def test_the_eye_hides_one_mask_and_shows_it_again(self):
        w = self.w
        both = w.preview_pixels.copy()
        self.click(self.place(self.rows()[0].eye))
        self.settled()
        self.assertEqual([mask.hidden for mask in self.masks()], [True, False])
        self.assertTrue(self.rows()[0].property('dimmed'))
        only = w.preview_pixels.copy()
        self.assertGreater(apart(both, only).max(), 3000)
        expected = render_color(w.current.photo.image, build_cube(), Optics(masks=(RADIAL,)), use_gpu=False)
        self.assertLessEqual(apart(only, expected).max(), 1)
        self.assertEqual(len(self.masks()), 2)                      # it is kept, with its settings
        self.assertEqual(self.masks()[0].exposure, 1.)
        self.click(self.place(self.rows()[0].eye))
        self.settled()
        self.assertFalse(self.masks()[0].hidden)
        np.testing.assert_array_equal(w.preview_pixels, both)
        self.type(Qt.Key.Key_Z, qa.CTRL)                            # an edit like any other
        self.assertTrue(self.masks()[0].hidden)

    def test_rename_by_the_menu_and_by_a_double_click(self):
        w, panel = self.w, self.page.list_panel
        self.menu(1, '重新命名')
        editor = QApplication.focusWidget()
        self.assertIsInstance(editor, QLineEdit)
        self.assertEqual(editor.text(), '遮罩 2')
        QTest.keyClicks(editor, 'BLR ')                             # (the old name was selected: typing replaces it)
        editor.insert('臉 亮一點')
        self.assertEqual(len(self.masks()), 2)                      # B, L, R typed into a name make no mask
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.pump()
        self.assertEqual((self.masks()[1].name, self.names()), ('BLR 臉 亮一點', ['遮罩 1', 'BLR 臉 亮一點']))
        self.assertNotIsInstance(QApplication.focusWidget(), QLineEdit)
        QTest.mouseDClick(w.windowHandle(), qa.LEFT, qa.PLAIN, self.place(self.rows()[0].name))
        self.pump()
        editor = QApplication.focusWidget()
        self.assertIsInstance(editor, QLineEdit)
        QTest.keyClicks(editor, 'brl')
        QTest.keyClick(editor, Qt.Key.Key_Delete)
        QTest.keyClick(editor, Qt.Key.Key_Escape)                   # Esc: the name stays what it was, the page stays
        self.pump()
        self.assertEqual((self.masks()[0].name, len(self.masks())), ('', 2))
        self.assertIs(w.pages.currentWidget(), self.page)
        self.assertIsNone(self.canvas.draw_light)
        self.menu(1, '重新命名')
        editor = QApplication.focusWidget()
        editor.clear()
        QTest.keyClick(editor, Qt.Key.Key_Return)                   # no name: the one the program gives
        self.pump()
        self.assertEqual((self.masks()[1].name, self.names()), ('', ['遮罩 1', '遮罩 2']))
        self.click(self.place(self.rows()[1].name))
        self.assertEqual(self.page.mask_title.text(), '遮罩 2')

    def test_duplicate_invert_and_duplicate_inverted(self):
        w = self.w
        self.menu(0, '複製')
        # (owner 2027-01-02: a mask keeps the number it was made with; the copy gets the next free one: test_mask_numbers33)
        self.assertEqual(self.names(), ['遮罩 1', '遮罩 3', '遮罩 2'])
        self.assertEqual(self.masks()[1], replace(self.masks()[0], number=3))
        self.assertEqual(w.light_picker.currentRow(), 1)
        self.menu(2, '反轉')                                          # a single shape: as 反轉 of its shape
        self.assertEqual((self.masks()[2].inverted, self.masks()[2].flipped), (True, False))
        self.assertTrue(w.invert_light.isChecked())
        self.menu(2, '反轉')
        self.assertEqual(self.masks()[2], replace(RADIAL, number=2))
        self.put(replace(LEFT_HALF, exposure=1., parts=(MaskPart('radial', 'subtract', (.2, .5), (.3, .7)),)))
        before = self.masks()[0].coverage((60, 90))
        self.menu(0, '複製並反轉')
        self.assertEqual(self.names(), ['遮罩 1', '遮罩 2'])
        copy = self.masks()[1]
        self.assertTrue(copy.flipped and not copy.inverted and copy.exposure == 1.)
        np.testing.assert_allclose(copy.coverage((60, 90)), 1 - before, atol=1e-6)
        self.settled()
        picture = self.rows()[1].thumb.pixmap().toImage()
        first = self.rows()[0].thumb.pixmap().toImage()
        at = QPoint(12, picture.height() // 2)
        self.assertGreater(abs(picture.pixelColor(at).red() - first.pixelColor(at).red()), 150)   # its picture is the negative
        self.put(*[RADIAL] * 12)
        menu = self.rows()[0].more.menu()
        self.assertEqual([action.isEnabled() for action in menu.actions() if action.text() in ('複製', '複製並反轉')], [False, False])

    def test_intersect_with_and_delete(self):
        w = self.w
        self.menu(1, '相交於…', '線性漸層')
        self.assertEqual((w.light_picker.currentRow(), self.canvas.draw_light), (1, 'linear'))
        self.press(self.on_photo(.3, .3))
        self.move(self.on_photo(.5, .5))
        self.move(self.on_photo(.6, .6))
        self.release()
        self.settled()
        self.assertEqual([(part.kind, part.mode) for part in self.masks()[1].parts], [('linear', 'intersect')])
        self.assertEqual(self.rows()[1].parts[1].text(), '∩ 線性漸層')
        self.menu(0, '相交於…', '亮度 · 高光')
        self.assertEqual([(part.kind, part.mode) for part in self.masks()[0].parts], [('bright_range', 'intersect')])
        self.menu(0, '刪除')
        self.assertEqual([mask.kind for mask in self.masks()], ['radial'])
        self.assertEqual(self.names(), ['遮罩 2'])                    # (deleting does not renumber)
        self.type(Qt.Key.Key_Z, qa.CTRL)
        self.assertEqual(len(self.masks()), 2)

    def test_the_switch_hides_what_all_masks_do_and_changes_nothing(self):
        w, page = self.w, self.page
        button = page.list_panel.all_button
        with_masks, state, steps = w.preview_pixels.copy(), self.masks(), len(w.undo_history)
        self.click(self.place(button))
        self.settled()
        self.assertTrue(page.all_off and button.isChecked())
        self.assertEqual(button.text(), '顯示全部效果')
        plain = render_color(w.current.photo.image, build_cube(), Optics(), use_gpu=False)
        self.assertLessEqual(apart(w.preview_pixels, plain).max(), 1)
        self.assertEqual((self.masks(), len(w.undo_history)), (state, steps))      # not an edit: nothing to undo
        self.assertEqual(w._snapshot(w.current).optics.masks, state)                # what is exported has its masks
        w.show_light_range.setChecked(True)
        self.pump()
        self.assertFalse(self.canvas.grade_overlay.isNull())                        # the mask itself can still be looked at
        w.light_knobs['exposure'].slider.setValue(150)                              # and worked on
        self.settled()
        self.assertEqual(self.masks()[0].exposure, 1.5)
        self.assertLessEqual(apart(w.preview_pixels, plain).max(), 1)
        self.click(self.place(button))
        self.settled()
        self.assertGreater(apart(w.preview_pixels, plain).max(), 3000)
        self.assertEqual(button.text(), '隱藏全部效果')

    def test_amount_whites_and_blacks_on_the_page(self):
        w, page = self.w, self.page
        knobs = w.light_knobs
        self.assertTrue(page.folds['light'].isAncestorOf(knobs['whites']) and page.folds['light'].isAncestorOf(knobs['blacks']))
        self.assertTrue(knobs['amount'].isVisibleTo(w))
        self.assertEqual((knobs['amount'].value, knobs['amount'].slider.minimum(), knobs['amount'].slider.maximum()), (100, 0, 200))
        before = w.preview_pixels.copy()
        self.press(self.handle(knobs['amount'].slider))             # a drag of 總量 is live and one step of the history
        steps = len(w.undo_history)
        self.move(self.pointer + QPoint(30, 0))
        self.move(self.pointer + QPoint(30, 0))
        self.release()
        self.settled()
        amount = self.masks()[0].amount
        self.assertGreater(amount, 1.2)
        self.assertEqual(len(w.undo_history), steps + 1)
        expected = render_color(w.current.photo.image, build_cube(), w.current.optics, use_gpu=False)
        self.assertLessEqual(apart(w.preview_pixels, expected).max(), 1)
        self.assertGreater(apart(w.preview_pixels, before).max(), 1000)
        knobs['whites'].slider.setValue(40)
        knobs['blacks'].slider.setValue(-30)
        self.assertEqual((self.masks()[0].whites, self.masks()[0].blacks), (.4, -.3))
        self.click(self.place(self.rows()[1].name))                 # each mask has its own
        self.assertEqual((knobs['amount'].value, knobs['whites'].value, knobs['blacks'].value), (100, 0, 0))
        self.click(self.place(self.rows()[0].name))
        self.assertEqual((knobs['amount'].value, knobs['whites'].value, knobs['blacks'].value), (round(amount * 100), 40, -30))
        page.folds['color'].set_expanded(True)
        self.assertTrue(page.folds['color'].isAncestorOf(knobs['hue']))
        self.assertEqual((knobs['hue'].slider.minimum(), knobs['hue'].slider.maximum()), (-180, 180))
        knobs['hue'].slider.setValue(90)
        self.assertEqual(self.masks()[0].hue, .9)
        self.click(self.place(page.folds['color'].reset_button))
        self.assertEqual((self.masks()[0].hue, knobs['hue'].value), (0., 0))
        self.click(self.place(page.folds['light'].reset_button))    # 重設 of 亮度: its sliders, not 總量
        mask = self.masks()[0]
        self.assertEqual((mask.whites, mask.blacks, mask.exposure, mask.amount), (0., 0., 0., amount))
        QTest.mouseDClick(w.windowHandle(), qa.LEFT, qa.PLAIN, self.handle(knobs['amount'].slider))
        self.pump()
        self.assertEqual(self.masks()[0].amount, 1.)

    def test_a_record_of_33_comes_back_as_it_was(self):
        w = self.w
        self.click(self.place(self.rows()[0].eye))
        w.light_knobs['amount'].slider.setValue(150)
        self.menu(0, '重新命名')
        QTest.keyClicks(QApplication.focusWidget(), 'sky')
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Return)
        self.pump()
        masks = self.masks()
        record = edit_state.encode_state(edit_state.EditSettings(optics=w.current.optics))
        self.assertEqual(edit_state.decode_state(record).optics.masks, masks)
        self.show(1)
        self.show(0)
        self.assertEqual(self.names(), ['sky', '遮罩 2'])
        self.assertTrue(self.rows()[0].property('dimmed'))


import test_mask_items33 as test_items  # noqa: E402

if __name__ == '__main__':
    unittest.main()
