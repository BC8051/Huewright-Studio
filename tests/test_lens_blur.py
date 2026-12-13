import unittest
from dataclasses import asdict, replace

import numpy as np

from tone_relay.lens_blur import (LensBlur, SHAPES, STYLES, decode_lens, focus_range,
                                  relative_map, render_lens, signed_coc)


class LensTests(unittest.TestCase):
    def setUp(self):
        self.s = LensBlur(enabled=True, amount=1., mode='manual', low=1., high=1., boost=0)
        self.rgb = np.zeros((163, 371, 3), np.uint16)
        self.z = np.zeros(self.rgb.shape[:2], np.float32)
        self.rgb[81, 185] = (65535, 32768, 0)

    def test_bypass(self):
        self.assertIs(render_lens(self.rgb, None, LensBlur()), self.rgb)
        self.assertIs(render_lens(self.rgb, None, replace(self.s, amount=0)), self.rgb)
        self.assertIs(render_lens(self.rgb, 1-self.z, self.s), self.rgb)

    def test_apertures(self):
        images = [render_lens(self.rgb, self.z, replace(self.s, shape=k)) for k in SHAPES]
        for i, a in enumerate(images):
            for b in images[i+1:]:
                self.assertGreater(np.abs(a.astype(float) - b).sum(), 50000)
        self.assertLess(images[3][81, 185, 0], 3)
        self.assertGreater(images[0][81, 185, 0], images[1][81, 185, 0])
        self.assertLess(np.count_nonzero(images[4][81]), np.count_nonzero(images[0][81]))

    def test_boost(self):
        self.rgb[:, :70] = 65535
        a = render_lens(self.rgb, self.z, self.s)
        b = render_lens(self.rgb, self.z, replace(self.s, boost=1))
        self.assertGreater(b[81, 185, 0], a[81, 185, 0])
        self.assertEqual(b[..., 2][:, 120:].max(), 0)
        np.testing.assert_allclose(b[:, :70], a[:, :70], atol=1)

    def test_radial_pupils(self):
        self.rgb[81, 14] = self.rgb[12, 185] = 65535
        a = render_lens(self.rgb, self.z, replace(self.s, cat_eye=1))[..., 0]
        def aspect(y, x):
            window = a[y-10:y+11, x-10:x+11].astype(float)**2
            return (window.sum(0) @ np.arange(-10, 11)**2) / (window.sum(1) @ np.arange(-10, 11)**2)
        self.assertAlmostEqual(aspect(81, 185), 1., delta=.12)
        self.assertLess(aspect(81, 14), .65)
        self.assertGreater(aspect(12, 185), 1.5)

    def test_occlusion_and_foreground_spread(self):
        self.rgb[:, :185] = [65535, 0, 0]
        self.rgb[:, 185:] = [0, 65535, 0]
        self.z[:, :185] = 1.
        rear = render_lens(self.rgb, self.z, self.s)
        np.testing.assert_allclose(rear, self.rgb, atol=1)
        front = render_lens(self.rgb, self.z, replace(self.s, low=0., high=0.))
        self.assertGreater(front[80, 186, 0], 15000)
        self.assertGreater(front[80, 183, 1], 15000)
        self.assertGreater(front[..., :2].max(2).min(), 44000)

    def test_continuity_and_direction(self):
        z = np.linspace(0., 1., 501)
        c = signed_coc(z, (.31, .71))
        self.assertLess(c[0], 0)
        self.assertGreater(c[-1], 0)
        self.assertLess(abs(np.diff(c)).max(), .00201)
        np.testing.assert_array_equal(c[155:356], 0.)
        self.assertGreater(relative_map(np.array([[2, 5]]), 'metric')[0, 0], .9)
        self.assertRaises(ValueError, relative_map, self.z, 'unknown')
        self.assertRaises(ValueError, render_lens, self.rgb, self.z+np.nan, self.s)

    def test_focus_modes(self):
        self.z[:30, :50] = .84
        self.z[80, 50] = .45
        for s, value in ((LensBlur(), .84), (LensBlur(mode='area', region=(.01, .01, .14, .2)), .84),
                         (LensBlur(mode='area', region=(50/370, 80/162)*2), .45)):
            low, high = focus_range(self.z, s, (self.z > .75).astype(np.float32))
            self.assertLess(low, value)
            self.assertGreater(high, value)
            self.assertLess(high - low, .15)

    def test_seams_and_constant_field(self):
        rgb = np.random.default_rng(8).integers(0, 65536, self.rgb.shape, np.uint16)
        self.z[:] = np.linspace(0., 1., self.z.shape[1])
        s = replace(self.s, cat_eye=.77, low=.44, high=.52)
        full = render_lens(rgb, self.z, s)
        tiled = render_lens(rgb, self.z, s, tile=127)
        np.testing.assert_allclose(tiled, full, atol=3)
        rgb.fill(33333)
        np.testing.assert_allclose(render_lens(rgb, self.z, s), rgb, atol=2)

    def test_preset_replay_and_visualization(self):
        self.assertEqual(len(STYLES), 9)
        for k in STYLES:
            s = self.s.preset(k)
            self.assertEqual(decode_lens(asdict(s)), s)
        self.z[:, :20] = 1
        viz = render_lens(self.rgb, self.z, self.s, visualize=True)
        self.assertGreater(viz[0, 0, 1], viz[0, 0, 0])
        self.assertGreater(viz[0, 30, 2], viz[0, 30, 0])

    def test_cancellation(self):
        def stop(i, total):
            if i == 1:
                raise InterruptedError
        self.assertRaises(InterruptedError, render_lens, self.rgb, self.z, self.s, tile=128, progress=stop)

    def test_correction_replay_erase_and_auto_mask(self):
        from tone_relay.lens_blur import Correction
        from tone_relay.depth_refinement import correct, edge_refiner
        self.rgb[:, 186:] = 65535
        box = (0, 0, *self.z.shape)
        rgb = self.rgb.astype(np.float32) / 65535
        brush = Correction('focus', ((.48, .5), (.52, .5)), size=.2)
        for original in (self.z-.6, self.z+.8):
            out = correct(self.rgb, rgb, original, box, (brush,))
            self.assertEqual(out[81, 179], 0)
            self.assertEqual(out[81, 188], original[81, 188])
            erased = correct(self.rgb, rgb, original, box, (brush, replace(brush, mode='erase')))
            self.assertEqual(erased[81, 179], original[81, 179])
        s = replace(self.s, strokes=(replace(brush, mode='blur', auto_mask=False),))
        self.assertEqual(s, decode_lens(asdict(s)))
        output = render_lens(self.rgb, self.z+1, s, refine=edge_refiner(alpha=rgb[..., 1]))
        self.assertGreater(output[81, 184, 0], 0)

    def test_matte_radiance_and_tile_edges(self):
        from tone_relay.depth_refinement import edge_refiner, emitters
        from tone_relay.color import linear_to_srgb, to_u16
        alpha = self.z.copy()
        alpha[:, :181] = 1
        alpha[:, 181:190] = np.linspace(.95, .05, 9)
        alpha[::3, 190:196] = .6
        rgb = np.dstack((alpha, .2+alpha*.3, 1.-alpha))
        image = to_u16(linear_to_srgb(rgb))
        z = (alpha > .5).astype(np.float32)
        idx, _, _, _, fg, bg = emitters(rgb, alpha, z, 1-z)
        np.testing.assert_allclose(fg+bg, rgb[idx], atol=1e-6)
        self.assertGreaterEqual(fg.min(), 0.)
        self.assertGreaterEqual(bg.min(), 0.)
        refine = edge_refiner(alpha=alpha)
        a = render_lens(image, z, self.s, refine=refine)
        b = render_lens(image, z, self.s, refine=refine, tile=93)
        np.testing.assert_allclose(a, b, atol=4)
        np.testing.assert_allclose(a[:, :160], image[:, :160], atol=1)
        self.assertGreater(a[81, 192, 0], 25000)  # fine partial strand
        self.assertLess(a[82, 192, 0], 15000)  # space immediately below

    def test_connected_subject_and_separate_bystander(self):
        z = self.z.copy()
        z[:, :100] = np.linspace(.65, 1., 100)
        z[:, -60:] = .24
        mask = (z > .1).astype(np.float32)
        lo, hi = focus_range(z, LensBlur(), mask)
        self.assertGreater(lo, .45)
        self.assertLess(lo, .67)
        self.assertGreater(hi, .97)

    def test_strand_beyond_local_depth_support(self):
        from tone_relay.lens_analysis import LensMaps
        z = self.z.copy()
        z[:, :143] = 1.
        alpha = z.copy()
        alpha[80, 143:182] = .82
        rgb = np.repeat(np.uint16(65535*alpha)[..., None], 3, axis=2)
        maps = LensMaps(z, alpha, alpha, (), ())
        a = maps.render(rgb, self.s)
        b = maps.render(rgb, self.s, tile=89)
        np.testing.assert_allclose(a, b, atol=3)
        self.assertGreater(a[80, 179, 0], 46000)
        self.assertLess(a[81, 179, 0], 12000)
        # A distant background speck cannot borrow the portrait plane.
        alpha[80, 300] = .82
        rgb[80, 300] = 51000
        fresh = LensMaps(z, alpha, alpha, (), ())
        self.assertLess(fresh.render(rgb, self.s)[80, 300, 0], 18000)
