"""3.3: 眼白血絲 (tone_relay/eye_veins.py), measured.

    python benchmarks/portrait_cosplay/veins.py truth PHOTOS... [--eyes 80]   # vessels drawn on the whites of real eyes
    python benchmarks/portrait_cosplay/veins.py real PHOTOS...                # what changes on photos as they are
    python benchmarks/portrait_cosplay/veins.py sizes PHOTOS...               # the preview against the export
    python benchmarks/portrait_cosplay/veins.py time PHOTO MP...              # time and memory of the step

`truth`: branching vessels, 1.2 to 4.5 % of the iris' radius wide, that take .25, .45 or .8 stops of green and .22 of
that in red, sharp or out of focus, with or without noise. What the photo has of its own is taken out before."""
from pathlib import Path
import json
import resource
import sys
from time import perf_counter

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tone_relay import eye_veins, retouch                                               # noqa: E402
from tone_relay.color import as_float, linear_to_srgb, srgb_to_linear, to_u16             # noqa: E402
from tone_relay.imaging import LUMA, load_photo, resize_photo                             # noqa: E402

WORK = 1560


def faces_only(image):
    return retouch.Analysis(retouch.detect_faces(resize_photo(image, WORK)), None)


def eyes_of(path):
    """(photo, its analysis, [(crop of an eye, that eye in fractions of the crop, radius in pixels)])."""
    image = load_photo(path).image
    analysis = faces_only(image)
    h, w = image.shape[:2]
    result = []
    for (x, y), radius, outline in eye_veins._found(analysis, 'eyes', image, eye_veins.find_eyes):
        points = np.vstack((outline, ((x, y),))) * (w, h)
        reach = 2.6 * radius * w
        x0, y0 = np.maximum(points.min(axis=0) - reach, 0).astype(int)
        x1, y1 = np.minimum(points.max(axis=0) + reach, (w, h)).astype(int)
        if min(x1 - x0, y1 - y0) < 8:
            continue
        size = np.array((x1 - x0, y1 - y0), float)
        place = lambda p: tuple((np.asarray(p) * (w, h) - (x0, y0)) / size)              # noqa: E731
        result.append((image[y0:y1, x0:x1], (place((x, y)), radius * w / size[0], tuple(map(place, outline))), radius * w))
    return image, analysis, result


def cleared(crop, eye, amount=1.):
    part = eye_veins._without(crop, eye)
    return crop if part is None else to_u16(eye_veins.paste(as_float(crop).copy(), 0, [part], amount))


def white(crop, eye):
    """The white `eye_veins` sees on a crop, at its size, or None."""
    h, w = crop.shape[:2]
    scale = min(1., eye_veins.SIDE / (eye[1] * w))
    small = resize_photo(crop, round(max(h, w) * scale))
    size = np.array(small.shape[1::-1], float)
    logs = np.log2(srgb_to_linear(as_float(small)) + np.float32(eye_veins.FLOOR))
    found = eye_veins.white_of(logs, np.array(eye[0]) * size - .5, eye[1] * size[0], np.array(eye[2]) * size - .5)
    return None if found is None else cv2.resize(found[0], (w, h), interpolation=cv2.INTER_LINEAR)


def draw(on, radius, rng):
    """The cover (0..1) of a few branching vessels that begin on the white."""
    h, w = on.shape
    ys, xs = np.nonzero(on > .5)
    cover, scale = np.zeros((h * 4, w * 4), np.float32), 4
    for _ in range(rng.integers(2, 5)):
        k = rng.integers(len(ys))
        trees = [(np.array((xs[k], ys[k]), float), rng.uniform(0, 2 * np.pi), rng.uniform(.012, .045) * radius,
                  rng.uniform(.5, 1.4) * radius)]
        while trees:
            point, turn, width, left = trees.pop()
            points, bend = [point], 0.
            while left > 0:
                bend = .75 * bend + rng.normal(0, .16)
                turn += bend
                point = point + .05 * radius * np.array((np.cos(turn), np.sin(turn)))
                points.append(point)
                left -= .05 * radius
                if rng.random() < .10 and width > .014 * radius:
                    trees.append((point, turn + rng.choice((-1, 1)) * rng.uniform(.4, .9), width * .7, left * rng.uniform(.4, .9)))
            line, thick = np.zeros_like(cover), max(1, round(width * scale))
            cv2.polylines(line, [np.round((np.array(points) + .5) * scale * 8).astype(np.int32)], False, 1., thick, cv2.LINE_AA, 3)
            cover = np.maximum(cover, line * min(1., width * scale / thick) * rng.uniform(.7, 1.))
    return cv2.resize(cover, (w, h), interpolation=cv2.INTER_AREA)


