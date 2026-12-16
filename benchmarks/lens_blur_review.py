"""Assemble a local inspection page and registered sRGB16 inputs outside Git."""
import argparse
import base64
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from urllib.parse import quote, unquote
from zipfile import ZipFile, ZIP_DEFLATED

import cv2
import numpy as np
from PIL import ImageCms
import tifffile

from benchmarks.lens_blur_photos import BY, CASES, COMMONS, SA
from benchmarks.lens_blur_xt5 import INPUT, WINDOWS
from research.lens_blur.baseline import digest
from research.lens_blur.charts import charts
from research.lens_blur.perspective import planes
from scripts.fetch_raw_qa import FIXTURES, PEOPLE_FIXTURE

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT/'research/lens_blur/continuation'
KIT = ('white-1200','glasses-512','track-512','fence-512','X-T5-512','night-512',
       'spectacles-512','pavement','near-rail','transparent-frame')
ORDER = ('white-1200','white-512','portrait-960','glasses-512','spectacles-512',
         'silver-512','ornament-512','pink-512','studio-512','elf-512','people-512',
         'portrait-512','platform-512','petals-512','fence-512','stairs-512','walkway-512',
         'track-512','night-512','forest-512','X-T5-512','a7RV-lossless-large-512','70D-full-512')


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def credits():
    out = {}
    for name,url,sha,credit,terms,point in CASES:
        if COMMONS in url:
            url = 'https://commons.wikimedia.org/wiki/File:'+quote(unquote(url.split('/')[-1]))
        license_name = {SA:'CC BY-SA 4.0', BY:'CC BY 2.0'}.get(terms,'Unsplash')
        out[name] = (sha, point, [credit, url, license_name, terms])
    out['people'] = (PEOPLE_FIXTURE[3],(.5,.5),['COCO val2017 #872',PEOPLE_FIXTURE[1],'CC BY 2.0',BY])
    for file,identifier,original,_,sha in FIXTURES:
        url = f'https://raw.pixls.us/getfile.php/{identifier}/nice/{original}'
        out[Path(file).stem] = (sha,(.5,.5),[f'raw.pixls.us #{identifier}',url,
                                  'CC0','https://creativecommons.org/publicdomain/zero/1.0/'])
    for r in read(DOC/'additional.json'):
        out[r['scene']] = (r['sha256'],r['center'],[r['author'],r['source'],r['license'],r['terms']])
    return out


