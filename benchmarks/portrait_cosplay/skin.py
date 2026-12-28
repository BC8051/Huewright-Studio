"""Measures the skin steps of portrait retouching (`Retouch.method` 2, tone_relay/skin_steps.py) against those of
3.0.1 (method 1) on folders of photos. No photo belongs to the repository.

    python benchmarks/portrait_cosplay/skin.py spots PORTRAITS...              spots of 修痘 on clear portraits
    python benchmarks/portrait_cosplay/skin.py acne PHOTOS --boxes boxes.json  recall on annotated lesions
    python benchmarks/portrait_cosplay/skin.py sizes PHOTOS...                 preview (1560 px) against export
    python benchmarks/portrait_cosplay/skin.py redeye PORTRAITS...             eyes that are not red; lenses; red eyes
    python benchmarks/portrait_cosplay/skin.py light PORTRAITS...              rim and colour of the local dodge / burn
    python benchmarks/portrait_cosplay/skin.py groups PORTRAITS...             skin of small faces, on collages
    python benchmarks/portrait_cosplay/skin.py time PHOTO --megapixels 24

`boxes.json`: {"file name without suffix": {"xmin": [...], "ymin": [...], "xmax": [...], "ymax": [...]}, ...} in
pixels of the file. `--limit N` takes the first N photos after a shuffle with `--seed`.
"""
import argparse
from dataclasses import replace
import json
from pathlib import Path
import random
import resource
import sys
import time

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tone_relay import retouch, skin_steps                                                          # noqa: E402
from tone_relay.color import linear_to_srgb, srgb_to_linear                                         # noqa: E402
from tone_relay.imaging import resize_photo                                                         # noqa: E402
from tone_relay.portrait_landmarks import EYE_OPENINGS                                              # noqa: E402
from tone_relay.retouch import Retouch, analyze, render_retouch, skin_selection                     # noqa: E402

LIGHTS = {'daylight': (1, 1, 1), 'warm': (1.05, .80, .52), 'cool': (.78, .95, 1.15), 'dim': (.16, .15, .13)}


def load(path, side=None):
    rgb = np.ascontiguousarray(cv2.imread(str(path), cv2.IMREAD_COLOR)[..., ::-1]).astype(np.uint16) * 257
    return rgb if side is None else resize_photo(rgb, side)


def photos(options):
    found = []
    for folder in map(Path, options.photos):
        found += [folder] if folder.is_file() else sorted(p for p in folder.iterdir() if p.suffix.lower() in ('.jpg', '.jpeg'))
    random.Random(options.seed).shuffle(found)
    return found[:options.limit]


def levels(a, b):
    return np.abs(a.astype(np.int32) - b.astype(np.int32)).max(axis=-1) / 257


def lit(image, light):
    return np.rint(linear_to_srgb(np.clip(srgb_to_linear(image.astype(np.float32) / 65535) * np.array(light, np.float32),
                                          0, 1)) * 65535).astype(np.uint16)


def spots(image, analysis, method):
    strokes = retouch._adjustment_maps(resize_photo(image, 1250), analysis, Retouch(acne=1., method=method), image)[1]
    return np.array([stroke.points[0] for stroke in strokes]).reshape(-1, 2)


def clear_portraits(options):
    counts = {1: [], 2: []}
    for path in photos(options):
        image = load(path, 1560)
        analysis = analyze(image)
        if len(analysis.faces):
            for method in counts:
                counts[method].append(len(spots(image, analysis, method)))
            print(f'{path.stem:24s} 3.0.1 {counts[1][-1]:3d}   new {counts[2][-1]:3d}')
    for method, name in ((1, '3.0.1'), (2, 'new')):
        n = np.array(counts[method])
        print(f'{name:5s} {len(n)} photos: mean {n.mean():.1f}, median {np.median(n):.0f}, 90 % {np.percentile(n, 90):.0f}, '
              f'most {n.max()}, none on {np.mean(n == 0):.0%}')


