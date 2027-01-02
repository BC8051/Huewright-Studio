"""What 3.3 added to masks, in random combinations with everything else: is a photo one picture everywhere?

    PYTHONPATH=. python benchmarks/integration33/one33.py <count> <seed> <out.json> <model store> <photo...>

Each: settings drawn at random as `benchmarks/integration32/one_picture.py` draws them (crop, turns, mirror, straighten,
perspective, lens modes and looks of a RAW, retouch, sky, effects, film …), and 1 to 3 masks of 3.3: named, hidden, with 總量,
白色, 黑色, 色相, turned round as a whole, numbered; of a person found on the photo (whole or parts), of a colour taken from the
photo, of an object (a box or a stroke; with MobileSAM in the model store), as the mask and as components. Every third is the
settings of the one before pasted onto this photo (the places stay: another person, thing and colour may be there).

Compared to the last bit: the 100 % view, the file as the window writes it, the file of a photo nobody opened (the batch), the
same through a virtual copy; the photo with its hidden masks against the photo without them (they must do nothing anywhere);
stored and read again, the settings must draw the same. The settled preview against the file made smaller is told in numbers.
The models are those of the store: the scene model as it is, BiRefNet Lite and MobileSAM when they are there."""
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests'), str(ROOT / 'benchmarks' / 'integration32')]

import cv2                          # noqa: E402
import numpy as np                  # noqa: E402
import tifffile                     # noqa: E402

import old_edits                    # noqa: E402
import one_picture as one           # noqa: E402
from test_sky32 import new_sky      # noqa: E402
from tone_relay import colour_range, copy_settings, model_store, object_select, people_select, scene_effects, sky_store     # noqa: E402
from tone_relay.batch import as_edited, process_batch                       # noqa: E402
from tone_relay.color_gpu import accelerator                                # noqa: E402
from tone_relay.edit_state import decode_state, encode_state, feature_levels    # noqa: E402
from tone_relay.exports import Formats, Target, export_targets              # noqa: E402
from tone_relay.imaging import LightMask, MaskPart, load_photo              # noqa: E402
from tone_relay.look_thumbnail import shown                                 # noqa: E402
from tone_relay.photo_copies import file_of, path_of                        # noqa: E402
from tone_relay.preview import PreviewRenderer                              # noqa: E402
from tone_relay.retouch import analyze, analyze_pose                        # noqa: E402


def masks_for(frame, persons, random, about):
    number = lambda low, high: round(float(random.uniform(low, high)), 3)       # noqa: E731
    choose = lambda values: values[int(random.integers(len(values)))]           # noqa: E731
    chance = lambda share: random.random() < share                              # noqa: E731
    point = lambda: (number(.1, .9), number(.1, .9))                            # noqa: E731

    def kind(shapes=True):
        options = ['colour', 'colour', 'subject', 'sky', 'person'] + (['linear', 'radial', 'brush'] if shapes else []) + (['object', 'object'] if object_select.available() else [])
        options += ['one', 'one', 'one'] if persons else []
        what = choose(options)
        about.append(what)
        if what == 'one':
            person = choose(persons)
            parts = [part for part in person.parts if chance(.35)] if chance(.6) else ()
            return people_select.kind_of(person.place, parts or ('whole',))
        if what == 'colour':
            return colour_range.kind_of(colour_range.sample(frame, point()), number(.1, .7))
        if what == 'object':
            a = point()
            return object_select.box_kind(a, (a[0] + number(.1, .4), a[1] + number(.1, .4))) if chance(.5) else object_select.stroke_kind([a, (a[0] + .05, a[1] + .03)])
        return what
    strokes = ((.08, False, (point(), point())), (.03, True, (point(), point())))
    masks = []
    for _ in range(int(random.integers(1, 4))):
        what = kind()
        parts = tuple(MaskPart(k, choose(('add', 'subtract', 'intersect')), point(), point(), number(0, 1), chance(.3), strokes if k == 'brush' else ())
                      for k in (kind() for _ in range(int(random.integers(0, 3)))))
        values = {name: number(-1, 1) for name in ('exposure', 'contrast', 'highlights', 'shadows', 'saturation', 'temperature', 'tint', 'texture', 'clarity') if chance(.35)}
        values.setdefault('exposure', number(.3, 1.2))
        added = {}
        for name, low, high, share in (('amount', 0, 2, .5), ('whites', -1, 1, .4), ('blacks', -1, 1, .4), ('hue', -1.8, 1.8, .4)):
            if chance(share):
                added[name] = number(low, high)
        added.update(hidden=chance(.2), flipped=chance(.25), name=choose(('', '', '天空', 'A "b"')), number=choose((0, 0, 3, 17)))
        about.extend(name for name, value in added.items() if value and name not in ('name', 'number'))
        masks.append(LightMask(what, point(), point(), feather=number(0, 1), inverted=chance(.2), strokes=strokes if what == 'brush' else (), parts=parts, **values, **added))
    return tuple(masks)


def batch(path, state, folder, name):
    result, = process_batch([one.batch_photo(path, state)], None, destination=folder, suffix=name, formats=Formats(tiff=True))
    return (None, str(result.problems)[:300]) if result.problems or not result.outputs else (tifffile.imread(result.outputs[0]), '')


