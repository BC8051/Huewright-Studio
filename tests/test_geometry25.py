"""Studio 2.5 (2026-12-24): geometry - turns, mirror, straighten, Lightroom's Geometry sliders and Upright.

Owner: the crop needs a visible button, and "Lightroom 的那個 geometry 一些功能也幫我全部做進去". The geometry is one
projective transform of the finished picture (geometry.py): the canvas draws the developed frame through it, an
export warps the finished frame and cuts the crop out of the result, and every position the other tools keep
stays a position in the developed frame. Upright (upright.py) finds the sliders that make a photo's lines upright.
"""
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from tone_relay import copy_settings, edit_state, geometry as geo, upright  # noqa: E402
from tone_relay.crop import FULL, crop_pixels  # noqa: E402
from tone_relay.edit_state import EditSettings, look_digest  # noqa: E402
from tone_relay.geometry import Geometry  # noqa: E402


def through(matrix, points):
    """Points (n, 2) through a 3x3 matrix."""
    out = np.column_stack([points, np.ones(len(points))]) @ matrix.T
    return out[:, :2] / out[:, 2:]


def lean(matrix, line):
    """Degrees a line (x0, y0, x1, y1) is from the nearer of vertical and horizontal after `matrix`."""
    (x0, y0), (x1, y1) = through(matrix, np.array(line, float).reshape(2, 2))
    angle = np.degrees(np.arctan2(y1 - y0, x1 - x0))
    return abs((angle + 45) % 90 - 45)


