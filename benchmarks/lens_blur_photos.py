"""Rebuild local review TIFFs from digest-pinned, licensed fixtures. Do not commit photos."""
import argparse
from dataclasses import asdict, replace
from hashlib import file_digest, sha256
import json
from pathlib import Path
from time import perf_counter
from urllib.parse import unquote, quote
from urllib.request import Request, urlopen

import cv2
import numpy as np
import tifffile

from tone_relay.imaging import load_photo
from tone_relay.lens_analysis import analyze
from tone_relay.lens_blur import LensBlur, SHAPES, focus_range
from tone_relay.model_store import configure_store, DEPTH_FP32, MODNET, SUBJECT

SA = 'https://creativecommons.org/licenses/by-sa/4.0/'
BY = 'https://creativecommons.org/licenses/by/2.0/'
UNSPLASH = 'https://unsplash.com/license'
COMMONS = 'https://upload.wikimedia.org/wikipedia/commons/'
CASES = (
    ('pink', COMMONS+'2/2a/Cosplayer_in_pink_hair_at_the_19th_CICAF.jpg',
     'c7e38703a17e8a05a4d1dde050fce90161c8fd34b1774a1e21813f607271faee', 'Leiem', SA, (.52, .23)),
    ('white', COMMONS+'e/e9/Cosplayer_with_white_hair_at_NJ_ComicDawn.jpg',
     '940b97bc2c767a412c103438773f9fb952c18e6062abb7fd84b7c4f33148740b', 'Leiem', SA, (.47, .36)),
    ('studio', COMMONS+'9/9f/White_hair_cosplayer_%28Manguo_Exhibition%29.jpg',
     'cfe1fc6690df54db2dc52733235dfbbace49562cb9e91deccbcde386e022eec6', 'Leiem', SA, (.58, .29)),
    ('glasses', COMMONS+'a/ac/Glasses_Woman.jpg',
     '24bf36f68af8dd79d2ad8db726cf3c60f87253e499033561503246064b5933a3', 'alexisnyal', BY, (.4, .4)),
    ('night', COMMONS+'1/1f/City_lights_at_Night.jpg',
     'baa2c8bddf46d9e8fe62657a10efacf549abcecb526750672835aca2e6033e9e', 'FN-082', SA, (.56, .36)),
    ('forest', 'https://images.unsplash.com/photo-1441974231531-c6227db76b6e?w=960&q=85',
     'bd1c12dc2b9bf2089c0ff630906d425184d2dce152e64d92b460353e70e596fd', 'Unsplash', UNSPLASH, (.26, .53)),
    ('portrait', 'https://images.unsplash.com/photo-1508214751196-bcfd4ca60f91?w=960&q=85',
     'd21ba4ac4cb3e667945b96664981c721e645a998dab8c6aa0bbd6481a9478188', 'Unsplash', UNSPLASH, (.28, .56)),
)


def run(source, out, models, size):
    configure_store(models)
    cv2.setNumThreads(2)
    out.mkdir(exist_ok=True, parents=True)
    source.mkdir(exist_ok=True, parents=True)
    records = []
    for name, url, digest, credit, license_url, center in CASES:
        filename = unquote(url.split('/')[-1].split('?')[0])
        if 'unsplash.com' in url:
            filename = filename.removeprefix('photo-')+'.jpg'
        path = source / filename
        if not path.exists():
            req = Request(url, headers={'User-Agent': 'ToneRelay-PhotoQA/1.0 (local research)'})
            with urlopen(req, timeout=45) as response:
                data = response.read(10_000_000)
                if sha256(data).hexdigest() != digest:
                    raise ValueError(f'Changed fixture {name}')
            path.write_bytes(data)
        with path.open('rb') as stream:
            if file_digest(stream, 'sha256').hexdigest() != digest:
                raise ValueError(f'Unexpected fixture {name}')
        rgb = load_photo(path, size).image
        height, width = rgb.shape[:2]
        s = LensBlur(enabled=True, amount=.65, boost=.45, subject_model=SUBJECT.version,
                     depth_model=DEPTH_FP32.version, alpha_model=MODNET.version if name not in ('night','forest') else '')
        if name == 'night':
            s = replace(s, mode='manual', low=.8, high=1., amount=.95, boost=.9)
        if name == 'forest':
            s = replace(s, mode='area', region=(.23, .25, .31, .84))
        t = perf_counter()
        maps = analyze(rgb, s, gpu=False)
        elapsed = perf_counter()-t
        t = perf_counter()
        result = maps.render(rgb, s)
        render = perf_counter()-t
        depth = maps.render(rgb, s, visualize=True)
        x, y = round(width*center[0]), round(height*center[1])
        crop = np.s_[max(0,y-144):y+144, max(0,x-144):x+144]
        for suffix, image in [('input', rgb), ('lens', result), ('depth', depth),
                              ('crop', np.hstack((rgb[crop],result[crop])))]:
            tifffile.imwrite(out/f'{name}-{suffix}.tif', image, photometric='rgb')
        if name == 'night':
            for key in SHAPES:
                image = maps.render(rgb, replace(s, shape=key))
                tifffile.imwrite(out/f'{name}-{key}.tif', image, photometric='rgb')
        source_url = ('https://commons.wikimedia.org/wiki/File:'+quote(filename) if COMMONS in url else url)
        records.append(dict(name=name, source=source_url, credit=credit, license=license_url, sha256=digest,
                            settings=asdict(s), backends=maps.backends, dimensions=[width,height],
                            interval=focus_range(maps.depth,s,maps.subject), analysis_ms=round(elapsed*1000),
                            render_ms=round(render*1000), changed=bool(np.any(rgb != result)),
                            input_rgb16=sha256(rgb.tobytes()).hexdigest(), output_rgb16=sha256(result.tobytes()).hexdigest()))
        (out/'photos.json').write_text(json.dumps(records, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        print(name, records[-1]['interval'], records[-1]['changed'], flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for key in ('source', 'out', 'models'):
        parser.add_argument(key, type=Path)
    parser.add_argument('--size', type=int, default=1200)
    args = parser.parse_args()
    run(args.source, args.out, args.models, args.size)
