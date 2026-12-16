"""P4-1: decompose real expert edits (FiveK dev, paired) into style components.

    python -m research.color_match_p4.analysis4 DATA_DIR OUT.json      # also writes prior_fivek_dev.json (dev only)

For every dev image and expert (a, c, e), measured on the aligned (original, expert) pair:
  tone        output - input lightness at quantiles .05 / .5 / .95 (shadow, mid, highlight)
  rolloff     highlight slope  (Lout(.99) - Lout(.95)) / (Lin(.99) - Lin(.95))
  shadow      shadow slope     (Lout(.15) - Lout(.01)) / (Lin(.15) - Lin(.01))
  chroma      log median chroma ratio on chromatic pixels (paired)
  hue_bias    chroma-weighted mean hue rotation on chromatic pixels (degrees)
  split_wb    neutral-cast change per band (a, b) on pixels neutral in the original
  selective   spread over hue sectors of the per-sector log chroma ratio (beyond the global one)
  local       mean CIEDE2000 left after the best global paired cube for that very image
Questions answered per expert and component:
  1. constant transform or normalised output? Compare the spread of the *change* with the
     spread of the *output statistic* across images (output more consistent -> normalising).
  2. identifiable from graded references alone? Spread of the expert's output statistic divided by
     the spread of the same statistic over the ungraded originals (< 1: the expert's outputs are
     more consistent than scenes, so the statistic carries style; ~1: it is scene content).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from skimage.color import deltaE_ciede2000, rgb2lab

from tone_relay.color import apply_cube, as_float, rgb_to_lab

from . import p4 as P
from .splits import EXPERTS, names

HERE = Path(__file__).resolve().parent


def load(data, name, suffix):
    return np.asarray(Image.open(Path(data) / 'img' / f'{name}_{suffix}.png')).astype(np.uint16) * 257


def components(o, e):
    lo, le = rgb_to_lab(as_float(o)).reshape(-1, 3), rgb_to_lab(as_float(e)).reshape(-1, 3)
    qi = np.quantile(lo[:, 0], [.01, .05, .15, .5, .95, .99])
    qo = np.quantile(le[:, 0], [.01, .05, .15, .5, .95, .99])
    co, ce = np.hypot(lo[:, 1], lo[:, 2]), np.hypot(le[:, 1], le[:, 2])
    chrom = (co > .04) & (ce > .02)
    ho, he = np.arctan2(lo[:, 2], lo[:, 1]), np.arctan2(le[:, 2], le[:, 1])
    dh = np.degrees(np.angle(np.exp(1j * (he - ho))))
    out = dict(tone=(qo[[1, 3, 4]] - qi[[1, 3, 4]]).tolist(),
               rolloff=float((qo[5] - qo[4]) / max(qi[5] - qi[4], 1e-3)),
               shadow=float((qo[2] - qo[0]) / max(qi[2] - qi[0], 1e-3)),
               chroma=float(np.log(np.median(ce[chrom]) / np.median(co[chrom]))) if chrom.sum() > 100 else np.nan,
               hue_bias=float((dh[chrom] * co[chrom]).sum() / co[chrom].sum()) if chrom.sum() > 100 else np.nan)
    neutral = co < P.NEUTRAL_C
    sw = []
    for c in P.BANDS:
        w = neutral * np.exp(-.5 * ((lo[:, 0] - c) / .12) ** 2)
        sw += ((((le[:, 1:] - lo[:, 1:]) * w[:, None]).sum(0) / w.sum()).tolist() if w.sum() > 30 else [np.nan, np.nan])
    out['split_wb'] = sw
    sec = ((np.degrees(ho) + 360) % 360 // (360 / P.SECTORS)).astype(int)
    ratios = [np.log(np.median(ce[chrom & (sec == k)]) / np.median(co[chrom & (sec == k)]))
              for k in range(P.SECTORS) if (chrom & (sec == k)).sum() > 100]
    out['selective'] = float(np.std(ratios)) if len(ratios) >= 3 else np.nan
    disp, occ = P.pair_fit(o, e)
    fitted = apply_cube(as_float(o), P.cube_from_disp(P.merge_pairs([(disp, occ)])))
    out['local'] = float(deltaE_ciede2000(rgb2lab(np.clip(fitted, 0, 1)), rgb2lab(as_float(e))).mean())
    return out


def spread(v):
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    return float(1.4826 * np.median(np.abs(v - np.median(v)))) if len(v) else np.nan


def main(data, out):
    index = json.loads((Path(data) / 'fivek_index.json').read_text())
    dev = names(index, 'dev')
    orig_stats = {n: P.stats(load(data, n, 'orig')) for n in dev}
    comp, out_stats = {}, {}
    for e in EXPERTS:
        comp[e], out_stats[e] = {}, {}
        for n in dev:
            o, x = load(data, n, 'orig'), load(data, n, e)
            comp[e][n] = components(o, x)
            out_stats[e][n] = P.stats(x)
        print('expert', e, len(dev), flush=True)
    # 1-2. per expert: change spread vs output spread; output spread vs originals' spread
    report = dict(n_dev=len(dev), experts={})
    orig = {k: P.stack(list(orig_stats.values()), k) for k in P.COMPONENTS}
    disp_orig = {k: P.dispersion(orig[k]) for k in P.COMPONENTS}
    consistency = {k: [] for k in P.COMPONENTS}
    for e in EXPERTS:
        rows = list(comp[e].values())
        summary = {}
        for key in ('tone', 'rolloff', 'shadow', 'chroma', 'hue_bias', 'split_wb', 'selective', 'local'):
            vals = np.array([r[key] for r in rows], float)
            summary[key] = dict(mean=np.round(np.nanmean(vals, 0), 4).tolist(),
                                spread=np.round(np.atleast_1d([spread(vals[:, j]) for j in range(vals.shape[1])])
                                                if vals.ndim == 2 else spread(vals), 4).tolist())
        outs = {k: P.stack(list(out_stats[e].values()), k) for k in P.COMPONENTS}
        ident = {}
        for k in P.COMPONENTS:
            ratio = P.dispersion(outs[k]) / np.maximum(disp_orig[k], 1e-4)
            ident[k] = np.round(ratio, 3).tolist()
            consistency[k].append(float(np.clip(1 - np.nanmedian(ratio), 0, 1)))
        # constant transform vs normalised output, for tone quantiles .05/.5/.95
        tone_change = np.array([r['tone'] for r in rows])
        tone_out = outs['tone'][:, [1, 4, 7]]
        summary['tone_change_vs_output_spread'] = dict(
            change=np.round([spread(tone_change[:, j]) for j in range(3)], 4).tolist(),
            output=np.round([spread(tone_out[:, j]) for j in range(3)], 4).tolist())
        report['experts'][e] = dict(components=summary, output_vs_original_spread=ident)
    prior = dict(version=P.VERSION, source='FiveK dev originals (P4 split)', n=len(dev),
                 dispersion={k: disp_orig[k].tolist() for k in P.COMPONENTS},
                 consistency={k: round(float(np.mean(v)), 4) for k, v in consistency.items()})
    path = HERE / 'prior_fivek_dev.json'
    if not path.exists():
        path.write_text(json.dumps(prior, indent=1) + '\n')
    report['prior'] = prior
    Path(out).write_text(json.dumps(report, indent=1) + '\n')
    print(json.dumps(report['experts'], indent=1)[:6000])


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
