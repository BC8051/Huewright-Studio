"""Offline CPU experiment. Estimate bounded looks, never recover physical illumination from a JPEG."""
from dataclasses import dataclass, asdict
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import json

import cv2
import numpy as np

from tone_relay.color import (as_float, apply_cube, build_cube, fit_match, lab_to_rgb,
                              rgb_to_lab, smoothstep, to_u16)
from tone_relay.imaging import resize_photo
from tone_relay.portrait_segments import MODEL, segment_portrait
from tone_relay.scene_match import combine_scenes, sample_scene

LIMITS = np.array([.09, .19, .024, .035, .24])
SEED = 314159


def checked_image(x):
    if x.ndim != 3 or x.shape[-1] != 3 or x.dtype != np.uint16 or min(x.shape[:2]) < 2:
        raise ValueError('Use encoded sRGB16 H×W×3')
    return x


def legacy_cube(source, refs, weights):
    group = combine_scenes(tuple(sample_scene(x) for x in refs), tuple(weights))
    return build_cube(fit_match(source, group, 'scene'), tone=1., chroma=1., protect=.4, size=33)


def masks(image):
    expected = json.loads((Path(__file__).resolve().parents[2]/'SOURCE_ASSETS.json').read_text())
    pin = expected['files']['tone_relay/assets/portrait.onnx']['sha256']
    if not MODEL.is_file() or sha256(MODEL.read_bytes()).hexdigest() != pin:
        raise ValueError('No verified portrait model. Abstain or explicitly use original engine.')
    m = segment_portrait(checked_image(image), [])
    # Union keeps wigs protected even when assigned to clothing.
    fields = dict(skin=m.skin, hair=m.hair, wardrobe=m.protected, foreground=1-m.background)
    return {k: cv2.resize(v, image.shape[1::-1], interpolation=cv2.INTER_LINEAR).clip(0, 1)
            for k, v in fields.items()}


def protection(fields, skin=1., hair=1., wardrobe=1.):
    w = skin*fields['skin'] + hair*fields['hair'] + wardrobe*fields['wardrobe']
    return smoothstep(.16, .78, w).astype(np.float32)


def transform(lab, params):
    """Anchored monotone tone, two opponent color biases and chroma gain."""
    shift, contrast, a, b, sat = np.asarray(params, np.float32)
    light = lab[..., 0]
    bell = 4*light*(1-light)
    out = lab.copy()
    out[..., 0] = light + bell*(shift+contrast*(light-.5))
    out[..., 1:] = (lab[..., 1:]*(1+sat) +
                    (bell*(1.28-.65*light))[..., None]*np.array([a,b], np.float32))
    return out


def descriptors(lab):
    """Fixed light bands with low-chroma anchors, not a target hue histogram."""
    p = lab.reshape(-1, 3).astype(np.float64)
    l, a, b = p.T
    c = np.hypot(a,b)
    f = list(np.quantile(l,[.1,.25,.5,.75,.9])) + list(np.quantile(c,[.15,.5,.85]))
    for center in (.28, .5, .72):
        w = np.exp(-((l-center)/.14)**2 - (c/.042)**2)
        f.extend([w.mean(), *(w @ p[:,1:] / max(w.sum(), .5))])
    return np.array(f)


@lru_cache(maxsize=1)
def train():
    """Ridge fit on synthetic paint chips only. No evaluations or photos used in fitting."""
    rng = np.random.default_rng(SEED)
    X, Y = [], []
    for _ in range(240):
        light = np.clip(rng.normal(rng.uniform(.40,.68),rng.uniform(.13,.29),512),.06,.96)
        hues = rng.uniform(-np.pi,np.pi,512)
        dominant = rng.random(512)<rng.uniform(0,.75)
        hues[dominant] = rng.normal(rng.uniform(-np.pi,np.pi),.17,dominant.sum())
        chroma = rng.uniform(.025, .14,512)
        neutral = rng.random(512)<rng.uniform(.16,.68)
        chroma[neutral] *= .11
        p = np.stack([light,chroma*np.cos(hues),chroma*np.sin(hues)],-1).astype(np.float32)
        p = rgb_to_lab(lab_to_rgb(p))
        for _ in range(5):
            v = rng.uniform(-1,1,5)
            sample = rgb_to_lab(lab_to_rgb(transform(p, v*LIMITS)))
            X.append(descriptors(sample))
            Y.append(v)
    mean = np.mean(X,axis=0)
    std = np.maximum(np.std(X,axis=0),1e-6)
    z = (X-mean)/std
    coef = np.linalg.solve(z.T @ z + 20*np.eye(z.shape[1]), z.T @ Y)
    return mean, std, coef


