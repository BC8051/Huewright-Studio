"""2.4.1 known-issue regressions (owner list, 2026-12-20): repeated colour match, cross-photo isolation.

Model-free and asset-free: procedural images only, so the hosted runners exercise every case.
"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cv2
import numpy as np
from PIL import Image

from tone_relay.color import Color, apply_cube, build_cube, fit_match, rgb_to_lab
from tone_relay.portrait_v2 import studio as pv2


def scene(seed, shape=(300, 450), tint=(1., 1., 1.)):
    rng = np.random.default_rng(seed)
    h, w = shape
    img = np.zeros((h, w, 3), np.float32)
    img[:] = np.linspace(.08, .92, w, dtype=np.float32)[None, :, None]
    for _ in range(18):
        colour = rng.uniform(.1, .9, 3).tolist()
        cv2.circle(img, (int(rng.integers(0, w)), int(rng.integers(0, h))), int(rng.integers(15, 90)),
                   colour, -1, cv2.LINE_AA)
    img = np.clip(img * np.asarray(tint, np.float32), 0, 1)
    return (np.clip(img + rng.normal(0, .01, img.shape), 0, 1) * 65535).astype(np.uint16)


def neutral_lightness(cube):
    n = len(cube)
    return rgb_to_lab(np.array([cube[i, i, i] for i in range(n)]).reshape(-1, 3))[:, 0]


class RepeatedColourMatch(unittest.TestCase):
    """Owner report: 'the first match is fine, the second one turns the photo into a negative'.

    Not reproduced on 2.4.0 (CPU and GPU LUT paths, 23 editor steps, see docs/studio/KNOWN-ISSUES-2.4.1.md).
    These cases pin the properties that would break if it came back: a refit always starts from the
    unmodified original, repeats are identical, and no fitted look reverses the neutral tone axis.
    """

    def test_repeated_fits_are_identical_and_never_invert(self):
        source = scene(1)
        references = [scene(2, tint=(1.1, .95, .8)), scene(3, tint=(.8, .95, 1.15)), scene(4, shape=(360, 360))]
        for reference in references:
            for mode in ('scene', 'distribution'):
                first = build_cube(fit_match(source, reference, mode), .65, .85, .4)
                second = build_cube(fit_match(source, reference, mode), .65, .85, .4)
                np.testing.assert_array_equal(first, second)
                lightness = neutral_lightness(first)
                self.assertTrue(np.all(np.diff(lightness) > -1e-4), (mode, np.diff(lightness).min()))
                out = apply_cube(source, first)
                luma = as_luma(source)
                self.assertGreater(np.corrcoef(luma.ravel(), as_luma(out).ravel())[0, 1], .95)

    def test_matching_the_matched_output_does_not_compound(self):
        """Refitting from a rendered (already matched) frame was the old suspect. A second fit from the original
        must equal the first; feeding the output back in would differ, which is why the editor never does it."""
        source, reference = scene(5), scene(6, tint=(1.15, 1., .8))
        cube = build_cube(fit_match(source, reference, 'distribution'), 1., 1., 0.)
        once = apply_cube(source, cube)
        again = apply_cube(source, build_cube(fit_match(source, reference, 'distribution'), 1., 1., 0.))
        np.testing.assert_array_equal(once, again)
        rendered = (np.clip(once, 0, 1) * 65535).astype(np.uint16)
        compounded = apply_cube(source, build_cube(fit_match(rendered, reference, 'distribution'), 1., 1., 0.))
        self.assertGreater(np.abs(compounded - once).mean(), 1e-4)


def as_luma(rgb):
    rgb = rgb.astype(np.float32)
    if rgb.max() > 1.5:
        rgb = rgb / 65535
    return rgb @ np.array([.2126, .7152, .0722], np.float32)


class PortraitV2LiveIsolation(unittest.TestCase):
    """2.4.0 found the live (drag) analysis by aspect ratio alone, so photo B from the same camera was warped with
    photo A's people until B's own settled analysis existed."""

    def setUp(self):
        pv2.clear()
        self.addCleanup(pv2.clear)

    def test_live_lookup_never_returns_another_photos_analysis(self):
        a = np.zeros((400, 600, 3), np.uint16)
        b = np.ones((400, 600, 3), np.uint16)
        marker = object()
        with pv2._LOCK:
            pv2._ANALYSES.insert(0, (a, marker))
        small_b = cv2.resize(b, (300, 200))
        small_a = cv2.resize(a, (300, 200))
        self.assertIsNone(pv2.cached_for(small_b, b))
        self.assertIsNone(pv2.cached_for(small_b, None))
        self.assertIs(pv2.cached_for(small_a, a), marker)
        self.assertIsNone(pv2.cached_for(cv2.resize(a, (200, 200)), a))     # a different crop shape

    def test_live_renderer_uses_the_origin_frame(self):
        from tone_relay.preview import PreviewRenderer
        from tone_relay.retouch import Retouch
        renderer = PreviewRenderer(live=True)
        source = scene(7)
        derived = source.copy()            # e.g. the live Kelvin preview
        renderer.render(derived, (None, .65, .85, .4, Color()), _optics(), Retouch(), (), None, origin=source)
        self.assertIs(renderer.origin, source)
        renderer.render(source, (None, .65, .85, .4, Color()), _optics(), Retouch(), (), None)
        self.assertIs(renderer.origin, source)


def _optics():
    from tone_relay.imaging import Optics
    return Optics()


class GuardPlanIdentity(unittest.TestCase):
    def test_plan_is_rebuilt_for_a_different_frame_object(self):
        from tone_relay import content_guard, preview
        from tone_relay.content_guard import ContentGuard
        from tone_relay.color import Match
        from tone_relay.retouch import Retouch
        calls = []
        real = content_guard.plan

        def counting(image, guard, base):
            calls.append(image)
            return real(image, guard, base)
        content_guard.plan = counting
        self.addCleanup(setattr, content_guard, 'plan', real)
        source, reference = scene(8), scene(9, tint=(1.1, 1., .85))
        match = fit_match(source, reference, 'distribution')
        guard = ContentGuard()
        renderer = preview.PreviewRenderer()
        color = (match, .65, .85, .4, Color(), guard)
        renderer.render(source, color, _optics(), Retouch(), (), None)
        renderer.render(source, color, _optics(), Retouch(), (), None)
        self.assertEqual(len(calls), 1)
        other = scene(10)
        renderer.render(other, color, _optics(), Retouch(), (), None)
        self.assertEqual(len(calls), 2)
        self.assertIs(calls[-1], renderer.adjusted)


class PortraitV2CacheSeparation(unittest.TestCase):
    def test_live_and_settled_renders_keep_separate_contexts(self):
        frame = np.zeros((300, 400, 3), np.uint16)
        analysis = object()
        settled = pv2._context(analysis, frame)
        live = pv2._context(analysis, frame, live=True)
        self.assertIsNot(settled, live)
        self.assertIs(pv2._context(analysis, frame), settled)
        self.assertIs(pv2._context(analysis, frame, live=True), live)


ASSETS = Path(__file__).resolve().parents[1] / 'tone_relay' / 'assets'
FIXTURES = Path(os.environ.get('TR_RAW_QA', '/nonexistent'))


@unittest.skipUnless((ASSETS / 'face.onnx').is_file() and (ASSETS / 'face_mesh_v2.onnx').is_file()
                     and (ASSETS / 'demo_source.jpg').is_file() and (ASSETS / 'portrait.onnx').is_file(),
                     'bundled face models or the demo photo are not staged')
class FeatureMaskPlacement(unittest.TestCase):
    """Owner report: mouth and eye masks in the wrong place. Eye and mouth effects now follow the Face Mesh
    contours (already computed for skin protection) and the head roll."""

    def test_masks_follow_a_tilted_face(self):
        from tone_relay.imaging import load_photo
        from tone_relay import retouch
        image = load_photo(ASSETS / 'demo_source.jpg').image
        upright = retouch.analyze(image)
        h, w = image.shape[:2]
        turn = cv2.getRotationMatrix2D((w / 2, h / 2), 25, 1.)
        tilted = cv2.warpAffine(image, turn, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        analysis = retouch.analyze(tilted)
        self.assertEqual(len(analysis.faces), 1)
        masks = retouch.feature_masks(tilted.shape[:2], analysis)

        def reference(outlines):
            mask = np.zeros((h, w), np.uint8)
            for outline in outlines:
                if outline is not None:
                    points = cv2.transform((outline * (w, h))[None].astype(np.float32), turn)[0]
                    cv2.fillPoly(mask, [np.round(points).astype(np.int32)], 1)
            return mask.astype(bool)

        def iou(a, b):
            return (a & b).sum() / max(1, (a | b).sum())
        eyes = reference([o for pair in upright.eyes for o in pair])
        lips = reference(upright.lips)
        self.assertGreater(iou(masks.eyes > .5, eyes), .45)
        self.assertGreater(iou(masks.mouth > .5, lips), .5)
        # 2.4.0 placed the upright eye ellipses beside the tilted eyes.
        _, old_eyes, _ = retouch.make_masks(tilted.shape[:2], analysis.faces)
        self.assertLess(iou(old_eyes > .5, eyes), .2)

    def test_rotated_ellipse_fallback_without_contours(self):
        from dataclasses import replace
        from tone_relay import retouch
        face = np.zeros(15, np.float32)
        face[:4] = (.3, .3, .4, .4)
        # Eyes on a 30 degree line; mouth corners parallel to it.
        c, s = np.cos(np.radians(30)), np.sin(np.radians(30))
        face[4:8] = (.4, .42, .4 + .2 * c, .42 + .2 * s)
        face[10:14] = (.4 - .05, .6, .4 - .05 + .14 * c, .6 + .14 * s)
        analysis = retouch.Analysis(np.array([face]), None)
        masks = retouch.feature_masks((400, 400), analysis)
        ys, xs = np.nonzero(masks.mouth > .5)
        slope = np.polyfit(xs, ys, 1)[0]
        self.assertAlmostEqual(np.degrees(np.arctan(slope)), 30, delta=8)


@unittest.skipUnless((ASSETS / 'person.onnx').is_file() and (FIXTURES / '000000000872.jpg').is_file(),
                     'bundled person model or the COCO fixture are not staged')
class SmallPeople(unittest.TestCase):
    def test_distant_people_are_selected(self):
        from tone_relay.ai_masks import person_matte_tiles, person_probability
        from tone_relay.imaging import load_photo
        people = load_photo(FIXTURES / '000000000872.jpg').image
        alpha = cv2.resize(person_probability(people), people.shape[1::-1]) > .5
        ys, xs = np.nonzero(alpha)
        crop, cut = people[ys.min():ys.max(), xs.min():xs.max()], alpha[ys.min():ys.max(), xs.min():xs.max()]
        canvas = np.full((1040, 1560, 3), 30000, np.uint16)
        canvas[:520] = 52000                                     # a plain sky above a plain ground
        truth = np.zeros(canvas.shape[:2], bool)
        scale = 110 / crop.shape[0]                               # about a tenth of the frame height
        small = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        mask = cv2.resize(cut.astype(np.uint8), small.shape[1::-1], interpolation=cv2.INTER_NEAREST).astype(bool)
        for x in (200, 900):
            region = np.s_[700:700 + small.shape[0], x:x + small.shape[1]]
            canvas[region][mask] = small[mask]
            truth[region] |= mask
        old = cv2.resize(person_probability(canvas), canvas.shape[1::-1]) > .5
        new = person_matte_tiles(canvas) > .5        # (the way without the scene model of 2.8)
        recall = lambda found: (found & truth).sum() / truth.sum()
        self.assertGreater(recall(new), .6)
        self.assertGreater(recall(new), recall(old) + .3)
        self.assertLess((new & ~cv2.dilate(truth.astype(np.uint8), np.ones((15, 15), np.uint8)).astype(bool)).mean(), .01)


@unittest.skipUnless((ASSETS / 'pose_estimation_mediapipe_2023mar.onnx').is_file()
                     and (FIXTURES / '000000000872.jpg').is_file(), 'pose model or the COCO fixture are not staged')
class ClothesHeldLegs(unittest.TestCase):
    """Owner report: body sliders sometimes do nothing. With clothes protection on, covered thighs and calves are
    frozen by design; the editor now names those sliders instead of failing silently."""

    def test_covered_legs_are_reported(self):
        from tone_relay.imaging import load_photo
        from tone_relay.reshape import Reshape, clothes_held
        from tone_relay.retouch import Retouch, analyze, analyze_pose, retouch_warp
        image = load_photo(FIXTURES / '000000000872.jpg').image
        analysis = analyze_pose(image, analyze(image))
        held = clothes_held(image.shape[:2], analysis.pose, analysis.segments)
        self.assertIn('thighs', held)
        protected = retouch_warp(image.shape[:2], Retouch(shape=Reshape(thighs=.6)), (), analysis)
        free = retouch_warp(image.shape[:2], Retouch(shape=Reshape(thighs=.6, protect_clothes=False)), (), analysis)
        self.assertIsNone(protected)                              # nothing moves while protected
        self.assertIsNotNone(free)


class PortraitV2ParserSwitch(unittest.TestCase):
    """SegFormer-B2 (non-commercial terms) can be replaced by the bundled MediaPipe model; not the default yet."""

    def setUp(self):
        self.saved = os.environ.get('TONERELAY_PORTRAIT_V2_PARSER')
        self.addCleanup(self._restore)

    def _restore(self):
        if self.saved is None:
            os.environ.pop('TONERELAY_PORTRAIT_V2_PARSER', None)
        else:
            os.environ['TONERELAY_PORTRAIT_V2_PARSER'] = self.saved

    def test_default_is_unchanged_and_mediapipe_needs_no_segformer_download(self):
        from tone_relay.portrait_v2 import parsing
        os.environ.pop('TONERELAY_PORTRAIT_V2_PARSER', None)
        self.assertEqual(parsing.backend(), 'segformer')
        self.assertIn('parsing_b2', pv2.required())
        os.environ['TONERELAY_PORTRAIT_V2_PARSER'] = 'mediapipe'
        self.assertEqual(parsing.backend(), 'mediapipe')
        self.assertNotIn('parsing_b2', pv2.required())
        self.assertNotIn('segformer', ' '.join(f for f, _ in pv2.licences()))
        os.environ['TONERELAY_PORTRAIT_V2_PARSER'] = 'unknown'
        self.assertEqual(parsing.backend(), 'segformer')

    @unittest.skipUnless((ASSETS / 'portrait.onnx').is_file() and (ASSETS / 'demo_source.jpg').is_file(),
                         'bundled portrait model or the demo photo are not staged')
    def test_mediapipe_labels_follow_the_keypoints(self):
        from tone_relay.portrait_v2 import parsing, models
        from tone_relay.portrait_v2.parsing import INDEX
        from tone_relay.imaging import load_photo
        os.environ['TONERELAY_PORTRAIT_V2_PARSER'] = 'mediapipe'
        models.release()                                              # sessions are process-wide
        rgb = (load_photo(ASSETS / 'demo_source.jpg').image >> 8).astype(np.uint8)
        h, w = rgb.shape[:2]
        box = np.array((40, 20, w - 40, h - 1), np.float32)
        points = np.zeros((133, 2), np.float32)
        scores = np.zeros(133, np.float32)
        # Head and shoulders of the astronaut (512 px demo photo); no hips or knees in view.
        for index, (x, y) in {0: (250, 170), 1: (272, 150), 2: (228, 150), 3: (300, 155), 4: (200, 155),
                              5: (370, 330), 6: (130, 330)}.items():
            points[index] = (x, y)
            scores[index] = .9
        labels, conf, origin = parsing.parse(rgb, box, keypoints=points, scores=scores)
        x0, y0 = origin
        self.assertEqual(labels.shape, conf.shape)
        self.assertLess(int(labels.max()), len(parsing.LABELS))
        present = {parsing.LABELS[i] for i in np.unique(labels)}
        self.assertTrue({'face', 'hair', 'upper_clothes'} <= present, present)
        self.assertFalse({'pants', 'skirt'} & present)                    # no knee in view: no lower garment
        self.assertEqual(labels[160 - y0, 250 - x0], INDEX['face'])
        self.assertNotIn('parsing_b2', models._SESSIONS)


if __name__ == '__main__':
    unittest.main()
