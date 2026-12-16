"""P4 regression tests (fast, procedural inputs only)."""
import json
from pathlib import Path

import numpy as np

from tone_relay.color import as_float, rgb_to_lab

from . import p4 as P
from . import raw4 as R
from .splits import KS, references, split_of

HERE = Path(__file__).resolve().parent


def img(seed, shape=(96, 128)):
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[:shape[0], :shape[1]] / max(shape)
    base = np.stack([.2 + .6 * xx, .25 + .5 * yy, .7 - .4 * xx], -1) + rng.normal(0, .03, shape + (3,))
    return np.rint(np.clip(base, 0, 1) * 65535).astype(np.uint16)


def grade(x):
    return np.rint(np.clip(as_float(x) ** .85 * [1.06, 1., .9], 0, 1) * 65535).astype(np.uint16)


def test_split_rule_is_fixed():
    assert split_of('a0001-jmac_DSC1459') == split_of('a0001-jmac_DSC1459')
    counts = {s: 0 for s in ('dev', 'val', 'holdout')}
    for i in range(2000):
        counts[split_of(f'x{i}')] += 1
    assert 700 < counts['dev'] < 900 and 500 < counts['val'] < 700 and 500 < counts['holdout'] < 700
    pool = [f'n{i}' for i in range(30)]
    refs = references('n3', pool, 20, salt='c')
    assert 'n3' not in refs and refs == references('n3', pool, 20, salt='c') and len(set(refs)) == 20
    assert KS == (1, 3, 5, 10, 15, 20)


def test_pair_fit_of_identity_is_zero():
    disp, occ = P.pair_fit(img(1), img(1))
    assert occ.sum() > 0 and np.abs(disp).max() < 1e-6


def test_paired_style_reproduces_a_fixed_grade():
    refs = [img(s) for s in range(2, 7)]
    style = P.Style('paired', 5, P.merge_pairs([P.pair_fit(r, grade(r)) for r in refs]),
                    {k: np.nanmedian(P.stack([P.stats(grade(r)) for r in refs], k), 0) for k in P.COMPONENTS},
                    {k: 0. for k in P.COMPONENTS})
    target = img(9)
    out, _ = P.render(target, style)
    err = np.abs(as_float(out) - as_float(grade(target))).mean()
    assert err < .01 < np.abs(as_float(target) - as_float(grade(target))).mean()


def test_strength_zero_and_protection():
    refs = [img(s) for s in range(2, 7)]
    style = P.Style('paired', 5, P.merge_pairs([P.pair_fit(r, grade(r)) for r in refs]),
                    {k: np.nanmedian(P.stack([P.stats(grade(r)) for r in refs], k), 0) for k in P.COMPONENTS},
                    {k: 1. for k in P.COMPONENTS})
    target = img(11)
    out, _ = P.render(target, style, P.Controls(strength=0.))
    assert np.abs(out.astype(int) - target.astype(int)).max() <= 2
    mask = np.zeros(target.shape[:2], np.float32)
    mask[:, :40] = 1
    out, _ = P.render(target, style, P.Controls(skin=1.), {'skin': mask})
    lab_o, lab_t = rgb_to_lab(as_float(out)), rgb_to_lab(as_float(target))
    assert np.abs(lab_o[:, :40, 1:] - lab_t[:, :40, 1:]).max() < .004       # protected hue/chroma unchanged
    assert np.abs(lab_o[:, 60:, 1:] - lab_t[:, 60:, 1:]).mean() > .003      # elsewhere the style applies


def test_single_unpaired_reference_is_conservative_by_default():
    prior = {k: np.ones(len(P.stats(img(1))[k])) * .05 for k in P.COMPONENTS}
    style = P.estimate([grade(img(3))], prior=prior)
    assert all(v == 0 for v in style.confidence.values())
    out, info = P.render(img(4), style)
    assert np.abs(out.astype(int) - img(4).astype(int)).max() <= 2


def test_inverse_display_and_shaper():
    x = np.random.default_rng(0).uniform(0, 3, (40, 40, 3)).astype(np.float32)
    d = R.display(x)
    ok = d.max(-1) < .999
    assert np.abs(R.display(R.inverse_display(d)) - d)[ok].max() < 1e-4
    y = np.clip(x, .001, None)          # the shaper floors at 0.18 * 2^-8
    assert np.allclose(R.log_shaper_inv(R.log_shaper(y)), y, rtol=1e-4)


def test_frozen_files_when_present():
    for name in ('manifest_fivek.json', 'p4_frozen.json'):
        p = HERE / name
        if p.exists():
            json.loads(p.read_text())
