"""Deep test of the 3.1 integration, 2026-12-29: finished pictures, and that the preview, the 100 % view, a drag, a batch and an
export agree when the new things are used together. What was tried is in docs/studio/INTEGRATION-3.1.md, second part."""
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
from PIL import Image
import tifffile

from tone_relay import exports, light_scene, match_region, retouch
from tone_relay.color import GradeWheel, build_cube, fit_match
from tone_relay.color_gpu import accelerator
from tone_relay.content_guard import ContentGuard
from tone_relay.edit_state import EditSettings, decode_state, encode_state
from tone_relay.film import BUILTINS, Film
from tone_relay.imaging import LightMask, Optics, load_photo
from tone_relay.preview import PreviewRenderer
from tone_relay.relight import StudioLight
from tone_relay.retouch import Retouch, analyze

PERSON = Path(light_scene.__file__).with_name('assets') / 'demo_source.jpg'


class NeverOpened(unittest.TestCase):
    """A photo in a batch that was never opened gets the picture it has in the window."""

    def sides(self, portrait):
        """The long sides of the frames an export of a 2400 px photo looked for people on."""
        sides, real = [], retouch.analyze

        def analyze(image):
            sides.append(max(image.shape[:2]))
            return real(image)
        with TemporaryDirectory() as folder, patch.object(exports, 'analyze_people', analyze), patch.object(retouch, 'analyze', analyze):
            source = Path(folder) / 'large.png'
            Image.open(PERSON).convert('RGB').resize((2400, 1600)).save(source)
            exports.export_photo(source, folder, 'out', exports.Formats(png=True), build_cube(), Optics(), portrait)
            return sides

    def test_the_vessels_of_the_eyes_are_looked_for_on_the_frame_of_the_window(self):
        # `needs_method` leaves 眼白血絲 out, and so the eyes were looked for on the full-size frame: other vessels than on screen.
        for portrait in (Retouch(eye_veins=1.), Retouch(eye_veins=1., method=1), Retouch(eye_veins=1., smooth=.4, method=1)):
            self.assertEqual(self.sides(portrait), [1560], portrait)
        self.assertEqual(self.sides(Retouch(smooth=.4, method=1)), [2400])      # (3.0.1, to the bit)


class AllOfThemTogether(unittest.TestCase):
    """Glow of version 2, a match on parts with content guard, mask items, a lamp of version 2, a film look with halation, 眼白血絲."""

    def test_the_100_percent_view_is_the_file_and_that_of_a_photo_never_opened(self):
        self.addCleanup(accelerator.set_enabled, accelerator.enabled)
        accelerator.set_enabled(False)              # (the graphics device is a code of 16 bits off)
        wheels = GradeWheel(200., .5, .1), GradeWheel(), GradeWheel(30., .4), GradeWheel(300., .2)
        optics = Optics(glow=.5, halation=.4, bloom=.4, diffusion_amount=.4, glow_model=2, light_model=2, light_ambient=.3,
                        studio_lights=(StudioLight(kind='softbox', x=.7, y=.3, scope='subject', use_depth=False),),
                        masks=(LightMask('subject', (0., 0.), (1., 1.), exposure=.2, texture=.5, clarity=-.3, wheels=wheels),))
        portrait = Retouch(smooth=.4, eye_veins=1.)
        with TemporaryDirectory() as folder:
            source = Path(folder) / 'large.png'
            Image.open(PERSON).convert('RGB').resize((1800, 1800)).save(source)
            frame, full = load_photo(source, light_scene.SIDE).image, load_photo(source).image
            analysis = analyze(frame)
            other = frame[..., [2, 0, 1]].copy()
            match = match_region.fit(fit_match(frame, other, 'distribution'), match_region.on_photo(frame, portrait, (), analysis),
                                     match_region.Reference((other,)), 'distribution')
            state = decode_state(encode_state(EditSettings(
                optics=optics, portrait=portrait, match=match, match_regions=('hair', 'clothes'), tone=80, chroma=90, skin=30,
                match_guard=ContentGuard(strength=.9, hair=.3), film=replace(Film.for_preset(BUILTINS['cinestill800t']), halation=.6))))
            colour = state.match, .8, .9, .3, state.grade, state.match_guard, state.match_regions
            view = PreviewRenderer(gpu=False, scopes=False).render(full, colour, state.optics, portrait, (), analysis, state.film,
                                                                  origin=frame)[0]
            self.assertGreater(np.abs(view.astype(int) - full).mean(), 257)
            for name, known in (('opened', analysis), ('never', None)):
                made = exports.export_photo(source, folder, name, exports.Formats(tiff=True), build_cube(*colour[:5], film=state.film),
                                            state.optics, portrait, (), known, state=state)
                self.assertLessEqual(np.abs(tifffile.imread(made[0]).astype(int) - view).max(), 1, name)


if __name__ == '__main__':
    unittest.main()
