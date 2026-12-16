"""P1 reference routing: identity -> abstain, same scene -> paired fit, cross scene -> Scene 2.2.

Every call starts from the immutable original and the immutable references. Nothing
from an earlier render, an earlier photograph or an earlier fit is read. The result
is a Recipe whose global cube and evidence make the render replayable bit-for-bit.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict, replace

import numpy as np

from tone_relay.color import apply_cube, rgb_to_lab, lab_to_rgb

from . import engine as G
from .pairing import RESIDUAL_MAX, paired_cube, register, verify_fit

VERSION = 'p1-route-3'   # route-3: sub-pixel ECC refinement before the noise fingerprint
IDENTITY_SHIFT = .01    # occupancy-weighted OKLab shift of a paired fit treated as no grade (~1 dE dead-band)


@dataclass(frozen=True)
class MatchConfig:
    same_scene_threshold: float = .80   # ECC correlation on gradient images
    cross_scene: str = 'scene22'        # 'scene22' (incumbent, default) | 'consensus' (median of per-ref fits)
    conservative: float = 0.            # >0 shrinks cross-scene displacement by k x between-reference spread
    conflict_ratio: float = .8          # per-ref displacement disagreement that triggers a 'conflict' flag
    cube_size: int = 33
    pairing_rule: str = 'v3'            # 'v1' P1 M3 texture; 'v2' + tile agreement; 'v3' + noise fingerprint (default)


def _grid(n=33):
    axis = np.linspace(0, 1, n, dtype=np.float32)
    return np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1)


def _disp(cube):
    g = _grid(len(cube)).reshape(-1, 3)
    return rgb_to_lab(cube.reshape(-1, 3)) - rgb_to_lab(g)


def _from_disp(d, n=33):
    g = _grid(n)
    return lab_to_rgb(rgb_to_lab(g.reshape(-1, 3)) + d).reshape(g.shape).astype(np.float32)


def _occupancy(source, n=33):
    x = source[::4, ::4].reshape(-1, 3).astype(np.float32) / 65535
    idx = np.rint(x * (n - 1)).astype(int)
    w = np.bincount((idx[:, 0] * n + idx[:, 1]) * n + idx[:, 2], minlength=n ** 3).astype(np.float64)
    return w / w.sum()


def fit(source, references, weights=None, cfg: MatchConfig = MatchConfig()):
    """Return (cube or None, evidence). None means: keep the original (abstain)."""
    G.checked(source)
    if not references:
        raise ValueError('Need at least one reference')
    weights = np.ones(len(references)) if weights is None else np.asarray(weights, np.float64)
    if weights.shape != (len(references),) or not np.isfinite(weights).all() or (weights < 0).any() or weights.max() <= 0:
        raise ValueError('Invalid reference weights')
    refs = []
    for i, (r, w) in enumerate(zip(references, weights)):
        G.checked(r)
        p = register(source, r, threshold=cfg.same_scene_threshold, rule=cfg.pairing_rule)
        kind = 'identity' if p.identity else 'same-scene' if p.same_scene else 'cross-scene'
        cube_i = residual = None
        if kind == 'same-scene':
            cube_i = paired_cube(source, r, p, cfg.cube_size)
            residual = verify_fit(source, r, p, cube_i)
            if residual > RESIDUAL_MAX:     # not explainable by one global map: not the same scene/look
                kind = 'cross-scene'
                p = replace(p, same_scene=False, reason=f'paired residual {residual:.3f} > {RESIDUAL_MAX}')
            else:
                shift = float((_occupancy(source, len(cube_i)) * np.linalg.norm(_disp(cube_i), axis=1)).sum())
                if shift < IDENTITY_SHIFT:  # registered same scene whose fitted map is ~identity
                    kind = 'identity'
                    p = replace(p, identity=True, reason=f'paired shift {shift * 100:.2f} < {IDENTITY_SHIFT * 100:.1f} (x100)')
        refs.append(dict(index=i, weight=float(w), kind=kind, ecc=round(p.score, 4), texture=round(p.texture, 3),
                         noise=None if p.noise is None else round(p.noise, 4), tiles_ok=p.tiles_ok,
                         paired_residual=None if residual is None else round(residual, 4), pairing_note=p.reason,
                         cube=cube_i if kind == 'same-scene' else None,
                         median_delta=None if not np.isfinite(p.median_delta) else round(p.median_delta, 5),
                         coverage=round(p.coverage, 3), pairing=p, sha=G.sha(r)))
    active = [r for r in refs if r['weight'] > 0]
    reasons, status = [], ''
    same = [r for r in active if r['kind'] == 'same-scene']
    ident = [r for r in active if r['kind'] == 'identity']
    cross = [r for r in active if r['kind'] == 'cross-scene']
    cube = None
    occ = _occupancy(source)
    if same:
        # paired evidence beats distribution statistics; cross-scene references are not mixed in
        ds = np.stack([_disp(r['cube']) for r in same])
        w = np.array([r['weight'] for r in same])
        cube = _from_disp(np.tensordot(w / w.sum(), ds, 1), cfg.cube_size)
        status = 'same-scene-paired'
        if cross:
            reasons.append(f'{len(cross)} cross-scene reference(s) ignored: same-scene pairs available')
        if ident:
            reasons.append(f'{len(ident)} identical reference(s) ignored')
    elif ident and not cross:
        status = 'identity'
        reasons.append('reference shows the same pixels as the original: no style difference, keep original')
    elif cross:
        sel = [references[r['index']] for r in cross]
        w = [r['weight'] for r in cross]
        if ident:
            reasons.append(f'{len(ident)} identical reference(s) ignored for cross-scene fitting')
        per = np.stack([_disp(G.scene22_cube(source, [x])) for x in sel]) if len(sel) > 1 else None
        if cfg.cross_scene == 'consensus' and len(sel) >= 3:
            med = np.median(per, 0)
            d = med
            status = 'cross-scene-consensus-median'
        else:
            d = _disp(G.scene22_cube(source, sel, w))
            status = 'cross-scene-scene22'
        if per is not None:
            mean = per.mean(0)
            agreement = float((occ * np.linalg.norm(mean, axis=1)).sum() /
                              max((occ * np.linalg.norm(per, axis=2).mean(0)).sum(), 1e-9))
            spread = np.sqrt(((per - mean) ** 2).sum(-1).mean(0))
            if agreement < cfg.conflict_ratio:
                reasons.append(f'references disagree (agreement {agreement:.2f}); review before applying')
            if cfg.conservative > 0:
                mag = np.linalg.norm(d, axis=1)
                keep = np.maximum(mag - cfg.conservative * spread / np.sqrt(len(sel)), 0) / np.maximum(mag, 1e-9)
                d = d * keep[:, None]
        else:
            agreement = None
            reasons.append('single cross-scene reference: grade and scene content cannot be separated; '
                           'identity cannot be detected automatically')
        cube = _from_disp(d, cfg.cube_size)
    else:
        status = 'no-active-reference'
    magnitude = None
    if cube is not None:
        dm = np.linalg.norm(_disp(cube), axis=1)
        magnitude = float((occ * dm).sum() * 100)      # occupancy-weighted OKLab shift x100 (~ dE)
    evidence = dict(version=VERSION, status=status, abstain=cube is None, reasons=reasons,
                    references=[{k: v for k, v in r.items() if k not in ('pairing', 'cube')} for r in refs],
                    expected_shift=magnitude, config=asdict(cfg))
    if status.startswith('cross-scene') and len(cross) > 1:
        evidence['agreement'] = agreement
    return cube, evidence


def recipe(source, references, *, mode='person', weights=None, cfg: MatchConfig = MatchConfig(),
           tone_pass=1., refine=None, provenance=None, strength=1.):
    cube, evidence = fit(source, references, weights, cfg)
    kwargs = dict(source_sha=G.sha(source), regions=G.preset(mode, tone_pass) if mode in G.MODES else (),
                  mode=mode, fit=evidence, cube=cube, cube_size=cfg.cube_size, strength=strength,
                  mask_provenance=provenance or {})
    if refine is not None:
        kwargs['refine'] = refine
    return G.Recipe(**kwargs)
