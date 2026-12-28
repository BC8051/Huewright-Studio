"""AI stray hair measured on photos with true mattes: 3.0.1 (method 1), the Portrait V2 detector, method 2.

    python benchmarks/portrait_cosplay/hair.py marks  FOLDER [FOLDER ...] [--names LIST.json:KEY] [--out RESULT.json]
    python benchmarks/portrait_cosplay/hair.py agree  FOLDER ...      preview = full size = export, protection, turned
    python benchmarks/portrait_cosplay/hair.py speed  PHOTO ...       time and memory at 24 and 40 MP (enlarged)

A folder holds NNN.jpg and its alpha NNN_a.png (255 = person). `--names` takes the part of a list like
{"dev": ["folder/NNN", ...]}. No photo belongs into the repository.

Certain background: further than 1 % of the long side from every pixel with alpha > 0. A changed pixel there is a
mistake (or hair the matte does not have: look at it). True strands: thin parts of the alpha (gone after an opening
of .32 % of the long side) outside the person's solid body, nearer to its hair than to its skin and clothes, and
visible: 14 of 255 or more off the background. `cleared` is the share of their contrast the step takes away.
"""
import argparse
import json
from pathlib import Path
import resource
import sys
import time

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tone_relay.flyaway_repair import repair_flyaways                                   # noqa: E402
from tone_relay.flyaways import detect_flyaways                                         # noqa: E402
from tone_relay.imaging import resize_photo                                             # noqa: E402
from tone_relay.portrait_segments import PortraitSegments                               # noqa: E402
from tone_relay.retouch import Analysis, Retouch, analyze, plan_hair, render_retouch     # noqa: E402
from tone_relay.stray_hair import NAME, SIDE                                            # noqa: E402

PREVIEW = 1560


def disc(radius):
    side = 2 * max(1, int(round(radius))) + 1
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (side, side))


def far_from(mask):
    return cv2.distanceTransform((~mask).astype(np.uint8), cv2.DIST_L2, 5)


def load(path):
    photo = cv2.cvtColor(cv2.imread(str(path)), cv2.COLOR_BGR2RGB).astype(np.uint16) * 257
    alpha = path.with_name(path.stem + '_a.png')
    return photo, cv2.imread(str(alpha), 0) if alpha.exists() else None


