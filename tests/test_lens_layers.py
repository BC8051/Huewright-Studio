import unittest
from dataclasses import replace

import numpy as np

from tone_relay.lens_analysis import LensMaps
from tone_relay.lens_blur import LensBlur, Correction
from tone_relay.lens_layers import pair, refine_coverage


class LayerTests(unittest.TestCase):
    def setUp(self):
        shape = 115, 591
        self.rgb = np.random.default_rng(302).random((*shape,3), dtype='f')
        self.a = np.zeros(shape,'f')
        self.a[:,181:221] = .22
        self.a[:,176:181] = 1.
        self.a[:,221:228] = 1.
        self.a[46:56,340:410] = .65
        self.a[20:85,410:445] = 1.
        self.z = np.where(self.a>0,.83,.15).astype('f')
        self.s = LensBlur(renderer=2, enabled=True, mode='manual', low=.32, high=.54,
                          amount=.76, boost=0)
        self.maps = LensMaps(self.z, self.a, self.a, (), ())

    def test_recombine_mixed_radiance(self):
        a, f, b, fr, br = pair(self.rgb, self.a, self.z, self.a*0)
        self.assertTrue(np.isfinite(fr+br).all())
        self.assertGreaterEqual(min(f.min(), b.min()),0.)
        np.testing.assert_allclose(a[...,None]*f+(1-a[...,None])*b, self.rgb,atol=2.e-6)

    def test_reversed_and_corrected_visibility(self):
        start = self.rgb*.8
        ones = np.ones_like(self.z)
        self.assertIs(refine_coverage(start,self.rgb,self.a,-ones,ones,
                      self.s,self.a.shape,(0,0)),start)
        self.assertIs(refine_coverage(start,self.rgb,self.a,ones,-ones,
                      self.s,self.a.shape,(0,0),ones>0),start)

    def test_layered_tiles_and_paint(self):
        im = (self.rgb*65535).astype('H')
        before = self.maps.render(im,self.s)
        tiled = self.maps.render(im,self.s,tile=169)
        np.testing.assert_allclose(before,tiled,atol=3)
        # A distant paint correction must not disable all other alpha work.
        edits = (Correction('focus', ((.95,.6),), auto_mask=False),)
        after = self.maps.render(im,replace(self.s,strokes=edits))
        np.testing.assert_array_equal(before[:,:250],after[:,:250])
        self.assertFalse(np.array_equal(before,after))

    def test_no_shadow_on_flat_surface(self):
        rgb = np.full(self.rgb.shape,37483,'H')
        out = self.maps.render(rgb,self.s)
        np.testing.assert_allclose(out,rgb,atol=3)

    def test_defocused_neighbors_do_not_override_a_sharp_object(self):
        # A nearby true two-layer transition should not transfer background
        # into an adjacent focused hairpin with a trace of matte noise.
        a = self.a.copy()
        a[:,228:233] = .012
        rear = np.where(a==.012,0,-2).astype('f')
        front = np.zeros_like(a)
        start = .8*self.rgb
        out = refine_coverage(start,self.rgb,a,front,rear,self.s,a.shape,(0,0))
        np.testing.assert_array_equal(start[:,228:233],out[:,228:233])
        self.assertGreater(abs(start[:,185:214]-out[:,185:214]).mean(),1.e-3)

    def test_nearer_pupil_can_cover_a_sharp_background(self):
        a = np.zeros_like(self.a)
        a[:,203:220] = .45
        fr = (a>0).astype('f')*4
        image = np.repeat(a[...,None],3,axis=-1)
        out = refine_coverage(image,image,a,fr,fr*0,self.s,a.shape,(0,0))
        self.assertGreater(float(out[:,220].mean()),.02)
        np.testing.assert_array_equal(out[:,260:],image[:,260:])
