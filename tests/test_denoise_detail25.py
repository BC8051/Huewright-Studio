"""Studio 2.5 (2026-12-24): the AI denoise gives detail back (`Optics.denoise_detail`, denoise.keep_detail).

Owner: "只用 AI 降噪的效果比用 AI raw 檔降噪還要好一些…留著 AI 降噪就好，但是再增加一些細節…它有時候塗抹感還是比較重".
What the network removed is given back as luminance: all of it where the cleaned picture has structure, the
finest part of it, at a fraction, elsewhere. Colour noise is never given back. A record made before the setting
existed keeps its picture.
"""
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from tone_relay import copy_settings, denoise, edit_state  # noqa: E402
from tone_relay.edit_state import EditSettings  # noqa: E402
from tone_relay.imaging import Optics  # noqa: E402


def fine(image):
    light = image @ np.array([.2126, .7152, .0722], np.float32)
    return float((light - cv2.GaussianBlur(light, (0, 0), 1.5)).std())


class Kept(unittest.TestCase):
    def scene(self):
        """A clean picture, flat on the left and striped on the right, and the same with noise."""
        chance = np.random.default_rng(4)
        clean = np.full((160, 320, 3), .35, np.float32)
        clean[:, 160:] += (.12 * np.sign(np.sin(np.arange(160) * 1.1)))[None, :, None].astype(np.float32)
        noisy = clean + chance.normal(0, .02, clean.shape).astype(np.float32)
        return clean, noisy

    def test_nothing_is_given_back_at_zero(self):
        clean, noisy = self.scene()
        self.assertIs(denoise.keep_detail(noisy, clean, 0.), clean)

    def test_structure_gets_its_detail_back_and_flat_areas_a_fine_grain(self):
        clean, noisy = self.scene()
        flat, striped = (slice(20, 140), slice(20, 140)), (slice(20, 140), slice(180, 300))
        half, whole = denoise.keep_detail(noisy, clean, .5), denoise.keep_detail(noisy, clean, 1.)
        # On the stripes everything that was removed comes back at 100.
        np.testing.assert_allclose(whole[striped] @ denoise._LUMA, noisy[striped] @ denoise._LUMA, atol=2e-3)
        # A flat area gets a grain, finer and much weaker than the noise that was there.
        noise, grain_half, grain_whole = fine(noisy[flat]), fine(half[flat]), fine(whole[flat])
        self.assertEqual(fine(clean[flat]), 0.)
        self.assertGreater(grain_half, .05 * noise)
        self.assertLess(grain_half, grain_whole)
        self.assertLess(grain_whole, .6 * noise)
        self.assertLess(abs(float((whole[flat] - clean[flat]).mean())), 2e-4)      # the brightness stays
        blotch = lambda image: float(cv2.GaussianBlur((image[flat] - clean[flat]).mean(axis=2), (0, 0), 4).std())
        self.assertLess(blotch(whole), .25 * blotch(noisy))                        # the coarse mottle stays out
        self.assertEqual(whole.dtype, np.float32)

    def test_colour_noise_is_not_given_back(self):
        clean = np.full((120, 120, 3), .4, np.float32)
        tint = np.random.default_rng(2).normal(0, .03, (120, 120)).astype(np.float32)
        noisy = clean.copy()
        noisy[..., 0] += tint * .7152                              # red against green: a colour, no luminance
        noisy[..., 1] -= tint * .2126
        back = denoise.keep_detail(noisy, clean, 1.)
        np.testing.assert_allclose(back, clean, atol=1e-5)

    def test_the_denoiser_uses_it_tile_by_tile_and_zero_is_the_former_result(self):
        def soften(packed, gpu):                                    # a stand-in for the network: a blur
            half = denoise._SIDE // 2
            picture = denoise._unpack(packed[0, :12].copy())
            return denoise._pack(cv2.GaussianBlur(picture, (0, 0), 2.5), 0.)[:, :12]
        chance = np.random.default_rng(7)
        image = np.clip(chance.normal(.4, .03, (500, 700, 3)), 0, 1)
        image[200:300, 100:600] += (.15 * np.sign(np.sin(np.arange(500) * .9)))[None, :, None]
        image = (np.clip(image, 0, 1) * 65535).astype(np.uint16)
        former = denoise._infer
        denoise._infer = soften
        try:
            plain = denoise.denoise_rgb(image, .5, gpu=False)
            none = denoise.denoise_rgb(image, .5, detail=0., gpu=False)
            some = denoise.denoise_rgb(image, .5, detail=.5, gpu=False)
            most = denoise.denoise_rgb(image, .5, detail=1., gpu=False)
            moved = denoise.denoise_rgb(np.ascontiguousarray(image[37:, 61:]), .5, detail=1., gpu=False)
        finally:
            denoise._infer = former
        np.testing.assert_array_equal(plain, none)
        self.assertEqual((most.shape, most.dtype), (image.shape, image.dtype))
        distance = lambda result: float(np.abs(result.astype(int) - image.astype(int)).mean())
        self.assertLess(distance(most), distance(some))
        self.assertLess(distance(some), distance(none))
        # No seams where the tiles meet: the same picture cut elsewhere into tiles gives the same result
        # (away from the picture's own edge, where the tiles are padded).
        same = np.abs(most[37 + 40:-40, 61 + 40:-40].astype(int) - moved[40:-40, 40:-40].astype(int))
        self.assertLess(int(same.max()), 400)                       # of 65535

    def test_the_cache_key_of_the_denoised_frame(self):
        self.assertEqual(denoise.denoise_key(Optics()), 0.)
        self.assertEqual(denoise.denoise_key(Optics(denoise_detail=.9)), 0.)       # off: the detail does not matter
        self.assertEqual(denoise.denoise_key(Optics(denoise=.4, denoise_detail=.9)), (.4, .9))
        self.assertNotEqual(denoise.denoise_key(Optics(denoise=.4)), denoise.denoise_key(Optics(denoise=.4, denoise_detail=0.)))


