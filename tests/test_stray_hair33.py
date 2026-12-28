"""AI stray hair: method 2 (tone_relay/stray_hair.py) on drawn scenes, and method 1 as 3.0.1 had it. No model, no photo."""
from threading import Barrier, Thread
import unittest
from unittest import mock

import cv2
import numpy as np

from tone_relay import retouch, stray_hair
from tone_relay.imaging import resize_photo
from tone_relay.portrait_segments import PortraitSegments
from tone_relay.retouch import Analysis, Retouch, Stroke, plan_hair, render_retouch

HEIGHT, WIDTH = 1100, 900
CENTRE, RADII = (450, 480), (170, 210)
# What the code of tag v3.0.1 gives for the drawn scene of `Method1`.
BOUNDS_301, MARKED_301, CHANGED_301, MEAN_301 = (8, 0, 892, 1100), 1866, 1801, 40681.3


def _grow(mask, radius):
    return cv2.dilate(np.uint8(mask), np.ones((2 * radius + 1,) * 2, np.uint8)) > 0


class Scene:
    """A head of hair with strands before a plain ground, and what the 256 px parser would say about it: right on
    the whole, soft and a little off at the outline."""

    def __init__(self, hair=(38, 28, 24), ground=(176, 178, 182), strands=True, seed=1):
        self.hair, self.rng = hair, np.random.default_rng(seed)
        self.image = np.empty((HEIGHT, WIDTH, 3), np.float32)
        self.image[:] = np.array(ground, np.float32) + np.linspace(-12, 12, WIDTH, dtype=np.float32)[None, :, None]
        self.head = np.zeros((HEIGHT, WIDTH), np.uint8)
        cv2.ellipse(self.head, CENTRE, RADII, 0, 0, 360, 1, -1)
        self.strands = np.zeros((HEIGHT, WIDTH), np.uint8)
        self.clothes = np.zeros((HEIGHT, WIDTH), np.uint8)
        cv2.ellipse(self.clothes, (450, 1090), (330, 330), 0, 0, 360, 1, -1)
        self.things = np.zeros((HEIGHT, WIDTH), np.uint8)
        if strands:
            for degrees, bend, length in ((-150, 18, 75), (-120, -14, 60), (-60, 16, 70), (-28, -20, 80), (170, 14, 60),
                                          (12, -16, 70)):
                angle = np.radians(degrees)
                start = np.array(CENTRE) + np.array((np.cos(angle), np.sin(angle))) * RADII * .97
                out, side = np.array((np.cos(angle), np.sin(angle))), np.array((-np.sin(angle), np.cos(angle)))
                t = np.linspace(0, 1, 24)[:, None]
                line = start + out * t * length + side * bend * t ** 2
                cv2.polylines(self.strands, [np.rint(line * 8).astype(np.int32)], False, 1, 2, cv2.LINE_8, 3)

    def draw(self, mask, colour):
        self.image[mask > 0] = colour

    def finish(self, blur=.7):
        self.draw(self.clothes, (70, 86, 120))
        self.draw(self.strands, self.hair)
        streaks = cv2.GaussianBlur(self.rng.normal(0, 1, (HEIGHT, WIDTH)).astype(np.float32), (0, 0), 1.5, sigmaY=12)
        self.image[self.head > 0] = (np.array(self.hair, np.float32) + streaks[..., None] * 60)[self.head > 0]
        picture = cv2.GaussianBlur(self.image, (0, 0), blur) + self.rng.normal(0, 1.2, self.image.shape)
        self.photo = np.rint(np.clip(picture, 0, 255) * 257).astype(np.uint16)
        small = lambda mask: cv2.GaussianBlur(cv2.resize(mask.astype(np.float32), (WIDTH // 4, HEIGHT // 4),
                                                         interpolation=cv2.INTER_AREA), (0, 0), 1.)
        hair, clothes = small(self.head), small(self.clothes)
        clothes = np.minimum(clothes, 1 - hair)
        zero = np.zeros_like(hair)
        self.analysis = Analysis(np.empty((0, 15), np.float32), hair + clothes, PortraitSegments(
            zero, hair, 1 - hair - clothes, clothes, face_skin=zero, body_skin=zero, clothes=clothes))
        return self

    def marks(self, amount=1., **settings):
        plan = plan_hair(self.photo, self.analysis, Retouch(flyaway=amount, **settings), ())
        return np.zeros((HEIGHT, WIDTH), bool) if plan is None else plan.preview_mask((HEIGHT, WIDTH)) > 0


class Strands(unittest.TestCase):
    def test_dark_hair_on_light_and_light_hair_on_dark_lose_their_strands_and_nothing_else_changes(self):
        for hair, ground in (((38, 28, 24), (176, 178, 182)), ((225, 205, 170), (52, 60, 66)), ((190, 60, 90), (120, 130, 120))):
            with self.subTest(hair=hair):
                scene = Scene(hair, ground).finish()
                strands = (scene.strands > 0) & ~_grow(scene.head, 8)
                marks = scene.marks()
                self.assertGreater(marks[strands].mean(), .85)
                self.assertFalse(marks[~_grow(scene.strands, 12) & ~_grow(scene.head, 6)].any())   # the ground beside them
                self.assertFalse(marks[scene.clothes > 0].any())
                done = render_retouch(scene.photo, Retouch(flyaway=1.), analysis=scene.analysis)
                np.testing.assert_array_equal(done[~marks], scene.photo[~marks])
                clean = Scene(hair, ground, strands=False).finish().photo / 257.
                before = np.abs(scene.photo / 257. - clean)[strands].mean()
                after = np.abs(done / 257. - clean)[strands].mean()
                self.assertLess(after, .15 * before)

    def test_a_repaired_place_has_the_grain_of_the_ground(self):
        scene = Scene().finish()
        done = render_retouch(scene.photo, Retouch(flyaway=1.), analysis=scene.analysis) / 257.
        rough = np.abs(done - cv2.GaussianBlur(done, (0, 0), 2.)).mean(2)
        repaired = (scene.strands > 0) & ~_grow(scene.head, 12)
        ground = _grow(scene.strands, 40) & ~_grow(scene.strands, 14) & ~_grow(scene.head, 14) & (scene.clothes == 0)
        self.assertAlmostEqual(rough[repaired].mean() / rough[ground].mean(), 1., delta=.35)

    def test_no_hair_no_amount_no_segmentation(self):
        scene = Scene().finish()
        self.assertIsNone(plan_hair(scene.photo, scene.analysis, Retouch(flyaway=0.), ()))
        self.assertNotIn(stray_hair.NAME, scene.analysis.found)
        self.assertIsNone(plan_hair(scene.photo, Analysis(scene.analysis.faces, None), Retouch(flyaway=1.), ()))
        parts = scene.analysis.segments
        bald = Analysis(scene.analysis.faces, None, PortraitSegments(parts.hair, parts.skin, parts.background, parts.protected))
        self.assertIsNone(plan_hair(scene.photo, bald, Retouch(flyaway=1.), ()))
        np.testing.assert_array_equal(render_retouch(scene.photo, Retouch(flyaway=1.), analysis=bald), scene.photo)


class Kept(unittest.TestCase):
    """Things of the scene and of the costume, all of them touching the hair: none may be marked."""

    def _nothing(self, scene):
        self.assertEqual(np.count_nonzero(scene.finish().marks()), 0)

    def test_window_frame(self):
        scene = Scene(strands=False)
        for x in range(60, WIDTH, 130):
            cv2.line(scene.things, (x, 0), (x + 12, HEIGHT), 1, 5)
        for y in range(40, HEIGHT, 150):
            cv2.line(scene.things, (0, y), (WIDTH, y - 14), 1, 5)
        scene.draw(scene.things, (60, 48, 42))
        self._nothing(scene)

    def test_brick_wall(self):
        scene = Scene(strands=False, ground=(168, 120, 98))
        for row, y in enumerate(range(0, HEIGHT, 34)):
            cv2.line(scene.things, (0, y), (WIDTH, y), 1, 3)
            for x in range(-(row % 2) * 40, WIDTH, 80):
                cv2.line(scene.things, (x, y), (x, y + 34), 1, 3)
        scene.draw(scene.things, (70, 52, 46))
        self._nothing(scene)

    def test_lettering(self):
        scene = Scene(strands=False)
        for y in range(90, 700, 110):
            cv2.putText(scene.things, 'HUEWRIGHT STUDIO', (10, y), cv2.FONT_HERSHEY_SIMPLEX, 2.8, 1, 5)
        scene.draw(scene.things, (58, 44, 40))
        self._nothing(scene)

    def test_straight_pole(self):
        for dark in ((45, 40, 38), (240, 240, 238)):
            scene = Scene(strands=False)
            cv2.line(scene.things, (330, 330), (170, 0), 1, 4)
            scene.draw(scene.things, dark)
            self._nothing(scene)

    def test_horn_with_a_bright_rim(self):
        for hair, ground in (((225, 205, 170), (72, 80, 86)), ((38, 28, 24), (176, 178, 182))):
            scene = Scene(hair, ground, strands=False)
            horn = np.array(((330, 330), (400, 292), (330, 130)), np.int32)
            cv2.fillPoly(scene.things, [horn], 1)
            scene.draw(scene.things, (120, 40, 34))
            rim = np.zeros_like(scene.things)
            cv2.line(rim, (330, 130), (330, 330), 1, 3)
            scene.draw(rim, (236, 226, 214))
            with self.subTest(hair=hair):
                self._nothing(scene)

    def test_lace_on_the_clothes(self):
        scene = Scene((225, 205, 170), (72, 80, 86), strands=False).finish()
        lace = np.zeros((HEIGHT, WIDTH), np.uint8)
        for x in range(200, 720, 24):
            cv2.ellipse(lace, (x, 800), (12, 16), 0, 0, 180, 1, 2)
            cv2.line(lace, (x, 800), (x, 700), 1, 2)
        lace &= _grow(scene.clothes == 0, 6) == 0
        scene.photo[lace > 0] = np.array((226, 214, 190)) * 257
        self.assertEqual(np.count_nonzero(scene.marks()), 0)


class Settings(unittest.TestCase):
    def test_hair_protection_leaves_step_by_step_less(self):
        scene = Scene().finish()
        areas = [np.count_nonzero(scene.marks(hair_protect=value)) for value in (0., .25, .5, .75, 1.)]
        self.assertEqual(sorted(areas, reverse=True), areas)
        self.assertLess(areas[2], .85 * areas[0])
        self.assertLess(areas[4], .75 * areas[2])
        everything = scene.marks()
        self.assertFalse((scene.marks(hair_protect=1.) & ~everything).any())

    def test_search_reaches_further_and_a_stroke_keeps_what_it_covers(self):
        scene = Scene().finish()
        self.assertGreaterEqual(np.count_nonzero(scene.marks(hair_search=1.)), np.count_nonzero(scene.marks()))
        marks = scene.marks()
        stroke = Stroke('hair_keep', ((.05, .2), (.05, .8), (.25, .2), (.25, .8)), .22, 1.)
        plan = plan_hair(scene.photo, scene.analysis, Retouch(flyaway=1.), (stroke,))
        kept = plan.preview_mask((HEIGHT, WIDTH)) > 0
        self.assertTrue(marks[:, :270].any())
        self.assertFalse(kept[:, :270].any())
        np.testing.assert_array_equal(kept[:, 620:], marks[:, 620:])

    def test_other_settings_do_not_get_each_others_plan(self):
        scene = Scene().finish()
        full, less = scene.marks(1.), scene.marks(1., hair_protect=.6)
        again = scene.marks(1.)
        self.assertGreater(np.count_nonzero(full), np.count_nonzero(less))
        np.testing.assert_array_equal(full, again)
        self.assertEqual(list(scene.analysis.found), [stray_hair.NAME])


class OnePlan(unittest.TestCase):
    def _large(self):
        scene = Scene().finish()
        large = cv2.resize(scene.photo, (WIDTH * 4, HEIGHT * 4), interpolation=cv2.INTER_CUBIC)
        return scene, large, resize_photo(large, stray_hair.SIDE)

    def test_preview_full_size_and_export_have_the_same_marks_and_nearly_the_same_picture(self):
        scene, large, preview = self._large()
        cfg = Retouch(flyaway=1.)
        shape = preview.shape[:2]
        with mock.patch.object(stray_hair, '_find', wraps=stray_hair._find) as find:
            half = cv2.resize(large, (WIDTH * 2, HEIGHT * 2), interpolation=cv2.INTER_AREA)
            plans = [plan_hair(frame, scene.analysis, cfg, ()) for frame in (preview, large, half)]
            self.assertEqual(find.call_count, 1)
        for plan in plans[1:]:
            np.testing.assert_array_equal(plan.preview_mask(shape), plans[0].preview_mask(shape))
        # An export that starts from the file, without the preview's analysis, finds the same strands.
        alone = Analysis(scene.analysis.faces, scene.analysis.person, scene.analysis.segments)
        np.testing.assert_array_equal(plan_hair(large, alone, cfg, ()).preview_mask(shape), plans[0].preview_mask(shape))
        seen = render_retouch(preview, cfg, analysis=scene.analysis)
        export = resize_photo(render_retouch(large, cfg, analysis=scene.analysis), stray_hair.SIDE)
        marks = plans[0].preview_mask(shape) > 0
        self.assertLess(np.abs(seen[marks] / 257. - export[marks] / 257.).mean(), 1.5)

    def test_a_drag_frame_is_replaced_by_the_first_larger_one_and_never_the_other_way_round(self):
        scene, large, preview = self._large()
        cfg = Retouch(flyaway=1.)
        plan_hair(resize_photo(large, 520), scene.analysis, cfg, ())
        self.assertEqual(scene.analysis.found[stray_hair.NAME][0], 520)
        plan_hair(preview, scene.analysis, cfg, ())
        held = scene.analysis.found[stray_hair.NAME]
        self.assertEqual(held[0], stray_hair.SIDE)
        plan_hair(resize_photo(large, 520), scene.analysis, cfg, ())
        self.assertIs(scene.analysis.found[stray_hair.NAME], held)
        self.assertLess(held[1].nbytes, 1 << 20)

    def test_two_threads_find_once_and_agree(self):
        scene, large, preview = self._large()
        start, plans = Barrier(2), {}

        def ask(name, frame):
            start.wait()
            plans[name] = plan_hair(frame, scene.analysis, Retouch(flyaway=1.), ())
        with mock.patch.object(stray_hair, '_find', wraps=stray_hair._find) as find:
            threads = [Thread(target=ask, args=item) for item in (('preview', preview), ('export', large))]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(find.call_count, 1)
        np.testing.assert_array_equal(plans['preview'].opacity, plans['export'].opacity)

    def test_turned_and_mirrored_photos_have_turned_and_mirrored_marks(self):
        scene = Scene().finish()
        marks = scene.marks()
        for turn in (np.rot90, np.fliplr):
            parts = scene.analysis.segments
            turned = Analysis(scene.analysis.faces, None, PortraitSegments(*(
                np.ascontiguousarray(turn(layer)) for layer in (parts.skin, parts.hair, parts.background, parts.protected))))
            photo = np.ascontiguousarray(turn(scene.photo))
            found = plan_hair(photo, turned, Retouch(flyaway=1.), ()).preview_mask(photo.shape[:2]) > 0
            want = turn(marks)
            self.assertGreater((found & want).sum() / (found | want).sum(), .9)


class Method1(unittest.TestCase):
    def test_a_photo_retouched_with_301_keeps_its_strands_and_its_pixels(self):
        scene = Scene().finish()
        cfg = Retouch(flyaway=.8, method=1)
        with mock.patch.object(retouch, 'plan_stray_hair', side_effect=AssertionError), \
                mock.patch.object(retouch, 'clear_stray_hair', side_effect=AssertionError):
            plan = plan_hair(scene.photo, scene.analysis, cfg, ())
            fast = render_retouch(scene.photo, cfg, analysis=scene.analysis, fast=True)      # the fill without LaMa
        self.assertEqual(scene.analysis.found, {})
        changed = (fast != scene.photo).any(-1)
        self.assertEqual(plan.bounds, BOUNDS_301)
        # (OpenCV rounds a little differently from processor to processor; on the machine they were taken on, all
        # three are equal to 3.0.1's, and so is every pixel of the picture.)
        self.assertAlmostEqual(int(plan.mask.sum()), MARKED_301, delta=.02 * MARKED_301)
        self.assertAlmostEqual(int(changed.sum()), CHANGED_301, delta=.02 * CHANGED_301)
        self.assertAlmostEqual(float(fast[changed].mean()), MEAN_301, delta=60.)

    def test_method_2_does_without_the_model(self):
        scene = Scene().finish()
        with mock.patch('tone_relay.flyaway_repair.inpaint_patch', side_effect=AssertionError), \
                mock.patch.object(retouch, 'repair_flyaways', side_effect=AssertionError):
            settled = render_retouch(scene.photo, Retouch(flyaway=1.), analysis=scene.analysis)
            drag = render_retouch(scene.photo, Retouch(flyaway=1.), analysis=scene.analysis, fast=True)
        np.testing.assert_array_equal(settled, drag)


class NoBackgroundNearby(unittest.TestCase):
    """A dense tangle on a plain ground came out with black specks: no donor lay near them, and the mean of nothing
    is 0."""

    def fill(self, donors):
        from tone_relay.stray_hair import StrayPlan, clear_stray_hair
        image = np.full((400, 400, 3), 36000, np.uint16)
        opacity = np.zeros((400, 400), np.float32)
        opacity[190:210, 190:210] = 1
        out = image.copy()
        out[190:210, 190:210] = 20000
        before = out.copy()
        clear_stray_hair(out, StrayPlan((400, 400), (0, 0, 400, 400), opacity, donors), 1.)
        return before, out

    def test_it_comes_from_further_away_or_the_photo_stays(self):
        donors = np.zeros((400, 400), bool)
        before, out = self.fill(donors)
        self.assertTrue(np.array_equal(before, out))
        donors[:, :40] = donors[:, -40:] = True
        _, out = self.fill(donors)
        self.assertLess(np.abs(out[190:210, 190:210].astype(int) - 36000).max(), 200)


if __name__ == '__main__':
    unittest.main()