def package(studio, portraits, photos, large, extra, optics, paired, page, kit, xt5=None):
    if page.exists() or kit.exists() or ROOT in page.resolve().parents or ROOT in kit.resolve().parents:
        raise ValueError('Choose fresh files outside the repository')
    cv2.setNumThreads(1)
    original = credits()
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
    scenes, manifest, encodings = [], [], {}

    def add(scene, key, path, checksum=None):
        data = path if isinstance(path,np.ndarray) else tifffile.imread(path)
        dig = digest(data)
        if checksum is not None and dig != checksum:
            raise ValueError(f"RGB16 mismatch for {scene['id']} / {key}")
        h,w,c = data.shape
        if c!=3 or data.dtype!=np.uint16 or scene.setdefault('wh',[w,h])!=[w,h]:
            raise ValueError('Expected matched RGB16 frames')
        if dig not in encodings:
            screen = (data[...,::-1]>>8).astype('B')
            ok, buf = cv2.imencode('.webp', screen, [cv2.IMWRITE_WEBP_QUALITY,101])
            if not ok or not np.array_equal(screen,cv2.imdecode(buf,1)):
                raise ValueError('Lossless WebP verification failed')
            encodings[dig] = base64.b64encode(buf).decode('ascii')
        scene['assets'][key] = dig
        if scene['id'] in KIT and key in ('input','r1','studio','fine','fp32-v1','fp32-v2'):
            datafile = BytesIO()
            tifffile.imwrite(datafile,data,photometric='rgb',iccprofile=icc,metadata=None,
                             compression='deflate',predictor=True)
            payload = datafile.getvalue()
            if digest(tifffile.imread(BytesIO(payload)))!=dig:
                raise ValueError('TIFF readback mismatch')
            rel = scene['id']+'/'+key+'.tif'
            archive.writestr(rel,payload)
            scene.setdefault('files',{})[rel] = dict(file_sha256=sha256(payload).hexdigest(),rgb16=dig)

    def finish(scene):
        if scene.get('files'):
            manifest.append({k:v for k,v in scene.items() if k!='assets'})
        scenes.append(scene)

    with ZipFile(kit,'x',compression=ZIP_DEFLATED,compresslevel=2) as archive:
        sources = {}
        for folder in (photos,large,extra):
            for path in folder.glob('*/record.json'):
                rec = read(path)
                sources[rec['scene']+'-'+str(max(rec['shape']))] = (path.parent,rec)
        rows = {(x['scene'],max(x['size'])):x for x in read(studio/'studio-photos.json')}
        variants = {r['input']:r['variants'] for r in read(portraits/'portraits.json')}
        if set(sources)!=set(ORDER) or len(rows)!=23:
            raise ValueError('Expected all registered real cases')
        for tag in ORDER:
            source,rec = sources[tag]
            name = rec['scene']
            sha, point, credit = original[name]
            row = rows[name,max(rec['shape'])]
            if sha!=rec['source_sha256'] or row['input']!=rec['input'] or rec['focus']!=row['focus']:
                raise ValueError('Photo mismatch '+tag)
            s = dict(id=tag,name=name,kind='photo',focus=rec['focus'],point=point,
                     amount=rec['amount'],credit=credit,source_sha256=sha,assets={})
            add(s,'input',source/'input.tif',rec['input'])
            for key,v in row['versions'].items():
                add(s,key,studio/tag/(key+'.tif'),v['output'])
            add(s,'r2',source/'r2.tif',rec['r2'])
            for key,v in variants.get(rec['input'],{}).items():
                add(s,key,portraits/tag/(key+'.tif'),v['output'])
            finish(s)
        rows = read(studio/'studio-charts.json')
        pair_rows = read(paired/'paired.json')
        optical = read(optics/'optics.json')
        for chart in (*charts(),*planes()):
            n = chart.name
            s = dict(id=n,name=n,kind='chart',focus=[chart.focus]*2,amount=1,
                     credit=['ToneRelay','', '合成幾何',''],assets={},metrics={})
            for key in ('input','reference'):
                add(s,key,studio/'charts'/(n+'-'+key+'.tif'))
            for r in rows:
                if r['scene']!=n:
                    continue
                key = r['model']+'-v'+str(r['version'])
                add(s,key,studio/'charts'/(n+'-'+key+'.tif'),r['output'])
                s['metrics'][key] = [r[k] for k in ('mae','edge','spill','partial')]
            for r in optical:
                if r['scene']==n and r['model'] in ('fp32','truth'):
                    add(s,'ray-'+r['model'],optics/(n+'-'+r['model']+'.tif'),r['output'])
            for r in pair_rows:
                if r['scene']==n and r['model'] in ('fp32','small','base') and r['path']=='r2':
                    add(s,'pair-'+r['model'],paired/(n+'-'+r['model']+'-r2.tif'),r['output'])
            finish(s)
        if len(manifest)!=len(KIT) or len(scenes)!=35:
            raise ValueError('Missing review items')
        archive.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2,allow_nan=False))
        archive.writestr('README.txt',(DOC/'LR-KIT.md').read_bytes())
    with ZipFile(kit) as check:
        if check.testzip() is not None:
            raise ValueError('ZIP readback failed')
        for row in manifest:
            for path,v in row['files'].items():
                data = check.read(path)
                if sha256(data).hexdigest()!=v['file_sha256']:
                    raise ValueError(path)
                with tifffile.TiffFile(BytesIO(data)) as f:
                    if f.pages[0].tags[34675].value!=icc or digest(f.asarray())!=v['rgb16']:
                        raise ValueError(path)
    if xt5:
        source,folder = xt5
        runs = read(folder/'xt5.json')
        if runs['pixels']!=INPUT or runs['crops']!={k:list(v) for k,v in WINDOWS.items()}:
            raise ValueError('X-T5 registered windows changed')
        group = {k:dict(id='xt5-'+k,name='xt5-'+k,kind='crop',assets={},credit=original['X-T5'][2],
                         focus=[.45609375,.54390625],amount=.65,xyxy=box) for k,box in WINDOWS.items()}
        for key in ('input','r1','studio'):
            data = tifffile.imread(source if key=='input' else folder/(key+'.tif'))
            check = INPUT if key=='input' else runs['versions'][key]['output']
            if digest(data)!=check:
                raise ValueError('Mismatched full resolution file')
            for k,(x,y,u,v) in WINDOWS.items():
                expected = None if key=='input' else runs['versions'][key]['crops'][k]['sha']
                add(group[k],key,data[y:v,x:u],expected)
            del data
        scenes.extend(group.values())
    payload = json.dumps(dict(scenes=scenes,images=encodings),separators=(',',':'),
                         ensure_ascii=False,allow_nan=False).replace('<',r'\u003c')
    template = (DOC/'inspect.html.in').read_text(encoding='utf-8')
    if template.count('__DATA__')!=1:
        raise ValueError('Check review template')
    page.write_text(template.replace('__DATA__',payload),encoding='utf-8')
    print(len(scenes),len(encodings),len(manifest),page.stat().st_size,kit.stat().st_size)


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    for field in ('studio','portraits','photos','large','extra','optics','paired','page','kit'):
        parser.add_argument(field,type=Path)
    parser.add_argument('--xt5',type=Path,nargs=2,metavar=('TIFF','OUTPUT'))
    package(**vars(parser.parse_args()))