def estimate(image, fields):
    side = 256
    small = resize_photo(checked_image(image),side)
    lab = rgb_to_lab(as_float(small))
    support = cv2.resize(fields['foreground'],small.shape[1::-1],interpolation=cv2.INTER_AREA)
    bg = lab[support < .30]
    if len(bg) < .15 * support.size:
        bg = lab.reshape(-1,3)
    mean, std, coef = train()
    z = (descriptors(bg)-mean)/std
    effect = (z.clip(-3,3) @ coef).clip(-1,1)*LIMITS
    light = bg[:,0]
    chroma = np.linalg.norm(bg[:,1:], axis=1)
    usable = (chroma < .035) & (light > .14) & (light < .86)
    bands = np.histogram(light[usable],[.14,.38,.62,.86])[0] >= max(16, .01*len(bg))
    resultant = np.linalg.norm(np.mean(bg[:,1:],axis=0))/max(np.mean(chroma),1e-6)
    return effect, dict(anchor_bands=int(bands.sum()), neutral_fraction=float(usable.mean()),
                        hue_concentration=float(resultant), max_abs_z=float(abs(z).max()),
                        median_light=float(np.median(light)), background_fraction=float((support<.30).mean()))


@dataclass(frozen=True)
class Look:
    lift: float
    contrast: float
    tint_a: float
    warmth_b: float
    saturation: float
    strength: float = 1.
    skin: float = 1.
    hair: float = 1.
    wardrobe: float = 1.

    def __post_init__(self):
        if not np.isfinite(list(asdict(self).values())).all() or np.any(np.abs(self.params)>LIMITS+1e-7):
            raise ValueError('Invalid or unbounded grade')
        if not all(0 <= t <= 1 for t in (self.strength,self.skin,self.hair,self.wardrobe)):
            raise ValueError('Invalid blend')

    @property
    def params(self):
        return np.array([self.lift,self.contrast,self.tint_a,self.warmth_b,self.saturation])

    def cube(self, n=33):
        if n not in (33,64,65):
            raise ValueError('Invalid experimental grid')
        axis = np.linspace(0,1,n,dtype=np.float32)
        rgb = np.stack(np.meshgrid(axis,axis,axis,indexing='ij'),-1)
        if not self.params.any() or self.strength == 0:
            return rgb
        return lab_to_rgb(transform(rgb_to_lab(rgb),self.strength*self.params))


def fit(source, refs, weights):
    if not refs or len(refs)!=len(weights) or np.ndim(weights)!=1:
        raise ValueError('Reference and weight mismatch')
    w = np.array(weights,dtype=np.float64)
    if not np.isfinite(w).all() or (w<0).any() or w.max()<=0:
        raise ValueError('Invalid weights')
    w /= w.max()
    estimates, evidence = zip(*(estimate(x,masks(x)) for x in refs))
    source_median = float(np.median(rgb_to_lab(as_float(resize_photo(checked_image(source),256)))[...,0]))
    reliable = np.array([e['anchor_bands']>=2 and e['hue_concentration']<.86 and
                         abs(source_median-e['median_light']) < .32 and e['max_abs_z']<4
                         for e in evidence])
    # A proposed look may still be inspected when auto application abstains.
    auto = bool((w*reliable).sum())
    if auto:
        w *= reliable
    values = np.array(estimates)/LIMITS
    distance = np.linalg.norm(values[:,None]-values[None,:],axis=2)
    medoid = np.argmin(distance @ w)
    w *= np.minimum(1., .60/np.maximum(distance[medoid],1e-8))
    w /= w.sum()
    proposal = w @ values
    disagreement = float(np.sum(w*np.linalg.norm(values-proposal,axis=1)))
    auto = auto and disagreement<.65
    if not auto:
        # For explicit creative preview only. Limit cast and saturation changes,
        # do not interpret scene brightness as the target exposure.
        proposal = np.clip(proposal,[-.7,-.35,-.45,-.5,-.55],[.7,.35,.45,.5,.55])
    return Look(*map(float,proposal*LIMITS)), dict(auto=auto, evidence=evidence,
                source_median=source_median, dispersion=disagreement, weights=w.tolist())


def render(original, look, fields, *, enabled, use_masks=True, n=33):
    """Always supply the immutable source. No state is carried between calls."""
    checked_image(original)
    if not enabled or not look.strength or not look.params.any():
        return original.copy()
    weight = protection(fields,look.skin,look.hair,look.wardrobe) if use_masks else None
    cube = look.cube(n)
    result = np.empty_like(original)
    for y in range(0,len(original),128):
        section = slice(y,y+128)
        x = as_float(original[section])
        mapped = apply_cube(x,cube)
        if use_masks:
            mapped = x + (mapped-x)*(1-weight[section,...,None])
        result[section] = to_u16(mapped)
    return result
