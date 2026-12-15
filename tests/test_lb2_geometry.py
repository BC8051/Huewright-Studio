import unittest
import numpy as np
from research.lens_blur.geometry import align, refine, upsample


class DepthTests(unittest.TestCase):
    def setUp(self):
        self.z=np.broadcast_to(np.linspace(.1,.8,64,dtype='f'),(32,64)).copy()

    def test_two_bodies_with_relief(self):
        z=self.z*.2
        z[:,32:]+=.7
        d,c=refine(z,(128,256))
        self.assertGreater((d[:,128]-d[:,127]).min(),.68)
        self.assertGreater(d[60,110]-d[60,20],.04)
        self.assertLess(c[60,127],c[60,30])
        self.assertGreaterEqual(c.min(),0)

    def test_robust_alignment(self):
        local=3*self.z+.12
        local[:1]=.8
        self.assertLess(abs(align(local,self.z)[2:]-self.z[2:]).max(),.003)
        for x in (-self.z,self.z*0):
            with self.assertRaises(ValueError):
                align(x,self.z)

    def test_device_holes_and_stale_geometry(self):
        device=1/self.z
        device[:,5:12]=np.nan
        device[:2]=0
        raw=refine(self.z,self.z.shape)[0]
        out,confidence=refine(self.z,self.z.shape,device_m=device,registered=True)
        np.testing.assert_array_equal(out[:,5:12],raw[:,5:12])
        self.assertTrue(np.isfinite(confidence).all())
        for field in (dict(device_m=device),dict(local=self.z,registered=True,geometry_changed=True)):
            with self.assertRaises(ValueError):
                refine(self.z,self.z.shape,**field)

    def test_registered_local_and_affine_surface(self):
        hd=upsample(self.z,(128,256))
        z,c=refine(self.z,hd.shape,local=2*hd+.05,registered=True)
        self.assertLess(abs(z[:,20:-20]-hd[:,20:-20]).max(),.0001)
        self.assertLessEqual(c.max(),1.)
        self.assertEqual(z.dtype,np.float32)
