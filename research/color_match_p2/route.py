"""P2 recipe: P1 routing (identity / same-scene paired / cross-scene) with the P2 cross-scene policy.

Cross-scene references get the frozen P2 candidate 's22_content75':
  global layer  - Scene 2.2 cube shrunk to 75 % toward identity. Tetrahedral interpolation is linear
                  in the table values, so cube75 = grid + .75 (cube - grid) renders exactly
                  x + .75 (cube(x) - x): still one exportable 33^3 cube.
  spatial layer - content guard: face .9, skin .8, hair .5, clothes .5, sky .5 and a vegetation
                  plane (hue/chroma heuristic, carried in the 'custom' region), tone pass 100 %.
Same-scene and identity routes are unchanged from P1 (paired fit / keep original).
"""
from __future__ import annotations

from dataclasses import replace

import cv2
import numpy as np

from research.color_match_p1 import engine as G
from research.color_match_p1 import match as M

from . import transfer as T

STRENGTH = .75
CONTENT = dict(face=.9, skin=.8, hair=.5, clothes=.5, sky=.5, custom=.4)
VERSION = 'p2-cross-1'


def shrink_cube(cube, k):
    n = len(cube)
    axis = np.linspace(0, 1, n, dtype=np.float32)
    grid = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1)
    return (grid + k * (cube - grid)).astype(np.float32)


def content_masks(masks, image):
    """Add the vegetation heuristic as the 'custom' plane (unless the user painted one)."""
    out = dict(masks)
    if not np.any(out.get('custom', 0)):
        # masks may live at a working resolution (<= 12 MP); derive vegetation at that size
        shape = next(iter(masks.values())).shape[:2]
        small = image if image.shape[:2] == shape else cv2.resize(image, shape[::-1], interpolation=cv2.INTER_AREA)
        out['custom'] = T.class_masks(masks, small)['vegetation']
    return out


def recipe(source, references, masks, *, cross_policy='p2', weights=None, cfg=M.MatchConfig()):
    """Return (Recipe, masks to render with)."""
    rec = M.recipe(source, references, mode='person', weights=weights, cfg=cfg)
    status = rec.fit.get('status', '')
    if cross_policy == 'p2' and status.startswith('cross-scene') and rec.cube is not None:
        regions = tuple(G.Region(k, v, 1.) for k, v in CONTENT.items())
        fit = dict(rec.fit, p2=dict(version=VERSION, strength=STRENGTH, content=CONTENT,
                                    vegetation='hue/chroma heuristic (no pinned model)'))
        rec = replace(rec, cube=shrink_cube(rec.cube, STRENGTH), regions=regions, mode='p2-content', fit=fit)
        return rec, content_masks(masks, source)
    return rec, masks


def replay_masks(recipe_obj, masks, image):
    """Masks a stored recipe must be rendered with: the P2 vegetation plane is derived, not stored."""
    uses_custom = any(r.name == 'custom' and r.strength > 0 for r in recipe_obj.regions)
    return content_masks(masks, image) if (recipe_obj.fit or {}).get('p2') and uses_custom else masks
