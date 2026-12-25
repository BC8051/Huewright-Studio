"""2.8 QA, letter D: colour and RAW development."""
from dataclasses import replace
import os
from pathlib import Path
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtWidgets import QDialog  # noqa: E402

import test_shortcuts25 as keys  # noqa: E402
from tone_relay import film_negative  # noqa: E402
from tone_relay.color import linear_to_srgb, neutral_balance, srgb_to_linear, to_u16  # noqa: E402
from tone_relay.film_negative import Negative, invert_negative  # noqa: E402
from tone_relay.imaging import resize_photo  # noqa: E402


class NegativePreviewAndExport(unittest.TestCase):
    """A photo made into a grainy negative with an orange base (measured 2026-12-25 on three photos at 6144 x 4096:
    the full-size conversion was 0.4 to 2.6 % of the range lighter than the preview's; 0.0 to 0.4 % since)."""

    @staticmethod
    def scan():
        with Image.open(Path(film_negative.__file__).with_name('assets') / 'demo_reference.jpg') as photo:
            small = np.asarray(photo.convert('RGB').resize((900, 600)))
        big = cv2.resize(small, (3600, 2400), interpolation=cv2.INTER_CUBIC).astype(np.float32)
        big = np.clip(big + np.random.default_rng(1).normal(0, 8, big.shape), 0, 255) / 255
        density = .05 + .6 * np.log10(np.maximum(srgb_to_linear(big), .002) / .002)
        film = 10 ** -density * np.array((.85, .45, .25), np.float32)
        film[:120] = film[-120:] = film[:, :120] = film[:, -120:] = (.85, .45, .25)
        return to_u16(linear_to_srgb(film))

    def test_a_grainy_negative_has_the_same_brightness_at_full_size(self):
        image = self.scan()
        for mode in ('color', 'mono'):
            full = invert_negative(image, Negative(mode))
            preview = invert_negative(resize_photo(image, 1560), Negative(mode))
            apart = (resize_photo(full, 1560).astype(float) - preview).mean() / 65535
            self.assertLess(abs(apart), .008, mode)      # 0.016 and 0.021 before; 0.004 and 0.002


class NeutralPicker(unittest.TestCase):
    def test_a_dark_grey_pick_does_not_darken_the_photo(self):
        for level in (.055, .06, .07, .0775, .2, .9):
            self.assertEqual(neutral_balance(np.full(3, level, np.float32)), (1., 1., 1.), level)
        warm = neutral_balance(np.array((.42, .40, .36), np.float32))      # a cast is still taken out
        self.assertLess(warm[0], 1.)
        self.assertGreater(warm[2], 1.)


class DevelopDialogKeeps(keys.Window):
    def test_a_negative_set_in_the_dialog_keeps_the_distortion_of_each_photo(self):
        shot = self.w.current
        self.w._change_photo('d', raw=replace(shot.raw, distortion=30., lens_correction='off'))
        self.settled()

        def accept(dialog):
            dialog.negative_mode.setCurrentIndex(dialog.negative_mode.findData('color'))
            return QDialog.DialogCode.Accepted
        with patch('tone_relay.desktop.exec_localized', accept):
            self.w._develop_options()
        self.settled()
        self.assertEqual(shot.negative.mode, 'color')
        self.assertEqual((shot.raw.distortion, shot.raw.lens_correction), (30., 'off'))


def load_tests(loader, _tests, _pattern):
    suite = loader.loadTestsFromTestCase(NegativePreviewAndExport)
    suite.addTests(loader.loadTestsFromTestCase(NeutralPicker))
    suite.addTest(DevelopDialogKeeps('test_a_negative_set_in_the_dialog_keeps_the_distortion_of_each_photo'))
    return suite


if __name__ == '__main__':
    unittest.main()
