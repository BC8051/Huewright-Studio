"""QA 2026-12-25: the cyan, magenta and yellow filters of a film look whose table ends a rounding step outside 0..1."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import warnings

import numpy as np

from tone_relay.color import Color, build_cube
from tone_relay.film import BUILTINS, Film
from tone_relay.lut_input import read_cube


class Filters(unittest.TestCase):
    def test_no_invalid_colour_at_any_exposure(self):
        # Kodak Ultramax 400 +1, Fortia SP 50: "調色計算產生無效色彩" in the preview; with no other setting
        # changed the table went on with invalid entries (black dots in the picture).
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            for key, exposure, yellow in (('emulsion-a07f1bda28a0f1d0ff3f', -1.2061895393890492, .7745846264207048),
                                          ('emulsion-a1b0508cb6d7c9639a53', -1.8091618422653775, .35752743753499194),
                                          ('emulsion-602a865478bb96d8a7ab', -1.6605174848283983, -.5116268079958148)):
                film = Film(BUILTINS[key], exposure=exposure, yellow=yellow)
                for grade in (Color(), Color(saturation=.3)):
                    self.assertTrue(np.isfinite(build_cube(None, .65, .85, .4, grade, size=17, film=film)).all())

    def test_a_cube_with_a_title_in_another_encoding(self):
        rows = ''.join(f'{x} {y} {z}\n' for z in (0, 1) for y in (0, 1) for x in (0, 1))
        with TemporaryDirectory() as folder:
            path = Path(folder) / '富士.cube'
            for encoding, name in (('utf-8', '經典'), ('utf-8-sig', '經典'), ('big5', '富士'), ('gb18030', '富士')):
                path.write_bytes(f'# 註解\nTITLE "經典"\nLUT_3D_SIZE 2\n{rows}'.encode(encoding))
                look = read_cube(path)
                self.assertEqual((look.name, look.table.shape), (name, (2, 2, 2, 3)), encoding)


if __name__ == '__main__':
    unittest.main()
