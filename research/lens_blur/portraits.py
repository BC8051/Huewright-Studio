"""Replay full-frame and local accessory evidence without writing any images to Git."""
import argparse
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
import tifffile

from tone_relay.ai_masks import subject_probability
from tone_relay.color import linear_to_srgb, srgb_to_linear, to_u16
from tone_relay.depth import depth_map
from tone_relay.lens_detail import portrait_detail
from tone_relay.model_store import BIREFNET, DEPTH_FP32, configure_store
from .accessory import WINDOWS
from .attachment import restrict
from .baseline import digest
from .engine import render
from .geometry import align
from .photos import evaluate, write

ROOT = Path(__file__).with_name('continuation')
# Manually marked opaque / background witnesses on the source proxy only.
# Exclude the uncertain contour. They are neither a trimap nor renderer inputs.
PROBES = {
    'white': {
        'staff': [(597,470), (588,489), (602,479), (595,496), (580,483)],
        'antler': [(465,394), (468,395), (474,396), (480,398), (494,401), (503,398), (512,394)],
        'face': [(410,428), (426,428), (435,433), (418,455)],
        'open': [(471,407), (509,420), (500,380), (515,395), (477,368), (490,373)]},
    'glasses': {
        'frame': [(114,119), (128,107), (152,94), (203,106), (245,94), (293,111)],
        'face': [(175,176), (185,214), (232,212), (199,140)],
        'open': [(15,22), (356,139), (374,213), (418,56)]}}


def locations(name, shape):
    h, w = shape
    height, width = (1200, 901) if name == 'white' else (346, 512)
    for region, xy in PROBES.get(name, {}).items():
        x, y = np.rint((np.array(xy)+.5)*[w/width, h/height]-.5).astype(int).T
        yield region, (y, x)


def local_support(image, d, s, rect, store):
    """Local model runs are separately timed. Fuse by support, never by focus."""
    h, w = d.shape
    x, y, r, b = rect
    if not (0 <= x < r <= w and 0 <= y < b <= h and min(b-y, r-x) >= 64):
        raise ValueError('Invalid registered crop')
    roi = np.s_[y:b, x:r]
    shape = r-x, b-y
    start = perf_counter()
    local, _ = depth_map(image[roi], gpu=False, model=DEPTH_FP32)
    split = perf_counter()
    mask, _, used = subject_probability(image[roi], gpu=False, strict=True,
        selection=(BIREFNET, store.location(BIREFNET)/BIREFNET.files[0].name))
    if used != BIREFNET:
        raise ValueError('Model fallback')
    end = perf_counter()
    selected = cv2.resize(mask, shape)
    registered = align(cv2.resize(local, shape), d[roi])
    # Respect global evidence on the crop border and where the crop loses
    # context. Only allow new structures tied to the same depth cluster.
    yy, xx = np.ogrid[:b-y, :r-x]
    distance = np.minimum(np.minimum(yy, b-y-1-yy), np.minimum(xx, r-x-1-xx))
    fade = np.clip(distance/(min(shape)*.1), 0, 1).astype('f')
    common = (selected > .98) & (s[roi] > .98) & (abs(registered-d[roi]) < .15)
    if common.sum() < 64:
        raise ValueError('No common local subject')
    correction = np.median(d[roi][common]-registered[common])
    z = np.clip(registered+correction, 0, 1)
    added = (selected > s[roi]) & (selected > .6)
    delta = abs(z - d[roi])
    trusted = (delta < .12) | ((selected > .98) & (z > d[roi]) & (z > .15))
    weight = fade * (added & trusted)
    new_s, new_d = s.copy(), d.copy()
    new_s[roi] += weight*(selected-s[roi])
    new_d[roi] += weight*(z-d[roi])
    return new_d, new_s, dict(crop=rect, depth_ms=(split-start)*1000,
                              semantic_ms=(end-split)*1000, delta=float(correction),
                              local_depth=digest(local), local_mask=digest(mask))