def acne(options):
    boxes = json.loads(Path(options.boxes).read_text())
    total = {1: np.zeros(3), 2: np.zeros(3)}
    lesions = seen = 0
    for path in photos(options):
        own = boxes.get(path.stem)
        image = load(path)
        analysis = analyze(image) if own else None
        if analysis is None or not len(analysis.faces):
            continue
        h, w = image.shape[:2]
        left, top, right, bottom = (np.array(own[k], float) for k in ('xmin', 'ymin', 'xmax', 'ymax'))
        small = resize_photo(image, 1560)
        for method in total:
            x, y = (spots(small, analysis, method) * (w, h)).T[:, :, None]
            within = (x >= left) & (x <= right) & (y >= top) & (y <= bottom)
            total[method] += within.any(axis=0).sum(), (~within.any(axis=1)).sum(), len(x)
        lesions, seen = lesions + len(left), seen + 1
    for method, name in ((1, '3.0.1'), (2, 'new')):
        hit, beside, n = total[method]
        print(f'{name:5s} {seen} photos, {lesions} boxes: recall {hit / lesions:.3f}, '
              f'spots outside of any box {beside / seen:.1f} of {n / seen:.1f} a photo')


def sizes(options):
    for path in photos(options):
        full = load(path)
        if max(full.shape[:2]) < 4000:
            full = np.clip(cv2.resize(full, None, fx=options.enlarge, fy=options.enlarge, interpolation=cv2.INTER_CUBIC), 0, 65535)
        analysis, preview = analyze(full), resize_photo(full, 1560)
        for name, cfg in (('acne .63', Retouch(acne=.63)), ('acne 1', Retouch(acne=1.)),
                          ('all', Retouch(acne=1., redeye=1., local_dodge=.6, local_burn=.6, backdrop=.5))):
            row = []
            for method in (1, 2):
                found = replace(analysis, found={})
                shown, saved = (render_retouch(i, replace(cfg, method=method), (), found) for i in (preview, full))
                apart = levels(resize_photo(saved, 1560), shown)
                row.append(f'{np.count_nonzero(apart > 4):6d} px over 4 levels, most {apart.max():5.1f}')
            print(f'{path.stem:24s} {full.shape[1]}x{full.shape[0]} {name:8s} 3.0.1 {row[0]} | new {row[1]}')


def paint_eyes(image, points, kind, draw):
    """A flash red eye or a coloured lens on both eyes, inside the lids, under the catch-light, in the face's light."""
    rgb = image.astype(np.float32) / 65535
    h, w = rgb.shape[:2]
    share, wide, hole = draw.uniform(.35, .75), draw.uniform(1., 1.25), draw.uniform(.28, .5)
    power, green = draw.uniform(.35, 1.), draw.uniform(.06, .28)
    tones = {'red': (1, .12, .10), 'pink': (1, .35, .60), 'purple': (.62, .25, .95), 'orange': (1, .48, .10)}
    for ring in skin_steps.IRIS:
        centre = points[ring[0]]
        radius = float(np.linalg.norm(points[list(ring[1:])] - centre, axis=1).mean())
        lids = min(EYE_OPENINGS, key=lambda eye: np.linalg.norm(points[list(eye)].mean(axis=0) - centre))
        opening = np.zeros((h, w), np.uint8)
        cv2.fillPoly(opening, [np.round(points[list(lids)] * 16).astype(np.int32)], 1, shift=4)
        reach = int(1.6 * radius + 4)
        x0, y0 = np.maximum((centre - reach).astype(int), 0)
        x1, y1 = np.minimum((centre + reach).astype(int) + 2, (w, h))
        below = srgb_to_linear(rgb[int(centre[1] + 2.2 * radius):int(centre[1] + 3.6 * radius) + 2,
                                   max(0, int(centre[0] - 1.5 * radius)):int(centre[0] + 1.5 * radius) + 2])
        light = np.median(below.reshape(-1, 3), axis=0) / (.46, .28, .20)
        light = light / light[0] * min(1., float(light[0]))
        linear = srgb_to_linear(rgb[y0:y1, x0:x1])
        gleam = np.clip((linear.mean(axis=-1) - .45) / .2, 0, 1)[..., None]
        v, u = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        away, soft = np.hypot(u - centre[0], v - centre[1]) / radius, max(.06, .5 / radius)
        step = lambda edge: 1 / (1 + np.exp(np.clip((away - edge) / (.5 * soft), -40, 40)))         # noqa: E731,B023
        if kind == 'flash':
            matte, colour = step(share), np.array((1, green, green)) * power * light * max(1, .35 / light[0])
        else:
            spokes = .8 + .25 * np.sin(24 * np.arctan2(v - centre[1], u - centre[0]))
            limbal = 1 - .75 * np.exp(-np.square((away - wide) / .12))
            matte = step(wide) * (1 - step(hole))
            colour = np.array(tones[kind]) * power * (spokes * limbal)[..., None] * light * .75
            linear = linear * (1 - .8 * step(hole)[..., None] * (1 - gleam))
        matte = (matte * cv2.GaussianBlur(opening.astype(np.float32), (0, 0), .7)[y0:y1, x0:x1])[..., None] * (1 - gleam)
        rgb[y0:y1, x0:x1] = linear_to_srgb(np.clip(linear + (colour - linear) * matte, 0, 1))
    return np.rint(np.clip(rgb, 0, 1) * 65535).astype(np.uint16)


