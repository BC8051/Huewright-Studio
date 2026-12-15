"""CPU speed probes. One constant circular layer, no model inference or file I/O."""
import argparse
import gc
import json
import platform
from time import perf_counter

import numpy as np

from .baseline import digest
from .disk import circle, convolve
from .engine import render


def rss():
    try:
        with open('/proc/self/status') as f:
            return {s.split(':')[0]:int(s.split()[1]) for s in f
                    if s.startswith(('VmRSS:', 'VmHWM:'))}
    except FileNotFoundError:
        return {}


def time_call(f):
    t=perf_counter()
    x=f()
    elapsed=(perf_counter()-t)*1000
    return x,elapsed


def run(h,w,studio=False):
    amount=.5
    focus=.6
    radius=float(np.float32(-focus)*np.float32(w*.023*amount))
    rgb=np.empty((h,w,3),dtype=np.uint16)
    x=np.arange(w,dtype='i')
    for i in range(h):
        rgb[i,:,0]=(x*431+i*937)%65536
        rgb[i,:,1]=np.where((x//19+i//25)%2,42000,9000)
        rgb[i,:,2]=(x*73+i*313)%65536
    rgb[h//2-320:h//2+321,w//2-320:w//2+321]=0
    rgb[h//2,w//2]=[65535,49876,30810]
    data=dict(shape=[h,w],cpu=platform.processor(),os=platform.system(),
              arch=platform.machine(),numpy=np.__version__,python=platform.python_version(),
              radius=radius,input=digest(rgb),mode='RGB16' if studio else 'linear FP32',
              single_plane=True,threads='one OpenCV worker where present')
    try:
        with open('/proc/cpuinfo') as f:
            data['cpu']=next(s.split(':')[1].strip() for s in f if s.startswith('model name'))
    except (FileNotFoundError,StopIteration):
        pass
    if studio:
        import cv2
        from tone_relay.lens_blur import LensBlur,render_lens
        from tone_relay.color import srgb_to_linear,linear_to_srgb,to_u16
        cv2.setNumThreads(1)
        s=LensBlur(enabled=True,amount=amount,low=focus,high=focus,mode='manual',boost=0)
        z=np.zeros((h,w),'f')
        def original():
            return render_lens(rgb,z,s)
        def candidate():
            if np.ptp(z)!=0:
                raise ValueError('Not a planar scene')
            lin=srgb_to_linear(rgb.astype('f')/65535)
            blurred=convolve(lin,abs(radius))
            return to_u16(linear_to_srgb(blurred))
        calls={'r1':original,'disk':candidate}
    else:
        lin=rgb.astype('f')/65535
        calls={'disk':lambda:convolve(lin,abs(radius))}
    for name,fn in calls.items():
        result,first=time_call(fn)
        assert np.isfinite(result).all()
        crop=result[h//2-120:h//2+121,w//2-120:w//2+121]
        psf=srgb_to_linear(crop.astype('f')/65535) if studio else crop
        y,x=np.ogrid[-120:121,-120:121]
        energy=psf[...,0].sum()
        diameter=2*np.sqrt(2*(psf[...,0]*(x*x+y*y)).sum()/energy)
        row=dict(first_ms=first,output=digest(result),energy=float(energy),diameter=float(diameter),
                 rss_kib=rss())
        del result,crop,psf
        if w==1920:
            times=[]
            for _ in range(7):
                out,ms=time_call(fn)
                times.append(ms)
                del out
            row.update(warm_ms=times,p50_ms=float(np.median(times)),p95_ms=float(np.percentile(times,95)))
        data[name]=row
    assert data['input']==digest(rgb)
    print('BENCH_JSON '+json.dumps(data,allow_nan=False),flush=True)


def batch():
    # Different held-in-memory generated frames, tiny cache stress only.
    rng=np.random.default_rng(46)
    readings=[]
    for i in range(100):
        image=rng.random((64,128,3),dtype='f')
        depth=np.zeros((64,128),'f')
        depth[:,i%64+16:]=.91
        out=render(image,depth,(.32,.44),amount=(15+i%75)/100,samples=32)
        assert np.isfinite(out).all()
        convolve(image,.51+i*.07)
        del image,depth,out
        if i%10==9:
            gc.collect()
            readings.append(rss())
    info=dict(batch=100,shape=[64,128],cache=circle.cache_info()._asdict(),rss_kib=readings)
    print('BENCH_JSON '+json.dumps(info),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--studio',action='store_true')
    args=parser.parse_args()
    for shape in ((1080,1920),(5178,7752),(6374,9566)):
        run(*shape,studio=args.studio)
    batch()
