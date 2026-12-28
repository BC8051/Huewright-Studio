"""3.3: the skin steps of `Retouch.method` 2 (tone_relay/skin_steps.py). Synthetic faces, no photo and no model.

Each case is a complaint about 3.0.1: spots that look different in the export, beards and moles taken for blemishes,
warm eye corners taken for red eyes, a bright rim round the face from the local dodge, small faces without skin.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import inspect
import unittest
from unittest import mock

import cv2
import numpy as np

from tone_relay import retouch, skin_steps
from tone_relay.color import linear_to_srgb, srgb_to_linear
from tone_relay.imaging import resize_photo
from tone_relay.portrait_segments import PortraitSegments
from tone_relay.retouch import Analysis, Retouch, Stroke, render_retouch

SKIN = (.80, .62, .52)


def face_row(box=(.2, .15, .6, .7), eyes=((.38, .40), (.62, .40)), nose=(.5, .55), mouth=((.42, .68), (.58, .68))):
    row = np.zeros(15, np.float32)
    row[:4], row[4:8], row[8:10], row[10:14], row[14] = box, np.ravel(eyes), nose, np.ravel(mouth), .95
    return row


def analysis_of(shape, faces, skin=None):
    h, w = shape
    skin = np.ones((h, w), np.float32) if skin is None else skin.astype(np.float32)
    none = np.zeros((h, w), np.float32)
    return Analysis(np.array(faces, np.float32).reshape(-1, 15), None,
                    PortraitSegments(skin, none, 1 - skin, none, face_skin=skin, body_skin=none, clothes=none),
                    lips=(None,) * len(faces), eyes=((None, None),) * len(faces))


def grainy_skin(h, w, amount=.02, seed=3):
    """Skin with a grain of pores that is still there in the preview, and finer noise that only the full size has."""
    draw = np.random.default_rng(seed)
    pores = cv2.GaussianBlur(draw.normal(0, 1, (h, w)).astype(np.float32), (0, 0), max(1., w / 1000))
    noise = cv2.GaussianBlur(draw.normal(0, 1, (h, w)).astype(np.float32), (0, 0), .7)
    light = 1 + amount * (pores / pores.std() + noise / noise.std())
    return np.array(SKIN, np.float32) * light[..., None]


def stain(rgb, x, y, radius, stops):
    """Darken a soft round spot by `stops` of red, green and blue light: what blood or pigment does."""
    h, w = rgb.shape[:2]
    reach = int(3 * radius)
    cx, cy = round(x * w), round(y * h)
    part = rgb[cy - reach:cy + reach + 1, cx - reach:cx + reach + 1]
    v, u = np.mgrid[-reach:reach + 1, -reach:reach + 1]
    soft = np.exp(-(u * u + v * v) / (2 * (.6 * radius) ** 2))[..., None].astype(np.float32)
    part[:] = linear_to_srgb(srgb_to_linear(part) * np.exp2(-soft * np.array(stops, np.float32)))


def setUpModule():
    """No model: the contour model takes some of these plain faces for a real one, with contours of its own."""
    patcher = mock.patch.object(skin_steps, '_mesh', lambda frame, face: None)
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


PIMPLE, MOLE = (.12, .65, .60), (1.1, 1.6, 2.6)
CHEEKS = ((.30, .60), (.70, .58), (.31, .54), (.50, .25), (.67, .66))


def photo(rgb):
    return np.rint(np.clip(rgb, 0, 1) * 65535).astype(np.uint16)


def levels(a, b):
    return np.abs(a.astype(np.int32) - b.astype(np.int32)).max(axis=-1) / 257


def fine(image):
    light = image.astype(np.float32)[..., 1] / 65535
    return light - cv2.GaussianBlur(light, (0, 0), 1.6)


class TheExportShowsWhatThePreviewShows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rgb = grainy_skin(4400, 3400)
        for x, y in CHEEKS:
            stain(rgb, x, y, 34, PIMPLE)
        cls.full = photo(rgb)
        cls.preview = resize_photo(cls.full, 1560)
        cls.analysis = analysis_of((900, 695), [face_row()])

    def both(self, cfg, strokes=()):
        found = replace(self.analysis, found={})
        return (render_retouch(self.preview, cfg, strokes, found), render_retouch(self.full, cfg, strokes, found))

    def test_healed_spots_are_the_same_at_both_sizes(self):
        for amount in (.63, 1.):
            preview, export = self.both(Retouch(acne=amount))
            self.assertGreater(np.count_nonzero(levels(preview, self.preview) > 4), 500)            # (something healed)
            self.assertLess(levels(resize_photo(export, 1560), preview).max(), 2.)
        preview, export = self.both(Retouch(acne=1., method=1))                                     # the complaint
        self.assertGreater(levels(resize_photo(export, 1560), preview).max(), 4)

    def test_so_are_strokes_of_the_hand_brush(self):
        strokes = (Stroke('heal', ((.30, .60),), .015, 1.),
                   Stroke('heal', tuple((.2 + .02 * i, .8 + .004 * i) for i in range(20)), .006, .8))
        for analysis in (replace(self.analysis, found={}), None):
            preview = render_retouch(self.preview, Retouch(), strokes, analysis)
            export = render_retouch(self.full, Retouch(), strokes, analysis)
            self.assertGreater(np.count_nonzero(levels(preview, self.preview)), 500)
            self.assertLess(levels(resize_photo(export, 1560), preview).max(), 2.)

    def test_a_healed_spot_keeps_the_grain_of_the_skin(self):
        """3.0.1 left a smooth disc at 100 %."""
        x, y = round(CHEEKS[0][0] * 3400), round(CHEEKS[0][1] * 4400)
        disc, beside = np.s_[y - 14:y + 15, x - 14:x + 15], np.s_[y - 14:y + 15, x + 150:x + 180]
        for amount, method, low, high in ((1., 2, .75, 1.35), (.63, 2, .75, 1.35), (1., 1, 0, .4)):
            _, export = self.both(Retouch(acne=amount, method=method),
                                  () if method == 2 else (Stroke('heal', (CHEEKS[0],), .02, 1.),))
            grain = fine(export)
            self.assertTrue(low <= grain[disc].std() / grain[beside].std() <= high, (amount, method))

    def test_nothing_beside_the_spots_changes(self):
        found = replace(self.analysis, found={})
        export = render_retouch(self.full, Retouch(acne=1.), (), found)
        strokes = skin_steps.blemishes(self.full, found, 1.)
        near = np.zeros(self.full.shape[:2], np.uint8)
        for stroke in strokes:
            cv2.circle(near, (round(stroke.points[0][0] * 3399), round(stroke.points[0][1] * 4399)),
                       round(stroke.radius * 3400) + 8, 1, -1)
        self.assertTrue(np.array_equal(export[near == 0], self.full[near == 0]))

    def test_reducing_undoes_raising(self):
        low = np.random.default_rng(1).random((90, 70, 3)).astype(np.float32)
        for shape in ((297, 231), (360, 280), (100, 78)):
            full = skin_steps._raise(low, (0, 0), low.shape[:2], (0, 0, shape[1], shape[0]), shape)
            back = cv2.resize(full, (70, 90), interpolation=cv2.INTER_AREA)
            self.assertLess(np.abs(back - low).max(), 2e-3, shape)


class WhatIsABlemish(unittest.TestCase):
    def spots(self, rgb, faces=None, **kinds):
        h, w = rgb.shape[:2]
        found = skin_steps.find_spots(photo(rgb), analysis_of((h, w), faces or [face_row()], **kinds))
        return [(x * w, y * h) for x, y, *_ in found]

    def hits(self, spots, places, w=1000, h=1200):
        return [any(np.hypot(a - x * w, b - y * h) < 8 for a, b in spots) for x, y in places]

    def test_pimples_are_found_and_moles_and_paint_are_not(self):
        rgb = grainy_skin(1200, 1000, .01)
        moles, paint = ((.36, .66), (.62, .24)), ((.40, .20),)
        for x, y in CHEEKS:
            stain(rgb, x, y, 8, PIMPLE)
        for x, y in moles:
            stain(rgb, x, y, 7, MOLE)
        for x, y in paint:
            stain(rgb, x, y, 9, (.1, 3.4, 3.2))
        spots = self.spots(rgb)
        self.assertEqual(self.hits(spots, CHEEKS), [True] * len(CHEEKS))
        self.assertEqual(self.hits(spots, moles + paint), [False] * 3)
        self.assertLessEqual(len(spots), len(CHEEKS) + 1)

    def test_a_beard_is_skipped_as_a_whole(self):
        """Stubble is dark without being red; 3.0.1 filled its 35 places with it."""
        rgb = grainy_skin(1200, 1000, .01)
        draw = np.random.default_rng(5)
        for x, y in zip(draw.uniform(.28, .72, 1500), draw.uniform(.70, .83, 1500)):
            stain(rgb, x, y, 2, (.8, 1.3, 1.8))
        beard = lambda spots: sum(y > .70 * 1200 for _, y in spots)                             # noqa: E731
        self.assertEqual(beard(self.spots(rgb)), 0)
        _, old = retouch._adjustment_maps(photo(rgb), analysis_of((1200, 1000), [face_row()]), Retouch(acne=1., method=1))
        self.assertGreater(len(old), 10)

    def test_the_limit_follows_the_grain_of_the_skin(self):
        """The same marks: spots on clear skin; on mottled skin they are what the rest of it is, and nothing is taken."""
        for amount in (.004, .13):
            rgb = grainy_skin(1200, 1000, .004)
            draw = np.random.default_rng(8)
            blood = cv2.GaussianBlur(draw.normal(0, 1, (1200, 1000)).astype(np.float32), (0, 0), 3)
            rgb[..., 1:] *= np.exp2(amount * blood / blood.std())[..., None]
            for x, y in CHEEKS:
                stain(rgb, x, y, 9, (.05, .48, .44))
            spots = self.spots(rgb)
            if amount < .01:
                self.assertEqual(self.hits(spots, CHEEKS), [True] * len(CHEEKS))
            else:
                self.assertLess(len(spots), 8)

    def test_ears_neck_and_hairline_are_no_place_for_it(self):
        rgb = grainy_skin(1200, 1000, .01)
        outside = ((.12, .45), (.88, .45), (.5, .95), (.10, .52), (.5, .06))
        for x, y in outside:
            stain(rgb, x, y, 8, PIMPLE)
        self.assertEqual(self.spots(rgb), [])

    def test_a_turned_photo_has_the_same_spots(self):
        rgb = grainy_skin(1200, 1000, .01)
        for x, y in CHEEKS:
            stain(rgb, x, y, 8, PIMPLE)
        for turns in range(4):
            turn = lambda p: ((p[0], p[1]), (p[1], 1 - p[0]), (1 - p[0], 1 - p[1]), (1 - p[1], p[0]))[turns]  # noqa: E731,B023
            corners = [turn(p) for p in ((.2, .15), (.8, .85))]
            low, high = np.min(corners, axis=0), np.max(corners, axis=0)
            face = face_row((*low, *(high - low)), [turn(p) for p in ((.38, .40), (.62, .40))], turn((.5, .55)),
                            [turn(p) for p in ((.42, .68), (.58, .68))])
            turned = np.ascontiguousarray(np.rot90(rgb, turns))
            h, w = turned.shape[:2]
            places = [turn(p) for p in CHEEKS]
            self.assertEqual(self.hits(self.spots(turned, [face]), places, w, h), [True] * len(places), turns)

    def test_no_face_no_spots(self):
        rgb = grainy_skin(600, 500, .01)
        stain(rgb, .5, .5, 8, PIMPLE)
        image = photo(rgb)
        nobody = analysis_of((600, 500), [])
        self.assertTrue(np.array_equal(render_retouch(image, Retouch(acne=1.), (), nobody), image))


class FoundOnce(unittest.TestCase):
    def setUp(self):
        rgb = grainy_skin(1900, 1600, .01)
        for x, y in CHEEKS:
            stain(rgb, x, y, 13, PIMPLE)
        self.full = photo(rgb)
        self.preview = resize_photo(self.full, 1560)
        self.analysis = analysis_of((950, 800), [face_row()])

    def test_the_preview_and_the_export_ask_once(self):
        with mock.patch.object(skin_steps, 'find_spots', wraps=skin_steps.find_spots) as find:
            for image in (self.preview, self.full):
                for amount in (.4, .9):
                    render_retouch(image, Retouch(acne=amount), (), replace(self.analysis))     # (as `analyze_pose` does)
        self.assertEqual(find.call_count, 1)

    def test_a_small_drag_frame_is_looked_at_again_on_the_preview(self):
        small = resize_photo(self.full, 520)
        with mock.patch.object(skin_steps, 'find_spots', wraps=skin_steps.find_spots) as find:
            for image in (small, small, self.preview, small, self.full):
                render_retouch(image, Retouch(acne=.8), (), self.analysis)
        self.assertEqual([max(call.args[0].shape) for call in find.call_args_list], [520, 1560])

    def test_two_threads(self):
        alone = [render_retouch(image, Retouch(acne=.8), (), replace(self.analysis, found={}))
                 for image in (self.preview, self.full)]
        for _ in range(3):
            shared = replace(self.analysis, found={})
            with mock.patch.object(skin_steps, 'find_spots', wraps=skin_steps.find_spots) as find, \
                    ThreadPoolExecutor(2) as pool:
                jobs = [pool.submit(render_retouch, image, Retouch(acne=.8), (), shared)
                        for image in (self.preview, self.full)]
                together = [job.result() for job in jobs]
            self.assertEqual(find.call_count, 1)
            for a, b in zip(alone, together):
                self.assertTrue(np.array_equal(a, b))


class TheFormerStepsStay(unittest.TestCase):
    def test_method_1_never_enters_the_new_module(self):
        rgb = grainy_skin(700, 600, .01)
        for x, y in CHEEKS:
            stain(rgb, x, y, 6, PIMPLE)
        image = photo(rgb)
        found = analysis_of((700, 600), [face_row()])
        names = {field.name for field in retouch.Retouch.__dataclass_fields__.values()} - {'shape', 'v2', 'method'}
        cfg = Retouch(**{name: .5 for name in names if name != 'flyaway'}, method=1)
        forbidden = {name: mock.Mock(side_effect=AssertionError(name)) for name, value in vars(skin_steps).items()
                     if (inspect.isfunction(value) or inspect.isclass(value)) and value.__module__ == skin_steps.__name__}
        self.assertIn('blemishes', forbidden)
        with mock.patch.multiple(skin_steps, **forbidden):
            render_retouch(image, cfg, (Stroke('heal', ((.3, .3),), .02, 1.),), found, detect_pose=False)
        self.assertEqual(found.found, {})


if __name__ == '__main__':
    unittest.main()
