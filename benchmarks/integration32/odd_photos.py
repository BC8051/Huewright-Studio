"""Very small, very long and damaged photos through everything of 3.2: nothing may fail but the opening of a damaged file, with a sentence.

    python odd_photos.py shapes <out.json>                       made here: 1 x 1 to 20000 x 60, 8 and 16 bits, grey, alpha, palette, CMYK
    python odd_photos.py damaged <out.json> <seed> <photo...>    copies cut short and with other bytes in them

Of every photo: what is read of the camera, the quick picture, the frame; then each feature of 3.2 as preview, drag frame, thumbnail,
side by side and file. Printed: errors that are no sentence for the user, crashes, pictures of another size than the file."""
from dataclasses import replace
import faulthandler
import json
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory
import time
import traceback
import warnings

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import one_picture                      # noqa: E402  (its paths and stand-ins)

import cv2                              # noqa: E402
import numpy as np                      # noqa: E402
from PIL import Image                   # noqa: E402
import tifffile                         # noqa: E402

from tone_relay import (colour_mist, camera_look, capture_info, compare_view, eyes, fuji_settings, lens_move, lens_sources, look_thumbnail, match_region,     # noqa: E402
                        model_store, photo_facts, scene_effects, sky_store, social_export)
from tone_relay.color import Color, fit_match                               # noqa: E402
from tone_relay.color_gpu import accelerator                                # noqa: E402
from tone_relay.crop import FULL                                            # noqa: E402
from tone_relay.edit_state import EditSettings                              # noqa: E402
from tone_relay.export_presets import Preset                                # noqa: E402
from tone_relay.exports import Formats, Target, export_targets              # noqa: E402
from tone_relay.failures import describe                                    # noqa: E402
from tone_relay.geometry import Geometry                                    # noqa: E402
from tone_relay.imaging import LightMask, Optics, load_photo, quick_preview # noqa: E402
from tone_relay.preview import PreviewRenderer                              # noqa: E402
from tone_relay.raw_engine import LEGACY                                    # noqa: E402
from tone_relay.reshape import Reshape                                      # noqa: E402
from tone_relay.retouch import Retouch, Stroke, analyze                     # noqa: E402
from tone_relay.batch import as_edited                                      # noqa: E402
from tone_relay.social_layout import Collage, Frame, Pair             # noqa: E402

READ = dict(info=capture_info.read, tags=capture_info.tags, sensor=capture_info.sensor, facts=photo_facts.read, fuji=fuji_settings.read,
            camera_jpeg=camera_look.has_one, camera_look=lambda path: camera_look.picture(path, 400), lens_choice=lens_sources.for_choice,
            lens=lambda path: lens_sources.look(path, lens_sources.Asked()), quick=lambda path: quick_preview(path, 800), eyes=eyes.find)


def said(error):
    """Whether an error is a sentence for the user (Chinese, no traceback of a library)."""
    text = describe(error)
    return bool(re.search('[\u4e00-\u9fff]', text)), text