def one_truth(crop, eye, radius, rng):
    on = white(crop, eye)
    if on is None or np.count_nonzero(on > .5) < 60:
        return None
    base = as_float(cleared(crop, eye))
    cover = draw(on, radius, rng)
    stops, blur, noise = float(rng.choice((.25, .45, .8))), float(rng.choice((0, .012, .03))), float(rng.choice((0, .006, .015)))
    if blur:
        cover = cv2.GaussianBlur(cover, (0, 0), blur * radius)
    grain = rng.normal(0, noise, base.shape).astype(np.float32) if noise else 0
    clean = to_u16(base + grain)
    photo = to_u16(linear_to_srgb(srgb_to_linear(base) * np.exp2(-stops * cover[..., None] * np.float32((.22, 1., .85)))) + grain)
    done, half = cleared(photo, eye), cleared(photo, eye, .5)
    c, p, d, half = (as_float(v) for v in (clean, photo, done, half))
    over = (cover > .25) & (on > .5)
    if np.count_nonzero(over) < 20:
        return None
    lost = (c - p)[..., 1][over]
    left = lambda v: float(((c - v)[..., 1][over] * lost).sum() / (lost * lost).sum())   # noqa: E731
    shade = lambda v: cv2.GaussianBlur(v @ LUMA, (0, 0), .18 * radius)[on > .5] * 255      # noqa: E731
    outside = cv2.dilate(np.float32(on > 0), eye_veins._disc(.14 * radius)) <= 0
    found = np.abs(d - p).max(axis=-1)[over] > .25 * np.abs(c - p).max(axis=-1)[over]
    return dict(radius=radius, stops=stops, blur=blur, noise=noise, removed=1 - left(d), half=1 - left(half),
                found=float((found * lost ** 2).sum() / (lost ** 2).sum()),
                there=float(((c - d)[..., 1][over] * lost * found).sum() / max(1e-9, (lost * lost * found).sum())),
                shade=float(np.abs(shade(d) - shade(c)).mean()), most=float(np.abs(shade(d) - shade(c)).max()),
                before=float(np.abs(shade(p) - shade(c)).mean()), outside=int((np.abs(d - p).max(axis=-1)[outside] > 0).sum()))


def truth(paths, eyes=80):
    rng, rows = np.random.default_rng(33), []
    for path in rng.permutation(paths):
        for crop, eye, radius in eyes_of(path)[2]:
            if radius >= 1.4 * eye_veins.LEAST:
                row = one_truth(crop, eye, radius, rng)
                if row is not None:
                    rows.append({'photo': path, **row})
        if len(rows) >= eyes:
            break
    Path('veins_truth.json').write_text(json.dumps(rows))

    def tell(name, chosen):
        a = {key: np.array([row[key] for row in chosen]) for key in rows[0] if key != 'photo'}
        if len(chosen):
            print(f'{name:28}{len(chosen):4} eyes  removed {a["removed"].mean():.2f} (median {np.median(a["removed"]):.2f}), at 50 '
                  f'{a["half"].mean():.2f}; found {a["found"].mean():.2f}, there {1 - (a["there"] * a["found"]).sum() / max(1e-9, a["found"].sum()):.2f}; '
                  f'shading off by {a["shade"].mean():.2f} levels (most {a["most"].max():.1f}, before {a["before"].mean():.2f}); '
                  f'outside {a["outside"].sum()} px')
    tell('all', rows)
    clear = [row for row in rows if row['radius'] >= 40 and row['blur'] < .02 and row['noise'] < .01]
    tell('iris over 40 px, in focus', clear)
    for low, high in ((0, 30), (30, 60), (60, 100), (100, 999)):
        tell(f'iris {low} to {high} px', [row for row in rows if low <= row['radius'] < high])
    for key in ('stops', 'blur', 'noise'):
        for value in sorted({row[key] for row in rows}):
            tell(f'{key} {value}', [row for row in rows if row[key] == value])


