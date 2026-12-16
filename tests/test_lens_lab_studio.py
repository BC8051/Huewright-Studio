from dataclasses import asdict, replace
import unittest

import numpy as np

from tone_relay.lens_analysis import LensMaps, DEVICE, prepare_lab
from tone_relay.lens_blur import LensBlur, decode_lens, map_radius, render_lens
from tone_relay.lens_surface import ramp
from tone_relay.model_store import BIREFNET


class LabStudioTests(unittest.TestCase):
    def setUp(self):
        self.s = LensBlur(enabled=True, renderer=2, low=.5, high=.5, amount=.91, mode='manual', boost=0)
        self.rgb = np.random.default_rng(9).integers(0,65535,(132,361,3),dtype='H')
        self.z = ramp(self.rgb.shape[:2], (0,0,1,0))

    def test_legacy_and_version(self):
        self.assertEqual(decode_lens({'enabled': True}), LensBlur(enabled=True))
        for value in (0, 3, True, '2'):
            with self.assertRaises(ValueError):
                decode_lens({'renderer': value})
        for g in ((.1,), (.2,.3,.2,.3)):
            self.assertRaises(ValueError, decode_lens, {'renderer': 2, 'gradient':g})
        s = replace(self.s, foreground=.23, background=.65, gradient=(0.,.5,1.,.5))
        self.assertEqual(decode_lens(asdict(s)), s)
        self.assertIs(render_lens(self.rgb, None, replace(s, amount=0)), self.rgb)

    def test_bias_and_shoulder(self):
        x = np.linspace(-1, 1, 2001, dtype='f')
        y = map_radius(x, replace(self.s, foreground=.5, background=.8))
        np.testing.assert_allclose(y[[0,1000,-1]], [-.8,0,.5])
        self.assertTrue((np.diff(y)>=0).all())
        self.assertLess(abs(y[1001]), .00003)
        for field,d in [('foreground',self.z*0+1), ('background',self.z*0)]:
            out = render_lens(self.rgb, d, replace(self.s, **{field:0}))
            np.testing.assert_array_equal(out, self.rgb)

    def test_energy_and_tile(self):
        one = np.zeros_like(self.rgb)
        one[55, 160, :] = 65535
        out = render_lens(one, self.z*0, self.s)
        from tone_relay.color import srgb_to_linear
        flux = srgb_to_linear(out.astype('f')/65535).sum((0,1))
        np.testing.assert_allclose(flux, 1., atol=.002)
        for eye in (0.,.55):
            s = replace(self.s, cat_eye=eye)
            full = render_lens(self.rgb, self.z, s)
            tiled = render_lens(self.rgb, self.z, s, tile=93)
            np.testing.assert_allclose(tiled, full, atol=3)

    def test_ramp_and_views(self):
        maps = LensMaps(self.z, self.z**2, 1-self.z, (), ())
        s = replace(self.s, gradient=(.5,0,.5,1))
        prepared = prepare_lab(self.rgb, maps, s)
        self.assertEqual(prepared.depth[0].max(),0)
        self.assertEqual(prepared.depth[-1].min(),1)
        before = prepared.render(self.rgb, s)
        views = set()
        for k in ('foreground','focus','alpha','subject','depth'):
            d = prepared.render(self.rgb,s,visualize=k)
            self.assertEqual(d.dtype, np.uint16)
            views.add(d.tobytes())
        self.assertEqual(len(views), 5)
        np.testing.assert_array_equal(prepared.render(self.rgb, s), before)
        self.assertRaises(ValueError, replace(maps,alpha=None).render,self.rgb,s,visualize='alpha')

    def test_compatible_maps_and_no_device_refit(self):
        d = ramp((36,68),(.5,.07,.5,.93))
        raw = LensMaps(d,d,None,(),())
        self.assertIs(prepare_lab(self.rgb,raw,LensBlur()),raw)
        self.assertIs(prepare_lab(self.rgb,raw,replace(self.s,depth_model=DEVICE)).depth,d)
        self.assertNotEqual(float(prepare_lab(self.rgb,raw,self.s).depth[1,1]),0.)
        self.assertIsNone(prepare_lab(self.rgb,raw,replace(self.s,subject_model=BIREFNET.version)).alpha)

    def test_live_cancel(self):
        def progress(i, _total):
            if i == 1:
                raise InterruptedError
        self.assertRaises(InterruptedError,render_lens,self.rgb,self.z,self.s,
                          tile=90,live=True,progress=progress)

    def test_opaque_tiles_preserve_edges_and_full_radius_paint(self):
        from tone_relay.lens_blur import Correction
        # A depth boundary through a tile corner, with a sparse brush far
        # from the focus band. Compare against the wider unoptimized halo.
        h, w = 124, 1132
        image = np.random.default_rng(551).integers(0,65535,(h,w,3),dtype='H')
        z = ramp((h,w),(0,0,1,.25))
        z[:,446:671] = .95
        maps = LensMaps(z,(z>.51).astype('f'),None,(),())
        for strokes in ((),(Correction('blur',((.395,.35),(.44,.65)),auto_mask=False),)):
            settings = replace(self.s,strokes=strokes,amount=.95,low=.42,high=.61,
                               foreground=.9,background=.72,boost=.36)
            expected = render_lens(image,z,settings,subject=maps.subject,
                                   refine=maps._refine,tile=223)
            actual = maps.render(image,settings,tile=223)
            np.testing.assert_allclose(actual,expected,atol=3)
