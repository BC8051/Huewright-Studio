"""P2 regression tests."""
import numpy as np
import pytest

from research.color_match_p1 import engine as G
from research.color_match_p1 import synth as S
from research.color_match_p1.masks import oracle_masks

from . import route as R
from . import transfer as T


@pytest.fixture(scope='module')
def scene():
    return S.render(S.SceneSpec(4242, .8, 'pink', 'black', 'outdoor', 'nikon', 'D65', 0., (160, 120)))


def test_shrunk_cube_equals_strength_blend(scene):
    refs = [S.grade(S.render(S.reference_specs(scene.spec, 1, np.random.default_rng(1))[0]).image, 'teal_orange')]
    cube = G.scene22_cube(scene.image, refs)
    full = G.render_cube_guarded(scene.image, cube).astype(np.float64)
    via = G.render_cube_guarded(scene.image, R.shrink_cube(cube, .75)).astype(np.float64)
    blend = scene.image + .75 * (full - scene.image)
    assert np.abs(via - blend).max() <= 1.0     # identical up to u16 rounding


def test_content_masks_at_working_resolution(scene):
    """Regression: masks at a reduced working size (>12 MP photos) crashed the vegetation plane."""
    m = {k: v[::2, ::2].copy() for k, v in oracle_masks(scene).items()}
    out = R.content_masks(m, scene.image)
    assert out['custom'].shape == m['face'].shape


def test_p2_recipe_routes_and_replays(scene):
    other = S.render(S.reference_specs(scene.spec, 1, np.random.default_rng(3))[0]).image
    masks = oracle_masks(scene)
    rec, m = R.recipe(scene.image, [S.grade(other, 'warm_fade')], masks)
    assert rec.mode == 'p2-content' and rec.fit['p2']['strength'] == R.STRENGTH
    a = G.render(scene.image, rec, m)
    again = G.Recipe.from_json(rec.to_json())
    assert np.array_equal(a, G.render(scene.image, again, R.replay_masks(again, masks, scene.image)))
    same, _ = R.recipe(scene.image, [S.grade(scene.image, 'warm_fade')], masks)
    assert same.fit['status'] == 'same-scene-paired' and same.mode != 'p2-content'
    ident, _ = R.recipe(scene.image, [scene.image], masks)
    assert ident.fit['status'] == 'identity' and np.array_equal(G.render(scene.image, ident, masks), scene.image)


def test_illuminant_estimates_are_normalised():
    rng = np.random.default_rng(0)
    img = (rng.random((64, 64, 3)) * 40000).astype(np.uint16)
    for k, e in T.illuminant(img, 'all').items():
        assert abs(float(e @ T.LUMA) - 1) < 1e-6 and (e > 0).all(), k
