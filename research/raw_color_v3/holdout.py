"""Second subject, new color operator and two editing intents with opposite ideal skin behavior."""
from pathlib import Path
import argparse
import json
import numpy as np
import cv2
from skimage.data import astronaut
from tone_relay.color import as_float, to_u16
from tone_relay.imaging import load_photo
from .evaluate import de, patch, summary, validate_inputs
from .guard import ablation, weights
from .repeat import digest

BOXES = dict(face=(193,110,211,128),hair=(206,37,254,65),suit=(66,302,112,393),
             cloud=(311,35,359,156),flag=(4,26,32,172),tower=(393,125,426,213))


def run(folder):
    validate_inputs(folder)
    img = astronaut()
    if digest(img) != 'a8c429c18afa7b0fd5673e598d73a21225d94c864a71bbb3885126fdecb41071':
        raise ValueError('Unexpected NASA fixture')
    src=img.astype(np.uint16)*257
    fields=weights(src)
    ref=load_photo(folder/'fixed.tif',640).image
    rows={}
    for sign in [-1,1]:
        def style(x):
            # Per-channel display curves, endpoints fixed, no learned parameters.
            z=as_float(x)
            return to_u16(z + sign*z*(1-z)*np.array([.24,-.03,-.25]))
        versions=ablation(src,[style(ref)],fields)
        target=style(src)
        results={}
        for name,v in dict(original=src,**versions).items():
            a,b=de(src,v),de(target,v)
            results[name]={k:dict(change=summary(patch(a,box)),error_to_grade=summary(patch(b,box)))
                           for k,box in BOXES.items()}
        rows[str(sign)]=results
    return dict(source=digest(img),roi=BOXES,results=rows)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('fixtures',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    cv2.setNumThreads(2)
    result=run(a.fixtures)
    with a.out.open('x') as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write('\n')