def background_of(photo, alpha):
    """The photo without the person, from the pixels with alpha 0 around each place."""
    height, width = alpha.shape
    side, known = max(alpha.shape), (alpha == 0).astype(np.float32)
    out, have = np.zeros_like(photo), np.zeros(alpha.shape, np.float32)
    for sigma in (.004 * side, .01 * side, .03 * side, .1 * side):
        k = max(1, int(sigma // 4))

        def blur(plane):
            small = cv2.resize(plane, (width // k, height // k), interpolation=cv2.INTER_AREA)
            return cv2.resize(cv2.GaussianBlur(small, (0, 0), sigma / k), (width, height))
        weight = blur(known)
        share = np.clip((weight - .05) / .2, 0, 1) * (1 - have)
        out += blur(photo * known[..., None]) * (share / np.maximum(weight, 1e-4))[..., None]
        have += share
    return out + photo * (1 - have)[..., None]


def truth(photo, alpha, segments):
    height, width = alpha.shape
    side, a = max(alpha.shape), alpha.astype(np.float32) / 255
    at = lambda layer: cv2.resize(layer, (width, height))                               # noqa: E731
    hair = (at(segments.hair) > .5) & (a > .5)
    rest = (np.maximum(at(segments.skin), at(segments.protected)) > .5) & (a > .5)
    beside_hair = np.zeros(alpha.shape, bool)
    if hair.any():
        to_hair = far_from(hair)
        beside_hair = (to_hair < .08 * side) & (to_hair < (far_from(rest) if rest.any() else np.inf))
    thin = a - cv2.morphologyEx(a, cv2.MORPH_OPEN, disc(.0032 * side))
    body = cv2.morphologyEx((a > .5).astype(np.uint8), cv2.MORPH_OPEN, disc(.006 * side))
    eight = (photo / 257.).astype(np.float32)
    contrast = eight - background_of(eight, alpha)
    strands = (thin > .12) & (a > .12) & (cv2.dilate(body, disc(2)) == 0)
    strands &= beside_hair & (np.abs(contrast).max(-1) > 14)
    return {'background': far_from(alpha > 0) > .01 * side if alpha.any() else np.ones(alpha.shape, bool),
            'solid': cv2.erode((a > .95).astype(np.uint8), disc(.003 * side)) > 0, 'strands': strands,
            'contrast': contrast[strands]}


def former(photo, analysis, amount, neural):
    plan = detect_flyaways(photo, analysis.segments, amount, analysis.person)
    done = photo.copy()
    repair_flyaways(done, plan, amount, neural=neural)
    return (np.zeros(photo.shape[:2], np.uint8) if plan is None else plan.preview_mask(photo.shape[:2])), done


def current(photo, analysis, amount, neural=False, **settings):
    cfg = Retouch(flyaway=amount, method=2, **settings)
    plan = plan_hair(photo, analysis, cfg, ())
    mask = np.zeros(photo.shape[:2], np.uint8) if plan is None else plan.preview_mask(photo.shape[:2])
    return mask, render_retouch(photo, cfg, analysis=analysis, hair_plan=plan)


def portrait_v2(photo, analysis, amount, neural=False):
    """The research panel's detector and line removal, given what the main window has instead of its own parser."""
    from tone_relay.portrait_v2 import flyaway, schema
    from tone_relay.portrait_v2.parsing import INDEX
    height, width = photo.shape[:2]
    k = min(1., PREVIEW / max(height, width))
    w, h = round(width * k), round(height * k)
    parts = analysis.segments
    hair, skin, protected, clothes, background = (
        cv2.resize(getattr(parts, name), (w, h)) for name in ('hair', 'skin', 'protected', 'clothes', 'background'))
    parsing = np.full((h, w), INDEX['background'], np.uint8)
    parsing[skin >= .4], parsing[clothes >= .4] = INDEX['face'], INDEX['upper_clothes']
    parsing[protected - clothes >= .4] = INDEX['hat']
    parsing[(hair >= .45) & (hair >= np.maximum.reduce([skin, protected, background]))] = INDEX['hair']
    person = 1 - background
    if analysis.person is not None:
        person = np.maximum(cv2.resize(analysis.person, (w, h)), person)
    unit = .28 * np.sqrt(np.count_nonzero(parsing == INDEX['hair']))
    if len(analysis.faces):
        face = analysis.faces[np.argmax(analysis.faces[:, 2] * analysis.faces[:, 3])]
        eyes = face[4:8].reshape(2, 2) * [w, h]
        unit = max(np.hypot(*(eyes[0] - eyes[1])), .35 * min(face[2] * w, face[3] * h))
    one = schema.Person(id=1, box=np.array((0, 0, w, h), np.float32), score=.9, window=(0, 0, w, h),
                        mask=person.astype(np.float32), keypoints=None, keypoint_scores=None, parsing=parsing,
                        others=np.zeros((h, w), bool), frame=(w, h))
    one.orientation = {'length': unit / .13}
    frame = schema.Photo(size=(width, height), people=[one], quality='balanced', models={})
    frame.scale, frame.work_size = width / w, (w, h)
    mask, done = np.zeros((height, width), np.uint8), photo.copy()
    found = flyaway.detect(one, frame, (photo >> 8).astype(np.uint8), amount) if unit > 8 else None
    if found is not None:
        x, y, part = found.full_mask(frame)
        part = part[:height - y, :width - x]
        mask[y:y + part.shape[0], x:x + part.shape[1]] = part
        patch = flyaway.remove(done, frame, found, soft=False)
        if patch is not None:
            x, y, part = patch
            done[y:y + part.shape[0], x:x + part.shape[1]] = part
    return mask, done


ENGINES = {'3.0.1': former, 'V2': portrait_v2, 'new': current}


def marks(paths, options):
    result = {}
    for path in paths:
        photo, alpha = load(path)
        analysis = analyze(resize_photo(photo, PREVIEW))
        true = truth(photo, alpha, analysis.segments)
        for engine in options.engines.split(','):
            for amount in (1., .5):
                start = time.perf_counter()
                mask, done = ENGINES[engine](photo, analysis, amount, neural=options.neural)
                changed, taken = (done != photo).any(-1), ((photo.astype(np.float32) - done) / 257)[true['strands']]
                result.setdefault(f'{engine} {amount}', {})[f'{path.parent.name}/{path.stem}'] = {
                    'background': int(np.count_nonzero(changed & true['background'])),
                    'solid': int(np.count_nonzero(changed & true['solid'])), 'marked': int(np.count_nonzero(mask)),
                    'strands': int(np.count_nonzero(true['strands'])),
                    'found': int(np.count_nonzero((mask > 0) & true['strands'])),
                    'taken': float((taken * true['contrast']).sum()),
                    'contrast': float((true['contrast'] ** 2).sum()),
                    'seconds': time.perf_counter() - start}
        print(path.parent.name, path.stem, flush=True)
    print(f'{"":10}{"photos with":>12}{"changed on":>12}{"on the":>9}{"marked":>10}{"strands":>9}{"mean per":>9}'
          f'{"cleared":>9}')
    print(f'{"":10}{"mistakes":>12}{"background":>12}{"person":>9}{"":>10}{"found":>9}{"photo":>9}')
    for name, rows in result.items():
        rows = list(rows.values())
        total = lambda key: sum(row[key] for row in rows)                               # noqa: E731
        each = [row['found'] / row['strands'] for row in rows if row['strands'] > 100]
        print(f'{name:10}{sum(row["background"] > 0 for row in rows):>12}{total("background"):>12}{total("solid"):>9}'
              f'{total("marked"):>10}{total("found") / max(1, total("strands")):>9.3f}{np.mean(each):>9.3f}'
              f'{total("taken") / max(1., total("contrast")):>9.3f}')
    return result


def turned(analysis, turn):
    parts = vars(analysis.segments)
    return Analysis(analysis.faces, None, PortraitSegments(**{
        key: None if layer is None else np.ascontiguousarray(turn(layer)) for key, layer in parts.items()}))


def agree(paths, options):
    result = {}
    overlap = lambda a, b: float((a & b).sum() / max(1, (a | b).sum()))                 # noqa: E731
    for path in paths:
        photo, _ = load(path)
        # What an export of a large file sees: the photo at 3.2 times the preview's size.
        k = 3.2 * PREVIEW / max(photo.shape[:2])
        large = cv2.resize(photo, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
        preview = resize_photo(large, PREVIEW)
        shape, analysis = preview.shape[:2], analyze(preview)
        fresh = lambda: Analysis(analysis.faces, analysis.person, analysis.segments)     # noqa: E731
        mask, seen = current(preview, analysis, 1.)
        if not mask.any():
            continue
        on = mask > 0
        full, export = current(large, analysis, 1.)
        row = {'marked': int(on.sum()), 'bytes': analysis.found[NAME][1].nbytes}
        plan = plan_hair(large, analysis, Retouch(flyaway=1.), ())
        row['same marks, one analysis'] = bool((plan.preview_mask(shape) == mask).all())
        reduced = lambda m: cv2.resize(m.astype(np.float32), shape[::-1], interpolation=cv2.INTER_AREA) >= .5     # noqa: E731
        row['full size reduced'] = overlap(reduced(full), on)
        row['own analysis'] = overlap(plan_hair(large, fresh(), Retouch(flyaway=1.), ()).preview_mask(shape) > 0, on)
        off = np.abs(resize_photo(export, PREVIEW)[on].astype(np.float32) - seen[on]).mean() / 257
        usual = np.abs(resize_photo(large, PREVIEW)[on].astype(np.float32) - preview[on]).mean() / 257
        row['picture'] = float(off), float(usual)
        for value in (.5, 1.):
            row[f'protect {value}'] = int(current(preview, analysis, 1., hair_protect=value)[0].sum()) / row['marked']
        for name, turn in (('turned', np.rot90), ('mirrored', np.fliplr)):
            other = current(np.ascontiguousarray(turn(preview)), turned(analysis, turn), 1.)[0] > 0
            row[name] = overlap(other, turn(on))
        old = former(preview, analysis, 1., False)[0] > 0, former(large, analysis, 1., False)[0]
        row['3.0.1 preview/export'] = overlap(reduced(old[1]), old[0])
        result[f'{path.parent.name}/{path.stem}'] = row
        print(path.parent.name, path.stem, row, flush=True)
    for key in next(iter(result.values())):
        values = np.array([np.atleast_1d(row[key])[0] for row in result.values()], float)
        print(f'{key:28} mean {values.mean():.3f}  worst {values.min():.3f} .. {values.max():.3f}')
    return result


def speed(paths, options):
    for path in paths:
        photo, _ = load(path)
        analysis = analyze(resize_photo(photo, PREVIEW))
        for megapixels in (24, 40):
            k = np.sqrt(megapixels * 1e6 / (photo.shape[0] * photo.shape[1]))
            large = cv2.resize(photo, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
            for engine in options.engines.split(','):
                analysis.found.clear()
                before, start = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, time.perf_counter()
                if engine == 'new':
                    render_retouch(large, Retouch(flyaway=1.), analysis=analysis)
                else:
                    ENGINES[engine](large, analysis, 1., neural=options.neural)
                peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                print(f'{path.stem} {megapixels} MP {engine}: {time.perf_counter() - start:.1f} s, '
                      f'peak {before / 1024:.0f} -> {peak / 1024:.0f} MB', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('what', choices=('marks', 'agree', 'speed'))
    parser.add_argument('places', nargs='+', type=Path)
    parser.add_argument('--names')
    parser.add_argument('--engines', default='3.0.1,V2,new')
    parser.add_argument('--neural', action='store_true', help='let 3.0.1 use LaMa (20 to 100 s a photo on two cores)')
    parser.add_argument('--every', type=int, default=1, help='only every n-th photo')
    parser.add_argument('--out', type=Path)
    options = parser.parse_args()
    cv2.setNumThreads(1)
    paths = sorted(p for place in options.places for p in (place.glob('*.jpg') if place.is_dir() else (place,)))
    if options.names:
        listing, key = options.names.rsplit(':', 1)
        wanted = set(json.loads(Path(listing).read_text())[key])
        paths = [p for p in paths if f'{p.parent.name}/{p.stem}' in wanted]
    result = globals()[options.what](paths[::options.every], options)
    if options.out and result:
        options.out.write_text(json.dumps(result, indent=1))
