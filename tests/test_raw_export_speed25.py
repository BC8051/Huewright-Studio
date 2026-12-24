"""Studio 2.5 export speed (2026-12-22): the one-pass X-Trans develop.

Owner report: the same eight X-T5 RAF take Lightroom about 6 s and Huewright about 23 s to export. Most of an export
is LibRaw's three-pass X-Trans interpolation; LibRaw's one-pass variant takes about half the time. It was opt-in
(`TONERELAY_XTRANS_PASSES=1`) until the owner accepted it as the default on 2026-12-24 (2.8): now one pass is what
a full-size X-Trans develop uses, and `TONERELAY_XTRANS_PASSES=3` gives the three passes back. These tests hold the
switch to X-Trans files developed at full size, and three passes to the pixels they always had.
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

    def test_the_default_is_one_pass_for_x_trans_and_nothing_for_bayer(self):
        self.assertEqual(L.xtrans_passes(), 1)
        self.assertEqual(L.demosaic_options(Fake(6)), {'demosaic_algorithm': rawpy.DemosaicAlgorithm.PPG})
        self.assertEqual(L.demosaic_options(Fake(2)), {})

    def test_only_the_value_3_asks_for_three_passes(self):
        for value, passes in (('3', 3), (' 3 ', 3), ('1', 1), ('2', 1), ('0', 1), ('', 1), ('slow', 1)):
            with patch.dict(os.environ, {'TONERELAY_XTRANS_PASSES': value}):
                self.assertEqual(L.xtrans_passes(), passes, value)

    def test_three_passes_add_no_argument(self):
        with patch.dict(os.environ, {'TONERELAY_XTRANS_PASSES': '3'}):
            self.assertEqual(L.demosaic_options(Fake(6)), {})
            self.assertEqual(L.demosaic_options(Fake(2)), {})

    def test_one_pass_applies_to_full_size_x_trans_only(self):
        for environment in ({}, {'TONERELAY_XTRANS_PASSES': '1'}):
            with patch.dict(os.environ, environment):
                self.assertEqual(L.demosaic_options(Fake(6)), {'demosaic_algorithm': rawpy.DemosaicAlgorithm.PPG})
                self.assertEqual(L.demosaic_options(Fake(6), half_size=True), {})
                self.assertEqual(L.demosaic_options(Fake(2)), {})

    def test_a_requested_algorithm_is_kept_unless_one_pass_replaces_it(self):
        ahd = rawpy.DemosaicAlgorithm.AHD
        self.assertEqual(L.demosaic_options(Fake(2), algorithm=ahd), {'demosaic_algorithm': ahd})
        self.assertEqual(L.demosaic_options(Fake(6), algorithm=ahd),
                         {'demosaic_algorithm': rawpy.DemosaicAlgorithm.PPG})
        with patch.dict(os.environ, {'TONERELAY_XTRANS_PASSES': '3'}):
            self.assertEqual(L.demosaic_options(Fake(6), algorithm=ahd), {'demosaic_algorithm': ahd})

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
        # What three passes produced before the switch existed: the same call without the new argument.
        with open_raw(path) as raw:
            raw.unpack()
            with L.deterministic(raw):
                reference = raw.postprocess(no_auto_bright=True, use_camera_wb=True,
                                            highlight_mode=rawpy.HighlightMode.Blend, output_bps=16,
                                            half_size=False, gamma=(1., 1.), output_color=rawpy.ColorSpace.ProPhoto)
            cls.reference = digest(reference)
            os.environ['TONERELAY_XTRANS_PASSES'] = '3'
            with L.deterministic(raw):
                default = raw.postprocess(no_auto_bright=True, use_camera_wb=True,
                                          highlight_mode=rawpy.HighlightMode.Blend, output_bps=16,
                                          half_size=False, gamma=(1., 1.), output_color=rawpy.ColorSpace.ProPhoto,
                                          **L.demosaic_options(raw))
            cls.default = digest(default)
            del reference, default
        try:
            cls.three = load_photo(path).image
            cls.preview_three = digest(load_photo(path, 1560).image)
        finally:
            os.environ.pop('TONERELAY_XTRANS_PASSES', None)
        cls.one = load_photo(path).image                    # the default
        cls.one_again = digest(load_photo(path).image)
        cls.preview_one = digest(load_photo(path, 1560).image)
        os.environ['TONERELAY_XTRANS_PASSES'] = '1'
        try:
            cls.one_asked = digest(load_photo(path).image)
        finally:
            os.environ.pop('TONERELAY_XTRANS_PASSES', None)

    @classmethod
    def tearDownClass(cls):
        if cls._saved is not None:
            os.environ['TONERELAY_XTRANS_PASSES'] = cls._saved

    def test_three_passes_are_bit_identical_to_the_call_without_the_switch(self):
        self.assertEqual(self.default, self.reference)

    def test_the_default_is_the_one_pass_develop(self):
        self.assertEqual(digest(self.one), self.one_asked)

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
