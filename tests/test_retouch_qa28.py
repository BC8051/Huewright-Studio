"""2.8.0 QA of portrait retouching (2026-12-25): faces that are not upright, and what the panel says.

Owner complaint re-tested: "mouth and eye masks in the wrong place". 2.4.1 made the masks follow a tilted head; a
head that lies on its side or is upside down (a sleeping child, a photo turned in the editor) still got the eye
mask on the cheeks and the mouth mask on the forehead, because the face detector reports such a face with the
landmarks of an upright one.
"""
from pathlib import Path
import unittest

import cv2
import numpy as np

import tone_relay

ASSETS = Path(tone_relay.__file__).with_name('assets')
MODELS = all((ASSETS / name).is_file() for name in ('face.onnx', 'face_mesh_v2.onnx', 'portrait.onnx', 'demo_source.jpg'))


def iou(a, b):
    return float((a & b).sum()) / max(1, int((a | b).sum()))


def face_row(eye_right, eye_left, mouth_right, mouth_left, box=(.3, .3, .4, .4)):
    face = np.zeros(15, np.float32)
    face[:4] = box
    face[4:6], face[6:8], face[10:12], face[12:14] = eye_right, eye_left, mouth_right, mouth_left
    return face


class FaceAxes(unittest.TestCase):
    """The mouth, not the picture, says which way is down the face."""

    def test_down_points_from_the_eyes_to_the_mouth_at_every_turn(self):
        from tone_relay.portrait_landmarks import face_axes
        upright = face_row((.40, .42), (.60, .42), (.43, .62), (.57, .62))
        centre = np.array((.5, .5), np.float32)
        for degrees in range(0, 360, 15):
            c, s = np.cos(np.radians(degrees)), np.sin(np.radians(degrees))
            turn = np.array(((c, -s), (s, c)), np.float32)
            face = upright.copy()
            for start in (4, 6, 10, 12):
                face[start:start + 2] = turn @ (upright[start:start + 2] - centre) + centre
            angle, along, down, _, _ = face_axes(face, 1000, 1000)
            np.testing.assert_allclose(down, turn @ (0, 1), atol=1e-3, err_msg=str(degrees))
            np.testing.assert_allclose(along, turn @ (1, 0), atol=1e-3, err_msg=str(degrees))
            self.assertAlmostEqual((angle - degrees + 180) % 360 - 180, 0, delta=.1)

    def test_an_upright_face_is_described_as_before(self):
        from tone_relay.portrait_landmarks import face_axes
        from tone_relay.retouch import _face_frame
        for tilt in (-60, -25, 0, 25, 60):
            c, s = np.cos(np.radians(tilt)), np.sin(np.radians(tilt))
            eyes = (.5 - .1 * c, .42 - .1 * s), (.5 + .1 * c, .42 + .1 * s)
            mouth = (.5 - .2 * s - .07 * c, .42 + .2 * c - .07 * s), (.5 - .2 * s + .07 * c, .42 + .2 * c + .07 * s)
            face = face_row(*eyes, *mouth, box=(.3, .25, .4, .5))
            angle, along, down, across, tall = face_axes(face, 800, 800)
            self.assertAlmostEqual(angle, tilt, delta=.5)       # 2.4.1: the angle of the line through the eyes
            self.assertGreater(down[1], 0)
            self.assertEqual((across, tall), (320., 400.) if abs(tilt) < 45 else (400., 320.))   # nearer lying than standing
            self.assertEqual(_face_frame(face, 800, 800)[0], angle)

    def test_a_head_on_its_side_swaps_the_sides_of_the_box(self):
        from tone_relay.portrait_landmarks import face_axes
        face = face_row((.42, .40), (.42, .60), (.62, .43), (.62, .57), box=(.2, .3, .6, .4))   # chin to the right
        _, _, down, across, tall = face_axes(face, 1000, 1000)
        np.testing.assert_allclose(down, (1, 0), atol=1e-3)
        self.assertEqual((across, tall), (400., 600.))