def features(sky, frame):
    """{name: EditSettings}: what 3.2 added, each alone, and all together."""
    analysis_free = dict(
        sky=EditSettings(optics=Optics(sky=sky.edit(gaps=((.5, .5),)))),
        **{kind: EditSettings(optics=Optics(scene_effects=replace(scene_effects.start(kind), amount=.9))) for kind in ('petals', 'snow', 'sparks', 'rain')},
        shade=EditSettings(raw=replace(LEGACY, vignetting=70., vignetting_midpoint=20., distortion=40.)),
        dark=EditSettings(raw=replace(LEGACY, vignetting=-70., distortion=-40.)),
        turned=EditSettings(geometry=Geometry(turns=1, flip=True, angle=5., vertical=10.), crop=(.2, .2, .7, .7)),
        noise=EditSettings(optics=Optics(denoise=.5, denoise_order=2, masks=(LightMask('subject', (0., 0.), (1., 1.), exposure=.5),))),
        **{kind: EditSettings(optics=Optics(diffusion_mode=kind, diffusion_amount=.8, diffusion_radius=.9, diffusion_ring=1.)) for kind in colour_mist.MODES},
        glow=EditSettings(optics=Optics(glow=.4, halation=.3, diffusion_amount=.3, clarity=.3, dehaze=.2, grain=.3, glow_model=2)),
        face=EditSettings(portrait=replace(Retouch(smooth=.5, eye_veins=.5), eye_shadow=.6, eye_liner=.6, eye_lashes=.6, iris_tint=.5, face_form=.6, shape=Reshape(jaw=.3),
                                           people=(((.5, .5), (('smooth', .9),)),))),
        parts=EditSettings(match=fit_match(frame, frame[..., [2, 0, 1]], 'distribution'), match_regions=match_region.at(('hair', 'clothes'), (.5, .5))),
        heal=EditSettings(strokes=(Stroke('heal', ((.5, .5),), .1, .9), Stroke('liquify', ((.3, .3), (.6, .6)), .2, .4))))
    s = analysis_free
    s['all'] = EditSettings(Color(exposure=.2), replace(s['glow'].optics, sky=s['sky'].optics.sky, scene_effects=s['snow'].optics.scene_effects, masks=s['noise'].optics.masks, denoise=.4),
                            s['face'].portrait, s['heal'].strokes, geometry=s['turned'].geometry, crop=s['turned'].crop, raw=s['shade'].raw)
    return s


def through(path, sky, folder, chosen=None):
    """[(where, error)] and the number of things done with one photo."""
    faults, count = [], 0

    def warned(message, _kind, filename, line, *_):
        if 'invalid value' in str(message) and Path(filename).name != 'eyes.py':        # (a number that is none may reach the pixels; there it is left out)
            frames = [f'{Path(one.filename).name}:{one.lineno}' for one in reversed(traceback.extract_stack()) if 'tone_relay' in one.filename]
            faults.append(('warning', str(message), ' < '.join(frames)[:300], ''))
    warnings.showwarning = warned
    warnings.simplefilter('always')

    def trying(name, do, opening=False):
        nonlocal count
        count += 1
        try:
            return do()
        except Exception as error:      # noqa: BLE001 - that is what is looked for
            good, text = said(error)
            if not (opening and good):
                last = traceback.extract_tb(error.__traceback__)[-1]
                faults.append((name, type(error).__name__, text[:160], f'{Path(last.filename).name}:{last.lineno}'))
            return None
    for name, read in READ.items():
        trying(name, lambda read=read: read(path), opening=name in ('quick', 'eyes', 'camera_look'))
    photo = trying('open', lambda: load_photo(path, 1560, keep_wide=True), opening=True)
    if photo is None:
        message = ''
        try:
            load_photo(path)
            faults.append(('open', 'the preview cannot be made, the full size can', '', ''))
        except Exception as error:      # noqa: BLE001
            message = said(error)[1]
        return faults, count, message
    for name, state in features(sky, photo.image).items():
        if chosen and name not in chosen:
            continue
        frame = photo
        if state.raw != LEGACY:
            frame = trying(f'{name}: develop', lambda: load_photo(path, 1560, raw_options=state.raw))
            if frame is None:
                continue
        analysis = trying(f'{name}: analyse', lambda: analyze(frame.image)) if state.portrait.in_use else None
        colour = state.match, .8, .9, .3, state.grade, None, state.match_regions
        values = colour, scene_effects.facing(state.optics, state.geometry), state.portrait, state.strokes, analysis, state.film

        def preview():
            renderer = PreviewRenderer(scopes=True, gpu=False)
            pixels, *_, mattes = renderer.render(frame.image, *values, frame_shape=frame.size[::-1])
            PreviewRenderer(live=True).render(frame.image, *values, frame_shape=frame.size[::-1], cached_ai=mattes, base=renderer.base)
            look_thumbnail.view(pixels, state.geometry, state.crop)
            return look_thumbnail.shown(pixels, state.geometry, state.crop), mattes.get('_skipped')
        seen = trying(f'{name}: preview', preview)
        if seen is not None and seen[1]:
            faults.append((f'{name}: preview', 'left out', str(seen[1]), ''))
        if look_thumbnail.plan(state)[0] is not None:
            trying(f'{name}: thumbnail', lambda: look_thumbnail.render(path, state))
        shown = trying(f'{name}: side by side', lambda: compare_view.develop(path, state, lambda: None)[1])
        batch = one_picture.batch_photo(path, state)
        trying(f'{name}: collage preview', lambda: social_export.shown(batch, 300))
        presets = [Preset('a', 'a', 'tiff'), Preset('b', 'b', 'jpeg', long_edge=1080, sharpen='screen', smooth=True, space='p3', frame=Frame(.05, '4:5', '#ffffff')),
                   Preset('c', 'c', 'png', long_edge=64)]
        cube, _ = as_edited(batch)
        out = Path(folder) / name
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        targets = [Target(out, preset.key, replace(preset.formats(), linear_dng=preset.key == 'a', psd=preset.key == 'a', webp=preset.key == 'b')) for preset in presets]
        done = trying(f'{name}: file', lambda: export_targets(path, targets, cube, state.optics, state.portrait, state.strokes, None, state=state))
        for one in done or ():
            if one.error is not None:
                good, text = said(one.error)
                if not (good and '65500' in text or '30000' in text or '16383' in text):
                    faults.append((f'{name}: file {one.target.stem}', type(one.error).__name__, text[:160], ''))
        file = next((file for one in done or () for file in one.outputs if file.suffix == '.tif'), None)
        if file is not None and shown is not None and max(frame.size) <= 1560:
            shape = tifffile.imread(file).shape[:2]
            if shape != (shown.height(), shown.width()):
                faults.append((f'{name}: size', 'side by side', f'{(shown.height(), shown.width())} file {shape}', ''))
    trying('collage', lambda: social_export.collage([one_picture.batch_photo(path, EditSettings())] * 2, Collage(), 300,
                                                    Target(Path(folder), 'collage', Formats(jpeg=True))))
    trying('before and after', lambda: social_export.before_after(one_picture.batch_photo(path, EditSettings(Color(exposure=.5))), Pair(), 300, Target(Path(folder), 'pair', Formats(jpeg=True))))
    for file in Path(folder).rglob('*'):
        if file.is_file():
            file.unlink()
    trying('lens move', lambda: lens_move.follow(EditSettings(crop=(.1, .1, .8, .8)), path, LEGACY, replace(LEGACY, distortion=50.)))
    return faults, count, ''


