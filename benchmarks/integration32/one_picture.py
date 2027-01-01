"""What the three rooms of 3.2 added, in random combinations: is a photo one picture everywhere?

    python one_picture.py <count> <seed> <out.json> <photo...>        prints what is not

For each: the view at 100 %, the file as the window writes it (its frames handed on), the file of a photo nobody opened, three files of
one export at once (16-bit TIFF, Display P3, a bordered 1080 px one) through a virtual copy's `file_of`, both pictures of the comparison
side by side, the settled preview against the file made smaller. What the file has to be to the last bit is compared to the last bit; the
eight bits of the comparison and the preview by how far they are apart. The scene and depth models are not in the source package: a sky is
where the photo is bright near the top, the ground comes nearer (as tests/test_all_together32.py does it)."""
from dataclasses import fields, replace
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

import cv2                          # noqa: E402
import numpy as np                  # noqa: E402
import tifffile                     # noqa: E402

from test_sky32 import new_sky      # noqa: E402
from tone_relay import (colour_mist, colour_spaces, colour_template, compare_view, eye_look, lens_sources, match_region, model_store, one_person,     # noqa: E402
                        scene_effects, sky, sky_store)
from tone_relay.batch import BatchPhoto, as_edited, process_batch           # noqa: E402
from tone_relay.color import Color, fit_match                               # noqa: E402
from tone_relay.color_gpu import accelerator                                # noqa: E402
from tone_relay.edit_state import EditSettings, decode_state, encode_state  # noqa: E402
from tone_relay.export_presets import Preset, Version, VersionNames         # noqa: E402
from tone_relay.exports import Formats, Target, export_targets              # noqa: E402
from tone_relay.film import BUILTINS, Film                                  # noqa: E402
from tone_relay.geometry import Geometry                                    # noqa: E402
from tone_relay.imaging import RAW_EXTS, LightMask, MaskPart, Optics, load_photo, resize_photo      # noqa: E402
from tone_relay.look_thumbnail import shown                                 # noqa: E402
from tone_relay.photo_copies import file_of, path_of                        # noqa: E402
from tone_relay.preview import PreviewRenderer                              # noqa: E402
from tone_relay.raw_engine import LEGACY                                    # noqa: E402
from tone_relay.reshape import Reshape                                      # noqa: E402
from tone_relay.retouch import Retouch, Stroke, analyze, analyze_pose       # noqa: E402
from tone_relay.social_layout import Frame                                  # noqa: E402

SIDE = 1560


def stand_ins():
    """A sky and a depth out of the picture itself, so that a frame that is not the shared one shows."""
    def area(image, known=None, progress=None):
        small = resize_photo(image, sky.WORK)
        h, w = small.shape[:2]
        grey = cv2.GaussianBlur(small.astype(np.float32).mean(-1) / 65535, (0, 0), 6)
        high = 1 - np.linspace(0, 1, h, dtype=np.float32)[:, None]
        share = np.clip((high * 1.6 + grey - 1.35) * 8, 0, 1).astype(np.float32)
        share[:max(1, round(.06 * h))] = 1.
        return sky.Area(small, share)

    def near(image):
        h, w = image.shape[:2]
        grey = cv2.GaussianBlur(image.astype(np.float32).mean(-1) / 65535, (0, 0), 20)
        return scene_effects.Scene((h, w), np.clip(np.linspace(0, .8, h, dtype=np.float32)[:, None] + .2 * grey, 0, 1).astype(np.float32), 'depth', .6, ())
    sky.look, scene_effects.look = area, near


def stored(state, path):
    return decode_state(encode_state(state, path=path), path=path)


