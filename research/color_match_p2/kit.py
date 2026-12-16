"""Build the RGB16 comparison kit (images are NOT committed; the manifest of hashes is).

Per case: source, reference(s), known target (when the look is known), outputs of no edit,
Scene 2.2, P1 (Scene 2.2 + person guard / same-scene paired), P2 candidate, as uncompressed-colour
sRGB16 TIFF (zlib, lossless), plus the replayable recipe JSON and a manifest with SHA-256 and dE00.
"""
from __future__ import annotations

import argparse
import json
import shutil
from hashlib import sha256
from pathlib import Path

import numpy as np
import tifffile
from skimage import data as skdata

from research.color_match_p1 import engine as G
from research.color_match_p1 import match as M
from research.color_match_p1 import synth as S
from research.color_match_p1.masks import model_masks, oracle_masks
from research.color_match_p1.realeval import subjects

from . import bench2 as B
from . import route as R

ROOT = Path(__file__).resolve().parents[2]


def save(folder, name, img):
    p = folder / f'{name}.tif'
    tifffile.imwrite(p, img, photometric='rgb', compression='zlib', metadata=None, software='ToneRelay P2 kit')
    return dict(file=p.name, pixel_sha256=G.sha(img), shape=list(img.shape))


def case(folder, src, refs, masks, target=None, note=''):
    folder.mkdir(parents=True)
    entry = dict(note=note, files={})
    entry['files']['source'] = save(folder, 'source', src)
    for i, r in enumerate(refs):
        entry['files'][f'reference_{i}'] = save(folder, f'reference_{i}', r)
    if target is not None:
        entry['files']['target_known_look'] = save(folder, 'target_known_look', target)
    s22 = G.scene22_cube(src, refs)
    p1 = M.recipe(src, refs, mode='person')
    p2, m2 = R.recipe(src, refs, masks, cross_policy='p2')
    outs = {'out_none': src, 'out_scene22': G.render_cube_guarded(src, s22),
            'out_p1': G.render(src, p1, masks), 'out_p2': G.render(src, p2, m2)}
    for k, v in outs.items():
        entry['files'][k] = save(folder, k, v)
    (folder / 'recipe_p1.json').write_text(p1.to_json())
    (folder / 'recipe_p2.json').write_text(p2.to_json())
    entry['route'] = p1.fit['status']
    if target is not None:
        entry['dE00_median_vs_target'] = {k: round(float(np.median(B.de(v, target))), 3) for k, v in outs.items()}
    entry['dE00_median_change'] = {k: round(float(np.median(B.de(v, src))), 3) for k, v in outs.items()}
    return entry


def build(out):
    out = Path(out)
    if out.exists():
        raise SystemExit('kit folder exists')
    out.mkdir(parents=True)
    manifest = dict(engine=G.ENGINE_VERSION, route=M.VERSION, p2=R.VERSION, colour='encoded sRGB, 16-bit, no ICC tag',
                    cases={})
    others = {n: getattr(skdata, n)().astype(np.uint16) * 257 for n in ('coffee', 'chelsea', 'rocket')}
    for name, (src, *_r) in subjects().items():
        masks, _ = model_masks(src)
        g = {k: S.grade(v, 'golden_hour') for k, v in others.items()}
        manifest['cases'][f'real_{name}_cross_golden_hour'] = case(out / f'real_{name}_cross_golden_hour', src, [g['coffee']], masks,
                                                                     S.grade(src, 'golden_hour'), 'real subject, cross-scene reference (coffee)')
        manifest['cases'][f'real_{name}_consensus_golden_hour'] = case(out / f'real_{name}_consensus_golden_hour', src, list(g.values()), masks,
                                                                         S.grade(src, 'golden_hour'), 'three cross-scene references')
        manifest['cases'][f'real_{name}_ungraded_reference'] = case(out / f'real_{name}_ungraded_reference', src, [others['coffee']], masks,
                                                                      src, 'ungraded cross-scene reference: ideal output = source')
        manifest['cases'][f'real_{name}_same_photo_kodak_warm'] = case(out / f'real_{name}_same_photo_kodak_warm', src,
                                                                         [S.grade(src[20:-30, 25:-15], 'kodak_warm')], masks,
                                                                         S.grade(src, 'kodak_warm'), 'same photograph re-cropped and graded')
    from tone_relay.imaging import load_photo
    nasa = skdata.astronaut().astype(np.uint16) * 257
    manifest['cases']['real_nasa_demo_reference'] = case(out / 'real_nasa_demo_reference', nasa,
                                                         [load_photo(ROOT / 'tone_relay/assets/demo_reference.jpg').image],
                                                         model_masks(nasa)[0], load_photo(ROOT / 'tone_relay/assets/demo_reference.jpg').image,
                                                         'real same-photo regrade shipped with v2.3.0')
    for spec in B.specs('p2blind')[:3]:
        sc = S.render(spec)
        refs = [S.render(r) for r in B.refs_for(spec)]
        m = oracle_masks(sc)
        look = B.P2_BLIND_LOOKS[spec.seed % 4]
        manifest['cases'][f'synthetic_{spec.seed}_cross_{look}'] = case(out / f'synthetic_{spec.seed}_cross_{look}', sc.image,
                                                                        [S.grade(refs[0].image, look)], m, S.grade(sc.image, look),
                                                                        f'synthetic spectral scene {spec.name}, oracle masks')
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=1) + '\n')
    (out / 'README.txt').write_text(README)
    return manifest


README = """ToneRelay AI Color Matching P2 - RGB16 comparison kit

Each folder: source, reference_*, target_known_look (when the look is known), out_none,
out_scene22 (incumbent), out_p1 (P1: same-scene paired / Scene 2.2 + person guard),
out_p2 (P2 candidate: Scene 2.2 at 75 % + content guard for cross-scene references),
recipe_p1.json / recipe_p2.json (replayable), manifest.json (SHA-256 of decoded pixels, dE00).
All TIFFs are encoded sRGB, 16 bits per channel, zlib (lossless), no ICC tag.

Sources and rights:
- NASA astronaut (Eileen Collins), public domain (NASA), via scikit-image.
- COCO val2017 000000000872, CC BY 2.0, original https://www.flickr.com/photo.gne?id=7805810128
- coffee and chelsea (CC0), rocket (NASA, public domain) from scikit-image 0.26.0.
- demo_reference.jpg: ToneRelay v2.3.0 demo regrade of the NASA photo.
- synthetic_*: generated by research/color_match_p1/synth.py (measured spectra; no real persons).
The known looks are display-referred research operators, not commercial presets.
"""

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('out')
    p.add_argument('--zip', action='store_true')
    a = p.parse_args()
    m = build(a.out)
    for k, v in m['cases'].items():
        print(k, v['route'], v.get('dE00_median_vs_target'))
    if a.zip:
        shutil.make_archive(a.out, 'zip', a.out)