class BlemishRemovalKeepsOffTheFeatures(unittest.TestCase):
    """修痘 at 100 % healed "spots" at the lash roots, in the eyebrows and at the nostrils: skin was painted over
    the corners of the eyes. Model-free: a plain skin tone with dark red dots."""

    def setUp(self):
        from tone_relay import retouch
        from tone_relay.portrait_segments import PortraitSegments
        self.retouch = retouch
        h, w = 1000, 800
        rgb = np.empty((h, w, 3), np.float32)
        rgb[:] = (.80, .62, .52)
        self.face = face_row((.38, .40), (.62, .40), (.42, .68), (.58, .68), box=(.2, .15, .6, .7))
        self.face[8:10] = (.5, .55)
        distance = .24 * w
        self.near = [(.38 * w, .40 * h + .21 * distance), (.62 * w, .40 * h + .21 * distance),       # lash roots
                     (.38 * w, .40 * h - .33 * distance), (.62 * w - 30, .40 * h - .33 * distance),  # brow hairs
                     (.5 * w - 20, .55 * h + .10 * distance), (.5 * w + 20, .55 * h + .10 * distance)]   # nostrils
        self.far = [(.30 * w, .62 * h), (.72 * w, .58 * h), (.5 * w, .24 * h)]                      # cheeks, forehead
        for x, y in self.near + self.far:
            cv2.circle(rgb, (round(x), round(y)), 2, (.60, .28, .26), -1, cv2.LINE_AA)
        self.image = (rgb * 65535).astype(np.uint16)
        ones, zeros = np.ones((h, w), np.float32), np.zeros((h, w), np.float32)
        segments = PortraitSegments(ones, zeros, zeros, zeros, face_skin=ones, body_skin=zeros, clothes=zeros)
        self.analysis = retouch.Analysis(np.array([self.face]), None, segments, lips=(None,), eyes=((None, None),))

    def spots(self):
        _, strokes = self.retouch._adjustment_maps(self.image, self.analysis, self.retouch.Retouch(acne=1.))
        h, w = self.image.shape[:2]
        return [(stroke.points[0][0] * w, stroke.points[0][1] * h, stroke.radius * min(h, w)) for stroke in strokes]

    def test_spots_on_clear_skin_are_healed_and_those_at_eyes_brows_and_nostrils_are_left(self):
        spots = self.spots()
        hit = lambda place: any(np.hypot(x - place[0], y - place[1]) < 6 for x, y, _ in spots)   # noqa: E731
        self.assertTrue(all(hit(place) for place in self.far), spots)
        self.assertFalse(any(hit(place) for place in self.near), spots)

    def test_no_healed_spot_reaches_an_eye_or_the_mouth(self):
        masks = self.retouch.feature_masks(self.image.shape[:2], self.analysis)
        features = np.maximum(masks.eyes, masks.mouth) > .1
        for x, y, radius in self.spots():
            disc = np.zeros(features.shape, np.uint8)
            cv2.circle(disc, (round(x), round(y)), int(np.ceil(radius)), 1, -1)
            self.assertFalse((features & (disc > 0)).any(), (x, y, radius))
        out = self.retouch.render_retouch(self.image, self.retouch.Retouch(acne=1.), (), self.analysis)
        self.assertTrue(np.array_equal(out[features], self.image[features]))


