"""Do stored edits of an earlier tree keep their record and every pixel in a later one?

    python former_edits.py make <tree> <records.json> <count> <photo...>   with the earlier tree: random edits, stored by it
    python former_edits.py write <tree> <out.json> <records.json>          once with each tree
    python former_edits.py compare <a.json> <b.json>

What part 2 of the portrait work touches: masks (drawn, AI, combined, with several components), reference matches (a scene, the whole
palette, a LUT; with and without the content guard), both methods of the retouching; since 3.2 every third with AI 降噪. For each record: the bytes a tree writes for what it
read, the name of the thumbnail, the settled preview, a drag frame, and the file. One process per tree: the module names are the same.
"""
from hashlib import sha256
import base64
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


def use(tree):
    sys.path.insert(0, str(Path(tree).resolve()))
    import tone_relay
    assert Path(tone_relay.__file__).resolve().is_relative_to(Path(tree).resolve()), tone_relay.__file__


def digest(image):
    return sha256(str(image.dtype).encode() + str(image.shape).encode() + image.tobytes()).hexdigest()[:20]


def make(tree, target, count, photos):
    use(tree)
    import numpy as np
    from tone_relay.ai_masks import resolve_ai_mattes
    from tone_relay.color import Color, GradeWheel, fit_match
    from tone_relay.content_guard import ContentGuard
    from tone_relay.edit_state import EditSettings, encode_state
    from tone_relay.imaging import AI_MASK_LABELS, LightMask, MaskPart, Optics, load_photo
    from tone_relay.retouch import Retouch, Stroke
    random, noise = np.random.default_rng(3103), np.random.default_rng(3104)
    frames = {path: load_photo(path, 1560).image for path in photos}

    def works(kind):
        """Some selections need a model that is fetched on request."""
        try:
            resolve_ai_mattes(frames[photos[0]][::4, ::4].copy(), (LightMask(kind, (0., 0.), (1., 1.)),), require_active=True, gpu=False)
        except (ValueError, OSError):
            return False
        return True

    def number(low, high):
        return round(float(random.uniform(low, high)), 3)

    def point():
        return number(.1, .9), number(.1, .9)

    def some(names, low=-1., high=1.):
        return {name: number(low, high) for name in names if random.random() < .5}

    kinds = ['linear', 'radial', 'brush', *(kind for kind in AI_MASK_LABELS if works(kind))]
    print('masks:', *kinds)
    strokes = ((.08, False, ((.2, .3), (.6, .5))), (.03, True, ((.4, .4), (.5, .45))))

    def mask():
        kind = str(random.choice(kinds))
        parts = tuple(MaskPart(kind=str(random.choice(kinds[:2] + ['subject', 'person', 'sky'])), mode=str(random.choice(['add', 'subtract', 'intersect'])),
                               start=point(), end=point(), feather=number(0, 1), inverted=bool(random.random() < .3))
                      for _ in range(int(random.integers(0, 3))))
        return LightMask(kind, point(), point(), exposure=number(-1.5, 1.5), feather=number(0, 1), inverted=bool(random.random() < .3),
                         strokes=strokes if kind == 'brush' else (), parts=parts,
                         **some(('contrast', 'highlights', 'shadows', 'saturation', 'temperature', 'tint')))

    records = []
    for index in range(count):
        photo = photos[index % len(photos)]
        settings = {}
        if random.random() < .75:
            settings['optics'] = Optics(masks=tuple(mask() for _ in range(int(random.integers(1, 4)))),
                                        **some(('texture', 'clarity', 'vignette', 'dehaze'), -.6, .6), **some(('glow', 'grain'), 0., .5))
        if random.random() < .7:
            reference = frames[photos[int(random.integers(len(photos)))]]
            mode = str(random.choice(['scene', 'distribution']))
            settings.update(match=fit_match(frames[photo], reference, mode), fitted_mode=mode, match_mode=mode,
                            tone=int(random.integers(20, 101)), chroma=int(random.integers(20, 101)), skin=int(random.integers(0, 101)))
            if random.random() < .5:
                settings['match_guard'] = ContentGuard(strength=number(.3, 1), hair=number(0, 1), clothes=number(0, 1))
        if random.random() < .5:
            settings['grade'] = Color(**some(('exposure', 'contrast', 'highlights', 'shadows', 'saturation'), -.5, .5),
                                      wheels=tuple(GradeWheel(number(0, 360), number(0, .6), number(-.3, .3)) for _ in range(4)))
        if random.random() < .5:
            method = {'method': int(random.integers(1, 3))} if hasattr(Retouch(), 'method') else {}     # (3.0.1 has the first only)
            settings['portrait'] = Retouch(**method, **some(('smooth', 'redness', 'acne', 'shine', 'eye_light', 'eye_white', 'eye_detail',
                                                           'teeth_white', 'lips'), 0., 1.))
        if random.random() < .3:
            settings['strokes'] = (Stroke('heal', (point(), point()), .012, .9),)
        if index % 3 == 2:                          # (3.2: with the noise reduction, denoise_order.py)
            settings['optics'] = replace(settings.get('optics', Optics()), denoise=round(float(noise.uniform(.1, 1)), 3),
                                         denoise_detail=round(float(noise.uniform(0, 1)), 3))
        records.append({'photo': str(Path(photo).resolve()), 'record': base64.b64encode(encode_state(EditSettings(**settings))).decode()})
    Path(target).write_text(json.dumps(records))
    print(len(records), 'records')


