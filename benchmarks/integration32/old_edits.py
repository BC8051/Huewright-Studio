"""Edits stored by 3.1.0 or 3.0.1, with everything those versions have: does a later tree keep record, thumbnail, preview, drag frame and files?

    python old_edits.py make <earlier tree> <records.json> <count> <seed> <photo...>
    python old_edits.py write <tree> <out.json> <records.json> [records to do now]     once with each tree; goes on where it stopped
    python old_edits.py develop <tree> <out.json> <RAW...>                             every look of the develop, no edit
    python old_edits.py compare <a.json> <b.json>

benchmarks/portrait_cosplay/former_edits.py goes into masks, matches and retouching, benchmarks/edited32/whole.py into the develop. This one
has what neither has: Creative Rays in all modes, lamps of both versions and light shafts, glow of both versions, film looks with their own
grain and halation, shapes of face and body, a match on parts, eye veins, the methods of the retouching, lens blur, negatives, brushes, and the
JPEG besides the TIFF. The depth model is not in the source package: `depth` gives both trees the same made-up depth, from the picture."""
import base64
from dataclasses import fields, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'portrait_cosplay'))
from former_edits import compare, digest, use        # noqa: E402

LOOKS = 'standard', 'adaptive', 'scene', 'scene_soft', 'scene_wide', 'camera'


def depth():
    """Near at the bottom and where the picture is dark, smooth: only its being the same for the same picture matters."""
    import cv2
    import numpy as np
    from tone_relay import ai_masks, depth as module, imaging, lens_analysis
    from tone_relay.model_store import DEPTH_FP32 as depth_model, SUBJECT as small

    def estimate(image, gpu, cache, model):
        if cache is not None and cache.get('_depth_key') == 'made up':
            return cache['_depth_result']
        h, w = image.shape[:2]
        scale = 518 / max(h, w)
        size = tuple(max(14, 14 * round(side * scale / 14)) for side in (w, h))
        grey = cv2.GaussianBlur(cv2.resize(image, size, interpolation=cv2.INTER_AREA).astype(np.float32).mean(-1), (0, 0), 9)
        relative = (1 + 3 * np.linspace(0, 1, size[1], dtype=np.float32)[:, None] + 2 * (1 - grey / 65535)).astype(np.float32)
        near, far = np.percentile(relative, [96, 4])
        result = np.clip((relative - far) / (near - far), 0, 1).astype(np.float32), relative, 'CPU'
        if cache is not None:
            cache.update(_depth_key='made up', _depth_result=result)
        return result
    module._estimate = estimate
    module.ready = imaging.depth_ready = lambda: True
    lens_analysis._registered = lambda family, version: (depth_model if family == 'depth' else small, None)
    lens_analysis.subject_probability = lambda sample, **_: (ai_masks._u2net(sample, 'subject'), 'CPU', small)


