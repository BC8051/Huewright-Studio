"""Glow of version 2 (tone_relay/glow2.py) against version 1, and version 1 against a released tree, bit for bit.

    python benchmarks/glow2.py lamps                                 # made scenes: coloured lamps, halation, hue, surfaces
    python benchmarks/glow2.py photos FOLDER [NAME ...]              # veil in the dark parts, tint of bright areas
    python benchmarks/glow2.py sizes FOLDER [NAME ...]               # the preview against the file, and the 100 % view
    python benchmarks/glow2.py speed PHOTO                           # frames of a drag, and a full-size render

    PYTHONPATH=OLD_TREE  python benchmarks/glow2.py make RECORDS N SEED              # edits as the old tree writes them
    PYTHONPATH=TREE      python benchmarks/glow2.py draw RECORDS FOLDER LOG [STORE]  # in each tree, a process of its own
    python benchmarks/glow2.py compare OLD_LOG NEW_LOG

`draw` writes the SHA-256 of every picture (settled preview, drag at 520 px and at full size, thumbnail; for every sixth
record also the 100 % view, a part of it, and an exported TIFF), of the record written again, and the thumbnail's name.
STORE: a model store with the depth model, for lamps that need it.
"""
import ast
from collections import Counter
from dataclasses import fields, replace
import hashlib
import json
from pathlib import Path
import pickle
import random
import sys
import tempfile
from time import perf_counter

import cv2
import numpy as np

from tone_relay import film as films
from tone_relay.color import Color, build_cube, srgb_to_linear
from tone_relay.imaging import LightMask, Optics, load_photo, render_color, resize_photo

LUMA = np.array([.2126, .7152, .0722], np.float32)
PLAIN = build_cube(None, 1., 1., 0., Color())
EFFECTS = {'glow': Optics(glow=1.), 'bloom': Optics(bloom=1.), 'black mist': Optics(diffusion_amount=1.),
           'halation': Optics(halation=1.)}
LAMPS = dict(white=(1, 1, 1), warm=(1, .86, .62), red=(1, 0, 0), green=(0, 1, 0), blue=(0, 0, 1), magenta=(1, 0, 1),
             orange=(1, .45, .05))
SURFACES = {'light skin': (.92, .75, .65), 'skin in warm light': (.95, .72, .55), 'dark skin': (.55, .38, .29),
            'red dress .60': (.60, .06, .08), 'red dress .80': (.80, .08, .10), 'sky': (.45, .65, .90), 'deep sky': (.20, .42, .80)}


def film(key):
    return films.Film.for_preset(films.BUILTINS[key])


def draw(image, optics, model, look=None, **options):
    cube = PLAIN
    if look is not None:
        cube, optics = build_cube(None, 1., 1., 0., Color(), film=look), look.apply_optics(optics)
    return render_color(image, cube, replace(optics, glow_model=model, grain=0.), use_gpu=False, depth=None, ai_mattes={}, **options)


def light(image):
    return srgb_to_linear(image.astype(np.float32) / 65535)


def room(colour, radius, back=.02, value=1., shape=(1040, 1560)):
    h, w = shape
    disc = np.zeros((h * 2, w * 2), np.uint8)
    cv2.circle(disc, (w, h), radius * 2, 255, -1, cv2.LINE_AA)
    disc = cv2.resize(disc, (w, h), interpolation=cv2.INTER_AREA)[..., None] / 255.
    return np.rint((back * (1 - disc) + np.multiply(colour, value) * disc) * 65535).astype(np.uint16)