@unittest.skipUnless(MODELS, 'bundled face models or the demo photo are not staged')
class TurnedFaces(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tone_relay import retouch
        from tone_relay.imaging import load_photo
        cls.retouch = retouch
        cls.image = load_photo(ASSETS / 'demo_source.jpg').image
        cls.upright = retouch.analyze(cls.image)
        cls.masks = retouch.feature_masks(cls.image.shape[:2], cls.upright)

    def test_the_upright_photo_keeps_its_face(self):
        """The row of an upright face is the one the single upright pass gave (2.4.1 behaviour)."""
        retouch = self.retouch
        detector = cv2.FaceDetectorYN.create('onnx', retouch._model_bytes('face.onnx'), np.empty(0, np.uint8),
                                             (640, 640), .77, .3, 80)
        reduced = [(side, (retouch.resize_photo(self.image, side) >> 8).astype(np.uint8)) for side in (640, 352)]
        np.testing.assert_array_equal(self.upright.faces, retouch._upright_faces(detector, reduced, 0))
        self.assertEqual(len(self.upright.faces), 1)
        self.assertIsNotNone(self.upright.lips[0])

    def test_eye_and_mouth_masks_stay_on_the_eyes_and_the_mouth(self):
        retouch = self.retouch
        for turns in (1, 2, 3):
            turned = np.ascontiguousarray(np.rot90(self.image, turns))
            analysis = retouch.analyze(turned)
            self.assertEqual(len(analysis.faces), 1, turns)
            masks = retouch.feature_masks(turned.shape[:2], analysis)
            for name in ('eyes', 'mouth'):
                back = np.rot90(getattr(masks, name), -turns)
                self.assertGreater(iou(back > .5, getattr(self.masks, name) > .5), .5, (name, turns))
            self.assertIsNotNone(analysis.lips[0], turns)           # the contour model saw the head upright
            # the landmarks are the same points of the face
            face = analysis.faces[0].copy()
            for _ in range(turns):
                old = face.copy()
                face[4:14:2], face[5:14:2] = 1 - old[5:14:2], old[4:14:2]
            np.testing.assert_allclose(face[4:14], self.upright.faces[0][4:14], atol=.02, err_msg=str(turns))

    def test_between_the_quarter_turns_the_contour_model_picks_the_reading(self):
        """At 45, 135, 225 and 315 degrees the detector scores two or more readings alike (one portrait in five had
        its masks upside down at 225). The mouth mask must stay on the mouth at every 45."""
        retouch = self.retouch
        h, w = self.image.shape[:2]
        for degrees in (45, 135, 225, 315):
            turn = cv2.getRotationMatrix2D((w / 2, h / 2), degrees, 1.)
            turned = cv2.warpAffine(self.image, turn, (w, h), flags=cv2.INTER_LINEAR, borderValue=(30000, 30000, 30000))
            analysis = retouch.analyze(turned)
            self.assertEqual(len(analysis.faces), 1, degrees)
            masks = retouch.feature_masks((h, w), analysis)
            for name in ('eyes', 'mouth'):
                back = cv2.warpAffine(getattr(masks, name), turn, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
                self.assertGreater(iou(back > .5, getattr(self.masks, name) > .5), .4, (name, degrees))

    def test_the_effects_act_on_the_same_part_of_the_face(self):
        """Teeth, lips, eye whites and dark circles change the pixels that they change on the upright photo."""
        retouch = self.retouch
        edit = retouch.Retouch(teeth_white=1., lips=1., eye_white=1., eye_light=1., under_eye_tone=1., blush=1.)
        reference = retouch.render_retouch(self.image, edit, (), self.upright)
        changed = np.abs(reference.astype(np.int32) - self.image).max(axis=2) > 2 * 257
        self.assertGreater(changed.sum(), 200)
        for turns in (1, 2, 3):
            turned = np.ascontiguousarray(np.rot90(self.image, turns))
            result = retouch.render_retouch(turned, edit, (), retouch.analyze(turned))
            there = np.rot90(np.abs(result.astype(np.int32) - turned).max(axis=2) > 2 * 257, -turns)
            self.assertGreater(iou(there, changed), .5, turns)


class NoFaceIsSaid(unittest.TestCase):
    """A photo without a face: the panel said 分析完成，可預覽皮膚遮罩 and the eye, teeth, lip and blemish sliders did
    nothing without a word."""

    def test_the_panel_says_that_no_face_was_found_in_three_languages(self):
        import json
        import os
        from tempfile import TemporaryDirectory
        from time import monotonic, sleep
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PIL import Image
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        import tone_relay.desktop as desktop
        catalog = json.loads(Path(desktop.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        for language in ('en', 'zh-Hans'):
            self.assertIn(desktop.NO_FACE_NOTE, catalog[language])
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        path = Path(folder.name).resolve() / 'wall.png'
        Image.fromarray(np.random.default_rng(1).integers(90, 130, (300, 400, 3), np.uint8)).save(path)
        w = desktop.MainWindow(settings=QSettings(str(Path(folder.name) / 'p.ini'), QSettings.Format.IniFormat),
                               data_dir=folder.name)
        w._alert = lambda title, error: self.fail(f'{title}: {error}')
        w.show()

        def wait(done):
            end = monotonic() + 120
            while not done():
                app.processEvents()
                sleep(.005)
                self.assertLess(monotonic(), end)

        def close():
            w.warm_timer.stop()
            wait(lambda: not w.jobs and not w.thumbnail_running)
            w.close()
            w.deleteLater()
        self.addCleanup(close)
        w.add_files([str(path)])
        wait(lambda: w.current is not None and w.current.photo is not None)
        w._change_page(2)
        w.retouch_knobs['teeth_white'].box.setValue(60)
        wait(lambda: w.current.analysis is not None and not w.detecting)
        self.assertEqual(len(w.current.analysis.faces), 0)
        self.assertEqual(w.face_status.text(), desktop.NO_FACE_NOTE)


if __name__ == '__main__':
    unittest.main()
