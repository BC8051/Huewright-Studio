"""Rebuild the private, registered development TIFF set outside the source tree."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

import numpy as np
from PIL import ImageCms
import tifffile

from .lens_blur_review import DOC, KIT, ROOT, read
from research.lens_blur.baseline import digest

EXTRA = ('elf-512','ornament-512','incline','floor','crossing-pane','crossing-rail',
         'backlit-strands','white-antler','overlap')


def paths(scene, inputs, studio, manual, planes, direction):
    name = scene['id']
    keys = scene['assets']
    if scene['kind']=='photo':
        # Accept both organized-by-ID inputs and original photo-analysis
        # folders where the same scene can occur at two resolutions.
        raw = None
        for root in inputs:
            for folder in (root/name, root/scene['name']):
                path = folder/'input.tif'
                if path.is_file() and digest(tifffile.imread(path))==keys['input']:
                    raw = path
                    break
            if raw is not None:
                break
        if raw is None:
            raise ValueError('Missing matched input for '+name)
        yield 'input', raw
        for k in ('r1','studio'):
            yield k, studio/name/(k+'.tif')
        if 'f1' in keys:
            yield 'f1', manual/(name+'-auto.tif')
            yield 'f2', manual/(name+'-manual.tif')
    else:
        for k in ('input','reference','fp32-v1','fp32-v2'):
            if k in keys:
                where = planes if 'whole' in keys else studio/'charts'
                yield k, where/(name+'-'+k+'.tif')
        for k in ('short','extended','reversed'):
            if k in keys:
                yield k, direction/(name+'-fp32-'+k+'.tif')
        for k in ('inferred','whole','guided','shift'):
            if k in keys:
                yield k, planes/(name+'-'+k+'.tif')


def verify_replay(studio):
    def records(path):
        rows = read(path/'studio-photos.json')
        if len(rows)!=23 or len({r['input'] for r in rows})!=23:
            raise ValueError('Incomplete image set')
        return {(r['input'],r['scene'],tuple(r['focus']),k):v['output']
                for r in rows for k,v in r['versions'].items()}

    def charts(path):
        rows = read(path/'studio-charts.json')
        if len(rows)!=74:
            raise ValueError('Incomplete chart set')
        return {(r['scene'],r['version'],r['model']):r['output'] for r in rows}

    results = records(studio)
    if len(results)!=58 or results!=records(DOC/'followup'):
        raise ValueError('Photo variant changed')
    if charts(studio)!=charts(DOC/'final-studio'):
        raise ValueError('Optical reference changed')


def build(page, studio, manual, planes, direction, output, inputs):
    verify_replay(studio)
    if ROOT in output.resolve().parents:
        raise ValueError('Choose a fresh path outside Git')
    source = page.read_text(encoding='utf-8').split('<script type="application/json" id="data">')[1]
    scenes = {s['id']:s for s in json.loads(source.split('</script>')[0])['scenes']}
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
    manifest = []
    with ZipFile(output,'x',compression=ZIP_DEFLATED,compresslevel=2) as archive:
        for name in (*KIT,*EXTRA):
            s = scenes[name]
            row = {k:s[k] for k in ('id','kind','focus','point','amount','wh','credit',
                                     'source_sha256','geometry') if k in s}
            row['files'] = {}
            for k, path in paths(s, inputs, studio, manual, planes, direction):
                pixels = tifffile.imread(path)
                checksum = s['assets'][k]
                if (digest(pixels)!=checksum or pixels.dtype!=np.uint16 or
                        pixels.shape!=(*s['wh'][::-1],3)):
                    raise ValueError('Incorrect RGB16 input '+name+'/'+k)
                stream = BytesIO()
                tifffile.imwrite(stream,pixels,iccprofile=profile,photometric='rgb',metadata=None,
                                 compression='deflate',predictor=True)
                data = stream.getvalue()
                rel = name+'/'+k+'.tif'
                archive.writestr(rel,data)
                row['files'][rel] = dict(rgb16=checksum,sha256=sha256(data).hexdigest())
            manifest.append(row)
        archive.writestr('manifest.json',json.dumps(manifest,indent=2,ensure_ascii=False)+'\n')
        instructions = (DOC/'LR-KIT.md').read_text(encoding='utf-8').split('## 同圖配準')[1]
        archive.writestr('README.txt',(DOC/'followup/KIT.md').read_text(encoding='utf-8')+
                         '\n## 同圖配準'+instructions)
    count = 0
    with ZipFile(output) as check:
        if check.testzip() is not None or json.loads(check.read('manifest.json'))!=manifest:
            raise ValueError('Invalid archive')
        for row in manifest:
            for path, info in row['files'].items():
                buf = check.read(path)
                with tifffile.TiffFile(BytesIO(buf)) as tif:
                    if (tif.pages[0].tags[34675].value!=profile or sha256(buf).hexdigest()!=info['sha256']
                            or digest(tif.asarray())!=info['rgb16']):
                        raise ValueError('Readback mismatch on '+path)
                count += 1
    print(len(manifest), count, output.stat().st_size)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    for key in ('page','studio','manual','planes','direction','output'):
        p.add_argument(key,type=Path)
    p.add_argument('inputs',type=Path,nargs='+')
    build(**vars(p.parse_args()))
