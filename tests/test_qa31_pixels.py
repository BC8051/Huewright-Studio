"""Deep test of the 3.1 integration, 2026-12-29: finished pictures, and that the preview, the 100 % view, a drag, a batch and an
export agree when the new things are used together. What was tried is in docs/studio/INTEGRATION-3.1.md, third part."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
from PIL import Image

from tone_relay import exports, light_scene, retouch
from tone_relay.color import build_cube
from tone_relay.imaging import Optics
from tone_relay.retouch import Retouch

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


if __name__ == '__main__':
    unittest.main()
