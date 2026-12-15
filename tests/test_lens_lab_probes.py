import unittest

import numpy as np

from research.lens_blur.attachment import attach, restrict
from research.lens_blur.focus_probe import boundary


class ProbeTests(unittest.TestCase):
    def test_boundary(self):
        truth=np.zeros((32,96),'f')
        truth[:,24:]=.75
        shifted=np.zeros_like(truth)
        shifted[:,26:]=.66
        b=boundary(shifted,truth)
        self.assertEqual(b['extra'],0.)
        self.assertEqual(b['missing'],0.)
        miss=boundary(np.zeros_like(shifted),truth)
        self.assertIsNone(miss['extra'])
        self.assertEqual(miss['missing'],1.)

    def test_depth_linked_opaque_support(self):
        person=np.zeros((64,128),'f')
        person[18:56,20:51]=1
        saliency=person.copy()
        saliency[32:44,46:80]=1
        # Separate high-saliency region cannot borrow the subject depth.
        saliency[18:52,92:108]=1
        z=.08+.64*saliency
        image=np.repeat(saliency[...,None],3,axis=2)
        d,a,seeds=attach(image,z,person,person,saliency)
        self.assertTrue(seeds[38,65])
        self.assertAlmostEqual(a[38,65],1)
        self.assertFalse(seeds[:,92:].any())
        np.testing.assert_array_equal(d[seeds],z[seeds])
        np.testing.assert_array_equal(a[person==1],person[person==1])
        # Transparent foreground evidence, then remote depth, must both veto.
        glass=person.copy()
        glass[32:44,51:80]=.22
        _,a,seeds=attach(image,z,glass,glass,saliency)
        self.assertFalse(seeds.any())
        np.testing.assert_array_equal(a,glass)
        _,a,seeds=attach(image,.08+.64*person,person,person,saliency)
        self.assertFalse(seeds.any())
        np.testing.assert_array_equal(a,person)

    def test_misaligned_evidence(self):
        a=np.zeros((48,48),'f')
        with self.assertRaises(ValueError):
            attach(np.zeros((48,48,3),'f'),a,a,a,a[1:])

    def test_finite_influence(self):
        old=np.zeros((48,64,3),'H')
        new=old+4096
        mask=np.zeros(old.shape[:2],bool)
        self.assertIs(restrict(old,new,mask,6.),old)
        mask[24,32]=True
        res=restrict(old,new,mask,5.9)
        self.assertEqual(res[24,38,2],4096)
        self.assertEqual(res[24,39,2],0)
