"""Offline named fixture comparison. Private output directory, no network access."""
import argparse
from dataclasses import replace
from hashlib import file_digest
import json
from pathlib import Path
from time import perf_counter
from urllib.parse import unquote

import cv2
import numpy as np
import tifffile

from benchmarks.lens_blur_photos import CASES
from scripts.fetch_raw_qa import FIXTURES, PEOPLE_FIXTURE
from tone_relay.ai_masks import subject_probability
from tone_relay.color import as_float, linear_to_srgb, srgb_to_linear, to_u16
from tone_relay.depth import depth_map
from tone_relay.imaging import load_photo
from tone_relay.lens_analysis import LensMaps
from tone_relay.lens_blur import LensBlur, focus_range
from tone_relay.model_store import BIREFNET, DEPTH_FP32, DEPTH_Q4, MODNET, SUBJECT, configure_store
from tone_relay.portrait_matte import portrait_alpha

from .baseline import digest
from .engine import render
from .geometry import refine, upsample
from .matte import trimap_refine


def approved():
    for name,url,sha,author,license_url,center in CASES:
        filename=unquote(url.split('/')[-1].split('?')[0])
        if 'unsplash.com' in url:
            filename=filename.removeprefix('photo-')+'.jpg'
        yield name,filename,sha,center,name not in ('forest','night')
    yield 'people',PEOPLE_FIXTURE[0],PEOPLE_FIXTURE[3],(.5,.5),True
    for name,_,_,_,sha in FIXTURES:
        yield name.split('.')[0],name,sha,(.5,.5),False


def checked(path,expected):
    with path.open('rb') as f:
        if file_digest(f,'sha256').hexdigest()!=expected:
            raise ValueError('Changed fixture')


def write(folder,name,pixels):
    file=folder/(name+'.tif')
    tifffile.imwrite(file,pixels,photometric='rgb',metadata=None)
    np.testing.assert_array_equal(tifffile.imread(file),pixels)


def evaluate(record,source,models,folder,side,samples):
    tag,filename,sha,center,person=record
    path=source/filename
    checked(path,sha)
    timings={}
    def measure(key,func,*args,**kwargs):
        start=perf_counter()
        answer=func(*args,**kwargs)
        timings[key]=round((perf_counter()-start)*1000,2)
        return answer
    image=measure('decode',load_photo,path,side).image
    folder.mkdir(parents=True,exist_ok=False)
    measure('tiff_input',write,folder,'input',image)
    image=tifffile.imread(folder/'input.tif')
    h,w=image.shape[:2]
    linear=srgb_to_linear(as_float(image))
    depth,provider=measure('fp32',depth_map,image,gpu=False,model=DEPTH_FP32)
    quant,qp=measure('q4',depth_map,image,gpu=False,model=DEPTH_Q4)
    def subject(model):
        loc=models.location(model)
        selection=model,loc/model.files[0].name
        m,p,used=measure(model.version,subject_probability,image,gpu=False,strict=True,selection=selection)
        if used.version!=model.version:
            raise ValueError('Model fallback')
        return m,p
    mask,mp=subject(SUBJECT)
    fine,bp=subject(BIREFNET)
    prior,ap=measure('modnet',portrait_alpha,image,weight=models.location(MODNET)/MODNET.files[0].name)
    s=LensBlur(enabled=True,amount=.65,boost=0,depth_model=DEPTH_FP32.version,
               subject_model=SUBJECT.version,alpha_model=MODNET.version if person else '')
    if not person:
        s=replace(s,mode='area',region=(*center,*center))
    if tag=='night':
        s=replace(s,mode='manual',low=.8,high=1.)
    focus=focus_range(depth,s,mask)
    maps=LensMaps(depth,mask,prior if person else None,(provider,mp,ap),())
    old=measure('r1',maps.render,image,s)
    d,confidence=measure('refine',refine,depth,(h,w))
    a=upsample(prior,(h,w),edge=False)
    def full(m):
        return cv2.resize(m,(w,h))
    # Only high-consensus semantic support can pin a portrait core. The
    # remainder is an opacity observation, never the segmentation value.
    mask_hi,fine_hi=full(mask),full(fine)
    trimap=np.ones((h,w),'B')
    trimap[(a>.985)&(np.maximum(mask_hi,fine_hi)>.75)]=2
    trimap[(a<.015)&(np.maximum(mask_hi,fine_hi)<.12)]=0
    opacity,weight=measure('matte',trimap_refine,linear,a,trimap)
    details={}
    answer=measure('r2',render,linear,d,focus,alpha=opacity if person else None,
                   amount=s.amount,samples=samples,debug=details)
    new=to_u16(linear_to_srgb(answer))
    measure('tiff_r1',write,folder,'r1',old)
    measure('tiff_r2',write,folder,'r2',new)
    x,y=round(w*center[0]),round(h*center[1])
    region=np.s_[max(0,y-96):y+96,max(0,x-96):x+96]
    write(folder,'crop',np.hstack([x[region] for x in (image,old,new)]))
    np.savez_compressed(folder/'analysis.npz',fp32=depth,q4=quant,subject=mask,birefnet=fine,
                        modnet=prior,alpha_candidate=opacity,trimap=trimap,weight=weight,refined=d,
                        confidence=confidence,**details)
    checked(path,sha)
    area=lambda x:float(np.mean(x>.5))
    report=dict(scene=tag,source_sha256=sha,shape=[h,w],input=digest(image),r1=digest(old),r2=digest(new),
                depth=digest(depth),q4=digest(quant),providers=[provider,qp,mp,bp,ap],times_ms=timings,
                focus=focus,amount=s.amount,boost=s.boost,samples=samples,portrait_alpha=person,
                autofocus_q4=focus_range(quant,s,mask),autofocus_lite=focus_range(depth,s,fine),
                fp32_q4_mae=float(abs(depth-quant).mean()),u2netp_area=area(mask_hi),
                birefnet_area=area(fine_hi),modnet_area=area(a),mask_disagreement=float(
                    ((mask_hi>.5)!=(fine_hi>.5)).mean()),layers=len(details.get('visibility',[])),
                r1_r2_code_mae=float(np.mean(abs(old.astype('f')-new))),readback=True)
    (folder/'record.json').write_text(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False)+'\n')
    return report


def run(source,models,out,side=512,samples=128,limit=None):
    cv2.setNumThreads(1)
    store=configure_store(models)
    for m in (DEPTH_FP32,DEPTH_Q4,SUBJECT,BIREFNET,MODNET):
        if store.location(m) is None:
            raise FileNotFoundError(m.version)
    selected=[r for r in approved() if not limit or r[0] in limit]
    if not selected or (limit and len(set(limit))!=len(selected)):
        raise ValueError('Unknown fixture')
    if not 128<=side<=2048:
        raise ValueError('Use a bounded proxy for this offline multi-model probe')
    for rec in selected:
        result=evaluate(rec,source,store,out/rec[0],side,samples)
        print('PHOTO_JSON '+json.dumps(result,ensure_ascii=False,allow_nan=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for key in ('source','models','out'):
        parser.add_argument(key,type=Path)
    parser.add_argument('--side',type=int,default=512)
    parser.add_argument('--samples',type=int,default=128)
    parser.add_argument('--limit',nargs='*')
    run(**vars(parser.parse_args()))