def compare(folder, dest, store):
    rec = json.loads((folder/'record.json').read_text())
    name = rec['scene']
    im, old, r1 = (tifffile.imread(folder/f'{k}.tif') for k in ('input', 'r2', 'r1'))
    if any(digest(v) != rec[k] for v, k in [(im,'input'), (old,'r2'), (r1,'r1')]):
        raise ValueError('Mismatched historical output')
    h, w = im.shape[:2]
    linear = srgb_to_linear(im.astype('f')/65535)
    with np.load(folder/'analysis.npz') as bank:
        z, prior, base = bank['refined'], bank['modnet'], bank['alpha_candidate']
        priors = {k: cv2.resize(bank[k], (w,h)) for k in ('subject','birefnet','modnet')}
    dest.mkdir(exist_ok=False, parents=True)
    row = dict(scene=name, size=[h,w], input=digest(im), variants={}, probes={})
    for k, idx in locations(name, (h,w)):
        row['probes'][k] = {key: [round(float(v),4) for v in m[idx]] for key,m in priors.items()}
    variants = [('global', z, priors['birefnet'])]
    if name == 'white':
        rect = [round(v*h/1200) for v in (275,267,724,722)]
        local, saliency, row['local_pass'] = local_support(im, z, priors['birefnet'], rect, store)
        variants.append(('crop', local, saliency))

    for tag, depth, selection in variants:
        t = perf_counter()
        refined, merged, seeds = portrait_detail(linear, depth, prior, selection)
        # Hold the original trimap everywhere except new evidence.
        changed = merged > prior
        d = np.where(changed, refined, z)
        a = np.where(changed, np.maximum(base, merged), base)
        changed = (a != base) | (d != z)
        t1 = perf_counter()
        out = old
        if changed.any():
            result = render(linear, d, rec['focus'], amount=rec['amount'], alpha=a, samples=rec['samples'])
            out = restrict(old, to_u16(linear_to_srgb(result)), changed, max(h,w)*.023*rec['amount'])
        t2 = perf_counter()
        item = dict(seeds=int(seeds.sum()), altered=int(changed.sum()), output=digest(out),
                    refinement_ms=(t1-t)*1000, render_and_restrict_ms=(t2-t1)*1000,
                    pixels_changed=int((out != old).any(-1).sum()), errors={})
        regions = dict(locations(name, (h,w)))
        if name == 'white':
            for k, xy in WINDOWS.items():
                l, top, r, b = np.rint(np.array(xy)*[w/384,h/512,w/384,h/512]).astype(int)
                regions[k+'_box'] = np.s_[top:b, l:r]
        for k, idx in regions.items():
            item['errors'][k] = {label: round(float(abs(v[idx].astype('i')-im[idx]).mean()), 3)
                                  for label,v in [('r1',r1), ('r2',old), ('new',out)]}
        write(dest, tag, out)
        np.savez_compressed(dest/(tag+'.npz'), opacity=a, depth=d, support=seeds)
        row['variants'][tag] = item
    return row


def run(models, source, photos, large, extra, output, prepare=False):
    cv2.setNumThreads(1)
    store = configure_store(models)
    if prepare:
        for v in json.loads((ROOT/'additional.json').read_text()):
            record = (v['scene'], v['file'], v['sha256'], v['center'], v['person'])
            evaluate(record, source, store, extra/v['scene'], 512, 128)
    output.mkdir(parents=True, exist_ok=False)
    rows = []
    for parent in (photos, large, extra):
        for p in sorted(parent.glob('*/record.json')):
            rec = json.loads(p.read_text())
            if rec['portrait_alpha']:
                dest = output/(rec['scene']+'-'+str(max(rec['shape'])))
                row = compare(p.parent, dest, store)
                rows.append(row)
                print(json.dumps(row, allow_nan=False), flush=True)
    (output/'portraits.json').write_text(json.dumps(rows, indent=2, allow_nan=False)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for key in ('models','source','photos','large','extra','output'):
        parser.add_argument(key, type=Path)
    parser.add_argument('--prepare', action='store_true')
    run(**vars(parser.parse_args()))
