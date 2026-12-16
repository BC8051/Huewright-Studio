"""P1 regression tests: replay purity, repeat matching, contamination, guard bounds, LUT interchange."""
from dataclasses import replace

import numpy as np
import pytest

from tone_relay.color import as_float, rgb_to_lab

from . import engine as G
from . import match as M
from . import synth as S
from .masks import Refine, Stroke, apply_strokes, combine, oracle_masks, refine, rasterize


@pytest.fixture(scope='module')
def scene():
    return S.render(S.SceneSpec(4242, .8, 'pink', 'black', 'outdoor', 'nikon', 'D65', 0., (160, 120)))


@pytest.fixture(scope='module')
def refs(scene):
    others = S.reference_specs(scene.spec, 2, np.random.default_rng(1))
    return [S.grade(S.render(o).image, 'teal_orange') for o in others]


def test_render_is_pure_and_replayable(scene, refs):
    src = scene.image.copy()
    rec = M.recipe(scene.image, refs, mode='person')
    masks = oracle_masks(scene)
    a = G.render(scene.image, rec, masks)
    b = G.render(scene.image, rec, masks)
    c = G.render(scene.image, G.Recipe.from_json(rec.to_json()), masks)
    assert np.array_equal(scene.image, src)          # original untouched
    assert np.array_equal(a, b) and np.array_equal(a, c)
    assert not np.array_equal(a, scene.image)


def test_repeated_match_starts_from_original_and_never_inverts(scene, refs):
    """Second, third ... match of the same photo must equal the first (no accumulated LUT)."""
    masks = oracle_masks(scene)
    first = G.render(scene.image, M.recipe(scene.image, refs), masks)
    for _ in range(3):
        again = G.render(scene.image, M.recipe(scene.image, refs), masks)
        assert np.array_equal(first, again)
    # matching the edited result against its own reference set is refused by the binding guard
    with pytest.raises(ValueError):
        G.render(first, M.recipe(scene.image, refs), masks)
    # the fitted cube keeps the neutral axis monotone (no negative / inversion)
    cube = M.recipe(scene.image, refs).cube
    grey = np.array([cube[i, i, i] for i in range(len(cube))])
    lum = rgb_to_lab(grey)[:, 0]
    assert np.all(np.diff(lum) > 0)


def test_identical_reference_is_identity(scene):
    rec = M.recipe(scene.image, [scene.image])
    assert rec.fit['status'] == 'identity' and rec.cube is None
    assert np.array_equal(G.render(scene.image, rec, oracle_masks(scene)), scene.image)


def test_same_scene_reference_is_paired(scene):
    graded = S.grade(scene.image, 'warm_fade')
    rec = M.recipe(scene.image, [graded], mode='full')
    assert rec.fit['status'] == 'same-scene-paired'
    out = G.render(scene.image, rec)
    err = np.abs(as_float(out) - as_float(graded)).mean()
    assert err < .02


def test_cross_photo_contamination_guard(scene, refs):
    rec = M.recipe(scene.image, refs)
    other = S.render(S.SceneSpec(77, .2, 'blue', 'white', 'indoor', 'sigma', 'A', 0., (160, 120))).image
    with pytest.raises(ValueError):
        G.render(other, rec, oracle_masks(scene))
    bound = rec.for_image(other)
    assert bound.source_sha == G.sha(other) and bound.strokes == () and bound.mask_provenance == {}


def test_guard_strength_endpoints(scene, refs):
    masks = oracle_masks(scene)
    rec = M.recipe(scene.image, refs, mode='person')
    zero = replace(rec, regions=tuple(replace(r, strength=0.) for r in rec.regions))
    assert np.array_equal(G.render(scene.image, zero, masks), G.render(scene.image, replace(rec, regions=()), masks))
    lock = replace(rec, regions=G.preset('person', tone_pass=0.), refine=Refine(0., 1e-3, 0., 0.))
    out = G.render(scene.image, lock, masks)
    inside = (masks['face'] > .999)
    d = np.abs(rgb_to_lab(as_float(out))[inside] - rgb_to_lab(as_float(scene.image))[inside]).max()
    assert d < 2e-3                                   # fully protected pixels keep L, a and b
    # tone-pass: chroma kept, lightness follows the look
    tp = G.render(scene.image, replace(lock, regions=G.preset('person', tone_pass=1.)), masks)
    lab_tp, lab_o = rgb_to_lab(as_float(tp))[inside], rgb_to_lab(as_float(scene.image))[inside]
    assert np.abs(lab_tp[:, 1:] - lab_o[:, 1:]).max() < 6e-3


def test_regions_and_strokes_validation():
    with pytest.raises(ValueError):
        G.Region('face', 1.2)
    with pytest.raises(ValueError):
        G.Region('elbow', .5)
    with pytest.raises(ValueError):
        Stroke('face', 'paint', ((.5, .5),))
    with pytest.raises(ValueError):
        G.Recipe(None, strength=1.5)
    shape = (40, 60)
    base = {'face': np.zeros(shape, np.float32)}
    add = Stroke('face', 'add', ((.2, .5), (.8, .5)), radius=.1, hardness=1.)
    m = apply_strokes(base, [add], shape)['face']
    assert m.max() > .99 and m[0, 0] == 0
    sub = Stroke('face', 'subtract', ((.5, .5),), radius=.2, hardness=1.)
    m2 = apply_strokes({'face': m}, [sub], shape)['face']
    assert m2[20, 30] < .01 and m2[20, 13] > .9
    assert rasterize(add, shape).dtype == np.float32
    u = combine(np.full(shape, .5, np.float32), np.full(shape, .5, np.float32))
    assert np.allclose(u, .75)


