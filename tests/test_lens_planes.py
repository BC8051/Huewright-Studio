from dataclasses import asdict, replace
import unittest

import numpy as np

from tone_relay.lens_analysis import LensMaps, prepare_lab
from tone_relay.lens_blur import Correction, LensBlur, decode_lens
from tone_relay.model_store import MODNET


class PlaneTests(unittest.TestCase):
    def setUp(self):
        self.rgb = np.random.default_rng(506).integers(0, 65536, (159, 501, 3), dtype='H')
        a = np.zeros(self.rgb.shape[:2], 'f')
        a[:, 143:215] = 1
        a[:, 215:242] = .35
        self.raw = LensMaps(a*.03, a, a, (), ())
        self.s = LensBlur(enabled=True, renderer=2, mode='manual', amount=.8, low=.79, high=.85,
                          planes=(.05,.7,.81), gradient=(0,.5,1,.5), alpha_model=MODNET.version)

    def test_roundtrip_and_invalid_geometry(self):
        record = asdict(self.s)
        self.assertEqual(decode_lens(record), self.s)
        for bad in ((.8,.5,.9), (.1,.1,0), (.2, .4), (0, .1, np.nan), (0, True, 1), None):
            with self.assertRaises(ValueError):
                decode_lens(dict(record, planes=bad))
        for k, v in [('alpha_model', ''), ('renderer', 1)]:
            self.assertRaises(ValueError, decode_lens, dict(record, **{k:v}))
        self.assertRaises(ValueError, prepare_lab, self.rgb, replace(self.raw, alpha=None), self.s)
        self.assertRaises(ValueError, self.raw.render, self.rgb, self.s)

    def test_separate_order_and_views(self):
        m = prepare_lab(self.rgb, self.raw, self.s)
        self.assertFalse(m.backing.flags.writeable)
        self.assertGreater(float(np.diff(m.backing, axis=1).min()), 0.)
        self.assertAlmostEqual(float(m.depth[70, 163]), .81, places=5)
        self.assertAlmostEqual(float(m.depth[70, 0]), .05, places=5)
        self.assertAlmostEqual(float(m.depth[70, -1]), .70, places=5)
        self.assertTrue(np.all(self.raw.depth <= .03))
        focus = m.render(self.rgb, self.s, visualize='focus')
        np.testing.assert_allclose(focus[70, 221], .35*65535, atol=1)
        out = m.render(self.rgb, self.s)
        np.testing.assert_array_equal(out[:, 143:215], self.rgb[:, 143:215])
        self.assertFalse(np.array_equal(out[:, 30], self.rgb[:, 30]))
        np.testing.assert_array_equal(m.render(self.rgb,replace(self.s,low=0.,high=1.)),self.rgb)

    def test_mixed_coverage_without_opaque_core(self):
        a = np.minimum(.35, self.raw.alpha)
        s = replace(self.s, gradient=(), low=.05, high=.05)
        m = prepare_lab(self.rgb, replace(self.raw, alpha=a), s)
        self.assertAlmostEqual(float(m.depth.max()), .05, places=6)
        out = m.render(self.rgb, s)
        self.assertFalse(np.array_equal(out, self.rgb))
        np.testing.assert_array_equal(out[:, :90], self.rgb[:, :90])

    def test_tiles_and_brush_isolation(self):
        m = prepare_lab(self.rgb, self.raw, self.s)
        out = m.render(self.rgb, self.s)
        np.testing.assert_allclose(m.render(self.rgb,self.s,tile=115),out,atol=3)
        edit = Correction('focus', ((.1,.3),), size=.2, auto_mask=False)
        after = m.render(self.rgb, replace(self.s, strokes=(edit,)))
        self.assertFalse(np.array_equal(after, out))
        np.testing.assert_array_equal(after[:, 140:],out[:, 140:])

    def test_extended_plane_uses_pixel_direction(self):
        from tone_relay.lens_surface import ramp
        line = (.2, .1, .5, .7)
        a = ramp((101,201), line, full=True)
        b = ramp((101,201), (.4,.4,.6,.8), full=True)
        np.testing.assert_allclose(a, b, atol=1.e-6)
        np.testing.assert_allclose(a + ramp(a.shape, (.5,.7,.2,.1), full=True), 1., atol=1.e-6)
        self.assertAlmostEqual(float(a[0,200]), 2/3, places=6)
        self.assertTrue(np.all(np.diff(a, axis=1)>0))
        self.assertEqual(float(ramp(a.shape,line)[0,200]), 1.)
        s = replace(self.s, full_plane=True, gradient=line)
        self.assertEqual(decode_lens(asdict(s)),s)
        self.assertRaises(ValueError,decode_lens,dict(asdict(s),gradient=[]))
        m = prepare_lab(self.rgb,self.raw,s)
        np.testing.assert_allclose(m.backing,.05+.65*ramp(m.depth.shape,line,full=True),atol=1.e-6)

    def test_ambiguity_advice_never_changes_geometry(self):
        from tone_relay.lens_analysis import DEVICE
        y,x = np.mgrid[:128,:256].astype('f')
        bowl = ((x-128)/128)**2
        img = np.repeat((((x+y)%2)*65535).astype('H')[...,None],3,axis=2)
        raw = LensMaps(bowl, bowl*0, None, (), ())
        s = replace(self.s, planes=(), gradient=(), alpha_model='')
        m = prepare_lab(img,raw,s)
        self.assertTrue(m.ambiguous)
        np.testing.assert_array_equal(m.depth,bowl)
        self.assertFalse(prepare_lab(img,raw,replace(s,depth_model=DEVICE)).ambiguous)
        self.assertFalse(prepare_lab(img,raw,replace(s,gradient=(0,0,1,1))).ambiguous)
        self.assertFalse(prepare_lab(img,replace(raw,depth=x/256),s).ambiguous)
        self.assertFalse(prepare_lab(img*0,raw,s).ambiguous)