def shapes(folder):
    random = np.random.default_rng(5)
    made = {}

    def picture(h, w):
        base = cv2.resize(random.integers(0, 65535, (max(1, min(h, 9)), max(1, min(w, 9)), 3), dtype=np.uint16), (w, h), interpolation=cv2.INTER_LINEAR)
        return base.reshape(h, w, 3)
    for h, w in ((1, 1), (1, 9), (9, 1), (6, 9), (2, 2), (3, 300), (31, 17), (120, 8000), (9000, 40), (60, 20000)):
        image = picture(h, w)
        eight = (image >> 8).astype(np.uint8)
        name = f'{w}x{h}'
        made[f'{name}.png'] = lambda path, eight=eight: Image.fromarray(eight).save(path)
        if max(h, w) < 400:
            made[f'{name}.jpg'] = lambda path, eight=eight: Image.fromarray(eight).save(path, quality=95)
            made[f'{name}_16.tif'] = lambda path, image=image: tifffile.imwrite(path, image, photometric='rgb')
    image = picture(90, 140)
    eight, alpha = (image >> 8).astype(np.uint8), np.linspace(0, 65535, 90 * 140).reshape(90, 140, 1).astype(np.uint16)
    made.update({
        'grey8.png': lambda path: Image.fromarray(eight[..., 0]).save(path), 'grey8.jpg': lambda path: Image.fromarray(eight[..., 0]).save(path),
        'grey16.png': lambda path: cv2.imwrite(str(path), image[..., 0]), 'grey16.tif': lambda path: tifffile.imwrite(path, image[..., 0], photometric='minisblack'),
        'alpha8.png': lambda path: Image.fromarray(np.dstack((eight, (alpha >> 8).astype(np.uint8)))).save(path),
        'alpha16.png': lambda path: cv2.imwrite(str(path), np.dstack((image, alpha))),
        'alpha16.tif': lambda path: tifffile.imwrite(path, np.dstack((image, alpha)), photometric='rgb', extrasamples=['unassalpha']),
        'grey_alpha.png': lambda path: Image.fromarray(np.dstack((eight[..., 0], (alpha[..., 0] >> 8).astype(np.uint8)))).save(path),
        'palette.png': lambda path: Image.fromarray(eight).quantize(16).save(path), 'cmyk.jpg': lambda path: Image.fromarray(eight).convert('CMYK').save(path),
        'black.jpg': lambda path: Image.fromarray(eight * 0).save(path), 'white.tif': lambda path: tifffile.imwrite(path, image * 0 + 65535, photometric='rgb'),
        'float.tif': lambda path: tifffile.imwrite(path, (image / 65535).astype(np.float32), photometric='rgb'),
        'webp.webp': lambda path: Image.fromarray(eight).save(path)})
    for name, make in made.items():
        make(folder / name)
        yield folder / name


