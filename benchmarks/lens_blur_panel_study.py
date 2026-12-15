"""Private, offline materialization and counterbalanced TIFF pairs for later blind review.

Each manifest entry corresponds to exactly one scene. Do not commit any working
directory or use this program to redistribute third-party images.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import random
import secrets

import numpy as np
from PIL import Image
import tifffile


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def verify(manifest,folder):
    rows=json.loads(manifest.read_text(encoding='utf-8'))
    if len(rows)<30 or len({r['sha256'] for r in rows})!=len(rows):
        raise ValueError('Require at least thirty distinct sources')
    if len({r['id'] for r in rows})!=len(rows):
        raise ValueError('Duplicate scene')
    for row in rows:
        tag=row['id']
        if not tag.isascii() or not tag.isalnum():
            raise ValueError('Unexpected scene ID')
        p=folder/(tag+'.jpg')
        if p.stat().st_size!=row['size'] or digest(p)!=row['sha256']:
            raise ValueError('Unexpected input '+tag)
        with Image.open(p) as img:
            orientation=img.getexif().get(274,1)
            display=img.size[::-1] if orientation in (5,6,7,8) else img.size
            if (img.format not in ('JPEG','MPO') or img.format!=row['container'] or
                    orientation!=row['orientation'] or list(display)!=row['wh'] or
                    img.tell()!=row['frame'] or row['frame']!=0):
                raise ValueError('Changed display dimensions or encoding '+tag)
            img.load()
    return rows


def paired(source,expected=None):
    with tifffile.TiffFile(source) as f:
        if len(f.pages)!=1 or f.pages[0].photometric.name!='RGB':
            raise ValueError('Require one RGB page')
        orientation=f.pages[0].tags.get('Orientation')
        if orientation and int(orientation.value)!=1:
            raise ValueError('Normalize orientation first')
        icc=f.pages[0].tags.get(34675)
        profile=icc.value if icc else None
        image=f.asarray()
    if image.dtype!=np.uint16 or image.ndim!=3 or image.shape[-1]!=3:
        raise ValueError('Require interleaved RGB16')
    if expected and expected!=(image.shape,profile):
        raise ValueError('The registered images must have matching geometry and ICC profile')
    return image,profile


def blind(rows,left,right,folder,seed=None):
    if folder.exists():
        raise FileExistsError(folder)
    seed=secrets.randbits(128) if seed is None else seed
    rng=random.Random(seed)
    order=[r['id'] for r in rows]
    rng.shuffle(order)
    flips=([0,1]*len(order))[:len(order)]
    rng.shuffle(flips)
    trials=folder/'viewer'
    trials.mkdir(parents=True)
    key=[]
    for index,(scene,flip) in enumerate(zip(order,flips),1):
        tag=f'T{index:03d}'
        sources=[x/(scene+'.tif') for x in (left,right)]
        if sources[0].resolve()==sources[1].resolve():
            raise ValueError('Same input path')
        row=dict(trial=tag,scene=scene,first='R' if flip else 'L')
        expected=None
        for j,side in enumerate(('a','b')):
            source=sources[j^flip]
            values,profile=paired(source,expected)
            expected=values.shape,profile
            path=trials/(tag+'-'+side+'.tif')
            tifffile.imwrite(path,values,photometric='rgb',iccprofile=profile,
                             metadata=None,software=False)
            row[side]=hashlib.sha256(values.tobytes()).hexdigest()
            del values
        key.append(row)
    with (trials/'ratings.csv').open('w',newline='',encoding='utf-8') as f:
        c=csv.writer(f)
        c.writerow(['trial','judge','preference_a_tie_b','severe_damage_a','severe_damage_b',
                    'transition','edge','hair','highlight','notes'])
        c.writerows([[q['trial']]+['']*9 for q in key])
    private=folder/'private-key.json'
    private.write_text(json.dumps(dict(seed=str(seed),trials=key),indent=2)+'\n')
    return key


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('originals',type=Path)
    parser.add_argument('--manifest',type=Path,default=Path(__file__).resolve().parents[1]/
                        'research/lens_blur/holdout.json')
    parser.add_argument('--pair',nargs=3,type=Path,metavar=('LEFT','RIGHT','FRESH_FOLDER'))
    args=parser.parse_args()
    records=verify(args.manifest,args.originals)
    print('Checked',len(records),'source JPEGs')
    if args.pair:
        blind(records,*args.pair)
        print('Keep private-key.json away from reviewers. Only use the completed viewer directory.')