def lamps():
    def beside(image, optics, model, radius):
        return (light(draw(image, optics, model)) - light(image))[518:523, 780 + radius + 8:780 + radius + 12].mean((0, 1)) * 1000

    def row(values):
        return ' '.join(f'{value:6.1f}' for value in values)
    print('light added 8 px beside a lamp of radius 30 and 8 (picture 1560 x 1040), linear x 1000, red green blue: version 1 | 2')
    for effect, optics in EFFECTS.items():
        for name, colour in LAMPS.items():
            print(f'{effect:10s} {name:8s}', '   '.join(' | '.join(row(beside(room(colour, r), optics, m, r)) for m in (1, 2)) for r in (30, 8)))
    print('halation beside a white lamp by distance (light added x 1000, green / red), and by the code value of the surroundings')
    for back in (.02, .1, .25, .5, .75):
        for model in (1, 2):
            image = room((1, 1, 1), 60, back)
            added = (light(draw(image, EFFECTS['halation'], model)) - light(image))[520, 840:]
            print(f'around {back:.2f} version {model}:', '  '.join(
                f'{p} px {added[p, 0] * 1000:4.0f} {added[p, 1] / max(added[p, 0], 1e-6):.2f}' for p in (3, 8, 16, 32, 64)))
    print('middle of a large area under halation (8 bit)')
    for value in (1., .95, .9, .8):
        print(value, *(np.round(draw(room((1, 1, 1), 330, .3, value), EFFECTS['halation'], m)[520, 780] / 257, 1) for m in (1, 2)))

    def hue(rgb):
        low, middle, high = np.sort(rgb)
        return (middle - low) / (high - low) * 60
    print('hue inside a lamp under bloom, degrees from its primary: photo, version 1, version 2')
    for name, colour in dict(orange=(1, .45, .05), amber=(1, .65, .1), yellow=(1, .85, .1), cyan=(.1, .9, 1)).items():
        image = room(colour, 60)
        print(f'{name:8s}', *(f'{hue(light(x)[520, 780]):.1f}' for x in (image, *(draw(image, EFFECTS["bloom"], m) for m in (1, 2)))))
    print('luminance added 12 px beside a surface of 500 x 700 in a room of .35 (x 1000): version 1 | 2')
    for name, colour in SURFACES.items():
        image = np.full((1040, 1560, 3), .35, np.float32)
        image[170:870, 530:1030] = colour
        image = np.rint(cv2.GaussianBlur(image, (0, 0), 1.2) * 65535).astype(np.uint16)
        print(f'{name:20s}', '   '.join(effect + ' ' + ' | '.join(f'{((light(draw(image, optics, m)) - light(image)) @ LUMA)[520, 1042] * 1000:5.1f}'
                                                                 for m in (1, 2)) for effect, optics in EFFECTS.items()))


def chosen(folder, names):
    return [path for path in sorted(Path(folder).glob('*.jpg')) if not names or path.stem in names]


def photos(folder, *names):
    print('5th percentile of the luminance, its mean, and red minus green where it is above 225 (all 0 to 255): the photo; changed by version 1; by 2')
    for effect, optics in (*EFFECTS.items(), ('CineStill', Optics())):
        look = film('cinestill800t') if effect == 'CineStill' else None
        for path in chosen(folder, names):
            image = load_photo(path, 1560).image
            base = draw(image, Optics(), 1, look and replace(look, halation=0.)).astype(np.float32) / 257

            def values(pixels, bright=(base @ LUMA) > 225):
                luma = pixels @ LUMA
                return np.array([np.percentile(luma, 5), luma.mean(), (pixels[..., 0] - pixels[..., 1])[bright].mean() if bright.sum() > 500 else 0.])
            first = values(base)
            changes = [values(draw(image, optics, m, look).astype(np.float32) / 257) - first for m in (1, 2)]
            print(f'{effect:10s} {path.stem:14s}', '  |  '.join(' '.join(f'{v:6.1f}' for v in row) for row in (first, *changes)), flush=True)