def make(tree, target, count, seed, photos):
    use(tree)
    import numpy as np
    from tone_relay import creative_rays, relight
    from tone_relay.color import Color, GradeWheel, fit_match
    from tone_relay.edit_state import EditSettings, encode_state
    from tone_relay.film import BUILTINS, Film
    from tone_relay.film_negative import Negative
    from tone_relay.geometry import Geometry
    from tone_relay.imaging import RAW_EXTS, LightMask, MaskPart, Optics, load_photo
    from tone_relay.lens_blur import LensBlur
    from tone_relay.raw_engine import LEGACY
    from tone_relay.reshape import Reshape
    from tone_relay.retouch import Retouch, Stroke
    depth()
    random = np.random.default_rng(seed)
    number = lambda low, high: round(float(random.uniform(low, high)), 3)       # noqa: E731
    choose = lambda values: values[int(random.integers(len(values)))]           # noqa: E731
    chance = lambda share: random.random() < share                              # noqa: E731
    point = lambda: (number(.1, .9), number(.1, .9))                            # noqa: E731
    has = lambda kind, name: name in {field.name for field in fields(kind)}     # noqa: E731
    some = lambda names, low, high: {name: number(low, high) for name in names if chance(.5)}       # noqa: E731
    newer = has(Optics, 'light_model')          # 3.1; 3.0.1 has the first version of everything
    films, frames = list(BUILTINS.values()), {}

    def frame(path):
        if path not in frames:
            frames[path] = load_photo(path, 1560).image
        return frames[path]
    subjects = 'rays', 'lamps', 'glow', 'film', 'reshape', 'match', 'face', 'blur', 'negative', 'brush', 'develop', 'shafts'
    modes = [(mode, look) for look in creative_rays.LOOKS for mode in creative_rays.MODES]
    records = []
    for index in range(count):
        photo = photos[index % len(photos)]
        raw = Path(photo).suffix.lower() in RAW_EXTS
        about = {subjects[(index + index // len(subjects)) % len(subjects)], choose(subjects), choose(subjects)} - ({'negative'} if chance(.5) else set())
        optics, settings = Optics(clarity=number(-.4, .5)), {}
        if 'rays' in about:
            mode, look = modes[(seed + index) % len(modes)]
            optics = replace(optics, rays=creative_rays.new_edit(mode, look) if chance(.6) else creative_rays.RaysEdit(True, creative_rays.default_scene(mode, look).to_json()))
        if 'lamps' in about:
            lamps = tuple(relight.StudioLight(kind=choose(('point', 'spot', 'softbox', 'ring', 'directional')), x=number(.1, .9), y=number(.1, .9), strength=number(.3, 1),
                                              azimuth=number(0, 360), color=(1., number(.6, 1), number(.6, 1)), scope=choose(('all', 'all', 'subject', 'background', 'near')),
                                              use_depth=chance(.6)) for _ in range(int(random.integers(1, 4))))
            optics = replace(optics, studio_lights=lamps, **({'light_model': 2, 'light_ambient': number(0, .5)} if newer and chance(.6) else {}))
        if 'shafts' in about:
            optics = replace(optics, light_shafts=relight.LightShafts(amount=number(.3, 1), x=number(.1, .9), azimuth=number(0, 180)))
        if 'glow' in about:
            optics = replace(optics, **some(('glow', 'halation', 'bloom'), .1, .8), diffusion_amount=number(0, .7), diffusion_mode=choose(('black_mist', 'white_mist', 'black_mist')),
                             **({'glow_model': 2} if newer and chance(.6) else {}))
        if 'blur' in about:
            optics = replace(optics, lens=LensBlur(enabled=True, amount=number(.2, .8), shape=choose(('circle', 'blade5')), renderer=choose((1, 2)) if chance(.0) else 1))
        if 'film' in about:
            settings['film'] = replace(Film.for_preset(choose(films)), amount=number(.4, 1), exposure=number(-.3, .3), halation=number(0, .5))
        portrait = {}
        if 'face' in about:
            portrait = some(('smooth', 'redness', 'acne', 'shine', 'eye_light', 'eye_white', 'eye_detail', 'teeth_white', 'lips', 'blush', 'eye_makeup', 'hair_light', 'skin_even',
                             'skin_relief', 'under_eye_tone', 'under_eye_relief', 'local_dodge', 'local_burn', 'flyaway', 'cool_skin', 'backdrop_even', 'cloth_even'), .1, .9)
            if has(Retouch, 'method'):
                portrait['method'] = int(random.integers(1, 3))
            if has(Retouch, 'eye_veins') and chance(.6):
                portrait['eye_veins'] = number(.3, 1)
        if 'reshape' in about:
            portrait['shape'] = Reshape(**some(('face_width', 'face_length', 'cheeks', 'jaw', 'chin', 'eyes', 'nose', 'mouth', 'smile', 'body', 'head', 'waist', 'legs', 'arms', 'shoulders'), -.5, .5))
        if portrait:
            settings['portrait'] = Retouch(**portrait)
        if 'brush' in about:
            strokes = ((.08, False, (point(), point())), (.03, True, (point(), point())))
            masks = (LightMask('brush', point(), point(), exposure=number(-1, 1), strokes=strokes, saturation=number(-.5, .5)),
                     LightMask(choose(('radial', 'linear', 'person', 'subject', 'sky')), point(), point(), exposure=number(-1, 1), feather=number(0, 1),
                               parts=(MaskPart(kind=choose(('radial', 'subject')), mode=choose(('add', 'subtract', 'intersect')), start=point(), end=point()),)))
            if newer and chance(.5):
                masks = replace(masks[0], texture=number(-.5, .5), clarity=number(-.5, .5), wheels=tuple(GradeWheel(number(0, 360), number(0, .5), 0.) for _ in range(4))), masks[1]
            optics = replace(optics, masks=masks)
            settings['strokes'] = (Stroke('heal', (point(), point()), .012, .9), Stroke('clone', (point(),), .02, .8, point()), Stroke('liquify', (point(), point()), .06, .4))
        if 'match' in about:
            reference, mode = choose(photos), choose(('scene', 'distribution'))
            match = fit_match(frame(photo), frame(reference), mode)
            settings.update(match=match, fitted_mode=mode, match_mode=mode, tone=int(random.integers(20, 101)), chroma=int(random.integers(20, 101)), skin=int(random.integers(0, 101)))
            if has(EditSettings, 'match_regions') and chance(.6):
                from tone_relay import match_region
                parts = tuple(part for part in match_region.PARTS if chance(.7)) or ('hair',)
                found = match_region.on_photo(frame(photo), settings.get('portrait', Retouch()), settings.get('strokes', ()), None, strict=False)
                settings.update(match=match_region.fit(match, found, match_region.Reference([frame(reference)]), mode), match_regions=parts)
        if 'negative' in about:
            settings['negative'] = Negative(choose(('color', 'mono')), None if chance(.5) else point(), number(-1, 1), number(.7, 1.5))
        if chance(.25):
            optics = replace(optics, denoise=number(.2, .9), denoise_detail=number(0, 1))
        if raw:
            made = replace(LEGACY, lens_correction=choose(('embedded', 'vignetting', 'off', *(('always',) if newer else ()))), look=choose([one for one in LOOKS if newer or one != 'adaptive']),
                           colour_noise=number(0, 1), luma_noise=choose((0., number(0, .6))), hot_pixels=number(0, 1), sharpen=number(0, 1.4), false_colour=number(0, 1))
            if chance(.4):
                made = replace(made, wb_kelvin=int(random.integers(3000, 9000)))
            if newer and made.look == 'adaptive' and chance(.7):
                made = replace(made, adaptive=number(0, 2))
            if chance(.15):
                made = replace(made, engine='fp32', method=choose(('edge', 'auto')), recovery=number(0, 1), shadows=number(0, 1))
            settings['raw'] = made
        if chance(.3):
            settings['raw'] = replace(settings.get('raw', LEGACY), distortion=number(-60, 60))
        if chance(.5):
            left, top = number(0, .3), number(0, .3)
            settings['crop'] = left, top, left + number(.4, .6), top + number(.4, .6)
        if chance(.5):
            settings['geometry'] = Geometry(turns=int(random.integers(4)), flip=chance(.5), angle=choose((0., number(-6, 6))), vertical=choose((0., number(-25, 25))), horizontal=choose((0., number(-15, 15))),
                                            scale=choose((100., number(90, 115))), constrain=chance(.3))
        if chance(.6):
            settings['grade'] = Color(**some(('exposure', 'contrast', 'highlights', 'shadows', 'saturation', 'warmth'), -.5, .5), wheels=tuple(GradeWheel(number(0, 360), number(0, .5), number(-.2, .2)) for _ in range(4)))
        record = encode_state(EditSettings(optics=optics, **settings))
        records.append({'photo': str(Path(photo).resolve()), 'about': sorted(about), 'record': base64.b64encode(record).decode()})
    Path(target).write_text(json.dumps(records))
    from collections import Counter
    print(len(records), 'records', Counter(name for item in records for name in item['about']))


def write(tree, target, records, at_most=10 ** 9):
    use(tree)
    import inspect
    from PIL import Image
    import numpy as np
    from tone_relay import look_thumbnail
    from tone_relay.batch import BatchPhoto, process_batch
    from tone_relay.color_gpu import accelerator
    from tone_relay.edit_state import decode_state, encode_state, look_digest
    from tone_relay.exports import Formats
    from tone_relay.imaging import load_photo
    from tone_relay.preview import PreviewRenderer
    from tone_relay.retouch import analyze, analyze_pose
    import tifffile
    depth()
    accelerator.set_enabled(False)
    target = Path(target)
    done = json.loads(target.read_text()) if target.is_file() else {}
    by_photo = 'path' in inspect.signature(encode_state).parameters
    for index, item in enumerate(json.loads(Path(records).read_text())):
        if str(index) in done or at_most <= 0:
            continue
        at_most -= 1
        began, path = time.time(), Path(item['photo'])
        record = base64.b64decode(item['record'])
        state = decode_state(record, path=path)
        again = encode_state(state, path=path) if by_photo else encode_state(state)
        found = {'record': sha256(again).hexdigest()[:20], 'name': look_digest(state, path)}
        try:
            found['thumbnail'] = digest(look_thumbnail.render(path, state))
        except ValueError as error:
            found['thumbnail'] = str(error)[:80]
        photo = load_photo(path, 1560, raw_options=state.raw, negative=state.negative)
        analysis = None
        if state.portrait.in_use if hasattr(type(state.portrait), 'in_use') else state.portrait != type(state.portrait)():
            analysis = analyze(photo.image)
            if state.portrait.needs_pose:
                analysis = analyze_pose(photo.image, analysis)
        colour = (state.match, state.tone / 100, state.chroma / 100, state.skin / 100, state.grade, state.match_guard) + (
            (state.match_regions,) if hasattr(state, 'match_regions') else ())
        settled = PreviewRenderer(scopes=False, gpu=False)
        arguments = photo.image, colour, state.optics, state.portrait, state.strokes, analysis, state.film
        pixels, _, _, _, mattes = settled.render(*arguments, frame_shape=photo.size[::-1], lens_path=path)
        found['preview'] = digest(pixels)
        found['skipped'] = str(sorted(mattes.get('_skipped', {})))
        live = PreviewRenderer(live=True)
        for name, more in (('drag', {}), ('drag on the frame', dict(base=settled.base))):
            found[name] = digest(live.render(*arguments, frame_shape=photo.size[::-1], cached_ai=mattes, **more)[0])
        values = {field.name: getattr(state, field.name) for field in fields(BatchPhoto) if hasattr(state, field.name)}
        batch = BatchPhoto(**{**values, 'source': path, 'preview': None, 'analysis': None, 'protect': state.skin / 100,
                              'tone': state.tone / 100, 'chroma': state.chroma / 100})
        with TemporaryDirectory() as folder:
            one, = process_batch([batch], None, destination=folder, suffix='_x', formats=Formats(tiff=True, jpeg=True))
            for name, ending in (('tiff', '.tif'), ('jpeg', '.jpg')):
                file = next((file for file in one.outputs if Path(file).suffix == ending), None)
                found[name] = (f'{one.problems}' if file is None else digest(tifffile.imread(file)) if name == 'tiff'
                               else digest(np.asarray(Image.open(file))))
        done[str(index)] = found
        target.write_text(json.dumps(done, indent=1))
        print(index, path.name, *item['about'], '| skipped', found['skipped'], '|', 'FAILED ' + found['tiff'][:200] if ' ' in found['tiff'] else '', f'{time.time() - began:.1f} s', flush=True)


def develop(tree, target, photos):
    use(tree)
    from tone_relay.imaging import load_photo
    from tone_relay.raw_engine import LEGACY
    target = Path(target)
    done = json.loads(target.read_text()) if target.is_file() else {}
    for path in photos:
        name = Path(path).name
        if name in done:
            continue
        began, found = time.time(), {}
        for look in LOOKS:
            for side in (1560, None) if look in ('standard', 'adaptive') else (1560,):
                try:
                    found[f'{look} {side or "full"}'] = digest(load_photo(path, side, raw_options=replace(LEGACY, look=look)).image)
                except Exception as error:      # noqa: BLE001 - both trees have to say the same
                    found[f'{look} {side or "full"}'] = f'{type(error).__name__} {error}'
        done[name] = found
        target.write_text(json.dumps(done, indent=1))
        print(name, f'{time.time() - began:.1f} s', flush=True)


if __name__ == '__main__':
    if sys.argv[1] == 'make':
        make(sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5]), sys.argv[6:])
    elif sys.argv[1] == 'write':
        write(*sys.argv[2:5], *map(int, sys.argv[5:6]))
    elif sys.argv[1] == 'develop':
        develop(sys.argv[2], sys.argv[3], sys.argv[4:])
    else:
        sys.exit(compare(*sys.argv[2:4]))