def test_refine_bounds(scene):
    m = (scene.alpha > .5).astype(np.float32)
    r = refine(m, scene.image, Refine(grow=.02))
    assert r.min() >= 0 and r.max() <= 1 and r.sum() > m.sum()
    r2 = refine(m, scene.image, Refine(grow=-.02))
    assert r2.sum() < m.sum()


def test_cube_interchange_and_guard_not_in_cube(tmp_path, scene, refs):
    from tone_relay.exports import write_cube
    from tone_relay.lut_input import read_cube
    rec = M.recipe(scene.image, refs, mode='person')
    for n in (33, 64):
        cube = G.export_cube(rec, n)
        path = tmp_path / f'p1-{n}.cube'
        write_cube(path, cube)
        assert np.allclose(read_cube(path).table, cube, atol=1e-6)
    # applying the exported cube equals the unguarded render, never the guarded one
    full = G.render(scene.image, replace(rec, regions=()))
    via_cube = G.render_cube_guarded(scene.image, G.export_cube(rec, 33))
    assert np.abs(full.astype(int) - via_cube.astype(int)).max() <= 1
    with pytest.raises(ValueError):
        G.Look().cube(65)


def test_fail_closed_inputs():
    with pytest.raises(ValueError):
        G.render(np.zeros((4, 4, 3), np.uint8), G.Recipe(None))
    with pytest.raises(ValueError):
        M.fit(np.zeros((32, 32, 3), np.uint16), [])
    with pytest.raises(ValueError):
        M.fit(np.zeros((32, 32, 3), np.uint16), [np.zeros((32, 32, 3), np.uint16)], [np.nan])
    rec = G.Recipe(None, regions=G.preset('person'))
    with pytest.raises(ValueError):
        G.render(np.zeros((32, 32, 3), np.uint16), rec)  # guard without masks


def test_recipe_rejects_tampered_cube(scene, refs):
    rec = M.recipe(scene.image, refs)
    text = rec.to_json().replace('"sha256": "', '"sha256": "0', 1)
    with pytest.raises(ValueError):
        G.Recipe.from_json(text)


def test_similar_layout_different_scene_is_not_paired():
    """Regression: two centred portraits of different scenes passed coarse ECC (0.82) before the
    fine-texture check and produced a 35.9 dE00 paired 'look'."""
    from .pairing import register
    spec = S.spec_grid('dev')[1]
    a = S.render(spec).image
    b = S.render(S.reference_specs(spec, 1, np.random.default_rng(5))[0]).image
    p = register(a, S.grade(b, 'vivid'))
    assert not p.same_scene
    rec = M.recipe(a, [S.grade(b, 'vivid')])
    assert rec.fit['status'] == 'cross-scene-scene22'


def test_same_scene_ungraded_crop_is_identity_after_jpeg_like_interpolation():
    """Regression (COCO 872): a 10 px ungraded crop registered as same-scene and was fitted
    as a 0.36 dE00 'look'. A paired map below the dead-band is identity."""
    from skimage import data as skdata
    img = skdata.astronaut().astype(np.uint16) * 257
    rec = M.recipe(img, [img[10:-10, 12:-8]])
    assert rec.fit['status'] == 'identity' and rec.cube is None


def test_round2_pairing_rejects_costume_and_burst_and_keeps_old_recipes():
    """Round 2: same wig/clothes in another scene or a burst frame is not the same photo
    (sensor-noise fingerprint); a pre-p1.1 recipe (no refine.core) replays unchanged."""
    from .pairing import register
    from .pairsets import base_specs, materialise, pairs_for
    spec = base_specs('pairdev')[0]
    kinds = {}
    for kind, look, ref in pairs_for(spec, 'pairdev'):
        if kind in ('costume', 'burst', 'positive') and kind not in kinds:
            src, r = materialise(spec, kind, look, ref)
            kinds[kind] = register(src, r).same_scene
    assert kinds == {'positive': True, 'costume': False, 'burst': False}
    import json as _json
    old = _json.loads(G.Recipe(None).to_json())
    del old['refine']['core']
    assert G.Recipe.from_json(_json.dumps(old)).refine.core is None


def test_protected_core_removes_inner_bleed(scene, refs):
    from .masks import Refine as R
    masks = oracle_masks(scene)
    regions = tuple(G.Region(n, 1., 0.) for n in ('face', 'skin', 'hair', 'clothes'))
    rec = G.Recipe(G.sha(scene.image), cube=G.scene22_cube(scene.image, refs), regions=regions)
    import cv2
    person = sum(masks[k] for k in ('face', 'skin', 'hair', 'clothes'))
    inside = cv2.erode((person > .98).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    for core, limit in ((None, None), (.002, 1e-6)):
        w, _ = G.guard_weight(replace(rec, refine=R(core=core)), masks, scene.image)
        if limit is not None:
            assert (1 - w[inside]).max() < .02