class Numbers(unittest.TestCase):
    def test_a_plain_geometry_changes_nothing(self):
        g = Geometry()
        self.assertTrue(g.plain)
        self.assertFalse(g.warped)
        frame = np.arange(40 * 60 * 3, dtype=np.uint16).reshape(40, 60, 3)
        self.assertIs(geo.apply_pixels(frame, g), frame)
        matrix, size = geo.matrix(g, 60, 40)
        np.testing.assert_allclose(matrix, np.eye(3), atol=1e-12)
        self.assertEqual(size, (60, 40))
        self.assertTrue(replace(g, constrain=True, upright='auto').plain)       # (these two move no pixel)

    def test_turns_and_mirrors_move_pixels_exactly_and_as_they_are_seen(self):
        frame = np.arange(4 * 6 * 3, dtype=np.uint16).reshape(4, 6, 3)
        right = lambda image: np.rot90(image, -1)
        g, seen = Geometry(), frame
        for step in ('right', 'mirror', 'right', 'mirror_v', 'left', 'left', 'mirror', 'right', 'mirror_v'):
            if step == 'right':
                g, seen = geo.turned(g, 1), right(seen)
            elif step == 'left':
                g, seen = geo.turned(g, -1), np.rot90(seen, 1)
            elif step == 'mirror':
                g, seen = geo.mirrored(g), seen[:, ::-1]
            else:
                g, seen = geo.mirrored(g, True), seen[::-1]
            np.testing.assert_array_equal(geo.apply_pixels(frame, g), seen, step)
            self.assertFalse(g.warped)
            self.assertEqual(geo.output_size(g, (6, 4)), (seen.shape[1], seen.shape[0]))
            # The matrix says the same: where the first pixel's centre goes.
            matrix, size = geo.matrix(g, 6, 4)
            self.assertEqual(size, (seen.shape[1], seen.shape[0]))
            x, y = through(matrix, np.array([[.5, .5]]))[0]
            np.testing.assert_array_equal(seen[int(y), int(x)], frame[0, 0])

    def test_the_crop_turns_with_the_picture(self):
        frame = np.arange(40 * 60 * 3, dtype=np.uint16).reshape(40, 60, 3)
        window = (.1, .25, .6, .75)
        for quarter in (1, 2, 3, -1):
            g = geo.turned(Geometry(), quarter)
            np.testing.assert_array_equal(crop_pixels(geo.apply_pixels(frame, g), geo.turn_crop(window, quarter)),
                                          np.rot90(crop_pixels(frame, window), -quarter))
        for vertical in (False, True):
            g = geo.mirrored(Geometry(), vertical)
            cut = crop_pixels(frame, window)
            np.testing.assert_array_equal(crop_pixels(geo.apply_pixels(frame, g), geo.mirror_crop(window, vertical)),
                                          cut[::-1] if vertical else cut[:, ::-1])

    def test_the_sliders_move_the_picture_as_lightrooms_do(self):
        corners = lambda **values: geo.picture(Geometry(**values), 600, 400)
        top = lambda quad: quad[1, 0] - quad[0, 0]
        bottom = lambda quad: quad[2, 0] - quad[3, 0]
        left = lambda quad: quad[3, 1] - quad[0, 1]
        right = lambda quad: quad[2, 1] - quad[1, 1]
        self.assertGreater(top(corners(vertical=-50)), bottom(corners(vertical=-50)))      # negative: the top wider
        self.assertLess(top(corners(vertical=50)), bottom(corners(vertical=50)))
        self.assertGreater(left(corners(horizontal=-50)), right(corners(horizontal=-50)))  # negative: the left taller
        for values in ({'vertical': -70}, {'horizontal': 40}, {'rotate': 7}, {'angle': -20}, {'aspect': 60},
                       {'vertical': 30, 'horizontal': -30, 'rotate': 5}):
            matrix, size = geo.matrix(Geometry(**values), 600, 400)
            self.assertEqual(size, (600, 400))
            np.testing.assert_allclose(through(matrix, np.array([[300., 200.]]))[0], (300, 200), atol=1e-9)   # the centre stays
        quad = corners(angle=10)                                                           # positive: to the right
        self.assertGreater(quad[1, 1], quad[0, 1])
        np.testing.assert_allclose(corners(scale=150), [[-.25, -.25], [1.25, -.25], [1.25, 1.25], [-.25, 1.25]], atol=1e-9)
        np.testing.assert_allclose(corners(x=100)[:, 0], [.5, 1.5, 1.5, .5], atol=1e-9)
        np.testing.assert_allclose(corners(y=-100)[:, 1], [-.5, -.5, .5, .5], atol=1e-9)
        wide = corners(aspect=100)
        self.assertAlmostEqual((wide[1, 0] - wide[0, 0]) / (wide[3, 1] - wide[0, 1]), geo.STRETCH)

    def test_the_pixels_follow_the_matrix_and_the_rest_is_white(self):
        frame = np.full((400, 600, 3), 20000, np.uint16)
        frame[190:210, 440:460] = (65535, 0, 0)
        g = Geometry(angle=12, vertical=-30, horizontal=10)
        out = geo.apply_pixels(frame, g)
        self.assertEqual((out.shape, out.dtype), (frame.shape, frame.dtype))
        x, y = through(geo.matrix(g, 600, 400)[0], np.array([[450., 200.]]))[0]
        ys, xs = np.nonzero((out[..., 0] > 50000) & (out[..., 1] < 12000))
        self.assertAlmostEqual(xs.mean(), x - .5, delta=1.)
        self.assertAlmostEqual(ys.mean(), y - .5, delta=1.)
        self.assertTrue((out[0, 0] == 65535).all())                            # outside the picture
        small = geo.apply_pixels((frame >> 8).astype(np.uint8), g)
        self.assertTrue((small[0, 0] == 255).all())

    def test_a_constrained_crop_lies_inside_the_picture_and_keeps_its_shape(self):
        for g in (Geometry(angle=10), Geometry(angle=-33), Geometry(vertical=-60), Geometry(horizontal=45, rotate=4),
                  Geometry(scale=70), geo.turned(Geometry(angle=8), 1)):
            window = geo.constrained(FULL, g, 600, 400)
            quad = geo.picture(g, 600, 400)
            corners = np.array([[window[0], window[1]], [window[2], window[1]], [window[2], window[3]], [window[0], window[3]]])
            self.assertTrue(geo._inside(quad, corners, slack=1e-6), g)
            self.assertAlmostEqual((window[2] - window[0]) / (window[3] - window[1]), 1., places=6)
            self.assertGreater(window[2] - window[0], .3)
            grown = (np.array(window) - .5) * 1.03 + .5                        # and it is as large as it can be
            bigger = np.array([[grown[0], grown[1]], [grown[2], grown[1]], [grown[2], grown[3]], [grown[0], grown[3]]])
            self.assertFalse(geo._inside(quad, bigger), g)
        inside = (.4, .4, .6, .6)
        self.assertEqual(geo.constrained(inside, Geometry(angle=10), 600, 400), inside)
        self.assertEqual(geo.constrained(FULL, Geometry(), 600, 400), FULL)

    def test_a_stored_geometry_is_made_safe(self):
        g = Geometry(turns=3, flip=True, angle=-12.5, vertical=40, horizontal=-10, rotate=2.5, aspect=20, scale=120, x=5,
                     y=-7, constrain=True, upright='guided', guides=(((.1, .2), (.15, .9)), ((.8, .1), (.7, .9))))
        self.assertEqual(geo.decode(json.loads(json.dumps(geo.encode(g)))), g)
        self.assertEqual(geo.decode(None), Geometry())
        self.assertEqual(geo.decode('x'), Geometry())
        odd = geo.decode({'turns': 7, 'angle': 900, 'vertical': 'x', 'scale': float('nan'), 'rotate': -99, 'upright': 'no',
                          'guides': [[[0, 0], [1, 2]], 'x', [[.1, .1]], [[0, 0], [float('nan'), 1]]]})
        self.assertEqual((odd.turns, odd.angle, odd.vertical, odd.scale, odd.rotate, odd.upright), (3, 45., 0., 100., -10., 'off'))
        self.assertEqual(odd.guides, (((0., 0.), (1., 1.)),))


