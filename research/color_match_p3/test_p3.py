"""P3 regression tests (fast; synthetic renders at the frozen manifest settings)."""
import ast
import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from research.color_match_p1 import synth as S
from research.color_match_p1 import engine as G

from . import data as D
from . import style as P

HERE = Path(__file__).resolve().parent


@pytest.fixture(scope='module')
def scene():
    spec = D.specs('p3dev')[2]
    return S.render(spec).image, [S.render(r).image for r in D.pool(spec)]


def test_frozen_manifests_reproduce_the_first_scenes():
    for split in ('p3dev', 'p3blind'):
        frozen = json.loads((HERE / f'manifest_{split}.json').read_text())
        spec = D.specs(split)[0]
        assert frozen['scenes'][0]['sha'] == D.digest(S.render(spec).image)
        assert frozen['scenes'][0]['refs'][4] == D.digest(S.render(D.pool(spec)[4]).image)
        assert frozen['looks'] == list(D.looks(split))


def test_blind_looks_are_new():
    used = set(S.DEV_LOOKS) | set(S.HOLD_LOOKS) | {'golden_hour', 'moody_desat', 'kodak_warm', 'cyan_shadow'}
    assert not used & set(D.P3_BLIND_LOOKS)


def test_prior_comes_from_dev_only():
    prior = json.loads(P.PRIOR.read_text())
    assert prior['n'] == 12 * 8 and len(prior['mu']) == len(G.DIMS)


def test_vignette_is_found_and_not_invented(scene):
    _, pool = scene
    prior = P.load_prior()
    graded = [S.grade(r, 'warm_fade_vig') for r in pool[:5]]
    plain = [S.grade(r, 'warm_fade') for r in pool[:5]]
    v_on, _ = P.estimate_vignette(graded, prior, np.ones(5))
    v_off, _ = P.estimate_vignette(plain, prior, np.ones(5))
    assert v_on > .15 and v_on - v_off > .15


def test_devignette_inverts_apply(scene):
    target, _ = scene
    back = P.devignette(P.apply_vignette(target, .3), .3)
    assert np.abs(back.astype(int) - target.astype(int)).mean() < 60


def test_tone_is_off_by_default_and_identity_without_refs_signal(scene):
    _, pool = scene
    est = P.estimate([pool[0]], cfg=P.P3Config())
    assert np.all(est.delta[:P.NQ] == 0)


def test_estimate_is_deterministic(scene):
    _, pool = scene
    refs = [S.grade(r, 'teal_orange') for r in pool[:3]]
    a, b = P.estimate(refs), P.estimate(refs)
    assert np.array_equal(a.delta, b.delta) and a.vignette == b.vignette


def test_six_references_estimate_the_cast_better_than_one(scene):
    """Truth: the look's mean cast change measured on paired (ungraded, graded) images."""
    _, pool = scene
    prior = P.load_prior()
    look = 'teal_orange'
    paired = np.nanmean([G.describe(S.grade(r, look))['d'] - G.describe(r)['d'] for r in pool], 0)[P.CAST]
    cfg = replace(P.P3Config(), shrink=0., vignette=False)
    err = lambda refs: float(np.nanmean(np.abs(P.estimate(refs, prior=prior, cfg=cfg).delta[P.CAST] - paired)))
    singles = np.mean([err([S.grade(r, look)]) for r in pool[:6]])
    assert err([S.grade(r, look) for r in pool[:6]]) < singles


def test_wct2_worker_imports_only_the_mit_model():
    tree = ast.parse((HERE / 'wct2' / 'worker.py').read_text())
    names = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
            {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert 'model' in names and not any(n and n.startswith('utils') for n in names)
    assert 'weights_only=True' in (HERE / 'wct2' / 'convert_wct2.py').read_text()
