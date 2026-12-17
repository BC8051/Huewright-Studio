"""Skin smoothing on real faces (300W, 8-bit sources, native resolution): 2.3.3 `retouch` smooth=1 vs Portrait V2 skin.smooth(1).

    python -m benchmarks.portrait_v2.eval_skin <300W dir> out.json [--faces 60]

Regions come from the V2 analysis for both engines (there is no ground-truth skin mask here; this favours V2 on the
"outside skin" rows and is stated in the report). All statistics are on the green channel or luma of the 8-bit result.
  blotch      energy left in the band between pore scale and blotch scale on solid skin (1 = untouched, lower = smoother);
              reported for all solid skin (includes folds and shadow edges, which should stay) and for open skin only
  pores       energy left below pore scale on solid skin (1 = texture kept)
  flat        share of solid-skin pixels whose 5 x 5 neighbourhood has a single 8-bit value (banding risk)
  new_edges   gradient magnitude the result has and the source did not, relative to the source's (contours, halos)
  features    mean change on eyes, brows and lips relative to the mean change on solid skin (leak)
  hair        the same for hair
"""
import glob
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np

from tone_relay import retouch as legacy
from tone_relay.portrait_v2 import engine, facemesh, skin
from tone_relay.portrait_v2.parsing import INDEX