class Distortion(unittest.TestCase):
    """Lightroom's manual Distortion: the one Geometry slider that is not a projective transform. It bends the
    loaded frame of any photo (raw_engine.RawOptions.distortion, imaging.load_photo)."""

    def lined(self):
        frame = np.full((400, 600, 3), 200, np.uint8)
        frame[:, 100:103] = 0                                       # a straight line, a sixth in from the left
        return frame

    def line_at(self, frame, row):
        return float(np.average(np.arange(300), weights=np.maximum(190. - frame[row, :300, 0], 0)))

    def test_it_bends_straight_lines_and_keeps_the_frame_filled(self):
        frame = self.lined()
        self.assertIs(geo.distort(frame, 0), frame)
        out = geo.distort(frame, 60)                                # takes out barrel: the middle is drawn smaller
        self.assertEqual((out.shape, out.dtype), (frame.shape, frame.dtype))
        self.assertGreater(self.line_at(out, 200), self.line_at(out, 5) + 4)       # the line bows towards the middle
        back = geo.distort(frame, -60)
        self.assertLess(self.line_at(back, 200), self.line_at(back, 5) - 4)        # and away from it
        flat = np.full((300, 500, 3), 30000, np.uint16)
        for amount in (-100, -35, 35, 100):                         # nothing from outside the frame comes in
            bent = geo.distort(flat, amount)
            self.assertEqual((int(bent.min()), int(bent.max())), (30000, 30000), amount)
        marked = np.zeros((301, 501), np.uint8)
        marked[150, 250] = 255
        self.assertEqual(np.unravel_index(geo.distort(marked, 80).argmax(), marked.shape), (150, 250))    # the centre stays
        tall = np.random.default_rng(3).integers(0, 255, (700, 90, 3), dtype=np.uint8)                    # more rows than one pass
        self.assertEqual(geo.distort(tall, 20).shape, tall.shape)

    def test_it_is_a_setting_of_the_photo_that_older_records_do_not_have(self):
        from tone_relay.raw_engine import LEGACY, RawOptions
        from tone_relay.same_scene import decode_digest
        from tone_relay.film_negative import Negative
        self.assertEqual(LEGACY.distortion, 0.)
        for bad in (101, -100.5, float('nan')):
            with self.assertRaises(ValueError):
                RawOptions(distortion=bad)
        state = EditSettings(raw=replace(LEGACY, distortion=-35.))
        self.assertEqual(edit_state.decode_state(edit_state.encode_state(state)).raw.distortion, -35.)
        data = json.loads(zlib.decompress(edit_state.encode_state(state)))
        del data['settings']['raw']['distortion']
        self.assertEqual(edit_state.decode_state(zlib.compress(json.dumps(data).encode())).raw, LEGACY)
        # A stored match stays valid for photos without it, and is asked again for a photo that has it.
        plain = {name: value for name, value in LEGACY.__dict__.items() if name != 'distortion'}
        self.assertEqual(decode_digest(LEGACY, Negative()), decode_digest(replace(LEGACY, **plain), Negative()))
        self.assertNotEqual(decode_digest(LEGACY, Negative()), decode_digest(replace(LEGACY, distortion=10.), Negative()))
        # It is copied with the geometry, not with the develop's detail settings.
        self.assertEqual(copy_settings.complete(), [])
        source = EditSettings(raw=replace(LEGACY, distortion=20.))
        self.assertEqual(copy_settings.modified(source), {'geometry'})
        self.assertEqual(copy_settings.chosen(source, EditSettings(), {'geometry'})['raw'].distortion, 20.)
        self.assertEqual(copy_settings.chosen(source, EditSettings(), {'detail'})['raw'].distortion, 0.)

    def test_any_photo_is_loaded_bent(self):
        from tone_relay.imaging import load_photo
        from tone_relay.raw_engine import LEGACY
        with TemporaryDirectory() as folder:
            Image.fromarray(self.lined()).save(Path(folder) / 'a.png')
            plain = load_photo(Path(folder) / 'a.png').image
            bent = load_photo(Path(folder) / 'a.png', raw_options=replace(LEGACY, distortion=60.)).image
            np.testing.assert_array_equal(bent, geo.distort(plain, 60.))
            self.assertFalse(np.array_equal(bent, plain))
            small = load_photo(Path(folder) / 'a.png', 300, raw_options=replace(LEGACY, distortion=60.)).image
            self.assertEqual(max(small.shape[:2]), 300)
            self.assertGreater(self.line_at((small >> 8).astype(np.uint8), 100), self.line_at((small >> 8).astype(np.uint8), 3) + 1.5)


