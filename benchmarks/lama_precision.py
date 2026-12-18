from argparse import ArgumentParser
from pathlib import Path
import json
from time import perf_counter

import cv2
import numpy as np
import onnxruntime as ort

def structural_similarity(a,b):
    def stats(array):
        return cv2.GaussianBlur(array,(11,11),1.5)
    ma,mb=stats(a),stats(b)
    va,vb=stats(a*a)-ma*ma,stats(b*b)-mb*mb
    cov=stats(a*b)-ma*mb
    similarity=(2*ma*mb+.01**2)*(2*cov+.03**2)/((ma*ma+mb*mb+.01**2)*(va+vb+.03**2))
    return similarity[5:-5,5:-5].mean()

cv2.setNumThreads(2)
parser = ArgumentParser(description='Compare real bundled and pinned LaMa weights on two synthetic masks.')
parser.add_argument('fp32', type=Path, help='Verified lama_fp32.onnx')
args = parser.parse_args()
bundle = Path(__file__).resolve().parents[1] / 'tone_relay/assets/lama.onnx'
compare = [bundle, args.fp32]
y,x=np.mgrid[:512,:512].astype(np.float32)
pattern=np.sin(x/13+y/31)*.04
stripes=(np.cos((x+y*.30)/22)>.86)*.16
target=np.stack([.37+x/1400+pattern+stripes, .22+y/1500+pattern+stripes,
                 .17+x/1800+y/1650+pattern+stripes], axis=2).astype(np.float32)
thin=np.zeros((512,512),np.uint8)
cv2.polylines(thin,[np.array([(p,round(220+30*np.sin(p/42))) for p in range(80,416)])],False,1,3)
wide=np.zeros_like(thin)
wide[182:350,211:327]=1
cases=(('thin',thin),('wide',wide))
results={}
for path in compare:
    samples={}
    opt=ort.SessionOptions()
    opt.intra_op_num_threads=4
    opt.inter_op_num_threads=1
    opt.graph_optimization_level=ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
    now=perf_counter()
    sess=ort.InferenceSession(str(path),sess_options=opt,providers=['CPUExecutionProvider'])
    samples['load_seconds']=round(perf_counter()-now,3)
    samples['io']=[(v.name,v.shape,v.type) for v in sess.get_inputs()+sess.get_outputs()]
    for name,m in cases:
        damaged=target.copy()
        damaged[m>0]=0
        start=perf_counter()
        out=sess.run(['output'],{'image':np.ascontiguousarray(damaged.transpose(2,0,1)[None]),
                                 'mask':m[None,None].astype(np.float32)})[0][0].transpose(1,2,0)/255
        sec=perf_counter()-start
        assert np.isfinite(out).all()
        regen=np.where(m[...,None],out,target)
        error=np.square(target[m>0]-regen[m>0]).mean()
        samples[name]={'PSNR_mask_dB':round(float(-10*np.log10(error)),3),
                       'SSIM_composited':round(float(structural_similarity(target,regen)),6),
                       'seconds':round(sec,3)}
    results[path.name]=samples
    del sess
print(json.dumps(results,indent=2))