def settings_for(path, photo, analysis, random, pictures):
    number = lambda low, high: round(float(random.uniform(low, high)), 3)       # noqa: E731
    choose = lambda values: values[int(random.integers(len(values)))]           # noqa: E731
    chance = lambda share: random.random() < share                              # noqa: E731
    point = lambda: (number(.1, .9), number(.1, .9))                            # noqa: E731
    frame, about = photo.image, []

    def has(name, share):
        if chance(share):
            about.append(name)
            return True
        return False
    raw, optics = LEGACY, Optics()
    if has('distortion', .3):
        raw = replace(raw, distortion=number(-60, 60))
    if has('vignetting', .3):
        raw = replace(raw, vignetting=number(-60, 80), vignetting_midpoint=number(10, 90))
    if path.suffix.lower() in RAW_EXTS:
        if has('lens mode', .3):
            raw = replace(raw, lens_correction=choose(('always', 'vignetting', 'off')))
        if has('lensfun', .3):
            _, key, _ = lens_sources.for_choice(path)
            if key:
                raw = replace(raw, lens_profile=key, lens_correction=choose(('embedded', 'always')))
            else:
                about.pop()
        if has('look', .3):
            raw = replace(raw, look=choose(('adaptive', 'scene', 'camera')))
    portrait = Retouch()
    persons = one_person.of(analysis, frame).persons
    if persons:
        if has('retouch', .4):
            portrait = replace(portrait, smooth=number(.2, .8), eye_veins=number(0, .8), lips=number(0, .6))
        if has('eye make-up', .4):
            portrait = replace(portrait, **{name: number(.2, 1) for name in eye_look.AMOUNTS if chance(.6)})
        if has('face form', .4):
            portrait = replace(portrait, face_form=number(.2, 1), shape=Reshape(jaw=number(-.3, .3), eyes=number(-.2, .3)))
        if has('one person', .5):
            place = choose(persons).place
            was = one_person.seen(portrait, place)
            portrait = one_person.kept(portrait, place, replace(was, smooth=number(.3, 1), blush=number(0, .8), **{name: number(.2, 1) for name in eye_look.AMOUNTS if chance(.4)},
                                                                shape=replace(was.shape, face_width=number(-.3, .3))))
    settings = {}
    if has('template', .35):
        pixels = pictures['other']
        template = colour_template.Template('角色', colour_template.measure(match_region.on_photo(pixels, Retouch(), (), None), pixels))
        settings['grade'] = Color(exposure=number(-.3, .3), warmth=number(-.3, .3))
        found = match_region.on_photo(frame, portrait, (), analysis, strict=False)
        who = choose(persons).place if persons and chance(.4) else None
        match = colour_template.fit(template, found.of(who), settings['grade'])
        if match.parts:
            settings.update(match=match, match_regions=match_region.at(match_region.PARTS, who), tone=int(random.integers(40, 101)), chroma=int(random.integers(40, 101)))
        else:
            about.pop()
    elif has('match', .3):
        settings.update(match=fit_match(frame, pictures['other'], 'distribution'), tone=80, chroma=80, skin=30)
    if has('sky', .45):
        optics = replace(optics, sky=pictures['sky'].edit(height=number(-.5, .5), across=number(-.5, .5), zoom=number(1, 2), edge=number(-.5, .5), follow=number(0, 1),
                                                          gaps=((number(.1, .9), number(.3, .7)),) if chance(.4) else ()))
    if has('effects', .45):
        optics = replace(optics, scene_effects=replace(scene_effects.start(choose(('petals', 'snow', 'sparks', 'rain'))), amount=number(.2, .9), seed=int(random.integers(1, 9999))))
    if has('masks', .4):
        optics = replace(optics, masks=(LightMask(choose(('subject', 'person', 'radial')), point(), point(), exposure=number(-1, 1), saturation=number(-.5, .5),
                                                  parts=(MaskPart('radial', 'subtract', point(), point()),)), LightMask('linear', point(), point(), exposure=number(-.6, .6), clarity=.3)))
    if has('noise', .3 if max(photo.size) < 3000 else .04):         # (a network over every pixel, three times a photo here)
        optics = replace(optics, denoise=number(.3, .9), denoise_detail=number(0, .8), denoise_order=2)
    if has('glow', .3):
        optics = replace(optics, glow=number(.1, .5), diffusion_amount=number(0, .4), glow_model=2)
    if has('film', .25):
        settings['film'] = replace(Film.for_preset(choose(list(BUILTINS.values()))), amount=number(.4, 1))
    if has('heal', .25):
        settings['strokes'] = (Stroke('heal', (point(), point()), .012, .9), Stroke('liquify', (point(), point()), .06, .3))
    if has('crop', .4):
        left, top = number(0, .3), number(0, .3)
        settings['crop'] = left, top, left + number(.4, .6), top + number(.4, .6)
    if has('geometry', .5):
        settings['geometry'] = Geometry(turns=int(random.integers(4)), flip=chance(.5), angle=choose((0., number(-6, 6))), vertical=choose((0., number(-20, 20))))
    if has('coloured mist', .4):
        optics = replace(optics, diffusion_mode=choose(colour_mist.MODES), diffusion_amount=number(.2, 1), diffusion_radius=number(0, 1),
                         diffusion_ring=number(.2, 1) if chance(.5) else 0., diffusion_scope=choose(('', '', 'subject')))
    return about, EditSettings(raw=raw, optics=optics, portrait=portrait, **settings)


