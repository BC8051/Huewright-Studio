from dataclasses import replace
import json
from unittest.mock import patch

import numpy as np
import pytest
from skimage.color import deltaE_ciede2000

from .semantic import Look, fit, masks, render, transform, train

LOOK = Look(-.05,.10,-.012,-.014,-.12)


def test_repeated_grade_and_identical_rgb_at_two_locations():
    src = np.full((18,36,3),32000,np.uint16)
    fields = {k:np.zeros(src.shape[:2],np.float32) for k in ('skin','hair','wardrobe')}
    fields['hair'][:,:18]=1
    original = src.copy()
    out = render(src,LOOK,fields,enabled=True)
    assert np.array_equal(src,original) and np.array_equal(out[:,:18],src[:,:18])
    assert not np.array_equal(out[:,18:],src[:,18:])
    reread = Look(**json.loads(json.dumps(vars(LOOK))))
    assert np.array_equal(out,render(src,reread,fields,enabled=True))
    assert np.array_equal(src,render(src,LOOK,fields,enabled=False))
    assert np.array_equal(src,render(src,replace(LOOK,strength=0),fields,enabled=True))
    assert np.array_equal(render(src,LOOK,fields,enabled=True,use_masks=False),
                          render(src,replace(LOOK,hair=0),fields,enabled=True))


def test_bounded_monotone_and_reference_validation():
    rgb = np.linspace(0,1,512,dtype=np.float32)
    lab = np.stack([rgb,rgb*0,rgb*0],-1)
    for lift in [-.09,.09]:
        for contrast in [-.19,.19]:
            light = transform(lab,replace(LOOK,lift=lift,contrast=contrast).params)[:,0]
            assert np.min(np.diff(light)) > 0 and light[0]==0 and light[-1]==1
    for weight in (np.nan,-1,0,np.inf):
        with pytest.raises(ValueError):
            fit(None,[None],[weight])
    with pytest.raises(ValueError):
        replace(LOOK,skin=1.1)
    assert all(np.isfinite(x).all() for x in train())


def test_fail_closed_no_weights(tmp_path):
    with patch(__package__+'.semantic.MODEL',tmp_path/'missing.onnx'),pytest.raises(ValueError):
        masks(np.ones((2,2,3),np.uint16))


def test_ciede2000_reference_vector():
    # Sharma, Wu and Dalal, supplementary test pair 1.
    actual = deltaE_ciede2000(np.array([50.,2.6772,-79.7751]),np.array([50.,0.,-82.7485]))
    assert abs(actual-2.0425)<.0001


def test_spatial_blend_endpoints_and_input_rejection():
    from .guard import blend
    src=np.full((8,8,3),4000,np.uint16)
    mapped=np.full((8,8,3),.8,np.float32)
    one=np.ones(src.shape[:2],np.float32)
    assert np.array_equal(blend(src,mapped,one),src)
    assert np.array_equal(blend(src,mapped,one,0),blend(src,mapped,one*0))
    with pytest.raises(ValueError):
        blend(src,mapped,one*np.nan)
    with pytest.raises(ValueError):
        blend(src,mapped,one[:4])


def test_current_interchange_limits(tmp_path):
    from tone_relay.exports import write_cube
    from tone_relay.lr_profile import make_look
    from tone_relay.lut_input import read_cube
    for n in (33,64,65):
        cube = LOOK.cube(n)
        path = tmp_path/f'base-{n}.cube'
        write_cube(path,cube)
        if n==65:
            with pytest.raises(ValueError):
                read_cube(path)
            with pytest.raises(ValueError):
                make_look(cube,'test')
        else:
            assert np.allclose(cube,read_cube(path).table,atol=1e-7,rtol=0)
            assert make_look(cube,'test').data