def redeye(options):
    changed, seen, hits = {1: 0, 2: 0}, 0, {}
    draw = np.random.default_rng(options.seed)
    for path in photos(options):
        image = load(path, 1560)
        analysis = analyze(image)
        if not len(analysis.faces):
            continue
        seen += 1
        for method in changed:
            result = render_retouch(image, Retouch(redeye=1., method=method), (), analysis)
            changed[method] += bool(np.any(levels(result, image) > (2 if method == 1 else 0)))
        face = max(analysis.faces, key=lambda row: row[2] * row[3])
        points = skin_steps._mesh(image, face)
        if points is None:
            continue
        iris = float(np.mean([np.linalg.norm(points[list(ring[1:])] - points[ring[0]], axis=1).mean() for ring in skin_steps.IRIS]))
        only = replace(analysis, faces=face[None])
        for light in ('daylight', 'warm'):
            for kind in ('none', 'flash', 'flash', 'red', 'pink', 'purple', 'orange'):
                size = float(draw.choice((3, 5, 8, 14)))
                scene = lit(image, LIGHTS[light])
                scene = scene if kind == 'none' else paint_eyes(scene, points, kind, draw)
                scale = min(1.5, size / iris)
                scene = cv2.resize(scene, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
                size = min((3, 5, 8, 14), key=lambda s: abs(np.log(s / (iris * scale))))
                row = hits.setdefault(('flash' if kind == 'flash' else 'none' if kind == 'none' else 'lens', size), [0, 0])
                row[0] += len(skin_steps.find_red_eyes(scene, only))
                row[1] += 2
    print(f'{seen} photos without red eyes; changed by 3.0.1 (over 2 levels) {changed[1]}, by the new step (at all) {changed[2]}')
    for (kind, size), (found, eyes) in sorted(hits.items()):
        print(f'{kind:6s} iris radius about {size:4.0f} px on the preview: taken for red eyes {found} of {eyes}')


def light(options):
    rows = {}
    for path in photos(options):
        image = load(path, 1250)
        analysis = analyze(image)
        if not len(analysis.faces):
            continue
        skin = skin_selection(image.shape[:2], analysis, 1)
        depth = cv2.distanceTransform(np.uint8(skin > .5), cv2.DIST_L2, 5) / (max(analysis.faces[:, 2]) * image.shape[1])
        band, inside = (depth > .004) & (depth < .035), depth > .07
        if band.sum() < 50 or inside.sum() < 200:
            continue
        for field in ('local_dodge', 'local_burn'):
            for method in (1, 2):
                cfg = Retouch(**{field: 1.}, method=method)
                stops = np.asarray(retouch._adjustment_maps(image, analysis, cfg)[0][7])
                chroma = 0.
                if field == 'local_burn' and np.any(stops < -.05):
                    place = stops < -.05
                    lab = [cv2.cvtColor(i.astype(np.float32) / 65535, cv2.COLOR_RGB2LAB)[place][:, 1:]
                           for i in (image, render_retouch(image, cfg, (), analysis))]
                    before, after = (np.linalg.norm(part, axis=1).mean() for part in lab)
                    chroma = float(after / max(before, 1e-3) - 1)
                rows.setdefault((field, method), []).append((stops[band].mean(), stops[inside].mean(), np.abs(stops).max(), chroma))
    for (field, method), values in sorted(rows.items()):
        v = np.array(values)
        print(f'{field:12s} {"3.0.1" if method == 1 else "new":5s} {len(v)} photos: along the edge {v[:, 0].mean():+.4f} EV, inside '
              f'{v[:, 1].mean():+.4f}, most {v[:, 2].max():.2f}, chroma where burnt {v[:, 3].mean():+.1%}')


def groups(options):
    """Collages of portraits: the skin a small head gets, against the skin the same head has when it is large."""
    heads = []
    for path in photos(options):
        image = load(path)
        analysis = analyze(image)
        if len(analysis.faces) == 1 and analysis.faces[0][2] * image.shape[1] >= 150:
            skin = skin_selection(image.shape[:2], analysis, 1)
            if skin_steps._covered(skin, analysis.faces[0]) > .9:
                heads.append((image, skin, analysis.faces[0]))
    draw, rows = random.Random(options.seed), {}
    for round_ in range(options.rounds):
        for light, tone in LIGHTS.items():
            canvas, truth = np.full((1040, 1560, 3), 30000, np.uint16), np.zeros((1040, 1560), np.float32)
            x = y = line = 0
            places = []
            for image, skin, face in draw.sample(heads, min(26, len(heads))):
                wide = draw.choice((36, 45, 60, 80, 110))
                h, w = image.shape[:2]
                left, top, fw, fh = face[:4] * (w, h, w, h)
                scale = wide / fw
                a, b = max(0, int(left - fw)), max(0, int(top - .7 * fh))
                cut = np.s_[b:min(h, int(top + 2.1 * fh)), a:min(w, int(left + 2 * fw))]
                size = tuple(max(1, round(n * scale)) for n in skin[cut].shape[::-1])
                if x + size[0] > 1560:
                    x, y, line = 0, y + line, 0
                if y + size[1] > 1040:
                    break
                there = np.s_[y:y + size[1], x:x + size[0]]
                canvas[there] = cv2.resize(image[cut], size, interpolation=cv2.INTER_AREA)
                truth[there] = cv2.resize(skin[cut], size, interpolation=cv2.INTER_AREA)
                places.append((wide, x + (left - a) * scale, y + (top - b) * scale, fh * scale))
                x, line = x + size[0], max(line, size[1])
            canvas = lit(canvas, tone)
            analysis = analyze(canvas)
            old, new = (skin_selection((1040, 1560), analysis, method) for method in (1, 2))
            for wide, left, top, tall in places:
                near = [f for f in analysis.faces if abs((f[0] + f[2] / 2) * 1560 - left - wide / 2) < .3 * wide
                        and abs((f[1] + f[3] / 2) * 1040 - top - tall / 2) < .3 * tall]
                if not near or skin_steps._covered(old, near[0]) >= .5:
                    continue
                cut = np.s_[max(0, int(top - .1 * tall)):int(top + 1.1 * tall), max(0, int(left - .1 * wide)):int(left + 1.1 * wide)]
                rows.setdefault((wide, light), []).append([
                    np.sum((m[cut] > .5) & (truth[cut] > .5)) / max(1, np.sum((m[cut] > .5) | (truth[cut] > .5))) for m in (old, new)])
    for (wide, light), values in sorted(rows.items()):
        v = np.array(values)
        print(f'{wide:4d} px {light:9s} {len(v):3d} faces without skin in 3.0.1: IoU {v[:, 0].mean():.2f} -> {v[:, 1].mean():.2f}')
    v = np.concatenate([np.array(r) for r in rows.values()])
    print(f'all {len(v)}: IoU {v[:, 0].mean():.3f} -> {v[:, 1].mean():.3f}, still without {np.mean(v[:, 1] < .05):.1%}')


def timing(options):
    image = load(photos(options)[0])
    scale = (options.megapixels * 1e6 / (image.shape[0] * image.shape[1])) ** .5
    image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    analysis = analyze(image)
    for name, cfg in (('acne', Retouch(acne=1.)), ('redeye', Retouch(redeye=1.)), ('light', Retouch(local_dodge=1., local_burn=1.))):
        for method in (1, 2):
            found, took = replace(analysis, found={}), []
            for _ in range(4):
                start = time.perf_counter()
                render_retouch(image, replace(cfg, method=method), (), found)
                took.append(time.perf_counter() - start)
            print(f'{image.shape[1]}x{image.shape[0]} {name:7s} {"3.0.1" if method == 1 else "new":5s} first {took[0]:.2f} s, '
                  f'then {sorted(took[1:])[1]:.2f} s; peak so far {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024} MB')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = {'spots': clear_portraits, 'acne': acne, 'sizes': sizes, 'redeye': redeye, 'light': light, 'groups': groups, 'time': timing}
    parser.add_argument('what', choices=what)
    parser.add_argument('photos', nargs='+', help='folders or files')
    parser.add_argument('--boxes')
    parser.add_argument('--limit', type=int)
    parser.add_argument('--seed', type=int, default=33)
    parser.add_argument('--enlarge', type=float, default=3.7)
    parser.add_argument('--rounds', type=int, default=3)
    parser.add_argument('--megapixels', type=float, default=24)
    options = parser.parse_args()
    cv2.setNumThreads(1)
    what[options.what](options)


if __name__ == '__main__':
    main()