def batch_photo(path, state):
    values = {field.name: getattr(state, field.name) for field in fields(BatchPhoto) if hasattr(state, field.name)}
    return BatchPhoto(**{**values, 'source': path, 'preview': None, 'analysis': None, 'protect': state.skin / 100, 'tone': state.tone / 100, 'chroma': state.chroma / 100})


def apart(a, b):
    """(largest, mean) difference in steps of 255."""
    if a.shape != b.shape:
        return f'{a.shape} and {b.shape}'
    away = np.abs(a.astype(np.float32) - b) / (257 if a.dtype == np.uint16 else 1)
    return round(float(away.max()), 2), round(float(away.mean()), 4)


def rgb8(image):
    """A QImage of the comparison as pixels."""
    rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    return rows[:, :3 * image.width()].reshape(image.height(), image.width(), 3).copy()


def one(path, random, pictures, folder):
    plain = load_photo(path, SIDE)
    about, state = settings_for(path, plain, analyze(plain.image), random, pictures)
    state, faults, told = stored(state, path), [], {}
    photo = load_photo(path, SIDE, raw_options=state.raw, negative=state.negative, keep_wide=True)
    analysis = analyze(photo.image) if state.portrait.in_use else None
    if analysis is not None and state.portrait.needs_pose:
        analysis = analyze_pose(photo.image, analysis)
    native = load_photo(path, raw_options=state.raw, negative=state.negative).image
    colour = state.match, state.tone / 100, state.chroma / 100, state.skin / 100, state.grade, state.match_guard, state.match_regions
    settings = colour, scene_effects.facing(state.optics, state.geometry), state.portrait, tuple(state.strokes), analysis, state.film
    common = dict(frame_shape=photo.size[::-1], lens_path=path, origin=photo.image)
    settled, _, _, _, mattes = PreviewRenderer(keep_going=True, scopes=False).render(photo.image, *settings, **common)
    full, _, _, _, other = PreviewRenderer(scopes=False, defer_v2=True, keep_going=True, rays_final=True).render(native, *settings, **common)
    if mattes.get('_skipped') or other.get('_skipped'):
        faults.append(('left out', str(mattes.get('_skipped')), str(other.get('_skipped'))))
    whole = shown(full, state.geometry, state.crop)

    # the file: as the window writes it, and of a photo nobody opened, three versions at once
    cube, _ = as_edited(batch_photo(path, state))
    taken = {}
    for name, more in (('the file', dict(developed=lambda: native, light_frame=photo.image, known=analysis)), ('nobody opened', dict(known=None))):
        known = more.pop('known')
        outcome, = export_targets(path, (Target(None, '', Formats(tiff=True), take=lambda image: taken.update({name: image.copy()})),), cube,
                                  state.optics, state.portrait, state.strokes, known, state=state, **more)
        if outcome.error is not None:
            faults.append((name, repr(outcome.error)))
            return about, faults, told
        if not np.array_equal(taken[name], whole):
            faults.append((f'100 % and {name}', apart(taken[name], whole)))
    presets = (Preset('a', 'master', 'tiff'), Preset('b', 'wide', 'tiff', space=str(random.choice(['p3', 'adobe']))),
               Preset('c', 'social', 'tiff', long_edge=1080, frame=Frame(.04, str(random.choice(['4:5', '1:1', '9:16'])), '#ffffff')))
    versions = []
    for preset in presets:
        place = Path(folder) / preset.name
        place.mkdir(exist_ok=True)
        versions.append(Version(preset.name, preset.formats(), place))
    copy = path_of(path, 1)
    result, = process_batch([batch_photo(file_of(copy), state)], None, destination=folder, names=VersionNames(versions))
    if result.problems or len(result.outputs) != 3:
        faults.append(('batch', result.problems))
    else:
        files = [tifffile.imread(file) for file in result.outputs]
        if not np.array_equal(files[0], taken['the file']):
            faults.append(('batch of three', apart(files[0], taken['the file'])))
        if not np.array_equal(files[1], colour_spaces.convert(files[0], presets[1].space)):
            faults.append((presets[1].space, apart(files[1], colour_spaces.convert(files[0], presets[1].space))))
        alone, = process_batch([batch_photo(path, state)], None, destination=folder, suffix='_alone', formats=replace(presets[2].formats()))
        if not np.array_equal(files[2], tifffile.imread(alone.outputs[0])):
            faults.append(('one version alone', apart(files[2], tifffile.imread(alone.outputs[0]))))

    # side by side, developed by itself and with the window's photo
    for name, held in (('side by side', None), ('side by side of the photo that is open', (photo, analysis, None))):
        developed, small, left_out = compare_view.develop(path, state, lambda: None, held)
        if left_out:
            faults.append((name, 'left out'))
        away = apart(rgb8(small), ((shown(settled, state.geometry, state.crop).astype(np.uint32) + 128) // 257).astype(np.uint8))
        if isinstance(away, str) or away[0] > 1:
            faults.append((f'{name}, fitted', away))
        away = apart(rgb8(compare_view.enlarge(path, developed, lambda: None, 0)), ((whole.astype(np.uint32) + 128) // 257).astype(np.uint8))
        if isinstance(away, str) or away[0] > 1:
            faults.append((f'{name}, 100 %', away))
    # the preview: the file made smaller, but for what lies on single pixels
    small = cv2.resize(full, settled.shape[1::-1], interpolation=cv2.INTER_AREA)
    told['preview'] = apart(small, settled)
    without = cv2.resize(native, settled.shape[1::-1], interpolation=cv2.INTER_AREA)
    told['developed'] = apart(without, photo.image)
    return about, faults, told


def main(count, seed, target, *photos):
    stand_ins()
    accelerator.set_enabled(False)
    target = Path(target)
    done = json.loads(target.read_text()) if target.is_file() else {}
    with TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        model_store.configure_store(Path(folder) / 'data' / 'models')
        cv2.imwrite(f'{folder}/sky.png', new_sky()[..., ::-1])
        person = load_photo(ROOT / 'tone_relay' / 'assets' / 'demo_source.jpg').image
        pictures = {'sky': sky_store.add(Path(folder) / 'sky.png'), 'other': np.ascontiguousarray(person[..., [2, 0, 1]])}
        for index in range(int(count)):
            if str(index) in done:
                continue
            path, began = Path(photos[index % len(photos)]).resolve(), time.time()
            out = Path(folder) / f'{index}'
            out.mkdir()
            about, faults, told = one(path, np.random.default_rng([int(seed), index]), pictures, out)
            for file in out.rglob('*'):
                if file.is_file():
                    file.unlink()
            done[str(index)] = dict(photo=path.name, about=about, faults=faults, told=told)
            target.write_text(json.dumps(done, indent=1, ensure_ascii=False, default=str))
            print(index, path.name, *about, '|', told, '|', 'FAULT' if faults else 'one picture', *faults, f'{time.time() - began:.0f} s', flush=True)
    print(sum(not item['faults'] for item in done.values()), 'of', len(done), 'are one picture')


if __name__ == '__main__':
    main(*sys.argv[1:])
