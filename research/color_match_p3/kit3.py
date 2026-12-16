"""RGB16 comparison kit for the P3 round (16-bit sRGB TIFF, zlib, lossless; not stored in Git).

Run each part with the matching source tree first on PYTHONPATH:
    PYTHONPATH=<product A tree>:. python -m research.color_match_p3.kit3 same-scene FIXTURES OUT
    PYTHONPATH=<product B tree>:. python -m research.color_match_p3.kit3 content-guard FIXTURES OUT
    PYTHONPATH=.                  python -m research.color_match_p3.kit3 multi-ref FIXTURES OUT
    python -m research.color_match_p3.kit3 manifest OUT          # SHA-256 list of every TIFF
Inputs: the digest-pinned RAW/COCO fixtures, v2.3.0 demo assets and scikit-image samples.
"""
from __future__ import annotations

import hashlib
import io
import json
import sys
import time
from pathlib import Path

import numpy as np
import tifffile
from PIL import Image

SIDE = 1024


def save(folder, name, image, notes, **meta):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'{name}.tif'
    tifffile.imwrite(path, np.ascontiguousarray(image), compression='zlib', photometric='rgb')
    notes[name] = dict(file=path.name, **meta)


def jpeg(image, quality=92):
    from tone_relay.color import as_float
    buffer = io.BytesIO()
    Image.fromarray((as_float(image) * 255 + .5).astype(np.uint8)).save(buffer, 'JPEG', quality=quality)
    buffer.seek(0)
    return np.asarray(Image.open(buffer)).astype(np.uint16) * 257


def regrade(image):
    from tone_relay.color import as_float
    x = np.clip(as_float(image) ** .9 * [1.05, .99, .9] + [0, .012, .035], 0, 1)
    return np.rint(x * 65535).astype(np.uint16)


def render(image, cube):
    from tone_relay.color import apply_cube, as_float
    return np.rint(np.clip(apply_cube(as_float(image), cube), 0, 1) * 65535).astype(np.uint16)