def damaged(folder, seed, photos):
    random = np.random.default_rng(int(seed))
    for photo in map(Path, photos):
        data = photo.read_bytes()
        size = len(data)
        ways = {'cut10': data[:size // 10], 'cut60': data[:size * 6 // 10], 'cut99': data[:size - max(2, size // 100)], 'cut300': data[:300], 'empty': b''}
        for name, span, count in (('head', min(size, 4096), 12), ('first', min(size, 200000), 200), ('everywhere', size, 2000), ('zeros', size, 0)):
            other = bytearray(data)
            if count:
                for at in random.integers(8, span, count):
                    other[at] = int(random.integers(256))
            else:
                other[size // 3:size // 2] = bytes(size // 2 - size // 3)
            ways[name] = bytes(other)
        ways['wrong ending'] = None
        for name, content in ways.items():
            path = folder / f'{photo.stem} {name}{photo.suffix}'
            if content is None:
                if photo.suffix.lower() not in ('.jpg', '.png'):
                    continue
                path = folder / f'{photo.stem} {name}.tif'
                content = data
            path.write_bytes(content)
            yield path
            path.unlink()


def main(kind, target, *rest):
    faulthandler.enable()
    one_picture.stand_ins()
    accelerator.set_enabled(False)
    target = Path(target)
    done = json.loads(target.read_text()) if target.is_file() else {}
    with TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        folder = Path(folder)
        model_store.configure_store(folder / 'data' / 'models')
        cv2.imwrite(str(folder / 'sky.png'), one_picture.new_sky()[..., ::-1])
        sky = sky_store.add(folder / 'sky.png')
        photos = folder / 'photos'
        photos.mkdir()
        for path in shapes(photos) if kind == 'shapes' else damaged(photos, *rest[:1], rest[1:]):
            if path.name in done:
                continue
            began = time.time()
            target.with_suffix('.now').write_text(path.name)       # (which one it was, should the process end)
            faults, count, message = through(path, sky, folder / 'out', None if kind == 'shapes' else ('all', 'sky', 'parts') if path.stat().st_size < 9_000_000 else ('sky', 'shade'))
            done[path.name] = dict(count=count, message=message, faults=faults)
            target.write_text(json.dumps(done, indent=1, ensure_ascii=False))
            print(path.name, count, message[:150] or 'opened', '|', *(('FAULT', *faults) if faults else ('good',)), f'{time.time() - began:.0f} s', flush=True)
    print(len(done), 'photos,', sum(item['count'] for item in done.values()), 'steps,', sum(bool(item['faults']) for item in done.values()), 'with a fault')


if __name__ == '__main__':
    main(*sys.argv[1:])
