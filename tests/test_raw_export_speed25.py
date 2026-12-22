"""Studio 2.5 export speed (2026-12-22): the opt-in one-pass X-Trans develop.

Owner report: the same eight X-T5 RAF take Lightroom about 6 s and Huewright about 23 s to export. Most of an export
is LibRaw's three-pass X-Trans interpolation. `TONERELAY_XTRANS_PASSES=1` asks LibRaw for its one-pass variant at
full size. It changes pixels, so it is off unless set: these tests hold the default to the pixels it had, and hold
the switch to X-Trans files developed at full size.
"""
import hashlib
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np
import rawpy

from tone_relay import libraw_threads as L

QA = Path(os.environ.get('TR_RAW_QA', '/nonexistent'))


class Fake:
    def __init__(self, n):
        self.raw_pattern = np.zeros((n, n), np.uint8)




class Switch(unittest.TestCase):
    def setUp(self):
        self._saved = os.environ.pop('TONERELAY_XTRANS_PASSES', None)

    def tearDown(self):
        os.environ.pop('TONERELAY_XTRANS_PASSES', None)
        if self._saved is not None:
            os.environ['TONERELAY_XTRANS_PASSES'] = self._saved

    def test_the_default_is_three_passes_and_adds_no_argument(self):
        self.assertEqual(L.xtrans_passes(), 3)
        self.assertEqual(L.demosaic_options(Fake(6)), {})
        self.assertEqual(L.demosaic_options(Fake(2)), {})

    def test_only_the_value_1_asks_for_one_pass(self):
        for value, passes in (('1', 1), (' 1 ', 1), ('3', 3), ('2', 3), ('0', 3), ('', 3), ('fast', 3)):
            with patch.dict(os.environ, {'TONERELAY_XTRANS_PASSES': value}):
                self.assertEqual(L.xtrans_passes(), passes, value)

    def test_one_pass_applies_to_full_size_x_trans_only(self):
        with patch.dict(os.environ, {'TONERELAY_XTRANS_PASSES': '1'}):
            self.assertEqual(L.demosaic_options(Fake(6)), {'demosaic_algorithm': rawpy.DemosaicAlgorithm.PPG})
            self.assertEqual(L.demosaic_options(Fake(6), half_size=True), {})
            self.assertEqual(L.demosaic_options(Fake(2)), {})

    def test_a_requested_algorithm_is_kept_unless_one_pass_replaces_it(self):
        ahd = rawpy.DemosaicAlgorithm.AHD
        self.assertEqual(L.demosaic_options(Fake(6), algorithm=ahd), {'demosaic_algorithm': ahd})
        with patch.dict(os.environ, {'TONERELAY_XTRANS_PASSES': '1'}):
            self.assertEqual(L.demosaic_options(Fake(2), algorithm=ahd), {'demosaic_algorithm': ahd})
            self.assertEqual(L.demosaic_options(Fake(6), algorithm=ahd),
                             {'demosaic_algorithm': rawpy.DemosaicAlgorithm.PPG})

    def test_every_full_size_libraw_develop_goes_through_the_switch(self):
        root = Path(L.__file__).resolve().parent
        for name in ('raw_develop.py', 'imaging.py', 'raw_engine.py'):
            source = (root / name).read_text(encoding='utf-8')
            self.assertEqual(source.count('.postprocess('), source.count('demosaic_options('), name)


def digest(image):
    return hashlib.sha256(np.ascontiguousarray(image).tobytes()).hexdigest()


@unittest.skipUnless((QA / 'X-T5.RAF').is_file(), 'needs TR_RAW_QA/X-T5.RAF (scripts/fetch_raw_qa.py)')
class Pixels(unittest.TestCase):
    """Full-size develops of the public X-T5 sample (about a minute on two cores)."""

    @classmethod
    def setUpClass(cls):
        from tone_relay.imaging import load_photo, open_raw
        cls._saved = os.environ.pop('TONERELAY_XTRANS_PASSES', None)
        path = QA / 'X-T5.RAF'
        # What the default produced before the switch existed: the same call without the new argument.
        with open_raw(path) as raw:
            raw.unpack()
            with L.deterministic(raw):
                reference = raw.postprocess(no_auto_bright=True, use_camera_wb=True,
                                            highlight_mode=rawpy.HighlightMode.Blend, output_bps=16,
                                            half_size=False, gamma=(1., 1.), output_color=rawpy.ColorSpace.ProPhoto)
            cls.reference = digest(reference)
            with L.deterministic(raw):
                default = raw.postprocess(no_auto_bright=True, use_camera_wb=True,
                                          highlight_mode=rawpy.HighlightMode.Blend, output_bps=16,
                                          half_size=False, gamma=(1., 1.), output_color=rawpy.ColorSpace.ProPhoto,
                                          **L.demosaic_options(raw))
            cls.default = digest(default)
            del reference, default
        cls.three = load_photo(path).image
        os.environ['TONERELAY_XTRANS_PASSES'] = '1'
        try:
            cls.one = load_photo(path).image
            cls.one_again = digest(load_photo(path).image)
            cls.preview_one = digest(load_photo(path, 1560).image)
        finally:
            os.environ.pop('TONERELAY_XTRANS_PASSES', None)
        cls.preview_three = digest(load_photo(path, 1560).image)

    @classmethod
    def tearDownClass(cls):
        if cls._saved is not None:
            os.environ['TONERELAY_XTRANS_PASSES'] = cls._saved

    def test_the_default_develop_is_bit_identical_to_the_call_without_the_switch(self):
        self.assertEqual(self.default, self.reference)

    def test_one_pass_is_a_different_but_close_frame_of_the_same_size(self):
        self.assertEqual(self.one.shape, self.three.shape)
        self.assertNotEqual(digest(self.one), digest(self.three))
        error = np.mean((self.one[::3, ::3].astype(np.float32) - self.three[::3, ::3].astype(np.float32)) ** 2)
        self.assertGreater(10 * np.log10(65535. ** 2 / error), 50.)

    def test_one_pass_gives_the_same_pixels_every_time(self):
        self.assertEqual(digest(self.one), self.one_again)

    def test_the_preview_does_not_change_with_the_switch(self):
        self.assertEqual(self.preview_one, self.preview_three)


if __name__ == '__main__':
    unittest.main()