class Records(unittest.TestCase):
    def decoded(self, state, drop=True):
        data = json.loads(zlib.decompress(edit_state.encode_state(state)))
        if drop:
            del data['settings']['optics']['denoise_detail']
        return edit_state.decode_state(zlib.compress(json.dumps(data).encode()))

    def test_the_default_is_half_and_it_is_kept(self):
        self.assertEqual(Optics().denoise_detail, .5)
        state = EditSettings(optics=Optics(denoise=.4, denoise_detail=.8))
        self.assertEqual(self.decoded(state, drop=False).optics.denoise_detail, .8)

    def test_a_photo_denoised_before_the_setting_existed_keeps_its_picture(self):
        self.assertEqual(self.decoded(EditSettings(optics=Optics(denoise=.4))).optics.denoise_detail, 0.)
        # A photo that never used the denoise has the default: it is not "edited" because of this setting.
        plain = self.decoded(EditSettings())
        self.assertEqual(plain.optics.denoise_detail, .5)
        self.assertEqual(copy_settings.modified(plain), frozenset())
        self.assertEqual(self.decoded(EditSettings(optics=Optics(clarity=.3))).optics, Optics(clarity=.3))

    def test_it_is_copied_with_the_detail_group(self):
        self.assertEqual(copy_settings.complete(), [])
        source = EditSettings(optics=Optics(denoise=.4, denoise_detail=.9))
        pasted = copy_settings.chosen(source, EditSettings(), {'detail'})['optics']
        self.assertEqual((pasted.denoise, pasted.denoise_detail), (.4, .9))


class Window(unittest.TestCase):
    def test_the_slider_is_under_the_ai_denoise_and_the_detail_reset_puts_it_back(self):
        from PIL import Image
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        import tone_relay.desktop as desktop
        app = QApplication.instance() or QApplication([])
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        w = desktop.MainWindow(settings=QSettings(str(Path(folder.name) / 'p.ini'), QSettings.Format.IniFormat), data_dir=folder.name)
        w.show()

        def wait(predicate, message, seconds=120):
            end = monotonic() + seconds
            while monotonic() < end:
                app.processEvents()
                if predicate():
                    return
                sleep(.004)
            self.fail(message)

        def close():
            w.warm_timer.stop()
            w._save_catalog()
            wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
            w.close()
            w.deleteLater()
        self.addCleanup(close)
        Image.fromarray(np.random.default_rng(1).integers(40, 200, (300, 400, 3), dtype=np.uint8)).save(Path(folder.name) / 'a.jpg')
        w.add_files([str(Path(folder.name) / 'a.jpg')])
        wait(lambda: w.current is not None and w.current.photo is not None and w.preview_pixels is not None
             and not w.preview_running, 'photo')
        knob = w.optical_knobs['denoise_detail']
        self.assertEqual(knob.value, 50)
        self.assertIn('denoise_detail', w.GRADE_GROUPS['detail'])
        knob.slider.setValue(80)
        self.assertEqual(w.current.optics.denoise_detail, .8)
        self.assertEqual(w.current.optics.denoise, 0.)              # (the denoise itself is still off: no model runs)
        w._reset_grade_group('detail')
        self.assertEqual((w.current.optics.denoise_detail, knob.value), (.5, 50))


if __name__ == '__main__':
    unittest.main()
