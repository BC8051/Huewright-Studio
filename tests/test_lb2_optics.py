import unittest
import numpy as np
from research.lens_blur.optics import ThinLens, virtual, additional, pupil


class RadiusTests(unittest.TestCase):
    def test_metric_sign_and_projection(self):
        lens=ThinLens(50,2,2,36,6000)
        m=lens.radius([[1,2,3,4]])
        self.assertAlmostEqual(float(m[0,0]),53.418803,places=4)
        self.assertEqual(m[0,1],0)
        self.assertGreater(m[0,0],-m[0,2])
        self.assertAlmostEqual(float(m[0,3]),-.5*float(m[0,0]),places=4)
        with self.assertRaises(ValueError):
            lens.radius([[0]])

    def test_legacy_scale_and_smooth_shoulder(self):
        z=np.linspace(0,1,10001,dtype='f')[None,:]
        r=virtual(z,(.4,.6),1024,1.)
        np.testing.assert_allclose(r,.023*1024*(z-np.clip(z,.4,.6)),atol=.00001)
        t=virtual(z,(.4,.6),1024,1.,shoulder=.03)
        self.assertLess(abs(t[0,6001]),.00002)
        np.testing.assert_array_equal(t[:,:3600],r[:,:3600])
        self.assertGreaterEqual(np.diff(t).min(),0.)

    def test_prior_moments(self):
        a=additional([[-5,5,1,1]],[[3,3,4,4]],[[1,1,1,0]])
        np.testing.assert_array_equal(a,[[-4,4,0,1]])

    def test_energy_and_geometry(self):
        for shape in ('circle','ring','bubble','anamorphic','five'):
            p,w=pupil(1024,shape)
            self.assertAlmostEqual(w.sum(),1.)
            self.assertGreater(w.min(),0)
            self.assertFalse(p.flags.writeable)
            if shape=='circle':
                self.assertAlmostEqual((np.sum(p**2,axis=1)*w).sum(),.5)
            if shape=='anamorphic':
                self.assertLess(p[:,0].std()/p[:,1].std(),.56)