def real(paths):
    count = np.zeros(6, int)            # photos, eyes, eyes large enough, eyes changed, pixels by more than 4, photos with any
    for path in paths:
        eyes = eyes_of(path)[2]
        pixels = 0
        for crop, eye, radius in eyes:
            moved = np.abs(as_float(cleared(crop, eye)) - as_float(crop)).max(axis=-1) * 255
            here = int((moved > 4).sum())
            pixels += here
            count += (0, 1, radius >= eye_veins.LEAST, here > 0, here, 0)
            if here:
                print(f'{path}: iris {radius:.0f} px, {here} pixels by more than 4 of 255, most {moved.max():.0f}')
        count += (1, 0, 0, 0, 0, pixels > 0)
    print('photos {}, eyes {}, of them large enough {}, changed {}, pixels {}, photos changed {}'.format(*count))


def sizes(paths):
    """The preview (1560 px) with the step against the export reduced to that size."""
    for path in paths:
        image, analysis, eyes = eyes_of(path)
        small = resize_photo(image, WORK)
        edit = retouch.Retouch(eye_veins=1.)
        full = retouch.render_retouch(image, edit, (), analysis)
        again = retouch.render_retouch(image.copy(), edit, (), retouch.Analysis(analysis.faces, None))
        shown, meant = retouch.render_retouch(small, edit, (), analysis), resize_photo(full, WORK)
        off = np.abs(as_float(shown) - as_float(meant)).max(axis=-1) * 255
        gone = np.abs(as_float(meant) - as_float(small)).max(axis=-1) * 255
        print(f'{path}: iris {[round(e[2]) for e in eyes]} px, in the preview {[round(e[2] * small.shape[1] / image.shape[1]) for e in eyes]}; '
              f'export twice {"the same" if np.array_equal(full, again) else "NOT THE SAME"}; reduced export changes {(gone > 4).sum()} '
              f'preview pixels by more than 4, the preview is off there by {off[gone > 4].mean() if (gone > 4).any() else 0:.1f}, '
              f'{(off > 4).sum()} pixels by more than 4')


def times(path, megapixels):
    source = load_photo(path).image
    h, w = source.shape[:2]
    for value in megapixels:
        scale = (value * 1e6 / (h * w)) ** .5
        image = cv2.resize(source, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
        analysis = faces_only(image)
        for name, edit in (('眼白血絲 alone', dict(eye_veins=1.)), ('again (kept)', dict(eye_veins=.6)), ('淡眼白紅 alone', dict(eye_white=1.)),
                           ('both', dict(eye_white=1., eye_veins=1.))):
            if name == 'both':
                analysis.found.pop('vessels', None)
            before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            start = perf_counter()
            retouch.render_retouch(image, retouch.Retouch(**edit), (), analysis)
            print(f'{value:.0f} MP {name}: {perf_counter() - start:.2f} s, peak {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.0f} MB '
                  f'(before {before / 1024:.0f})')


if __name__ == '__main__':
    command, options = sys.argv[1], sys.argv[2:]
    if command == 'truth':
        eyes = int(options.pop(options.index('--eyes') + 1)) if '--eyes' in options else 80
        truth([option for option in options if option != '--eyes'], eyes)
    elif command == 'time':
        times(options[0], list(map(float, options[1:])))
    else:
        {'real': real, 'sizes': sizes}[command](options)
