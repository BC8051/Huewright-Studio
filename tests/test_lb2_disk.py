import unittest
import numpy as np
from research.lens_blur.disk import circle, convolve, one_defocused
from research.lens_blur.engine import reconstruct, render
from research.lens_blur.optics import virtual
from research.lens_blur.charts import charts


class DiskTests(unittest.TestCase):
    def test_analytic_area(self):
        self.assertAlmostEqual(float(circle(1)[1,1]),1/np.pi)
        for r in (.1,.51,2.5,4.,15.8,66.,110.):
            a=circle(r)
            self.assertAlmostEqual(float(a.sum()),1.,places=6)
            self.assertEqual(a.min()>=0,True)
            np.testing.assert_allclose(a,a[::-1],atol=1.e-7)
            self.assertFalse(a.flags.writeable)

    def test_border_and_seam(self):
        rgb=np.random.default_rng(4).random((133,204,3),dtype='f')
        a=convolve(rgb,8.35,tile=48)
        b=convolve(rgb,8.35,tile=244)
        np.testing.assert_allclose(a,b,atol=1.e-6)
        rgb.fill(-.6)
        np.testing.assert_allclose(convolve(rgb,14,tile=45),rgb,atol=1.e-6)
        rgb.fill(0)
        rgb[45,120]=[1,2,3]
        impulse=convolve(rgb,9.6,tile=48)
        np.testing.assert_allclose(impulse[35:56,110:131,0],circle(9.6),atol=1.e-7)

    def test_one_moving_layer(self):
        for c in charts(192,64):
            if c.name not in ('near-rail','transparent-frame','overlap'):
                continue
            image,z,a,_=c.observed()
            alpha=a if c.name=='transparent-frame' else None
            layers=reconstruct(image,z,alpha,10)
            interval=(c.focus,c.focus)
            radii=[virtual(obj.depth,interval,192,1.) for obj in layers]
            if c.name=='overlap':
                with self.assertRaises(ValueError):
                    one_defocused(layers,radii)
                continue
            ref=render(image,z,interval,amount=1.,alpha=alpha,samples=4096)
            fast=one_defocused(layers,radii)
            self.assertLess(abs(fast-ref).mean(),.001)
