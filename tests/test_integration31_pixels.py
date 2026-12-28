"""The three features of 3.1 together: the lamps of version 2 (light_scene.py) on a photo retouched with the steps of 3.0.1
(`Retouch.method` 1) or with the corrected ones."""
from dataclasses import replace
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np

import test_relight2_wiring31 as wiring
from tone_relay import desktop, light_scene, look_thumbnail
from tone_relay.color import Color
from tone_relay.edit_state import EditSettings
from tone_relay.film import Film
from tone_relay.imaging import Optics, load_photo
from tone_relay.preview import PreviewRenderer
from tone_relay.retouch import Retouch, Stroke, render_retouch

PERSON = Path(light_scene.__file__).with_name('assets') / 'demo_source.jpg'
SPOTS = (Stroke('heal', ((.47, .42),), .03, 1.), Stroke('heal', ((.3, .6), (.34, .62)), .02, 1.))
LAMPS = Optics(studio_lights=(wiring.LAMP,), light_model=2, light_ambient=.3)


class LampsOnRetouchedPhotos(unittest.TestCase):
    def setUp(self):
        self.models = wiring.Models(self)
        self.frame = load_photo(PERSON, 640).image

    def scene_frames(self, portrait, strokes, **render):
        """The frames the scene of a settled preview was asked to retouch, and the frame on screen."""
        made, real = [], light_scene.render_retouch

        def retouch(image, *args, **keys):
            made.append(real(image, *args, **keys))
            return made[-1]
        renderer = PreviewRenderer(keep_going=True)
        with patch.object(light_scene, 'render_retouch', retouch):
            renderer.render(self.frame, wiring.PLAIN, LAMPS, portrait, strokes, None)
        return made, renderer.adjusted

    def test_the_scene_is_made_from_the_spots_as_they_are_on_screen(self):
        for method in (1, 2):
            light_scene.forget()
            portrait = Retouch(method=method)
            shown = render_retouch(self.frame, portrait, SPOTS)
            np.testing.assert_array_equal(light_scene.picture(self.frame, portrait, SPOTS), shown)
        self.assertFalse(np.array_equal(light_scene.picture(self.frame, Retouch(method=1), SPOTS), shown))

    def test_an_older_photo_is_not_retouched_a_second_time_for_its_lamps(self):
        for method in (1, 2):
            light_scene.forget()
            made, adjusted = self.scene_frames(Retouch(method=method), SPOTS)
            self.assertEqual(made, [], f'method {method}')
        self.assertIsNotNone(adjusted)

    def test_a_change_of_the_method_makes_a_new_scene_only_where_a_spot_is_healed(self):
        def scene(portrait, strokes):
            return light_scene.for_photo(self.frame, LAMPS, portrait, strokes, strict=False)[0]
        self.assertIsNot(scene(Retouch(method=1), SPOTS), scene(Retouch(method=2), SPOTS))
        self.assertIs(scene(Retouch(method=1), ()), scene(Retouch(method=2), ()))
        self.assertIs(scene(Retouch(method=1, smooth=.4), ()), scene(Retouch(method=2), ()))


class SpotsOfAnOlderPhoto(unittest.TestCase):
    """Where the plain retouch stands in for the photo's own, the spots healed by hand keep the steps of 3.0.1."""

    def test_the_kept_thumbnail(self):
        for method in (1, 2):
            state = EditSettings(portrait=Retouch(method=method), strokes=SPOTS)
            image = load_photo(PERSON, look_thumbnail.SOURCE_SIDE).image
            whole = PreviewRenderer(scopes=False, gpu=False).render(
                image, wiring.PLAIN, state.optics, state.portrait, SPOTS, None, frame_shape=load_photo(PERSON).size[::-1])[0]
            seen = []
            with patch.object(look_thumbnail, 'view', lambda pixels, *_: seen.append(pixels)):
                look_thumbnail.render(PERSON, replace(state, tone=65, chroma=85, skin=40))
            np.testing.assert_array_equal(seen[0], whole)

    def test_the_preview_before_the_faces_are_known(self):
        window = SimpleNamespace(_effective_match=lambda shot: None, _hover_film=lambda shot: None,
                                 _trial_film=lambda shot: None)
        shot = SimpleNamespace(tone=65, chroma=85, skin=40, grade=Color(), match_guard=None, film=Film(), analysis=None,
                               optics=Optics(), strokes=SPOTS, portrait=Retouch(method=1, smooth=.5),
                               photo=SimpleNamespace(image=self))
        self.assertEqual(desktop.MainWindow._render_snapshot(window, shot)[3], Retouch(method=1))


if __name__ == '__main__':
    unittest.main()
