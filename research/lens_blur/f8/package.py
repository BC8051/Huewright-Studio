"""F8 visual package: RGB16 TIFFs, depth / confidence / alpha / CoC / difference maps, HTML viewer.

    python -m research.lens_blur.f8.package KIT MODELS OUT

KIT holds the nine F3 kit photographs (<name>/input.tif, SHA-checked against
the project manifest by the caller). Photos use the manifest focus interval
and Amount 0.65; synthetic regression scenes use the true focus plane.
No Lightroom output is included or implied.
"""
import argparse
import base64
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path

import cv2
import numpy as np
import tifffile
from PIL import Image

from tone_relay import lens_convolve
from tone_relay.ai_masks import subject_probability
from tone_relay.color import linear_to_srgb, to_u16
from tone_relay.lens_alpha_refine import refine as refine_alpha
from tone_relay.lens_analysis import analyze
from tone_relay.lens_blur import LensBlur, focus_range, map_radius, render_lens, signed_coc
from tone_relay.lens_depth_tiles import two_stage
from tone_relay.lens_multilayer import render_hybrid
from tone_relay.lens_prior_blur import estimate as estimate_prior
from tone_relay.model_store import BIREFNET, DEPTH_FP32, MODNET, SUBJECT, configure_store, store
from ..charts import oracle
from ..f6.arena import scene_list
from ..f7.depth_arena import session_for
from ..f7.kit_gate import FOCUS
from .ablation import scaled

FAMILY = {
    'white-1200': '白色假髮與頭部飾品／半身人像', 'elf-512': '逆光髮絲／半身人像', 'ornament-512': '頭飾、背景行人',
    'glasses-512': '眼鏡', 'spectacles-512': '眼鏡／半身人像', 'night-512': '夜景點光', 'track-512': '斜地面與連續景深',
    'fence-512': '前景遮擋（欄網）', 'X-T5-512': '建築與一般場景',
    'backlit-strands': '逆光髮絲（合成真值）', 'white-antler': '角飾（合成真值）', 'bystander': '多人不同距離（合成真值）',
    'dev-floor-person': '多人不同距離（合成真值）', 'transparent-frame': '半透明物體（合成真值）', 'glasses': '眼鏡（合成真值）',
    'near-rail': '前景遮擋（合成真值）', 'overlap': '多層遮擋（合成真值）', 'floor': '斜地面（合成真值）',
    'incline': '連續景深（合成真值）', 'night-spot': '夜景點光（合成真值）', 'staff-forward': '前伸物體（合成真值）',
}
SYNTHETIC = ('backlit-strands', 'white-antler', 'bystander', 'transparent-frame', 'glasses', 'near-rail', 'overlap',
             'floor', 'incline', 'night-spot', 'staff-forward', 'dev-floor-person')


def preview(rgb16, side=900):
    x = rgb16 if rgb16.ndim == 3 else np.dstack([rgb16] * 3)
    h, w = x.shape[:2]
    f = min(1., side / max(h, w))
    x8 = (x.astype(np.float32) / (257. if x.dtype == np.uint16 else 1.)).clip(0, 255).astype(np.uint8)
    if f < 1:
        x8 = cv2.resize(x8, (round(w * f), round(h * f)), interpolation=cv2.INTER_AREA)
    buf = io.BytesIO()
    Image.fromarray(x8).save(buf, 'JPEG', quality=90)
    return 'data:image/jpeg;base64,' + base64.b64encode(buf.getvalue()).decode()