class Records(unittest.TestCase):
    def test_the_geometry_is_kept_and_an_earlier_record_has_none(self):
        g = Geometry(turns=1, angle=3.5, vertical=-20, constrain=True, guides=(((.1, .2), (.15, .9)),))
        state = EditSettings(geometry=g)
        self.assertEqual(edit_state.decode_state(edit_state.encode_state(state)).geometry, g)
        data = json.loads(zlib.decompress(edit_state.encode_state(state)))
        del data['settings']['geometry']
        self.assertEqual(edit_state.decode_state(zlib.compress(json.dumps(data).encode())).geometry, Geometry())
        self.assertEqual(look_digest(state), look_digest(edit_state.decode_state(edit_state.encode_state(state))))
        self.assertNotEqual(look_digest(state), look_digest(EditSettings()))

    def test_it_is_a_group_of_its_own_when_settings_are_copied_and_off_at_first(self):
        self.assertEqual(copy_settings.complete(), [])
        self.assertIn('geometry', copy_settings.IDS)
        self.assertNotIn('geometry', copy_settings.DEFAULT)
        source = EditSettings(geometry=Geometry(turns=2))
        pasted = copy_settings.chosen(source, EditSettings(), {'geometry'})        # (with the Distortion, kept with the develop)
        self.assertEqual((pasted['geometry'], pasted['raw'], sorted(pasted)), (Geometry(turns=2), EditSettings().raw, ['geometry', 'raw']))
        self.assertEqual(copy_settings.modified(source), {'geometry'})

    def test_an_export_is_turned_straightened_and_then_cropped(self):
        from tone_relay.color import build_cube
        from tone_relay.exports import Formats, export_photo
        with TemporaryDirectory() as folder:
            folder = Path(folder)
            picture = np.random.default_rng(2).integers(30, 220, (400, 600, 3), dtype=np.uint8)
            Image.fromarray(picture).save(folder / 'a.png')
            save = lambda name, **settings: export_photo(folder / 'a.png', folder, name, Formats(png=True), build_cube(),
                                                         state=EditSettings(**settings))[0]
            with Image.open(save('whole')) as whole, Image.open(save('turned', geometry=geo.turned(Geometry(), 1))) as turned:
                self.assertEqual(turned.size, (400, 600))
                np.testing.assert_array_equal(np.asarray(turned), np.rot90(np.asarray(whole), -1))
            g = Geometry(angle=7)
            window = geo.constrained(FULL, g, 600, 400)
            with Image.open(save('straight', geometry=g)) as loose, Image.open(save('cut', geometry=g, crop=window)) as cut:
                self.assertEqual(loose.size, (600, 400))
                self.assertTrue((np.asarray(loose)[0, 0] == 255).all())                 # the corner is outside
                pixels = np.asarray(cut)
                self.assertLess(abs(pixels.shape[1] / pixels.shape[0] - 1.5), .02)
                self.assertFalse((pixels.min(axis=2) == 255).any())                     # nothing white inside the crop