def sizes(folder, *names):
    print('the preview (1560 px) against the full-size render made smaller, in steps of 255: mean, 99th percentile; and the largest '
          'difference of a part of the full-size view from the whole, in steps of 65535')
    for path in chosen(folder, names):
        full, small = load_photo(path).image, load_photo(path, 1560).image
        for effect, optics in EFFECTS.items():
            line = []
            for model in (1, 2):
                file = draw(full, optics, model)
                off = np.abs(cv2.resize(file.astype(np.float32) / 257, small.shape[1::-1], interpolation=cv2.INTER_AREA)
                             - draw(small, optics, model).astype(np.float32) / 257)
                y, x = full.shape[0] // 3, full.shape[1] // 3
                part = draw(full, optics, model, region=(x, y, x + 700, y + 500), maps_source=resize_photo(full, 1100))
                line.append(f'{off.mean():.3f} {np.percentile(off, 99):.2f} {np.abs(part.astype(int) - file[y:y + 500, x:x + 700]).max()}')
            print(f'{path.stem:14s} {effect:10s} version 1: {line[0]}   version 2: {line[1]}', flush=True)


def speed(path):
    full, small = load_photo(path).image, load_photo(path, 1560).image
    h, w = full.shape[:2]
    region = dict(region=(w // 4, h // 4, w // 4 + 1200, h // 4 + 800), maps_source=resize_photo(full, 1100))
    everything = Optics(glow=1., halation=1., bloom=1., diffusion_amount=1.)
    print('ms per frame, median of 9 (whole file: of 3), version 1 and 2 in turn')
    for effect, optics in (*EFFECTS.items(), ('all four', everything)):
        for name, image, times, options in (('drag, 1560 px', small, 9, {}), ('drag, part of the file', full, 9, region), ('whole file', full, 3, {})):
            taken = {1: [], 2: []}
            for _ in range(times + 1):
                for model in (1, 2):
                    began = perf_counter()
                    draw(image, optics, model, **options)
                    taken[model].append((perf_counter() - began) * 1000)
            first, second = (float(np.median(taken[model][1:])) for model in (1, 2))
            print(f'{effect:10s} {name:22s} {first:7.0f} {second:7.0f}   x {second / first:.2f}', flush=True)


def make(target, count, seed):
    from tone_relay.edit_state import EditSettings, encode_state
    from tone_relay.relight import SHAFT_PRESETS, STUDIO_LIGHT_KINDS, StudioLight
    r, records = random.Random(int(seed)), []
    lamps_2 = 'light_model' in {item.name for item in fields(Optics)}
    for n in range(int(count)):
        optics = dict(
            glow=r.choice((0, 0, .35, 1.)), halation=r.choice((0, 0, .5, 1.)), radius=r.random(), threshold=r.uniform(.1, .9),
            bloom=r.choice((0, 0, .6, 1.)), bloom_threshold=r.uniform(.01, .95), bloom_knee=r.random(), bloom_radius=r.random(),
            diffusion_amount=r.choice((0, .3, .8)), diffusion_mode=('orton', 'black_mist', 'glimmer')[n % 3], diffusion_radius=r.random(),
            diffusion_scope='subject' if n % 9 == 4 else '', vignette=r.choice((0, .3)), grain=r.choice((0, .2)),
            clarity=r.choice((0, 0, .3)), dehaze=r.choice((0, 0, .2)), texture=r.choice((0, 0, .3)))
        if n % 5 == 1:
            optics['masks'] = (LightMask('linear', (.2, .2), (.8, .7), exposure=.8),
                               LightMask('radial', (.4, .4), (.7, .6), exposure=-.5, saturation=.4))
        if n % 5 == 3:
            optics['studio_lights'] = tuple(StudioLight(
                kind=r.choice(STUDIO_LIGHT_KINDS), x=r.random(), y=r.random(), azimuth=r.randrange(360), tilt=r.randrange(76),
                strength=r.uniform(.4, 1), color=(1., r.random(), r.random()), use_depth=r.random() < .5) for _ in range(r.choice((1, 2))))
            if lamps_2 and n % 2:
                optics.update(light_model=2, light_ambient=r.random() * .5)
        if n % 11 == 7:
            optics['light_shafts'] = r.choice(SHAFT_PRESETS)[1]
        look = films.Film()
        if n % 4 == 2:
            look = film(r.choice(('cinestill800t', 'vision500t', 'portra400', 'trix400')))
            if n % 8 == 2:
                look = replace(look, halation=r.random(), amount=r.choice((1., .6)))
        grade = Color(exposure=r.choice((0., .3, -.4)), saturation=r.choice((0., .3)))
        records.append((n, encode_state(EditSettings(optics=Optics(**optics), grade=grade, film=look)), n % 6 == 5))
    Path(target).write_bytes(pickle.dumps(records))
    print(len(records), 'records', 'with lamps of both versions' if lamps_2 else 'with lamps of version 1')


def draw_records(source, folder, log, store=None):
    import tifffile

    from tone_relay import look_thumbnail, model_store
    from tone_relay.edit_state import decode_state, encode_state, look_digest
    from tone_relay.exports import Formats, export_photo
    from tone_relay.preview import PreviewRenderer
    if store:
        model_store.configure_store(store)

    def name(array):
        return hashlib.sha256(np.ascontiguousarray(array).tobytes()).hexdigest()[:20]
    with tempfile.TemporaryDirectory() as work, open(log, 'w') as out:
        frames = []
        for path in chosen(folder, ()):
            copy = Path(work) / f'{path.stem}.png'
            cv2.imwrite(str(copy), resize_photo(load_photo(path).image, 2100)[..., ::-1])
            frames.append((copy, load_photo(copy, 900).image))
        for n, blob, whole in pickle.loads(Path(source).read_bytes()):
            state = decode_state(blob)
            path, image = frames[(n + n // 6) % len(frames)]
            colour, rest = (None, .65, .85, .4, state.grade, None), (state.portrait, (), None, state.film)
            settled, live = PreviewRenderer(scopes=False, gpu=False), PreviewRenderer(live=True, gpu=False)
            pixels, *_, mattes = settled.render(image, colour, state.optics, *rest)
            row = dict(record=name(np.frombuffer(encode_state(state), np.uint8)), thumbnail_name=look_digest(state), settled=name(pixels),
                       drag_520=name(live.render(image, colour, state.optics, *rest, cached_ai=mattes)[0]),
                       drag=name(live.render(image, colour, state.optics, *rest, cached_ai=mattes, base=settled.base)[0]))
            if look_thumbnail.plan(state)[0] is not None:
                row['thumbnail'] = name(look_thumbnail.render(path, state))
            if whole:
                full, detail = load_photo(path).image, PreviewRenderer(scopes=False, gpu=False)
                options = dict(light_frame=lambda: image) if hasattr(state.optics, 'light_model') else {}
                pixels, *_, mattes = detail.render(full, colour, state.optics, *rest, origin=image, **options)
                h, w = full.shape[:2]
                part = live.render(full, colour, state.optics, *rest, cached_ai=mattes, base=detail.base,
                                   region=(w // 4, h // 4, w // 4 + 600, h // 4 + 400))[0]
                cube = build_cube(None, .65, .85, .4, state.grade, film=state.film)
                with tempfile.TemporaryDirectory() as target:
                    file, = export_photo(path, target, 'x', Formats(tiff=True), cube, state.optics, state=state)
                    row.update(view_100=name(pixels), part_100=name(part), export=name(tifffile.imread(file)))
            print(n, json.dumps(row), file=out, flush=True)


def compare(first, second):
    def read(path):
        return {int(line.split(' ', 1)[0]): ast.literal_eval(line.split(' ', 1)[1]) for line in open(path)}
    a, b = read(first), read(second)
    seen, off = Counter(), Counter()
    for n in a.keys() & b.keys():
        for key, value in a[n].items():
            seen[key] += 1
            if b[n].get(key) != value:
                off[key] += 1
                print('different', n, key)
    print(len(a.keys() & b.keys()), 'records of', len(a), 'and', len(b), dict(seen),
          'pictures', sum(count for key, count in seen.items() if key not in ('record', 'thumbnail_name')), 'different', dict(off))


if __name__ == '__main__':
    commands = dict(lamps=lamps, photos=photos, sizes=sizes, speed=speed, make=make, draw=draw_records, compare=compare)
    if len(sys.argv) < 2 or sys.argv[1] not in commands:
        sys.exit(__doc__)
    commands[sys.argv[1]](*sys.argv[2:])
