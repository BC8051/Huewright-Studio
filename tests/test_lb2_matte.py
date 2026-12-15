import unittest
import numpy as np

from research.lens_blur.charts import charts
from research.lens_blur.matte import separate, extend, trimap_refine


class MatteTests(unittest.TestCase):
    def test_radiance_roundtrip_signed_hdr(self):
        rng=np.random.default_rng(41)
        image=rng.uniform(-.35,6,(36,84,3)).astype('f')
        a=rng.uniform(.02,.98,image.shape[:2]).astype("f")
        a[:,:6]=0
        a[:,-6:]=1
        f,b,cf,cb=separate(image,a)
        np.testing.assert_allclose(a[...,None]*f+(1-a[...,None])*b,image,atol=3.e-6)
        self.assertEqual(cf[18,23],0)
        self.assertEqual(cb[18,71],0)

    def test_finite_extension(self):
        a=np.zeros((21,21),'f')
        a[10,10]=1
        b,c=extend(a,a,4)
        self.assertEqual(c[5,10],0)
        self.assertGreater(c[6,10],0)
        self.assertAlmostEqual(b[6,10],1)

    def test_wig_backlight_and_transmission(self):
        for scene in charts():
            if scene.name not in ('white-antler','backlit-strands','transparent-frame'):
                continue
            image,z,a,labels=scene.observed()
            f,b,cf,cb=separate(image,a)
            mixed=(a>0)&(a<1)
            self.assertTrue(mixed.any())
            np.testing.assert_allclose((a[...,None]*f+(1-a[...,None])*b)[mixed],image[mixed],atol=1.e-6)
            trimap=np.where(mixed,1,2*a)
            refined,w=trimap_refine(image,np.full_like(a,.5),trimap)
            np.testing.assert_array_equal(refined[~mixed],a[~mixed])
            self.assertLessEqual(w.max(),1.)

    def test_no_color_evidence(self):
        t=np.ones((17,17),'B')
        t[:,0],t[:,-1]=0,2
        a=np.full(t.shape,.32,'f')
        out,w=trimap_refine(np.ones((*a.shape,3),'f'),a,t)
        np.testing.assert_allclose(out[:,1:-1],.32)
        self.assertEqual(w.max(),0.)