def bands(y, w, unit):
    fine = max(.8, skin.FINE * unit)
    norm = lambda s: np.maximum(cv2.GaussianBlur(w, (0, 0), s), 1e-3)
    lo = cv2.GaussianBlur(y * w, (0, 0), fine) / norm(fine)
    k = min(1., 4. / (skin.MID * unit))
    small = lambda p: cv2.resize(p, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    mid = cv2.resize(cv2.GaussianBlur(small(y * w), (0, 0), skin.MID * unit * k) / np.maximum(cv2.GaussianBlur(small(w), (0, 0), skin.MID * unit * k), 1e-3),
                     (y.shape[1], y.shape[0]), interpolation=cv2.INTER_CUBIC)
    return y - lo, lo - mid


def stats(src, out, solid, parts, unit, w):
    luma = lambda im: im.astype(np.float32) @ skin.LUMA / 255
    ys, yo = luma(src), luma(out)
    hs, ms = bands(ys, w, unit)
    ho, mo = bands(yo, w, unit)
    energy = lambda p: float(np.mean(p[solid] ** 2))
    grad = lambda y: np.hypot(cv2.Sobel(y, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(y, cv2.CV_32F, 0, 1, ksize=3))
    g_src, g_out = src[..., 1], out[..., 1]
    flat = lambda g: float(((cv2.dilate(g, np.ones((5, 5), np.uint8)) == cv2.erode(g, np.ones((5, 5), np.uint8)))[solid]).mean())
    blur = lambda y: cv2.GaussianBlur(y, (0, 0), max(1., .012 * unit))          # contours, not pixel noise
    gs, go = grad(blur(ys)), grad(blur(yo))
    change = np.abs(out.astype(np.float32) - src).mean(-1)
    on_skin = float(change[solid].mean())
    # Open skin: the calmer half of the solid skin (low gradient of the smoothed source), i.e. away from folds and
    # shadow edges, where anything left in the band is unevenness rather than the shape of the face.
    calm = grad(cv2.GaussianBlur(ys, (0, 0), max(1., .05 * unit)))
    open_skin = solid & (calm <= np.median(calm[solid]))
    row = {'blotch': energy(mo) / max(energy(ms), 1e-12), 'pores': energy(ho) / max(energy(hs), 1e-12),
           'blotch_open': float(np.mean(mo[open_skin] ** 2) / max(np.mean(ms[open_skin] ** 2), 1e-12)),
           'flat_src': flat(g_src), 'flat_out': flat(g_out),
           'new_edges': float(np.maximum(go - gs, 0)[solid].sum() / max(gs[solid].sum(), 1e-9)),
           'change_skin': on_skin}
    for name, m in parts.items():
        row[name] = float(change[m].mean() / max(on_skin, 1e-6)) if m.sum() > 30 else None
    return row


def main(root, out, count=60):
    files = sorted(glob.glob(str(Path(root) / '*' / '*.png')))
    files = files[::max(1, len(files) // count)][:count]
    rows = []
    for fn in files:
        rgb = cv2.imread(fn)[..., ::-1].copy()
        photo = engine.analyze(rgb, quality='balanced')
        work, _ = engine.working_image(rgb, engine.QUALITY['balanced']['work'])
        people = [p for p in photo.people if p.face is not None and p.face.source == 'mesh' and p.parsing is not None]
        if not people:
            continue
        person = max(people, key=lambda p: p.face.interocular)
        t0 = time.perf_counter()
        result = skin.smooth(rgb, photo, person, work, 1.)
        v2_s = time.perf_counter() - t0
        if result is None:
            continue
        x0, y0, patch = result
        h, w = patch.shape[:2]
        src = rgb[y0:y0 + h, x0:x0 + w]
        image16 = rgb.astype(np.uint16) * 257
        analysis = legacy.analyze(image16)
        t0 = time.perf_counter()
        old = legacy.render_retouch(image16, legacy.Retouch(smooth=1.), analysis=analysis, reshape=False, detect_pose=False)
        old_s = time.perf_counter() - t0
        old = (old >> 8).astype(np.uint8)[y0:y0 + h, x0:x0 + w]
        # Regions in this patch, from the V2 analysis.
        k = photo.scale
        wx0, wy0, wx1, wy1 = person.window
        weight, _ = skin.weight(person, work)

        def to_patch(raster, nearest=False):
            full = np.zeros((int(np.ceil(photo.size[1] / k)) + 2, int(np.ceil(photo.size[0] / k)) + 2), np.float32)
            full[wy0:wy0 + raster.shape[0], wx0:wx0 + raster.shape[1]] = raster
            big = cv2.resize(full, None, fx=k, fy=k, interpolation=cv2.INTER_NEAREST if nearest else cv2.INTER_LINEAR)
            out = np.zeros((h, w), np.float32)
            sub = big[y0:y0 + h, x0:x0 + w]
            out[:sub.shape[0], :sub.shape[1]] = sub
            return out
        wf = to_patch(weight)
        unit = skin.unit_px(person) * k
        grow = max(1, int(.04 * unit))
        solid = cv2.erode((wf > .95).astype(np.uint8), np.ones((2 * grow + 1, 2 * grow + 1), np.uint8)).astype(bool)
        if solid.sum() < 400:
            continue
        masks, (fx, fy), _ = facemesh.semantic_masks(person.face, work, (person.parsing, (wx0, wy0)))
        feat = np.zeros_like(masks['face'])
        for name in ('left_eye', 'right_eye', 'left_brow', 'right_brow', 'lips'):
            feat = cv2.max(feat, masks[name])
        feat_w = np.zeros(weight.shape, np.float32)
        ax0, ay0 = max(wx0, fx), max(wy0, fy)
        ax1, ay1 = min(wx1, fx + feat.shape[1]), min(wy1, fy + feat.shape[0])
        feat_w[ay0 - wy0:ay1 - wy0, ax0 - wx0:ax1 - wx0] = feat[ay0 - fy:ay1 - fy, ax0 - fx:ax1 - fx] / 255.
        parts = {'features': cv2.erode((to_patch(feat_w) > .9).astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool),
                 'hair': cv2.erode((to_patch((person.parsing == INDEX['hair']).astype(np.float32)) > .9).astype(np.uint8),
                                   np.ones((2 * grow + 1, 2 * grow + 1), np.uint8)).astype(bool)}
        row = {'image': Path(fn).name, 'megapixels': rgb.shape[0] * rgb.shape[1] / 1e6, 'interocular_px': unit,
               'v2': stats(src, patch, solid, parts, unit, wf), 'legacy': stats(src, old, solid, parts, unit, wf),
               'v2_seconds': v2_s, 'legacy_seconds': old_s}
        rows.append(row)
        print(len(rows), row['image'], {e: {m: round(row[e][m], 3) for m in ('blotch', 'blotch_open', 'pores', 'new_edges')} for e in ('legacy', 'v2')}, flush=True)

    def table(engine_name):
        get = lambda key: [r[engine_name][key] for r in rows if r[engine_name][key] is not None]
        med = lambda key: float(np.median(get(key)))
        return {'blotch_energy_left_median': med('blotch'), 'blotch_energy_left_open_skin_median': med('blotch_open'),
                'pore_energy_left_median': med('pores'),
                'flat_share_source_median': med('flat_src'), 'flat_share_result_median': med('flat_out'),
                'faces_where_flat_share_rose_by_over_0.02': int(np.sum(np.array(get('flat_out')) - np.array(get('flat_src')) > .02)),
                'new_edges_median': med('new_edges'), 'new_edges_p90': float(np.percentile(get('new_edges'), 90)),
                'change_on_features_vs_skin_median': med('features'), 'change_on_hair_vs_skin_median': med('hair'),
                'mean_change_on_skin_8bit_levels_median': med('change_skin')}
    summary = {'faces': len(rows), 'legacy': table('legacy'), 'v2': table('v2'),
               'v2_seconds_median': float(np.median([r['v2_seconds'] for r in rows])),
               'legacy_seconds_median': float(np.median([r['legacy_seconds'] for r in rows])),
               'megapixels_median': float(np.median([r['megapixels'] for r in rows]))}
    Path(out).write_text(json.dumps({'summary': summary, 'records': rows}, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == '__main__':
    count = int(sys.argv[sys.argv.index('--faces') + 1]) if '--faces' in sys.argv else 60
    main(sys.argv[1], sys.argv[2], count)