def crop(rgb16, box):
    y0, x0, y1, x1 = box
    buf = io.BytesIO()
    Image.fromarray((rgb16[y0:y1, x0:x1].astype(np.float32) / 257.).clip(0, 255).astype(np.uint8)).save(buf, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()


def colormap(x, cmap=cv2.COLORMAP_TURBO):
    u8 = (np.clip(x, 0, 1) * 255).astype(np.uint8)
    return cv2.cvtColor(cv2.applyColorMap(u8, cmap), cv2.COLOR_BGR2RGB).astype(np.uint16) * 257


def coc_map(coc):
    """Signed CoC: blue = behind focus, orange = in front, black = in focus (normalised to the frame max)."""
    m = max(float(np.abs(coc).max()), 1e-6)
    t = np.clip(coc / m, -1, 1)
    out = np.zeros(coc.shape + (3,), np.float32)
    out[..., 0] = np.maximum(t, 0)
    out[..., 1] = .55 * np.abs(t)
    out[..., 2] = np.maximum(-t, 0)
    return (out ** .7 * 65535).astype(np.uint16)


def diff_map(a, b, gain=8.):
    d = np.abs(a.astype(np.float32) - b.astype(np.float32)).max(-1) / 65535 * gain
    return colormap(d, cv2.COLORMAP_INFERNO)


def busiest_box(alpha, shape, size=256):
    h, w = shape[:2]
    a = cv2.resize(np.asarray(alpha, np.float32), (w, h))
    edge = ((a > .05) & (a < .95)).astype(np.float32)
    s = min(size, h, w)
    score = cv2.boxFilter(edge, -1, (s, s), normalize=False)
    y, x = np.unravel_index(np.argmax(score[s // 2:h - s // 2 + 1, s // 2:w - s // 2 + 1]), (h - s + 1, w - s + 1))
    return int(y), int(x), int(y + s), int(x + s)


def run(kit, models, out):
    out.mkdir(parents=True, exist_ok=False)
    (out / 'tiff').mkdir()
    cv2.setNumThreads(2)
    lens_convolve.set_backend('exact', 2)
    configure_store(models)
    m = store()
    fp32 = session_for(DEPTH_FP32)
    sel = lambda k: (k, m.location(k) / k.files[0].name)
    items, manifest = [], {}

    def save(name, key, rgb16):
        path = out / 'tiff' / name / f'{key}.tif'
        path.parent.mkdir(exist_ok=True)
        tifffile.imwrite(path, rgb16, photometric='rgb', compression='zlib')
        manifest[f'{name}/{key}.tif'] = hashlib.sha256(path.read_bytes()).hexdigest()

    for name, (lo, hi) in FOCUS.items():
        im = tifffile.imread(kit / name / 'input.tif')
        h, w = im.shape[:2]
        s = LensBlur(enabled=True, amount=.65, mode='manual', low=lo, high=hi, renderer=2,
                     depth_model=DEPTH_FP32.version, subject_model=SUBJECT.version, alpha_model=MODNET.version)
        maps = analyze(im, s, cache={}, gpu=False)
        alpha = subject_probability(im, gpu=False, strict=True, selection=sel(BIREFNET))[0]
        alpha8 = refine_alpha(im, alpha)
        ts = two_stage(fp32, im, scale=1., roi=np.zeros((1, 1), bool))
        depth = cv2.resize(maps.depth, (w, h))
        coc = map_radius(signed_coc(depth, focus_range(depth, s, None)), s)
        variants = {
            'input': im,
            'r2': maps.render(im, s),
            'hybrid': render_hybrid(im, maps.depth, alpha, maps.subject, s),
            'hybrid-f8-alpha': render_hybrid(im, maps.depth, alpha8, maps.subject, s),
        }
        prior = estimate_prior(im, depth)
        if prior.accepted:
            variants['r2-prior-guard'] = maps.render(im, s, prior=prior.plane(depth))
        mp = {
            'depth': colormap(depth), 'confidence': colormap(cv2.resize(ts.confidence, (w, h))),
            'alpha': colormap(cv2.resize(alpha, (w, h)), cv2.COLORMAP_BONE),
            'alpha-f8': colormap(alpha8, cv2.COLORMAP_BONE), 'coc': coc_map(coc),
            'diff-hybrid-vs-r2': diff_map(variants['hybrid'], variants['r2']),
            'diff-f8alpha-vs-hybrid': diff_map(variants['hybrid-f8-alpha'], variants['hybrid']),
        }
        for k, v in {**variants, **mp}.items():
            save(name, k, v)
        box = busiest_box(alpha, im.shape)
        items.append(dict(name=name, kind='photo', family=FAMILY.get(name, ''), size=[w, h], focus=[lo, hi],
                          prior=dict(accepted=prior.accepted, reason=prior.reason, k=round(prior.k, 2)),
                          scene_confidence=round(ts.scene_confidence, 3),
                          views={k: preview(v) for k, v in {**variants, **mp}.items()},
                          crops={k: crop(v, box) for k, v in variants.items()}, box=box))
        print('photo', name, flush=True)

    for group, scene in scene_list(large=False):
        if scene.name not in SYNTHETIC:
            continue
        rgb, z, a, _ = scene.observed()
        im = to_u16(linear_to_srgb(np.clip(rgb, 0, None)))
        h, w = z.shape
        ref = to_u16(linear_to_srgb(oracle(scene)[0]))
        s = LensBlur(enabled=True, mode='manual', low=scene.focus, high=scene.focus, amount=1., renderer=2,
                     depth_model=DEPTH_FP32.version, subject_model=SUBJECT.version, alpha_model=MODNET.version)
        subj = subject_probability(im, gpu=False, strict=True, selection=sel(SUBJECT))[0]
        alpha = subject_probability(im, gpu=False, strict=True, selection=sel(BIREFNET))[0]
        ai = cv2.resize(two_stage(fp32, im, scale=1., roi=np.zeros((1, 1), bool)).depth, (w, h))
        v = float(ai[h // 2, w // 2])
        from .focus_ablation import click_on_focus
        x, y = click_on_focus(scene)
        v = float(ai[round(y * (h - 1)), round(x * (w - 1))])
        sa = replace(s, low=v, high=v)
        variants = {
            'input': im, 'reference-oracle': ref,
            'true-depth-r2': render_lens(im, z, s),
            'ai-depth-r2': render_lens(im, ai, sa),
            'ai-depth-hybrid': render_hybrid(im, ai, alpha, subj, sa),
            'ai-depth-hybrid-f8-alpha': render_hybrid(im, ai, refine_alpha(im, alpha), subj, sa),
        }
        coc = map_radius(signed_coc(z, (scene.focus, scene.focus)), s)
        mp = {'true-depth': colormap(z), 'ai-depth': colormap(ai), 'true-alpha': colormap(a, cv2.COLORMAP_BONE),
              'alpha': colormap(cv2.resize(alpha, (w, h)), cv2.COLORMAP_BONE), 'coc': coc_map(coc),
              'diff-ai-hybrid-vs-reference': diff_map(variants['ai-depth-hybrid'], ref),
              'diff-true-r2-vs-reference': diff_map(variants['true-depth-r2'], ref)}
        if scene.name in ('floor', 'incline', 'bystander', 'backlit-strands'):
            pre = to_u16(linear_to_srgb(oracle(scaled(scene, .5))[0]))
            est = estimate_prior(pre, z)
            variants['prior-bokeh-input'] = pre
            variants['prior-bokeh-no-guard'] = render_lens(pre, z, s)
            if est.accepted:
                variants['prior-bokeh-guard'] = render_lens(pre, z, s, prior=est.plane(z))
        for k, img in {**variants, **mp}.items():
            save(scene.name, k, img)
        err = {k: round(float(np.abs(img.astype(np.float32) - ref.astype(np.float32)).mean() / 65535), 6)
               for k, img in variants.items() if k != 'reference-oracle'}
        box = busiest_box(a, im.shape, 128)
        items.append(dict(name=scene.name, kind='synthetic', family=FAMILY.get(scene.name, group), size=[w, h],
                          error_vs_reference=err, views={k: preview(img) for k, img in {**variants, **mp}.items()},
                          crops={k: crop(img, box) for k, img in variants.items()}, box=box))
        print('synthetic', scene.name, flush=True)
    (out / 'tiff' / 'manifest.json').write_text(json.dumps(manifest, indent=1) + '\n')
    (out / 'items.json').write_text(json.dumps(items))
    print('items', len(items), 'tiffs', len(manifest))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('kit', type=Path)
    p.add_argument('models', type=Path)
    p.add_argument('out', type=Path)
    a = p.parse_args()
    run(a.kit, a.models, a.out)
