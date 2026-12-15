import unittest
import numpy as np

from research.lens_blur.charts import charts, oracle
from research.lens_blur.engine import render
from research.lens_blur.optics import ThinLens


class RendererTests(unittest.TestCase):
    def setUp(self):
        self.image=np.random.default_rng(432).random((48,192,3),dtype='f')
        self.z=np.zeros(self.image.shape[:2],'f')

    def test_identity_and_registration(self):
        self.assertIs(render(self.image,None,None,amount=0),self.image)
        self.assertIs(render(self.image,self.z,(0,1)),self.image)
        with self.assertRaises(ValueError):
            render(self.image,self.z[1:],(.5,.5))

    def test_tile_invariance_and_cancel(self):
        for depth in (self.z,np.broadcast_to(np.linspace(.08,.9,192,dtype='f'),self.z.shape)):
            def run(tile,progress=None):
                return render(self.image,depth,(.7,.75),amount=.6,tile=tile,samples=48,progress=progress)
            np.testing.assert_array_equal(run(256),run(45))
            def stop(done,count):
                if done>0:
                    raise InterruptedError()
            with self.assertRaises(InterruptedError):
                run(45,stop)

    def test_visibility_and_sharp_blocker(self):
        self.z[:,:92]=1
        self.image[:,:92]=[.7,.1,.08]
        self.image[:,92:]=[.01,.4,2.6]
        debug={}
        result=render(self.image,self.z,(1,1),amount=1,debug=debug)
        np.testing.assert_array_equal(result[:,:92],self.image[:,:92])
        np.testing.assert_allclose(result[:,92:],self.image[:,92:],atol=1.e-5)
        near=render(self.image,self.z,(0,0),amount=1,debug=debug)
        self.assertGreater(near[20,92,0],.14)
        self.assertGreater(near[20,91,2],.45)
        np.testing.assert_array_equal(near[:,110:],self.image[:,110:])
        np.testing.assert_allclose(debug['visibility'].sum(0),1,atol=1.e-5)
        self.assertTrue((debug['hidden_confidence']<1).any())

    def test_oracle_and_unseen_color(self):
        c=next(s for s in charts(160,56) if s.name=='near-rail')
        rgb,z,*_=c.observed()
        ref,vis,_=oracle(c,n=18)
        result=render(rgb,z,(c.focus,c.focus),amount=1)
        self.assertLess(abs(result-ref).mean(),.012)
        # Alter only the oracle's hidden texture. A candidate may never read it.
        c.sheets[0].rgb[c.sheets[1].alpha==1]=.125
        np.testing.assert_array_equal(c.observed()[0],rgb)
        self.assertGreater(abs(oracle(c,n=18)[0]-ref).max(),.005)
        np.testing.assert_array_equal(render(rgb,z,(c.focus,c.focus),amount=1),result)

    def test_hdr_psf_and_metric(self):
        a=np.zeros_like(self.image)
        a[24,96]=[5,-.2,2]
        r=render(a,self.z,(1,1),amount=1)
        np.testing.assert_allclose(r.sum((0,1)),a[24,96],rtol=1.e-5)
        y,x=np.ogrid[-24:24,-96:96]
        diameter=2*np.sqrt(2*(r[...,0]*(x*x+y*y)).sum()/5)
        self.assertLess(abs(diameter/(2*192*.023)-1),.05)
        lens=ThinLens(50,2,2,36,192)
        out=render(a,self.z,None,amount=1,lens=lens,metric_m=self.z+1)
        self.assertLess(out.max(),a.max())

    def test_backlight_and_transparency(self):
        for c in charts(192,64):
            if c.name in ('white-antler','backlit-strands','transparent-frame'):
                rgb,z,a,_=c.observed()
                debug={}
                result=render(rgb,z,(c.focus,c.focus),amount=1,alpha=a,debug=debug)
                self.assertEqual(len(debug['visibility']),2)
                self.assertGreaterEqual(result.min(),0.)
                self.assertTrue(np.isfinite(result).all())
                if c.focus>.5:
                    np.testing.assert_array_equal(rgb[a==1],result[a==1])

    def test_prop_outside_portrait_does_not_inherit_distant_wall(self):
        from research.lens_blur.geometry import other_surface
        z=self.z
        body=np.s_[:,18:63]
        prop=np.s_[7:40,73:88]
        z[body]=.72
        z[prop]=.69
        a=np.zeros_like(z)
        a[body]=1
        a[prop]=1.e-6
        saliency=np.zeros_like(z)
        saliency[prop]=1
        support=other_surface(z,np.ones_like(z),saliency,a,a)
        self.assertFalse(support[:,18:63].any())
        self.assertFalse(other_surface(z,np.zeros_like(z),saliency,a,a).any())
        self.assertFalse(other_surface(z,z,saliency,a,np.ones_like(a)).any())
        self.assertTrue(support[23,80])
        kwargs=dict(amount=1,alpha=a,samples=48)
        old=render(self.image,z,(.65,.75),**kwargs)
        debug={}
        new=render(self.image,z,(.65,.75),**kwargs,visible_surface=support,debug=debug)
        self.assertGreater(abs(old[support]-self.image[support]).mean(),.1)
        np.testing.assert_array_equal(new[support],self.image[support])
        np.testing.assert_array_equal(debug['layer_alpha'][0],a)
        np.testing.assert_array_equal(new[:,110:],old[:,110:])
        with self.assertRaises(ValueError):
            render(self.image,z,(.65,.75),**kwargs,visible_surface=a>0)
