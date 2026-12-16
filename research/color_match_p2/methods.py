"""P2 method registry. Each method maps (immutable source, references, masks) -> sRGB16 output."""
from __future__ import annotations

import numpy as np

from tone_relay.color import as_float, lab_to_rgb, rgb_to_lab, to_u16

from research.color_match_p1 import engine as G
from . import transfer as T

DESCRIPTIONS = {
    'none': 'no edit',
    's22': 'Scene 2.2 global cube (incumbent)',
    's22_guard': 'Scene 2.2 + P1 person guard (p1.1)',
    'reinhard': 'Reinhard 2001 per-channel OKLab mean/std, bounded',
    'mkl': 'Pitie 2007 linear Monge-Kantorovich in OKLab, bounded',
    'mkl60': 'MKL at 60 % strength',
    'cc_mkl': 'colour-constancy normalised MKL, source white balance kept',
    'sem': 'semantic per-class MKL (sky/skin/vegetation/other), spatial',
    'sem_protect': 'semantic MKL with intrinsic shrinkage (skin .7, sky .4, vegetation .4)',
    'sem_guard': 'semantic MKL + P1 person guard',
    's22_75': 'Scene 2.2 at 75 % strength',
    's22_cc': 'Scene 2.2 fitted between illuminant-normalised images, source WB kept',
    's22_content': 'Scene 2.2 + content guard (face .9 skin .8 hair .5 clothes .5 sky .5 vegetation .4)',
    's22_50': 'Scene 2.2 at 50 % strength',
    's22_content75': 'Scene 2.2 at 75 % + content guard (P2 candidate)',
}
CONTENT = dict(face=.9, skin=.8, hair=.5, clothes=.5, sky=.5, custom=.4)
DEFAULT = tuple(DESCRIPTIONS)
P2_CANDIDATE = 's22_content75'   # frozen on p2dev before p2blind (see README)
BLIND = ('none', 's22', 's22_guard', 'reinhard', 'mkl', 'cc_mkl', 'sem_guard', 's22_75', 's22_50', 's22_content', 's22_content75')


def _pool(refs, masks=None):
    return np.concatenate([T._lab_pixels(r, None if masks is None else masks) for r in refs])


def guard(src, out, masks, mode='person'):
    """Apply the P1 semantic guard (OKLab chroma protection, tone pass) to any output image.
    mode 'content' uses CONTENT strengths; the 'custom' plane carries the vegetation heuristic."""
    if mode == 'content':
        masks = dict(masks, custom=T.class_masks(masks, src)['vegetation'])
        regions = tuple(G.Region(k, v, 1.) for k, v in CONTENT.items())
    else:
        regions = G.preset(mode)
    rec = G.Recipe(G.sha(src), regions=regions)
    w, t = G.guard_weight(rec, masks, src)
    la, lb = rgb_to_lab(as_float(out)), rgb_to_lab(as_float(src))
    w = np.asarray(w, np.float32)[..., None]
    mix = la.copy()
    mix[..., 1:] += (lb[..., 1:] - la[..., 1:]) * w
    mix[..., 0] += (lb[..., 0] - la[..., 0]) * np.asarray(t, np.float32)
    return to_u16(lab_to_rgb(mix))


def _sem(src, refs, ms, mrs, protect=None):
    # pool all references per class by stacking images side by side is unsafe (sizes differ);
    # use the first reference that has each class, else global over all refs.
    x = as_float(src)
    glob = T.bounded(*T.fit_linear(T._lab_pixels(src), _pool(refs)))
    cs = T.class_masks(ms, src)
    crs = [T.class_masks(m, r) for m, r in zip(mrs, refs)]
    out = np.zeros_like(x)
    total = np.zeros(x.shape[:2], np.float32)
    used = {}
    protect = protect or {}
    for k in T.CLASSES:
        ws = cs[k]
        if ws.max() <= 0:
            continue
        ps = T._lab_pixels(src, ws)
        pr = np.concatenate([T._lab_pixels(r, c[k]) for r, c in zip(refs, crs)])
        s = 1 - protect.get(k, 0.)
        if len(ps) >= 400 and len(pr) >= 400:
            fit = T.bounded(*T.fit_linear(ps, pr), strength=s)
            used[k] = 'class'
        else:
            a, mu_s, mu_t = glob
            fit = (np.eye(3) + s * (a - np.eye(3)), mu_s, mu_s + s * (mu_t - mu_s))
            used[k] = 'global'
        out += T.apply_affine_lab(x, *fit) * ws[..., None]
        total += ws
    return to_u16(out / np.maximum(total, 1e-6)[..., None]), used


def run_all(src, refs, masks, ref_masks, names=None):
    names = names or DEFAULT
    outs, info = {}, {}
    x = as_float(src)
    s22 = None
    for n in names:
        if n == 'none':
            outs[n] = src
        elif n in ('s22', 's22_guard', 's22_75', 's22_content', 's22_50', 's22_content75'):
            if s22 is None:
                s22 = G.scene22_cube(src, refs)
            o = G.render_cube_guarded(src, s22)
            if n == 's22':
                outs[n] = o
            elif n == 's22_guard':
                outs[n] = guard(src, o, masks)
            elif n == 's22_content':
                outs[n] = guard(src, o, masks, 'content')
            elif n == 's22_50':
                outs[n] = to_u16(x + (as_float(o) - x) * .5)
            elif n == 's22_content75':
                outs[n] = guard(src, to_u16(x + (as_float(o) - x) * .75), masks, 'content')
            else:
                outs[n] = to_u16(x + (as_float(o) - x) * .75)
        elif n == 's22_cc':
            es = T.illuminant(src)
            nsrc = T.to16(T.von_kries(x, 1 / es))
            nrefs = [T.to16(T.von_kries(as_float(r), 1 / T.illuminant(r))) for r in refs]
            cube = G.scene22_cube(nsrc, nrefs)
            y = G.render_cube_guarded(nsrc, cube)
            outs[n] = T.to16(T.von_kries(as_float(y), es))
            info[n] = dict(source_illuminant=es.tolist())
        elif n in ('reinhard', 'mkl', 'mkl60'):
            fit = T.fit_linear(T._lab_pixels(src), _pool(refs), 'reinhard' if n == 'reinhard' else 'mkl')
            outs[n] = to_u16(T.apply_affine_lab(x, *T.bounded(*fit, strength=.6 if n == 'mkl60' else 1.)))
        elif n == 'cc_mkl':
            y, meta = T.constancy_transfer(src, refs[0] if len(refs) == 1 else _mosaic(refs))
            outs[n] = to_u16(y)
            info[n] = meta
        elif n in ('sem', 'sem_guard'):
            o, used = _sem(src, refs, masks, ref_masks)
            outs[n] = o if n == 'sem' else guard(src, o, masks)
            info[n] = used
        elif n == 'sem_protect':
            outs[n], info[n] = _sem(src, refs, masks, ref_masks, {'skin': .7, 'sky': .4, 'vegetation': .4})
    return outs, info


def _mosaic(refs):
    """Concatenate references (resized to a common height) for statistics-only estimators."""
    import cv2
    h = min(r.shape[0] for r in refs)
    return np.concatenate([cv2.resize(r, (round(r.shape[1] * h / r.shape[0]), h), interpolation=cv2.INTER_AREA) for r in refs], 1)
