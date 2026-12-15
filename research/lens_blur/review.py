"""Generate a self-contained, offline chart report from measured RGB16 receipts."""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image

from .baseline import digest

TITLES={'incline':'連續斜面','floor':'斜向地板','near-rail':'前景欄杆','white-antler':'白髮與角飾',
        'backlit-strands':'逆光髮絲','transparent-frame':'透明鏡框','overlap':'多層交疊',
        'night-edge':'夜景輪廓','night-spot':'單一點光源'}


def read_rgb(path):
    # Only uncompressed contiguous 16-bit research outputs are accepted.
    with Image.open(path) as img:
        tags=img.tag_v2
        assert tags[258]==(16,16,16) and tags[259]==1 and len(tags[273])==1
        offset=tags[273][0]
        sizes=img.height,img.width,3
    raw=path.read_bytes()
    dtype='<u2' if raw[:2]==b'II' else '>u2'
    return np.frombuffer(raw,dtype=dtype,count=int(np.prod(sizes)),offset=offset).reshape(sizes)


def png(values):
    data=io.BytesIO()
    Image.fromarray(np.uint8(np.rint(255*np.clip(values,0,1)))).save(data,format='PNG')
    return 'data:image/png;base64,'+base64.b64encode(data.getvalue()).decode()


def encode(x):
    return np.where(x<.0031308,12.92*x,1.055*np.maximum(x,0)**(1/2.4)-.055)


def gather(root, variant):
    records=json.loads((root/'results.json').read_text())
    data=[]
    for name,title in TITLES.items():
        pair=sorted([r for r in records if r['case']==name and r['variant']==variant],
                    key=lambda r:r['renderer'])
        assert len(pair)==2
        source=read_rgb(root/(name+'.tif'))
        truth=np.load(root/(name+'-truth.npz'))
        assert digest(source)==pair[0]['input']==pair[1]['input']
        assert digest(truth['truth'])==pair[0]['truth']==pair[1]['truth']
        views={'source':png(source/65535),'gt':png(encode(truth['truth'])),
               'depth':png(truth['depth']),'alpha':png(truth['alpha'])}
        for j,row in enumerate(pair,1):
            tag=f'{name}-{variant}-r{j}'
            arr=np.load(root/(tag+'.npz'))
            output=read_rgb(root/(tag+'.tif'))
            assert digest(output)==row['output']==digest(arr['output'])
            views['r'+str(j)]=png(output/65535)
            x=output.astype('f')/65535
            lin=np.where(x<=.04045,x/12.92,((x+.055)/1.055)**2.4)
            error=abs(lin-truth['truth']).mean(-1)
            assert abs(error.mean()-row['mae'])<1.e-6
            views['e'+str(j)]=png(error*16)
            views['d'+str(j)]=png(arr['depth'])
            if j==2:
                views['vis']=png(arr['visibility'][0])
                views['conf']=png(arr['hidden_confidence'])
                coc=arr['signed_coc']/(.023*source.shape[1])
                views['coc']=png(np.dstack([np.maximum(coc,0),.3*(abs(coc)<.001),
                                             np.maximum(-coc,0)]))
        data.append(dict(id=name,label=title,pair=pair,views=views))
    return data


def make(root,out):
    data={key:gather(root,key) for key in ('truth','fp32','q4') if (root/f'floor-{key}-r2.npz').exists()}
    document=Path(__file__).with_name('review.html.in').read_text(encoding='utf-8')
    out.write_text(document.replace('__CHARTS__',json.dumps(data,ensure_ascii=False)),encoding='utf-8')
    print(out.name,hashlib.sha256(out.read_bytes()).hexdigest())


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('root',type=Path)
    cli.add_argument('out',type=Path)
    make(**vars(cli.parse_args()))