def check(path, state, folder, faults, told):
    """One picture of these settings: the 100 % view, the two files, the copy's file, the preview."""
    photo = load_photo(path, one.SIDE, raw_options=state.raw, negative=state.negative, keep_wide=True)
    analysis = analyze(photo.image) if state.portrait.in_use else None
    if analysis is not None and state.portrait.needs_pose:
        analysis = analyze_pose(photo.image, analysis)
    native = load_photo(path, raw_options=state.raw, negative=state.negative).image
    colour = state.match, state.tone / 100, state.chroma / 100, state.skin / 100, state.grade, state.match_guard, state.match_regions
    settings = colour, scene_effects.facing(state.optics, state.geometry), state.portrait, tuple(state.strokes), analysis, state.film
    common = dict(frame_shape=photo.size[::-1], lens_path=path, origin=photo.image)
    settled, _, _, _, mattes = PreviewRenderer(keep_going=True, scopes=False).render(photo.image, *settings, **common)
    full, _, _, _, other = PreviewRenderer(scopes=False, defer_v2=True, keep_going=True, rays_final=True).render(native, *settings, **common)
    for name, found in (('preview', mattes), ('100 %', other)):
        if found.get('_skipped') or found.get('_failed'):
            faults.append((f'left out in the {name}', str(found.get('_skipped')), str(found.get('_failed'))))
        if found.get('_coarse'):
            told[f'coarse in the {name}'] = sorted(found['_coarse'])
    whole = shown(full, state.geometry, state.crop)
    cube, _ = as_edited(one.batch_photo(path, state))
    taken = {}
    outcome, = export_targets(path, (Target(None, '', Formats(tiff=True), take=lambda image: taken.update(file=image.copy())),), cube,
                              state.optics, state.portrait, state.strokes, analysis, state=state, developed=lambda: native, light_frame=photo.image)
    if outcome.error is not None:
        faults.append(('the file', repr(outcome.error)[:300]))
        return None
    if not np.array_equal(taken['file'], whole):
        faults.append(('100 % and the file', one.apart(taken['file'], whole)))
    alone, problem = batch(path, state, folder, '_alone')
    if alone is None:
        faults.append(('nobody opened', problem))
    elif not np.array_equal(alone, taken['file']):
        faults.append(('the file and nobody opened', one.apart(alone, taken['file'])))
    small = cv2.resize(full, settled.shape[1::-1], interpolation=cv2.INTER_AREA)
    told['preview'] = one.apart(small, settled)
    return taken['file']


def main(count, seed, target, models, *photos):
    one.stand_ins()
    old_edits.depth()
    accelerator.set_enabled(False)
    model_store.configure_store(models)
    target = Path(target)
    done = json.loads(target.read_text()) if target.is_file() else {}
    print('models:', {family: str(model_store.store().model_path(family))[-46:] for family in ('scene', 'subject', 'object')}, flush=True)
    with TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        cv2.imwrite(f'{folder}/sky.png', new_sky()[..., ::-1])
        person = load_photo(ROOT / 'tone_relay' / 'assets' / 'demo_source.jpg').image
        pictures = {'sky': sky_store.add(Path(folder) / 'sky.png'), 'other': np.ascontiguousarray(person[..., [2, 0, 1]])}
        before = None
        for index in range(int(count)):
            path, began = Path(photos[index % len(photos)]).resolve(), time.time()
            random = np.random.default_rng([int(seed), index])
            plain = load_photo(path, one.SIDE)
            about, state = one.settings_for(path, plain, analyze(plain.image), random, pictures)
            about = [name for name in about if name != 'masks']
            if index % 3 == 2 and before is not None:
                about = ['PASTED'] + before[0]
                state = replace(state, **copy_settings.chosen(before[1], state, copy_settings.IDS))
            else:
                framed = load_photo(path, one.SIDE, raw_options=state.raw, negative=state.negative).image
                persons = people_select.persons(framed)
                about.append(f'{len(persons)} persons')
                state = replace(state, optics=replace(state.optics, masks=masks_for(framed, persons, random, about)))
            before = about, state
            if str(index) in done:
                continue
            out = Path(folder) / f'{index}'
            out.mkdir()
            faults, told = [], {}
            read = one.stored(state, path)
            record = encode_state(read, path=path)
            if encode_state(decode_state(record, path=path), path=path) != record:      # (EditSettings are compared by identity)
                faults.append(('stored and read again: other settings',))
            told['levels'] = feature_levels(read).get('masks')
            file = check(path, read, out, faults, told)
            if file is not None:
                copy, problem = batch(file_of(path_of(path, 1)), read, out, '_copy')
                if copy is None or not np.array_equal(copy, file):
                    faults.append(('the virtual copy', problem or one.apart(copy, file)))
                if any(mask.hidden for mask in read.optics.masks):
                    without = replace(read, optics=replace(read.optics, masks=tuple(mask for mask in read.optics.masks if not mask.hidden)))
                    bare, problem = batch(path, without, out, '_bare')
                    if bare is None or not np.array_equal(bare, file):
                        faults.append(('a hidden mask does something', problem or one.apart(bare, file)))
            for made in out.rglob('*'):
                if made.is_file():
                    made.unlink()
            done[str(index)] = dict(photo=path.name, about=about, faults=faults, told=told)
            target.write_text(json.dumps(done, indent=1, ensure_ascii=False, default=str))
            print(index, path.name, *about, '|', told, '|', 'FAULT' if faults else 'one picture', *faults, f'{time.time() - began:.0f} s', flush=True)
    print(sum(not item['faults'] for item in done.values()), 'of', len(done), 'are one picture')


if __name__ == '__main__':
    main(*sys.argv[1:])
