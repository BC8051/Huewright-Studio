"""Extend a frozen E3 inspection with matched F1 outputs and separately labelled manual planes."""
import argparse
import base64
from dataclasses import replace
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
import tifffile

from .lens_blur_review import DOC, ROOT, read
from research.lens_blur.baseline import digest
from research.lens_blur.photos import approved, checked, write
from tone_relay.imaging import load_photo
from tone_relay.lens_analysis import analyze
from tone_relay.lens_blur import LensBlur
from tone_relay.model_store import BIREFNET, DEPTH_FP32, MODNET, configure_store


def render(models, sources, output):
    cv2.setNumThreads(1)
    configure_store(models)
    output.mkdir(parents=True, exist_ok=False)
    files = {name:(file, sha) for name, file, sha, *_ in approved()}
    files.update({r['scene']:(r['file'],r['sha256']) for r in read(DOC/'additional.json')})
    rows = []
    for r in read(DOC/'followup/studio-photos.json'):
        if 'fine' not in r['versions']:
            continue
        name, side = r['scene'], max(r['size'])
        filename, expected = files[name]
        path = sources/filename
        checked(path, expected)
        im = load_photo(path, side).image
        if digest(im) != r['input']:
            raise ValueError('Input changed on '+name)
        lo, hi = r['focus']
        s = LensBlur(enabled=True, renderer=2, mode='manual', low=lo, high=hi,
                     amount=.65, boost=0, depth_model=DEPTH_FP32.version,
                     subject_model=BIREFNET.version, alpha_model=MODNET.version)
        cache = {}
        auto = analyze(im, s, cache=cache).render(im, s)
        if digest(auto) != r['versions']['fine']['output']:
            raise ValueError('F1 mismatch on '+name)
        # Deliberately uniform editing instruction for a sensitivity test.
        # Keep the subject in the middle of the previous focus band.
        front = round((lo+hi)*500)/1000
        manual = replace(s, planes=(min(.1, front), min(.55, front), front),
                         gradient=(.5,0.,.5,1.))
        t = perf_counter()
        maps = analyze(im, manual, cache=cache)
        middle = perf_counter()
        corrected = maps.render(im, manual)
        end = perf_counter()
        label = f'{name}-{side}'
        write(output, label+'-auto', auto)
        write(output, label+'-manual', corrected)
        write(output, label+'-alpha', maps.render(im, manual, visualize='alpha'))
        write(output, label+'-depth', maps.render(im, manual, visualize='depth'))
        delta = abs(corrected.astype('i')-auto)
        rows.append(dict(id=label, input=r['input'], auto=digest(auto), manual=digest(corrected),
                         focus=r['focus'], planes=manual.planes, gradient=manual.gradient,
                         prepare_cached_ms=1000*(middle-t), render_inclusive_ms=1000*(end-middle),
                         difference_u16=float(delta.mean()), p99_u16=float(np.percentile(delta,99))))
        print(label, rows[-1]['difference_u16'], flush=True)
    if len(rows) != 12:
        raise ValueError('Incomplete portrait set')
    (output/'manual.json').write_text(json.dumps(rows, indent=2, allow_nan=False)+'\n')


def extend(original, portraits, planes, direction, output):
    if output.exists() or ROOT in output.resolve().parents:
        raise ValueError('Use a fresh output path outside Git')
    cv2.setNumThreads(1)
    html = original.read_text(encoding='utf-8')
    data = json.loads(html.split('<script type="application/json" id="data">')[1].split('</script>')[0])
    scenes = {s['id']:s for s in data['scenes']}
    if len(scenes)!=39 or any('f1' in s['assets'] for s in scenes.values()):
        raise ValueError('Use the full E3 review, including all four native crops')
    for s in scenes.values():
        if any(link and not link.startswith('https://') for link in s['credit'][1::2]):
            raise ValueError('Unexpected credit link')

    def add(scene, tag, path, checksum=None, result=None):
        im = tifffile.imread(path)
        key = digest(im)
        h,w,c = im.shape
        if im.dtype!=np.uint16 or c!=3 or scene.setdefault('wh',[w,h])!=[w,h]:
            raise ValueError('Mismatched inspection image')
        if checksum is not None and checksum!=key:
            raise ValueError('Unexpected pixels in '+str(path))
        if key not in data['images']:
            src = (im[...,::-1]>>8).astype('B')
            ok, buf = cv2.imencode('.webp',src,[cv2.IMWRITE_WEBP_QUALITY,101])
            if not ok or not np.array_equal(src,cv2.imdecode(buf,1)):
                raise ValueError('WebP mismatch')
            data['images'][key] = base64.b64encode(buf).decode('ascii')
        scene['assets'][tag] = key
        if result is not None:
            scene.setdefault('metrics',{})[tag] = [result[k] for k in ('mae','edge','spill','partial')]

    def verify(scene, row):
        if scene['assets']['input']!=row['input'] or scene['focus']!=[row['focus']]*2:
            raise ValueError('Unmatched scene or focus')

    for r in read(portraits/'manual.json'):
        s = scenes[r['id']]
        if s['assets']['input']!=r['input'] or s['focus']!=r['focus']:
            raise ValueError('Unmatched photo or focus')
        s['geometry'] = r['planes']
        for tag,file in [('f1','auto'),('f2','manual'),('matte','alpha'),('twoDepth','depth')]:
            add(s, tag, portraits/(s['id']+'-'+file+'.tif'), r.get(file))
    for r in read(planes/'planes.json'):
        name = r['scene']
        if name not in scenes:
            s = dict(id=name,name=name,kind='chart',credit=['ToneRelay','','合成幾何',''],
                     focus=[r['focus']]*2,amount=1.,assets={})
            for file in ('input','reference'):
                add(s,file,planes/(name+'-'+file+'.tif'))
            scenes[name] = s
        s = scenes[name]
        verify(s,r)
        if r['tag']=='guided':
            s['geometry'] = r['planes']
        add(s,r['tag'],planes/(name+'-'+r['tag']+'.tif'),r['output'],r)
    for r in read(direction/'direction.json')['results']:
        if r['model']!='fp32':
            continue
        s = scenes[r['scene']]
        if s['assets']['input']!=r['input']:
            raise ValueError('Unmatched direction input')
        if r['tag']=='original' and s['assets']['fp32-v2']!=r['output']:
            raise ValueError('Unmatched automatic output')
        if r['tag']!='original':
            add(s,r['tag'],direction/(r['scene']+'-fp32-'+r['tag']+'.tif'),r['output'],r)
    if len(scenes)!=41 or sum('f1' in s['assets'] for s in scenes.values())!=12:
        raise ValueError('Incomplete review')
    data['scenes'] = list(scenes.values())
    payload = json.dumps(data, ensure_ascii=False, separators=(',',':'),allow_nan=False).replace('<',r'\u003c')
    template = (DOC/'inspect.html.in').read_text(encoding='utf-8')
    if template.count('__DATA__')!=1:
        raise ValueError('Missing template placeholder')
    with output.open('x', encoding='utf-8') as stream:
        stream.write(template.replace('__DATA__', payload))
    print(len(scenes), len(data['images']), sum(len(s['assets']) for s in scenes.values()))


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(required=True)
    for name, fn, args in [('render',render,('models','sources','output')),
                           ('extend',extend,('original','portraits','planes','direction','output'))]:
        sub = commands.add_parser(name)
        sub.set_defaults(fn=fn)
        for field in args:
            sub.add_argument(field, type=Path)
    options = vars(parser.parse_args())
    options.pop('fn')(**options)
