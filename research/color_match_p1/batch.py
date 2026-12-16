"""Batch colour matching with per-image isolation and replayable outputs.

Each photograph is processed from its own immutable original: fresh masks, a fresh fit
against the immutable references, a recipe bound to that original's SHA-256. Nothing
from the previous photograph (masks, strokes, fitted cube, evidence) is carried over.
Outputs per image: sRGB16 TIFF, recipe JSON (exact replay), global-only .cube.
"""
from __future__ import annotations

import argparse
import json
import time
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import numpy as np
import tifffile

from tone_relay.imaging import load_photo

from . import engine as G
from . import match as M
from .masks import model_masks


def file_sha(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def process(image, references, template: G.Recipe, *, cfg=M.MatchConfig(), masks=None, provenance=None,
            cross_policy='p1'):
    """One photograph. `template` carries user settings (mode, strengths, refine, strength).
    cross_policy 'p2' applies the frozen P2 cross-scene candidate (see research/color_match_p2/route.py)."""
    G.checked(image)
    if masks is None and (any(r.strength > 0 for r in template.regions) or cross_policy == 'p2'):
        masks, provenance = model_masks(image)
    if cross_policy == 'p2':
        from research.color_match_p2.route import recipe as p2_recipe
        fitted, masks = p2_recipe(image, references, masks, cross_policy='p2', cfg=cfg)
        if fitted.mode == 'p2-content':
            template = replace(template, regions=fitted.regions, mode='p2-content')
        cube, evidence = fitted.cube, fitted.fit
    else:
        cube, evidence = M.fit(image, references, cfg=cfg)
    recipe = replace(template, source_sha=G.sha(image), cube=cube, fit=evidence, strokes=(),
                     mask_provenance=provenance or {}, cube_size=cfg.cube_size)
    return G.render(image, recipe, masks), recipe


def run(paths, reference_paths, out_dir, *, mode='person', strength=1., tone_pass=1., max_side=None, cross_policy='p1'):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=False)
    refs = [load_photo(p, 1600).image for p in reference_paths]
    ref_meta = [dict(path=str(p), sha256=file_sha(p)) for p in reference_paths]
    template = G.Recipe(None, regions=G.preset(mode, tone_pass) if mode in G.MODES else (), mode=mode, strength=strength)
    rows = []
    for i, path in enumerate(paths):
        start = time.perf_counter()
        before = file_sha(path)
        image = load_photo(path, max_side).image if max_side else load_photo(path).image
        out, recipe = process(image, refs, template, cross_policy=cross_policy)
        stem = f'{i:03d}_{Path(path).stem}'
        tifffile.imwrite(out_dir / f'{stem}.tif', out, photometric='rgb', metadata=None, software='ToneRelay P1 research')
        (out_dir / f'{stem}.recipe.json').write_text(recipe.to_json())
        from tone_relay.exports import write_cube
        write_cube(out_dir / f'{stem}.global-only.cube', G.export_cube(recipe))
        rows.append(dict(index=i, source=str(path), source_sha256=before, original_unchanged=file_sha(path) == before,
                         status=recipe.fit['status'], reasons=recipe.fit['reasons'], output_pixel_sha=G.sha(out),
                         seconds=round(time.perf_counter() - start, 3)))
    manifest = dict(engine=G.ENGINE_VERSION, route=M.VERSION, mode=mode, strength=strength, tone_pass=tone_pass,
                    references=ref_meta, rows=rows,
                    note='global-only .cube omits the spatial guard by design; use the recipe or the TIFF')
    (out_dir / 'batch.json').write_text(json.dumps(manifest, indent=1))
    return manifest


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--ref', action='append', required=True, type=Path)
    p.add_argument('--out', required=True, type=Path)
    p.add_argument('--mode', default='person', choices=['person', 'scene', 'full'])
    p.add_argument('--strength', type=float, default=1.)
    p.add_argument('--tone-pass', type=float, default=1.)
    p.add_argument('--max-side', type=int)
    p.add_argument('--cross-policy', default='p1', choices=['p1', 'p2'])
    p.add_argument('images', nargs='+', type=Path)
    a = p.parse_args()
    m = run(a.images, a.ref, a.out, mode=a.mode, strength=a.strength, tone_pass=a.tone_pass, max_side=a.max_side,
            cross_policy=a.cross_policy)
    for r in m['rows']:
        print(r['index'], r['status'], r['seconds'], r['output_pixel_sha'][:12])