def same_scene(fixtures, out):
    """Product A: same photo (RAW vs cropped, regraded JPEG of it)."""
    from tone_relay import same_scene as SS
    from tone_relay.color import build_cube, fit_match
    from tone_relay.imaging import load_photo
    from tone_relay.raw_engine import LEGACY
    notes = {}
    for name, file in (('xt5', 'X-T5.RAF'), ('a7rv', 'a7RV-lossless-large.ARW'), ('eos70d', '70D-full.CR2')):
        src = load_photo(Path(fixtures) / file, SIDE, raw_options=LEGACY).image
        h, w = src.shape[:2]
        ref = jpeg(regrade(src[h // 20:-h // 25, w // 30:-w // 20]))
        folder = out / 'A_same_scene' / name
        t = time.perf_counter()
        route = SS.analyse(src, [ref])
        seconds = time.perf_counter() - t
        scene = render(src, build_cube(fit_match(src, ref, 'scene'), .65, .85, .4))
        paired = render(src, build_cube(SS.make_match(route), 1, 1, 0)) if route.cube is not None else src
        for key, img, text in (('original', src, 'RAW, Legacy decode'), ('reference', ref, 'crop + known grade, JPEG q92'),
                               ('scene22_toggle_off', scene, 'current 2.3.3 path'),
                               ('same_scene_toggle_on', paired, f'route {route.status}'),
                               ('known_target', regrade(src), 'the known grade on the original')):
            save(folder, key, img, notes.setdefault(f'A/{name}', {}), note=text)
        notes[f'A/{name}']['route'] = dict(status=route.status, seconds=round(seconds, 2),
                                           **{k: route.references[0].get(k) for k in ('ecc', 'noise', 'paired_residual')})
    (out / 'A_same_scene' / 'notes.json').write_text(json.dumps(notes, indent=1))


def content_guard(fixtures, out):
    """Product B: soft style suggestion on real photographs, single cross-scene reference."""
    from skimage import data as sk
    from tone_relay import content_guard as CG
    from tone_relay.color import build_cube, fit_match
    from tone_relay.imaging import load_photo, render_color
    from research.color_match_p1 import synth as S
    from research.color_match_p3 import data as D  # noqa: F401  registers the P3 looks
    ref = S.grade(sk.coffee().astype(np.uint16) * 257, 'tobacco')
    targets = {'coco872': load_photo(Path(fixtures) / '000000000872.jpg', SIDE).image,
               'nasa_demo': load_photo(Path(__file__).resolve().parents[2] / 'tone_relay/assets/demo_source.jpg', SIDE).image,
               'astronaut': sk.astronaut().astype(np.uint16) * 257}
    notes = {}
    for name, src in targets.items():
        folder = out / 'B_content_guard' / name
        cube = build_cube(fit_match(src, ref, 'scene'), .65, .85, .4)
        base = build_cube(None, .65, .85, .4, size=len(cube))
        t = time.perf_counter()
        guarded = render_color(src, cube, use_gpu=False, guard=CG.plan(src, CG.ContentGuard(), base))
        seconds = time.perf_counter() - t
        for key, img, text in (('original', src, ''), ('reference', ref, 'scikit-image coffee + tobacco look'),
                               ('scene22', render_color(src, cube, use_gpu=False), 'current 2.3.3 path'),
                               ('soft_suggestion_default', guarded, 'P2 candidate defaults'),
                               ('known_target', S.grade(src, 'tobacco'), 'the look on the original')):
            save(folder, key, img, notes.setdefault(f'B/{name}', {}), note=text)
        notes[f'B/{name}']['guard_seconds'] = round(seconds, 2)
    (out / 'B_content_guard' / 'notes.json').write_text(json.dumps(notes, indent=1))


def multi_ref(fixtures, out):
    """P3: one target, one vs six cross-scene references sharing a look (frozen P3 config)."""
    import json as _json
    from research.color_match_p1 import engine as G
    from research.color_match_p1 import synth as S
    from . import real3, style as P
    from .bench3 import cube_render
    cfg = P.P3Config(**_json.loads((Path(__file__).with_name('p3_config.json')).read_text())['p3'])
    targets, pool = real3.load(fixtures)
    notes = {}
    for look in ('faded_teal_vig', 'tobacco'):
        src = targets['nasa_demo']
        refs = [S.grade(v, look) for v in pool.values()]
        folder = out / 'C_multi_reference' / look
        for i, r in enumerate(refs):
            save(folder, f'reference_{i}_{list(pool)[i]}', r, notes.setdefault(f'C/{look}', {}))
        for key, img in (('original', src), ('scene22_k1', cube_render(src, G.scene22_cube(src, refs[:1]))),
                         ('scene22_k6', cube_render(src, G.scene22_cube(src, refs))),
                         ('p3_colour_consensus_k6', P.render(src, P.estimate(refs, cfg=cfg))),
                         ('known_target', S.grade(src, look))):
            save(folder, key, img, notes[f'C/{look}'])
        import os
        if os.environ.get('WCT2_PYTHON'):
            from .bench3 import WCT2
            wct2 = WCT2()
            save(folder, 'wct2_k1_research_only', wct2(src, refs[:1]), notes[f'C/{look}'])
            wct2.close()     # k6 pooled features exceed this machine's memory next to the kit
    (out / 'C_multi_reference' / 'notes.json').write_text(json.dumps(notes, indent=1))


def manifest(out):
    rows = {str(p.relative_to(out)): dict(sha256=hashlib.sha256(p.read_bytes()).hexdigest(), bytes=p.stat().st_size,
                                         shape=list(tifffile.imread(p).shape), dtype=str(tifffile.imread(p).dtype))
            for p in sorted(out.rglob('*.tif'))}
    (out / 'kit_manifest.json').write_text(json.dumps(rows, indent=1))
    print(len(rows), 'TIFF', sum(r['bytes'] for r in rows.values()) // 2**20, 'MiB')


if __name__ == '__main__':
    action = sys.argv[1]
    if action == 'manifest':
        manifest(Path(sys.argv[2]))
    else:
        {'same-scene': same_scene, 'content-guard': content_guard, 'multi-ref': multi_ref}[action](sys.argv[2], Path(sys.argv[3]))
