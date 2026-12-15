"""Locked inputs for four crossed comparisons. Write all arrays outside Git."""
import argparse
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
import tifffile

from tone_relay.lens_blur import LensBlur, render_lens, signed_coc
from tone_relay.color import srgb_to_linear, linear_to_srgb, to_u16
from .baseline import digest
from .charts import charts, oracle


def stats(actual, ref, image, depth, scene, alpha):
    e = np.abs(actual-ref)
    delta = e.mean(axis=2)
    band = cv2.dilate(depth,np.ones((15,15),'B'))-cv2.erode(depth,np.ones((15,15),'B'))>.12
    focus = (np.abs(depth-scene.focus)<1.e-6) & ~band
    def mean(mask):
        return float(delta[mask].mean()) if mask.any() else None
    def avg(a):
        return cv2.GaussianBlur(a,(11,11),1.5)
    a, b = avg(actual), avg(ref)
    ssim = (2*a*b+.0001)*(2*(avg(actual*ref)-a*b)+.0009)
    ssim /= (a*a+b*b+.0001)*(avg(actual**2+ref**2)-a*a-b*b+.0009)
    # Use a slope derivative in each axis so grid contrast itself is not an error.
    slope = max(float(np.percentile(abs(np.diff(actual-ref,axis=k)),99)) for k in (0,1))
    data = dict(mae=float(delta.mean()),p99=float(np.percentile(delta,99)),
                worst16=float(cv2.blur(delta,(16,16)).max()),gradient_p99=slope,
                ssim=float(ssim.mean()),psnr=-10*np.log10(max(1e-16,float((e**2).mean()))),
                edge=mean(band),spill=mean(band & (alpha==0)),
                occluder=mean(band & (alpha==1)),partial=mean((alpha>0)&(alpha<1)),
                focus_max=float(abs(actual[focus]-image[focus]).max()) if focus.any() else None)
    if scene.name=='night-spot':
        psf = actual[...,0]
        h,w = psf.shape
        y,x = np.ogrid[:h,:w]
        data.update(diameter=float(2*np.sqrt(2*(psf*((x-w//2)**2+(y-h//2)**2)).sum()/psf.sum())),
                    energy=[float(c.sum()) for c in actual.transpose(2,0,1)])
    return data


def order(z, truth):
    # Identical comparison pairs across runs and models. Ties score zero.
    i,j = np.random.default_rng(148).integers(0,z.size,(2,8192))
    d = truth.flat[i]-truth.flat[j]
    use = abs(d)>.08
    sign = (z.flat[i]-z.flat[j])*d
    return float((sign[use]>0).mean()) if use.any() else None


def run(folder, models=None, v2=False, limit=None, q4=False):
    folder.mkdir(parents=True,exist_ok=False)
    cv2.setNumThreads(1)
    if models:
        from tone_relay.depth import depth_map
        from tone_relay.model_store import configure_store, DEPTH_FP32, DEPTH_Q4
        manager=configure_store(models)
        versions={'fp32':DEPTH_FP32}
        if q4:
            versions['q4']=DEPTH_Q4
        for item in versions.values():
            if manager.location(item) is None:
                raise FileNotFoundError(item.version)
    elif q4:
        raise ValueError('Q4 requires a pinned model directory')
    if v2:
        from .engine import render
        from .geometry import refine
    results=[]
    for scene in charts():
        if limit and scene.name not in limit:
            continue
        rgb,z,a,ids = scene.observed()
        # Quantize once, use identical sRGB16 for both renderers.
        original = to_u16(linear_to_srgb(rgb))
        linear = srgb_to_linear(original.astype('f')/65535)
        gt,vis,n = oracle(scene)
        s = LensBlur(enabled=True,mode='manual',low=scene.focus,high=scene.focus,amount=1,boost=0)
        layers = np.stack([np.dstack([p.rgb,p.alpha,p.z]) for p in scene.sheets])
        tifffile.imwrite(folder/(scene.name+'.tif'),original,photometric='rgb',metadata=None)
        np.savez_compressed(folder/(scene.name+'-truth.npz'),linear=linear,alpha=a,instance=ids,
                            objects=ids>0,rgba_depth=layers,depth=z,visibility=vis,truth=gt)
        for variant in ['truth']+(list(versions) if models else []):
            t0=perf_counter()
            raw = z if variant=='truth' else depth_map(original,gpu=False,model=versions[variant])[0]
            depth = cv2.resize(raw,(z.shape[1],z.shape[0]))
            analysis = (perf_counter()-t0)*1000
            # Same alpha in all cells. Compare depth separately from segmentation.
            partial = np.any((a>0)&(a<1))
            def split(_rgb, plane, frame, box):
                assert box==(0,0,*z.shape)
                # Only use the visible background. No hidden RGB or hidden z.
                bg = cv2.dilate((a==0).astype('f')*(1-plane),np.ones((17,17),'B'))
                return plane, (a,plane,np.where(bg>0,1-bg,plane))
            for renderer in ([1,2] if v2 else [1]):
                details={}
                t=perf_counter()
                if renderer==1:
                    out=render_lens(original,depth,s,refine=split if partial else None)
                    pred=srgb_to_linear(out.astype('f')/65535)
                    d=depth
                else:
                    d,confidence = (depth,np.ones_like(depth)) if variant=='truth' else refine(raw,z.shape)
                    details['confidence']=confidence
                    pred=render(linear,d,(scene.focus,scene.focus),alpha=a if partial else None,
                                debug=details,amount=1.)
                    out=to_u16(linear_to_srgb(pred))
                    pred=srgb_to_linear(out.astype('f')/65535)
                ms=(perf_counter()-t)*1000
                coc=signed_coc(d,(scene.focus,scene.focus))*scene.scale
                tag=f'{scene.name}-{variant}-r{renderer}'
                tifffile.imwrite(folder/(tag+'.tif'),out,photometric='rgb',metadata=None)
                if renderer==1 and partial:
                    from tone_relay.depth_refinement import emitters
                    _,(_,front,rear)=split(None,d,z.shape,(0,0,*z.shape))
                    source=emitters(linear,a,(front-scene.focus)*scene.scale,
                                    (rear-scene.focus)*scene.scale)
                    if source is not None:
                        idx,opacity,fr,br,fore,back=source
                        details.update(mixed_rows=idx[0],mixed_cols=idx[1],mixed_alpha=opacity,
                                       front_px=fr,rear_px=br,fg_premul=fore,bg_premul=back)
                np.savez_compressed(folder/(tag+'.npz'),raw_depth=raw,depth=d,alpha=a,
                                    signed_coc=coc,radius=abs(coc),output=out,**details)
                rec=dict(case=scene.name,variant=variant,renderer=renderer,input=digest(original),
                         depth=digest(raw),alpha=digest(a),output=digest(out),truth=digest(gt),
                         rays=n,focus=scene.focus,depth_order=order(d,z),analysis_ms=analysis,
                         render_ms=ms,**stats(pred,gt,linear,z,scene,a))
                if renderer==2 and details.get('visibility') is not None:
                    actual=details['visibility']
                    if len(actual)==len(vis):
                        rec['visibility_mae']=float(np.abs(actual-vis[::-1]).mean())
                results.append(rec)
                print('CROSS_JSON '+json.dumps(rec,allow_nan=False),flush=True)
    (folder/'results.json').write_text(json.dumps(results,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    parser.add_argument('--models',type=Path)
    parser.add_argument('--v2',action='store_true')
    parser.add_argument('--q4',action='store_true')
    parser.add_argument('--limit',nargs='*')
    run(**vars(parser.parse_args()))
