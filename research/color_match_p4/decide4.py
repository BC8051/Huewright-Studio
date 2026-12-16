"""Apply the frozen Go rule (p4_frozen.json) to the single holdout score.

    python -m research.color_match_p4.decide4 HOLDOUT.json OUT.json

Paired bootstrap over targets (all three experts of a target resampled together), 4000 draws, seed 0.
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

FROZEN = Path(__file__).with_name('p4_frozen.json')
GO_KS = (3, 5, 10, 20)


def table(rows):
    t = defaultdict(dict)
    for r in rows:
        if 'error' not in r:
            t[(r['method'], r['k'])][(r['target'], r['expert'])] = r
    return t


def by_target(cells, key):
    acc = defaultdict(list)
    for (tg, _), r in cells.items():
        if r.get(key) is not None:
            acc[tg].append(r[key])
    return {tg: float(np.mean(v)) for tg, v in acc.items()}


def boot_diff(a, b, draws=4000, seed=0):
    keys = sorted(set(a) & set(b))
    d = np.array([a[k] - b[k] for k in keys])
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(d), (draws, len(d)))
    m = d[idx].mean(1)
    return float(d.mean()), float(np.percentile(m, 2.5)), float(np.percentile(m, 97.5)), len(d)


def mean(cells, key):
    v = [r[key] for r in cells.values() if r.get(key) is not None]
    return float(np.mean(v)) if v else None


def main(holdout, out):
    frozen = json.loads(FROZEN.read_text())
    h = json.loads(Path(holdout).read_text())
    t = table(h['rows'])
    none = {k: t[('none', k)] for k in (1,) + GO_KS}
    report = dict(n_targets=h['n_targets'], frozen=frozen['version'], rule=frozen['go_criteria']['rule'], methods={})
    for m in frozen['methods']:
        if m in ('none',):
            continue
        res = {}
        for k in (1,) + GO_KS:
            cells = t.get((m, k))
            if not cells:
                continue
            row = dict(de=mean(cells, 'de'), de_skin=mean(cells, 'de_skin'), de_objects=mean(cells, 'de_objects'),
                       ident=mean(cells, 'ident'), clip=mean(cells, 'clip'), jump=mean(cells, 'jump'), repeat=mean(cells, 'repeat'))
            row['vs_none'] = boot_diff(by_target(cells, 'de'), by_target(none[k], 'de'))
            if m != 's22' and ('s22', k) in t:
                row['vs_s22'] = boot_diff(by_target(cells, 'de'), by_target(t[('s22', k)], 'de'))
            res[k] = row
        report['methods'][m] = res
    # Go decision for candidates only
    decisions = {}
    for m, v in frozen['variants'].items():
        if v.get('role') != 'candidate':
            continue
        r = report['methods'][m]
        fails = []
        for k in GO_KS:
            x, s, n = r[k], report['methods']['s22'][k], none[k]
            if not (x['de'] < s['de'] and x['de'] < mean(n, 'de')):
                fails.append(f'k{k}: mean ΔE00 not below s22 and none')
            if not x['vs_s22'][2] < 0:
                fails.append(f'k{k}: 95% CI vs s22 not entirely below 0 ({x["vs_s22"][1]:+.3f}..{x["vs_s22"][2]:+.3f})')
            for key in ('de_objects', 'de_skin'):
                if x[key] is not None and x[key] > mean(n, key) + .10:
                    fails.append(f'k{k}: {key} {x[key]:.2f} > none {mean(n, key):.2f} + 0.10')
            if x['clip'] > s['clip']:
                fails.append(f'k{k}: clip {x["clip"]:.4f} > s22 {s["clip"]:.4f}')
        if r[1]['de'] > mean(none[1], 'de'):
            fails.append(f'k1: mean ΔE00 {r[1]["de"]:.3f} above none {mean(none[1], "de"):.3f}')
        decisions[m] = dict(go=not fails, failures=fails)
    report['none'] = {k: dict(de=mean(none[k], 'de'), de_skin=mean(none[k], 'de_skin'), de_objects=mean(none[k], 'de_objects'))
                      for k in (1,)}
    report['decisions'] = decisions
    Path(out).write_text(json.dumps(report, indent=1, ensure_ascii=False) + '\n')
    print('none', report['none'][1])
    for m, res in report['methods'].items():
        print(m.ljust(14), ' '.join(f"k{k}:{v['de']:.2f}" + (f"({v['vs_s22'][0]:+.2f} [{v['vs_s22'][1]:+.2f},{v['vs_s22'][2]:+.2f}])" if 'vs_s22' in v else '')
                                    for k, v in res.items()))
    for m, d in decisions.items():
        print('DECISION', m, 'GO' if d['go'] else 'NO-GO', d['failures'][:6])


if __name__ == '__main__':
    main(*sys.argv[1:3])