def write(tree, target, records):
    use(tree)
    from tone_relay import content_guard        # noqa: F401 - a tree without it is too old for these records
    from tone_relay.color import build_cube
    from tone_relay.edit_state import decode_state, encode_state, look_digest
    from tone_relay.exports import Formats, export_photo
    from tone_relay.imaging import load_photo
    from tone_relay.preview import PreviewRenderer
    from tone_relay.retouch import analyze, has_retouch
    import tifffile
    target, done = Path(target), {}
    if target.is_file():
        done = json.loads(target.read_text())
    kept = {}
    for index, item in enumerate(json.loads(Path(records).read_text())):
        if str(index) in done:
            continue
        began, path = time.time(), item['photo']
        if path not in kept:
            kept = {path: (photo := load_photo(path, 1560), analyze(photo.image))}
        photo, analysis = kept[path]
        state = decode_state(base64.b64decode(item['record']))
        found = {'record': sha256(encode_state(state)).hexdigest()[:20], 'name': look_digest(state)}
        colour = state.match, state.tone / 100, state.chroma / 100, state.skin / 100, state.grade, state.match_guard
        by = analysis if has_retouch(state.portrait, state.strokes) else None
        for view, live in (('preview', False), ('drag', True)):
            found[view] = digest(PreviewRenderer(live=live, scopes=False, gpu=False).render(
                photo.image, colour, state.optics, state.portrait, state.strokes, by, state.film, frame_shape=photo.size[::-1])[0])
        cube = build_cube(state.match, *colour[1:4], state.grade, film=state.film)
        with TemporaryDirectory() as folder:
            made = export_photo(path, folder, 'out', Formats(tiff=True), cube, state.optics, state.portrait, state.strokes, by, state=state)
            found['file'] = digest(tifffile.imread(next(file for file in made if Path(file).suffix.lower().startswith('.tif'))))
        done[str(index)] = found
        target.write_text(json.dumps(done, indent=1))
        print(index, Path(path).name, f'{time.time() - began:.1f} s', flush=True)


def compare(first, second):
    """(3.0.1 does not write by what version a record was made: against it `record` differs, and only that.)"""
    a, b = (json.loads(Path(path).read_text()) for path in (first, second))
    shared = [key for key in a if key in b]
    other = [(key, view) for key in shared for view in a[key] if a[key][view] != b[key][view]]
    print(f'{len(shared)} records, {sum(len(a[key]) for key in shared)} readings and pictures; {len(other)} differ')
    for item in other[:40]:
        print('  ', *item)
    return 1 if other or not shared else 0


if __name__ == '__main__':
    if sys.argv[1] == 'make':
        make(sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5:])
    elif sys.argv[1] == 'write':
        write(*sys.argv[2:5])
    else:
        sys.exit(compare(*sys.argv[2:4]))
