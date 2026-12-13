from types import SimpleNamespace
import numpy as np
import pytest
from tone_relay.raw_engine import orient
from .contract import Frame, Domain
from .cfa import measure


def test_explicit_boundary():
    a = np.array([[[-.25, 1.25, 4.]]], np.float32)
    frame = Frame(a, Domain.SCENE, ('synthetic',))
    raised = frame.expose(2)
    assert np.array_equal(raised.expose(-2).rgb, a)
    assert raised.rgb.max() == 16 and raised.rgb.min() == -1
    with pytest.raises(ValueError):
        frame.encode_transfer()
    with pytest.raises(ValueError):
        frame.rgb16()
    encoded = raised.map_sdr().encode_transfer()
    assert encoded.rgb16().dtype == np.uint16
    assert encoded.rgb[0,0,2] > encoded.rgb[0,0,1]
    with pytest.raises(ValueError):
        encoded.decode_transfer().expose(0)
    with pytest.raises(ValueError):
        encoded.encode_transfer()


def test_transfer_roundtrip_and_orientation():
    v = np.arange(65536, dtype=np.uint16).reshape(256, 256)
    a = np.stack([v, v.T, v[::-1]], -1)
    assert np.array_equal(Frame.from_render(a).decode_transfer().encode_transfer().rgb16(), a)
    for flip, turns in [(0,0), (3,2), (5,1), (6,-1)]:
        assert np.array_equal(orient(a[:80], flip), np.rot90(a[:80], turns))


def test_reject_untagged_or_malformed():
    for value in [np.zeros((2,2,3),np.uint8), np.zeros((2,2),np.float32),
                  np.full((1,1,3),np.nan,np.float32), np.zeros((0,1,3),np.float32)]:
        with pytest.raises(ValueError):
            Frame(value, Domain.SCENE, ('bad',))
    rgb = np.ones((2,3,3),np.float32)
    for method in ('Legacy','Markesteijn (LibRaw)','Linear DNG (LibRaw)'):
        with pytest.raises(ValueError):
            Frame.from_raw(SimpleNamespace(rgb=rgb,diagnostics=SimpleNamespace(method=method,fallback='')))


def test_cfa_replay():
    trials = measure()
    assert len(trials) == 20
    assert all(t['measured_exact'] and np.isfinite(t['rmse']) for t in trials)
