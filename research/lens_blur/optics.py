"""Signed radii in pixels. Optical-axis distances, not Euclidean ray lengths."""
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from .geometry import plane


@dataclass(frozen=True)
class ThinLens:
    focal_mm: float
    aperture_f: float
    focus_m: float
    sensor_mm: float  # active span after crop on axis measured by span_px
    span_px: int

    def radius(self, distance_m):
        f = self.focal_mm*.001
        s = self.focus_m
        z = plane(distance_m,bounded=False).astype(np.float64)
        inputs = [f,s,self.aperture_f,self.sensor_mm,self.span_px]
        if min(inputs)<=0 or not np.isfinite(inputs).all() or s<=f or z.min()<=f:
            raise ValueError('Invalid thin lens geometry')
        pupil_m = f/self.aperture_f
        radius_m = .5*pupil_m*f*(s-z)/(z*(s-f))
        return (radius_m*self.span_px/(self.sensor_mm*.001)).astype(np.float32)


def virtual(z, interval, span_px, amount, *, near=1., far=1., shoulder=0.):
    """Relative inverse depth has no calibrated f-number. Join to identity C1."""
    z=plane(z)
    lo,hi=interval
    if not (0<=lo<=hi<=1 and 0<=amount<=1 and 0<=near<=2 and 0<=far<=2
            and 0<=shoulder<=1 and span_px>0 and np.isfinite(span_px)):
        raise ValueError('Invalid virtual controls')
    signed = np.minimum(z-lo,0)*far+np.maximum(z-hi,0)*near
    if shoulder:
        x=np.minimum(abs(signed)/shoulder,1.)
        signed *= x*(2-x)
    return (signed*(float(span_px)*.023*float(amount))).astype('f')


def additional(target, existing, confidence):
    """Optional circular second-moment match. Does not reconstruct detail."""
    target=plane(target,bounded=False)
    existing=plane(existing,bounded=False)
    confidence=plane(confidence)
    if existing.shape!=target.shape or target.shape!=confidence.shape or existing.min()<0:
        raise ValueError('Unregistered or negative measured PSF radius')
    return np.sign(target)*np.sqrt(np.maximum(target**2-confidence*existing**2,0.))


@lru_cache(maxsize=48)
def pupil(count, shape='circle', blades=0, rotation=0., spherical=0., squeeze=1.):
    """Antipodal golden-angle pupil for round lenses, uniform area by radius².

    Spherical is a radial style bias. All presets are uncalibrated. Five blades
    cannot use antipodal duplication. Apply the polygon mask in pupil space.
    """
    if not (8<=count<=16384 and 0<=spherical<=1 and .25<=squeeze<=4
            and np.isfinite(rotation) and shape in ('circle','bubble','ring','five','anamorphic')):
        raise ValueError('Invalid pupil')
    blades=5 if shape=='five' else blades
    if blades and not 3<=blades<=24:
        raise ValueError('Invalid polygon')
    symmetric=blades%2==0
    n=(count+1)//2 if symmetric else count
    i=np.arange(n,dtype='d')
    phi=i*np.pi*(3-np.sqrt(5))
    r2=(i+.5)/n
    radius=np.sqrt(.49+.51*r2 if shape=='ring' else r2)
    if blades:
        sector=(phi+np.pi/blades)%(2*np.pi/blades)-np.pi/blades
        radius*=np.cos(np.pi/blades)/np.cos(sector)
    weight=.22+.78*radius**8 if shape=='bubble' else np.ones_like(radius)
    if blades:
        weight*=1/np.cos(sector)**2
    weight*=1+spherical*radius**4
    x=radius*np.cos(phi)*squeeze/(1.86 if shape=='anamorphic' else 1.)
    y=radius*np.sin(phi)
    cs,sn=np.cos(rotation),np.sin(rotation)
    points=np.stack([x*cs-y*sn,x*sn+y*cs],axis=1)
    if symmetric:
        points=np.concatenate([points,-points])
        weight=np.tile(weight,2)
    weight/=weight.sum()
    points.setflags(write=False)
    weight.setflags(write=False)
    return points,weight
