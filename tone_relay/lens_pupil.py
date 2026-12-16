"""Finite-area circle shared by the optical reference and opt-in Studio path."""
from functools import lru_cache
from math import ceil

import numpy as np


@lru_cache(maxsize=32)
def circle(radius):
    """Area integrals of the centered disk over unit pixel squares."""
    if not 0<=radius<=1024:
        raise ValueError('Out-of-range circular footprint')
    if radius<=.5:
        result=np.ones((1,1),'f')
    else:
        r=radius
        n=ceil(r-.5)
        edges=np.arange(-n,n+2,dtype='d')-.5
        p=np.minimum(abs(edges),r)
        x,y=p[None,:],p[:,None]
        def primitive(t):
            return .5*(t*np.sqrt(np.maximum(r*r-t*t,0))+r*r*np.arcsin(np.clip(t/r,0,1)))
        cut=np.minimum(x,np.sqrt(np.maximum(r*r-y*y,0)))
        area=cut*y+primitive(x)-primitive(cut)
        area*=np.sign(edges[None,:])*np.sign(edges[:,None])
        kernel=np.maximum(0,np.diff(np.diff(area,axis=1),axis=0))
        kernel=(kernel+kernel.T+kernel[::-1,::-1]+kernel.T[::-1,::-1])*.25
        result=(kernel/kernel.sum()).astype('f')
    result.setflags(write=False)
    return result
