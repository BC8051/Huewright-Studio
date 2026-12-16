"""P4 style learning (product candidate, off by default): parity with research, safety and records."""
import json
from pathlib import Path

import numpy as np
import pytest

from tone_relay import style_learn as S

FIX = np.load(Path(__file__).with_name('fixtures') / 'style_learn_p4_parity.npz')


@pytest.mark.parametrize('mode', ['paired', 'unpaired'])
@pytest.mark.parametrize('k', [1, 3, 5])
def test_parity_with_research_frozen_settings(mode, k):
    refs = list(FIX['refs'][:k])
    origs = list(FIX['origs'][:k]) if mode == 'paired' else None
    out, info = S.apply(FIX['target'], S.learn(refs, origs))
    ref = FIX[f'{mode}_{k}']
    assert out.dtype == np.uint16 and out.shape == ref.shape
    assert np.abs(out.astype(int) - ref.astype(int)).max() <= 64


def test_strength_zero_is_identity():
    style = S.learn(list(FIX['refs'][:3]))
    out, _ = S.apply(FIX['target'], style, S.Controls(strength=0.))
    assert np.array_equal(out, FIX["target"])


def test_single_unpaired_reference_only_moves_tone():
    style = S.learn([FIX['refs'][0]])
    assert style.confidence['wb'] == 0 and style.confidence['chroma'] == 0
    assert 0 < style.confidence['tone'] < .1


def test_full_protection_keeps_hue_and_chroma_inside_mask():
    from tone_relay.color import as_float, rgb_to_lab
    target = FIX['target']
    mask = np.ones(target.shape[:2], np.float32)
    style = S.learn(list(FIX['refs'][:5]), list(FIX['origs'][:5]))
    out, _ = S.apply(target, style, S.Controls(objects=1.), {'clothes': mask})
    a0 = rgb_to_lab(as_float(target))[..., 1:]
    a1 = rgb_to_lab(as_float(out))[..., 1:]
    # lightness may change (out-of-gamut clipping can nudge a/b slightly); hue/chroma stay put
    assert np.median(np.abs(a1 - a0)) < 2e-3


def test_record_round_trip_reproduces_render():
    for origs in (None, list(FIX['origs'][:3])):
        style = S.learn(list(FIX['refs'][:3]), origs)
        record = json.loads(json.dumps(S.to_dict(style), allow_nan=False))
        again = S.from_dict(record)
        a, _ = S.apply(FIX['target'], style)
        b, _ = S.apply(FIX['target'], again)
        assert np.abs(a.astype(int) - b.astype(int)).max() <= 2


def test_rejects_bad_input():
    with pytest.raises(ValueError):
        S.learn([])
    with pytest.raises(ValueError):
        S.learn(list(FIX['refs'][:2]), list(FIX['origs'][:1]))
    with pytest.raises(ValueError):
        S.from_dict({'schema': 'other'})


def test_repeatable():
    style = S.learn(list(FIX['refs'][:5]))
    a, _ = S.apply(FIX['target'], style)
    b, _ = S.apply(FIX['target'], S.learn(list(FIX['refs'][:5])))
    assert np.array_equal(a, b)