class Upright(unittest.TestCase):
    SIZE = (1200, 800)
    TALL = [(x, 80, x, 720) for x in (150, 400, 650, 900, 1050)]
    WIDE = [(100, y, 1100, y) for y in (120, 300, 480, 700)]

    def camera(self, pitch=0., yaw=0., roll=0.):
        """A photo taken with the camera turned (degrees): where the lines of an upright scene land."""
        width, height = self.SIZE
        centre = np.array([[1, 0, width / 2], [0, 1, height / 2], [0, 0, 1.]])
        turn = geo._camera(np.radians(pitch), np.radians(yaw), np.radians(roll), geo.focal_length(width, height))
        return centre @ turn @ np.linalg.inv(centre)

    def photographed(self, matrix, lines):
        return [tuple(through(matrix, np.array(line, float).reshape(2, 2)).ravel()) for line in lines]

    def guides(self, lines):
        width, height = self.SIZE
        return tuple(((x0 / width, y0 / height), (x1 / width, y1 / height)) for x0, y0, x1, y1 in lines)

    def test_drawn_lines_give_the_turn_that_makes_them_upright(self):
        width, height = self.SIZE
        for pitch, yaw, roll in ((12, 0, 0), (-9, 0, 3), (8, -10, 2), (-15, 12, -4), (0, 14, 1)):
            photo = self.camera(pitch, yaw, roll)
            tall, wide = self.photographed(photo, self.TALL), self.photographed(photo, self.WIDE)
            for name, drawn in (('vertical', tall[:2]), ('vertical4', tall[:4]), ('full', tall[:2] + wide[:2]),
                                ('horizontal', wide[:2])):
                found = upright.from_guides(self.guides(drawn), width, height)
                self.assertIsNotNone(found, (pitch, yaw, roll, name))
                fixed = geo.matrix(Geometry(**found), width, height)[0]
                # (the sliders are kept to a tenth: a few hundredths of a degree are left)
                if name != 'horizontal':
                    self.assertLess(max(lean(fixed, line) for line in tall), .12, (pitch, yaw, roll, name))
                if name in ('full', 'horizontal'):
                    self.assertLess(max(lean(fixed, line) for line in wide), .12, (pitch, yaw, roll, name))
        self.assertIsNone(upright.from_guides(self.guides(self.TALL[:1]), width, height))
        # One line of each kind: a roll that makes both upright in a photo that is only tilted.
        photo = self.camera(roll=4)
        found = upright.from_guides(self.guides(self.photographed(photo, [self.TALL[2], self.WIDE[1]])), width, height)
        self.assertAlmostEqual(found['rotate'], -4., delta=.11)
        self.assertEqual((found['vertical'], found['horizontal']), (0., 0.))

    def scene(self, matrix):
        width, height = self.SIZE
        plain = np.full((height, width, 3), 190, np.uint8)
        for x0, y0, x1, y1 in self.TALL + [(x, 80, x, 720) for x in (270, 530, 780)]:
            cv2.line(plain, (x0, y0), (x1, y1), (30, 30, 30), 5, cv2.LINE_AA)
        for x0, y0, x1, y1 in self.WIDE + [(100, y, 1100, y) for y in (210, 390, 590)]:
            cv2.line(plain, (x0, y0), (x1, y1), (60, 60, 60), 5, cv2.LINE_AA)
        return cv2.warpPerspective(plain, matrix, (width, height), flags=cv2.INTER_CUBIC, borderValue=(190, 190, 190))

    def test_the_lines_of_a_photo_are_found_and_made_upright(self):
        width, height = self.SIZE
        for pitch, yaw, roll in ((11, 0, 2), (-8, 9, -3)):
            photo = self.camera(pitch, yaw, roll)
            image = self.scene(photo)
            tall, wide = self.photographed(photo, self.TALL), self.photographed(photo, self.WIDE)
            before = max(lean(np.eye(3), line) for line in tall)
            found = upright.solve(image, 'vertical')
            self.assertIsNotNone(found)
            fixed = geo.matrix(Geometry(**found), width, height)[0]
            self.assertLess(max(lean(fixed, line) for line in tall), min(.5, before / 4), (pitch, yaw, roll, found))
            self.assertEqual(found['horizontal'], 0.)
            found = upright.solve(image, 'full')
            fixed = geo.matrix(Geometry(**found), width, height)[0]
            self.assertLess(max(lean(fixed, line) for line in tall + wide), .6, (pitch, yaw, roll, found))
            self.assertEqual(upright.solve(image, 'auto'), upright.solve(image, 'vertical'))
            self.assertEqual(upright.solve((image.astype(np.uint16) * 257), 'vertical'), upright.solve(image, 'vertical'))
        tilted = self.scene(self.camera(roll=5))
        found = upright.solve(tilted, 'level')
        self.assertAlmostEqual(found['rotate'], -5., delta=.3)
        self.assertEqual((found['vertical'], found['horizontal']), (0., 0.))

    def test_a_photo_without_lines_is_left_alone(self):
        flat = np.full((600, 900, 3), 128, np.uint8)
        noise = np.random.default_rng(1).integers(0, 255, (600, 900, 3), dtype=np.uint8)
        for image in (flat, cv2.GaussianBlur(noise, (0, 0), 6)):
            for mode in ('auto', 'level', 'vertical', 'full'):
                self.assertIsNone(upright.solve(image, mode), mode)


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def wait(self, predicate, message, seconds=120):
        from time import monotonic, sleep
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def settled(self):
        w = self.w
        self.wait(lambda: (w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                           and not w.preview_running and w.last_preview == w.preview_revision), 'settled preview')

    def setUp(self):
        from PySide6.QtCore import QSettings
        import tone_relay.desktop as desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                    data_dir=folder.name)
        self.messages = []
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        message = self.w._message
        self.w._message = lambda text, *rest: (self.messages.append(text), message(text, *rest))[1]
        self.w.resize(1300, 850)
        self.w.show()
        self.addCleanup(self.close_window)
        # First a tilted "building" (lines for Upright), then a plain picture.
        scene = Upright()
        Image.fromarray(scene.scene(scene.camera(10, 0, 2))).save(self.folder / 'p0.png')
        Image.fromarray(np.random.default_rng(1).integers(40, 200, (600, 900, 3), dtype=np.uint8)).save(self.folder / 'p1.jpg')
        self.w.add_files([str(self.folder / 'p0.png'), str(self.folder / 'p1.jpg')])
        self.wait(lambda: len(self.w.photos) == 2, 'photos listed')
        self.w.list.setCurrentRow(0)
        self.wait(lambda: self.w.current is self.w.photos[0], 'first photo')
        self.settled()

    def close_window(self):
        w = self.w
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def key(self, name):
        self.w.key_actions[name].trigger()
        self.app.processEvents()

    def test_the_crop_tool_has_a_button_and_a_page(self):
        w, canvas = self.w, self.w.canvas
        self.assertIn('crop', w.tool_rail.buttons)                  # the rail of the simple workspace
        self.assertEqual(w.nav.button(8).text().replace('&', ''), w.tool_rail.buttons['crop'].text())   # and a tab
        self.assertEqual(w.pages.count(), 10)                       # (3.3: the mask page is the tenth; the crop page stays the ninth)
        w.nav.button(4).click()
        w.tool_rail.buttons['crop'].click()
        self.app.processEvents()
        self.assertEqual(w.pages.currentIndex(), 8)
        self.assertEqual(canvas.crop_edit, FULL)                    # the tool is open on the photo
        self.assertTrue(w.crop_bar.isVisible())
        self.assertTrue(w.tool_rail.buttons['crop'].isChecked())
        canvas.edit_crop((.1, .1, .8, .8))
        w.geometry_done.click()
        self.app.processEvents()
        self.assertEqual(w.pages.currentIndex(), 4)                 # back where it was opened from
        self.assertEqual((canvas.crop_edit, w.current.crop), (None, (.1, .1, .8, .8)))
        self.key('crop')                                            # C opens the same page
        self.assertEqual((w.pages.currentIndex(), canvas.crop_edit), (8, (.1, .1, .8, .8)))
        self.key('crop')
        self.assertEqual((w.pages.currentIndex(), canvas.crop_edit), (4, None))
        w.nav.button(8).click()                                     # the classic tab
        self.app.processEvents()
        self.assertEqual(canvas.crop_edit, (.1, .1, .8, .8))
        w._finish_crop(False, leave=True)

    def test_a_quarter_turn_turns_the_picture_its_crop_and_what_the_tools_see(self):
        from PySide6.QtCore import QPointF
        w, canvas = self.w, self.w.canvas
        shot = w.current
        w._change_photo('test', crop=(.1, .25, .6, .75))
        w._sync()
        self.assertEqual(canvas.frame_size(), (1200, 800))
        self.key('rotate_right')                                    # Ctrl+]
        self.assertEqual((shot.geometry.turns, shot.geometry.flip), (1, False))
        self.assertEqual(canvas.frame_size(), (800, 1200))
        for got, wanted in zip(shot.crop, geo.turn_crop((.1, .25, .6, .75), 1)):
            self.assertAlmostEqual(got, wanted)
        self.assertEqual(canvas.crop, shot.crop)
        frame = canvas.frame_rect()
        self.assertAlmostEqual(frame.width() / frame.height(), 800 / 1200, places=2)
        # A place in the shown picture is the place of the developed frame that was turned there.
        window = canvas.crop_rect()
        for fx, fy in ((.5, .5), (.2, .3), (.9, .8)):
            seen = QPointF(window.left() + fx * window.width(), window.top() + fy * window.height())
            ox = shot.crop[0] + fx * (shot.crop[2] - shot.crop[0])          # fractions of the turned frame
            oy = shot.crop[1] + fy * (shot.crop[3] - shot.crop[1])
            x, y = canvas.image_point(seen)
            self.assertAlmostEqual(x, oy, places=3)                         # right turn: (x, y) -> (1 - y, x)
            self.assertAlmostEqual(y, 1 - ox, places=3)
            back = canvas._warp().map(canvas.virtual_pos(seen))
            self.assertAlmostEqual(back.x(), seen.x(), places=3)
            self.assertAlmostEqual(back.y(), seen.y(), places=3)
        self.assertIsNone(canvas.image_point(QPointF(window.left() - 5, window.center().y())))     # outside the crop
        self.wait(lambda: shot.thumb_stamp == shot.edit_stamp, 'thumbnail')
        size = shot.entry.icon().pixmap(168, 168).size()
        self.assertLess(size.width(), size.height())                # the thumbnail is turned too
        w.undo_action.trigger()
        self.app.processEvents()
        self.assertEqual((shot.geometry, shot.crop), (Geometry(), (.1, .25, .6, .75)))
        self.assertEqual(canvas.frame_size(), (1200, 800))
        self.key('rotate_left')
        self.assertEqual(shot.geometry.turns, 3)
        w.turn_buttons['mirror'].click()
        self.assertEqual((shot.geometry.turns, shot.geometry.flip), (1, True))
        w.turn_buttons['mirror_v'].click()
        self.assertEqual((shot.geometry.turns, shot.geometry.flip), (1, False))

    def test_other_tools_draw_on_a_turned_and_straightened_photo_in_the_developed_frame(self):
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtTest import QTest
        w, canvas = self.w, self.w.canvas
        shot = w.current
        self.key('rotate_right')
        w._set_geometry('test', replace(shot.geometry, angle=6., vertical=-25.))
        self.assertFalse(canvas.geometry.plain)
        frame = canvas.frame_rect()
        a = QPoint(round(frame.left() + .35 * frame.width()), round(frame.top() + .3 * frame.height()))
        b = QPoint(round(frame.left() + .6 * frame.width()), round(frame.top() + .7 * frame.height()))
        wanted = canvas.image_point(QPointF(a)), canvas.image_point(QPointF(b))
        matrix = geo.unit_matrix(shot.geometry, 1200, 800)             # developed frame -> shown frame, in fractions
        for point, seen in zip(wanted, (a, b)):
            x, y = through(matrix, np.array([point]))[0]
            self.assertAlmostEqual(frame.left() + x * frame.width(), seen.x(), delta=.6)
            self.assertAlmostEqual(frame.top() + y * frame.height(), seen.y(), delta=.6)
        drawn = []
        canvas.light_mask_drawn.connect(drawn.append)
        self.key('linear')                                          # a linear mask, dragged from a to b
        self.assertEqual(canvas.draw_light, 'linear')
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a)
        QTest.mouseMove(canvas, b)
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, b)
        self.assertEqual(len(drawn), 1)
        for got, point in zip(drawn[0], wanted):
            self.assertAlmostEqual(got[0], point[0], places=3)
            self.assertAlmostEqual(got[1], point[1], places=3)
        w._cancel_grade_tool()
        strokes = []
        canvas.stroke_done.connect(strokes.append)
        canvas.brush = 'heal'                                       # a brush stroke
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a)
        QTest.mouseMove(canvas, b)
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, b)
        canvas.brush = None
        self.assertEqual(len(strokes), 1)
        self.assertAlmostEqual(strokes[0][0][0], wanted[0][0], places=3)
        self.assertAlmostEqual(strokes[0][-1][1], wanted[1][1], places=3)
        canvas.grab()                                               # (and it paints)

    def test_the_windows_own_export_route_turns_and_crops(self):
        """Found on 2026-12-24: the window exports through `batch.process_batch`, whose settings had no crop,
        so the crop of the evening before showed on screen and was missing from the exported files."""
        from tone_relay.batch import process_batch
        from tone_relay.exports import Formats
        w = self.w
        shot = w.current
        out = self.folder / 'out'
        out.mkdir()
        w._change_photo('test', crop=(.25, .1, .75, .6))
        result, = process_batch((w._snapshot(shot),), destination=out, formats=Formats(png=True), suffix='_cut')
        self.assertEqual(result.problems, [])
        first = result.outputs[0]
        with Image.open(first) as cut:
            self.assertEqual(cut.size, (600, 400))                  # half of 1200 x 800 each way
        self.key('rotate_right')
        result, = process_batch((w._snapshot(shot),), destination=out, formats=Formats(png=True), suffix='_turned')
        with Image.open(result.outputs[0]) as turned, Image.open(first) as cut:
            self.assertEqual(turned.size, (400, 600))
            np.testing.assert_array_equal(np.asarray(turned), np.rot90(np.asarray(cut), -1))

    def test_straighten_keeps_the_crop_inside_the_picture_and_it_grows_back(self):
        w, canvas = self.w, self.w.canvas
        shot = w.current
        self.key('crop')
        knob = w.geometry_knobs['angle']
        before = len(w.undo_history)
        knob.slider.setValue(80)                                    # 8.0 degrees
        self.assertEqual(shot.geometry.angle, 8.)
        self.assertEqual(canvas.geometry, shot.geometry)
        self.assertEqual(len(w.undo_history), before + 1)
        tight = canvas.crop_edit
        quad = geo.picture(shot.geometry, 1200, 800)
        corners = np.array([[tight[0], tight[1]], [tight[2], tight[1]], [tight[2], tight[3]], [tight[0], tight[3]]])
        self.assertTrue(geo._inside(quad, corners, slack=1e-6))
        self.assertLess(tight[2] - tight[0], .95)
        knob.slider.setValue(20)
        looser = canvas.crop_edit
        self.assertGreater(looser[2] - looser[0], tight[2] - tight[0])      # less of a turn: more of the picture
        knob.slider.setValue(0)
        self.assertEqual(canvas.crop_edit, FULL)
        knob.slider.setValue(50)
        w._finish_crop(True, leave=True)
        self.assertEqual(shot.crop, geo.constrained(FULL, shot.geometry, 1200, 800))
        self.assertEqual(canvas.crop, shot.crop)
        # A drag is one step of the history.
        self.key('crop')
        before = len(w.undo_history)
        knob.slider.setSliderDown(True)
        for value in (60, 70, 90):
            knob.slider.setValue(value)
        knob.slider.setSliderDown(False)
        self.assertEqual((shot.geometry.angle, len(w.undo_history)), (9., before + 1))
        w._finish_crop(False, leave=True)

    def test_the_sliders_the_constraint_and_the_reset(self):
        w, canvas = self.w, self.w.canvas
        shot = w.current
        self.key('rotate_right')
        self.key('crop')
        w.geometry_knobs['vertical'].slider.setValue(-40)
        w.geometry_knobs['rotate'].slider.setValue(25)              # tenths of a degree
        w.geometry_knobs['scale'].slider.setValue(90)
        self.assertEqual((shot.geometry.vertical, shot.geometry.rotate, shot.geometry.scale), (-40., 2.5, 90.))
        self.assertEqual(canvas.crop_edit, FULL)                    # not constrained: the crop is left alone
        w.constrain_box.setChecked(True)
        self.assertTrue(shot.geometry.constrain)
        inside = canvas.crop_edit
        self.assertLess(inside[2] - inside[0], 1.)
        w.constrain_box.setChecked(False)
        self.assertEqual(canvas.crop_edit, FULL)
        w.geometry_reset.click()
        self.assertEqual(shot.geometry, Geometry(turns=1))          # the turn stays
        self.assertEqual([w.geometry_knobs[name].value for name in ('vertical', 'rotate', 'scale')], [0, 0, 100])
        # Another photo has its own; the controls follow the photo shown.
        w.geometry_knobs['horizontal'].slider.setValue(30)
        w.list.setCurrentRow(1)
        self.wait(lambda: w.current is w.photos[1], 'second photo')
        self.settled()
        self.assertEqual((w.current.geometry, canvas.geometry), (Geometry(), Geometry()))
        self.assertEqual(w.geometry_knobs['horizontal'].value, 0)
        w.list.setCurrentRow(0)
        self.wait(lambda: w.current is w.photos[0], 'first photo')
        self.settled()
        self.assertEqual(w.geometry_knobs['horizontal'].value, 30)
        self.assertEqual(canvas.geometry, shot.geometry)
        w._finish_crop(False, leave=True)

    def test_the_distortion_slider_bends_the_photo_when_it_is_let_go(self):
        w = self.w
        shot = w.current
        self.key('crop')
        before = np.array(w.preview_pixels)
        knob = w.geometry_knobs['distortion']
        steps = len(w.undo_history)
        knob.slider.setSliderDown(True)
        for value in (20, 45, 60):
            knob.slider.setValue(value)
        knob.slider.setSliderDown(False)
        self.assertEqual((shot.raw.distortion, len(w.undo_history)), (60., steps + 1))
        self.assertEqual(shot.geometry, Geometry())                 # (it is not one of the projective sliders)
        self.wait(lambda: shot.decoded_options == (shot.raw, shot.negative), 'the photo loaded again')
        self.settled()
        after = np.array(w.preview_pixels)
        self.assertEqual(after.shape, before.shape)
        self.assertGreater(float(np.abs(after.astype(int) - before.astype(int)).mean()), 200)
        self.assertTrue(shot.edited)
        w.geometry_knobs['vertical'].slider.setValue(-20)           # the other sliders go on working beside it
        self.assertEqual((shot.geometry.vertical, shot.raw.distortion), (-20., 60.))
        w.geometry_reset.click()
        self.assertEqual((shot.geometry, shot.raw.distortion, knob.value), (Geometry(), 0., 0))
        self.wait(lambda: shot.decoded_options == (shot.raw, shot.negative), 'the photo loaded again')
        self.settled()
        np.testing.assert_array_equal(np.array(w.preview_pixels), before)
        w._finish_crop(False, leave=True)

    def test_upright_puts_what_it_finds_on_the_sliders(self):
        w = self.w
        shot = w.current
        self.key('crop')
        w.geometry_knobs['angle'].slider.setValue(30)
        w.upright_buttons['vertical'].click()
        g = shot.geometry
        self.assertEqual((g.upright, g.angle, g.horizontal), ('vertical', 0., 0.))
        self.assertNotEqual(g.vertical, 0.)
        scene = Upright()
        tall = scene.photographed(scene.camera(10, 0, 2), scene.TALL)
        self.assertLess(max(lean(geo.matrix(g, 1200, 800)[0], line) for line in tall), .6)
        self.assertEqual(w.geometry_knobs['vertical'].value, round(g.vertical))
        self.assertTrue(w.upright_buttons['vertical'].isChecked())
        w.geometry_knobs['vertical'].slider.setValue(5)             # moved by hand: no longer Upright's
        self.assertEqual(shot.geometry.upright, 'off')
        self.assertFalse(w.upright_buttons['vertical'].isChecked())
        w.upright_buttons['auto'].click()
        self.assertEqual((shot.geometry.upright, shot.geometry.vertical), ('auto', g.vertical))
        w.upright_buttons['off'].click()
        self.assertEqual((shot.geometry.vertical, shot.geometry.rotate, shot.geometry.upright), (0., 0., 'off'))
        w._finish_crop(False, leave=True)
        w.list.setCurrentRow(1)                                     # a picture without lines
        self.wait(lambda: w.current is w.photos[1], 'second photo')
        self.settled()
        self.key('crop')
        w.upright_buttons['full'].click()
        self.assertEqual(w.current.geometry, Geometry())
        self.assertTrue(any('直線' in text for text in self.messages))
        self.assertFalse(w.upright_buttons['full'].isChecked())
        w._finish_crop(False, leave=True)

    def test_guided_upright_takes_lines_drawn_on_the_photo(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        w, canvas = self.w, self.w.canvas
        shot = w.current
        self.key('crop')
        w.guided_button.click()
        self.assertTrue(canvas.guide_draw)
        scene = Upright()
        tall = scene.photographed(scene.camera(10, 0, 2), scene.TALL)
        box = canvas.photo_rect()
        place = lambda x, y: QPoint(round(box.x() + x / 1200 * box.width()), round(box.y() + y / 800 * box.height()))
        part = lambda line: (line[0] + .5 * (line[2] - line[0]), line[1] + .5 * (line[3] - line[1]),
                             line[0] + .9 * (line[2] - line[0]), line[1] + .9 * (line[3] - line[1]))    # inside the frame
        for index, (x0, y0, x1, y1) in enumerate((part(tall[0]), part(tall[4]))):
            QTest.mousePress(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, place(x0, y0))
            QTest.mouseMove(canvas, place((x0 + x1) / 2, (y0 + y1) / 2))
            QTest.mouseMove(canvas, place(x1, y1))
            QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, place(x1, y1))
            self.assertEqual(len(shot.geometry.guides), index + 1)
            box = canvas.photo_rect()
            if index == 0:                                          # one line says nothing yet
                self.assertEqual(shot.geometry.vertical, 0.)
                (gx0, gy0), (gx1, gy1) = shot.geometry.guides[0]
                self.assertAlmostEqual(gx0 * 1200, x0, delta=3)
                self.assertAlmostEqual(gy1 * 800, y1, delta=3)
        g = shot.geometry
        self.assertEqual(g.upright, 'guided')
        self.assertNotEqual(g.vertical, 0.)
        self.assertLess(max(lean(geo.matrix(g, 1200, 800)[0], line) for line in tall), 1.)     # (drawn to the pixel)
        self.assertEqual(canvas.guides, g.guides)
        QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, place(600, 400))
        self.assertEqual(len(shot.geometry.guides), 2)              # a click draws no line
        w.geometry_reset.click()
        self.assertEqual((shot.geometry, canvas.guide_draw), (Geometry(), False))
        w._finish_crop(False, leave=True)


if __name__ == '__main__':
    unittest.main()
