"""Are the exported files the ones of a released version, byte for byte?

    python same_files.py write <tree> <out.json> [--raw <RAW file>...] [--quick]     once with each tree
    python same_files.py compare <released.json> <this.json>

For each case (crop, geometry, lens blur, a match on parts, the content guard, film, a negative, lamps, grain, retouching; each output
type; reduced, sharpened, with a watermark; one photo and a batch) the SHA-256 of every file an export writes, and its name. The only
thing that differs from run to run is the second in which the ICC profile was made: it is set to a fixed one here. The networks of the lens blur and of the lamps are stood in for by plain arithmetic, the same in both trees: what is compared is the
way of the pixels through the export. One process per tree: the module names are the same.
"""
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


def use(tree):
    sys.path.insert(0, str(Path(tree).resolve()))
    import tone_relay
    assert Path(tone_relay.__file__).resolve().is_relative_to(Path(tree).resolve()), tone_relay.__file__
    from PIL import ImageCms
    from tone_relay import batch, exports, imaging      # noqa: F401 - they hold the profile by its name
    raw = bytearray(imaging.SRGB_PROFILE.tobytes())
    raw[24:36] = b'\x07\xea\0\1\0\1' + b'\0' * 6
    former, fixed = imaging.SRGB_PROFILE, ImageCms.ImageCmsProfile(BytesIO(bytes(raw)))
    for module in list(sys.modules.values()):
        if getattr(module, 'SRGB_PROFILE', None) is former:
            module.SRGB_PROFILE = fixed
    import cv2
    import numpy as np
    from tone_relay import ai_masks, depth, lens_analysis

    def estimate(image, _gpu, cache, _model):
        height, width = image.shape[:2]
        size = tuple(max(14, 14 * round(side * 518 / max(height, width) / 14)) for side in (width, height))
        relative = cv2.resize(image, size, interpolation=cv2.INTER_CUBIC).astype(np.float32).sum(2) / 1e4
        return np.clip(relative / 20, 0, 1), relative, 'CPU'

    def maps(image, _settings, **_):
        small = cv2.resize(image, (512, 512), interpolation=cv2.INTER_AREA).astype(np.float32) / 65535
        near = np.tile(np.linspace(0, 1, 512, dtype=np.float32), (512, 1))
        return lens_analysis.LensMaps(near, cv2.GaussianBlur((small[..., 0] > .5).astype(np.float32), (0, 0), 4.), None, ('CPU',) * 3, ('x',) * 3)
    depth._estimate, depth.ready, lens_analysis.analyze = estimate, lambda: True, maps
    ai_masks._u2net = lambda image, *_: cv2.resize(image, (320, 320), interpolation=cv2.INTER_AREA)[..., 0].astype(np.float32) / 65535


def cases(folder, raws, quick):
    """(name, photo, settings, formats)"""
    import numpy as np
    from PIL import Image
    from tone_relay.color import Color, fit_match
    from tone_relay.content_guard import ContentGuard
    from tone_relay.edit_state import EditSettings
    from tone_relay.exports import Formats
    from tone_relay.film import BUILTINS, Film
    from tone_relay.film_negative import Negative
    from tone_relay.geometry import Geometry
    from tone_relay.imaging import LightMask, Optics, StudioLight, load_photo
    from tone_relay.lens_blur import LensBlur
    from tone_relay.output_finish import EncodingOptions, Sharpening, Watermark
    from tone_relay.retouch import Retouch
    assets = Path(sys.modules['tone_relay'].__file__).with_name('assets')
    person = folder / 'person.jpg'
    exif = Image.Exif()
    exif[271], exif[272], exif[315] = 'FUJIFILM', 'X-T5', 'Wei Lin'
    Image.open(assets / 'demo_source.jpg').convert('RGB').resize((1500, 1500)).save(person, quality=96, exif=exif)
    look = fit_match(load_photo(person, 1560).image, load_photo(assets / 'demo_reference.jpg', 1560).image, 'scene')
    matched = dict(match=look, tone=70, chroma=80, skin=30, match_mode='scene', fitted_mode='scene')
    mark = np.zeros((40, 120, 4), np.uint8)
    mark[8:32, 10:110] = 255, 240, 200, 220
    screen = Sharpening('screen', .6)
    web = Formats(jpeg=True, long_edge=900, sharpening=screen, watermark=Watermark(mark), plain_names=True,
                  encoding=EncodingOptions(jpeg_quality=88, jpeg_subsampling=2, preserve_metadata=True))
    every = Formats(tiff=True, png=True, jpeg=True, webp=True, psd=True, linear_dng=True, cube=True, long_edge=1000, sharpening=screen,
                    encoding=EncodingOptions(preserve_metadata=True))
    whole = Formats(tiff=True, plain_names=True)
    grade = Color(exposure=.3, contrast=.2, saturation=.15)
    found = [
        ('plain', person, EditSettings(), web), ('every type', person, EditSettings(grade=grade), every),
        ('editable', person, EditSettings(grade=grade, optics=Optics(vignette=.3)), Formats(editable_dng=True, tiff=True)),
        ('crop and turn', person, EditSettings(grade=grade, crop=(.1, .05, .8, .9), geometry=Geometry(turns=1, angle=2.5, vertical=8.)), web),
        ('crop, full size', person, EditSettings(crop=(.1, .05, .8, .9)), replace(whole, png=True)),
        ('lens blur', person, EditSettings(optics=Optics(lens=LensBlur(enabled=True, amount=.6))), web),
        ('lamps', person, EditSettings(optics=Optics(studio_lights=(StudioLight(kind='spot', x=.2, y=.3, tilt=40., azimuth=200., strength=.8),),
                                                     light_model=2, light_ambient=.4)), web),
        ('match', person, EditSettings(**matched, grade=grade), web),
        ('match, guard', person, EditSettings(**matched, match_guard=ContentGuard()), web),
        ('match on parts', person, EditSettings(**matched, match_regions=('skin', 'hair')), web),
        ('film', person, EditSettings(film=Film.for_preset(BUILTINS['portra400'])), web),
        ('grain and glow', person, EditSettings(optics=Optics(grain=.5, glow=.3, texture=.3, clarity=.2)), web),
        ('negative', person, EditSettings(negative=Negative('color', (.02, .02), .2, 1.1)), web),
        ('retouch', person, EditSettings(portrait=Retouch(smooth=.5, acne=.6, eye_white=.4)), web),
        ('mask', person, EditSettings(optics=Optics(masks=(LightMask('radial', (.4, .4), (.7, .7), exposure=.8),))), web)]
    if quick:
        found = [case for case in found if case[0] in ('plain', 'every type', 'crop and turn', 'match on parts')]
    for raw in raws:
        found += [(f'{Path(raw).name}, small', Path(raw), EditSettings(grade=grade, crop=(.1, .1, .7, .8)), web),
                  (f'{Path(raw).name}, whole', Path(raw), EditSettings(film=Film.for_preset(BUILTINS['portra400'])), replace(whole, jpeg=True))]
    return found


def entry(photo, state, preview):
    from tone_relay.batch import BatchPhoto
    return BatchPhoto(photo, preview, state.grade, state.optics, state.portrait, state.strokes, None, state.match, state.tone / 100,
                      state.chroma / 100, state.skin / 100, state.match_mode, state.fitted_mode, state.film, state.raw, state.negative,
                      state.match_p1, state.match_guard, state.crop, state.geometry, state.lens_kept, state.match_regions)


def write(tree, target, raws=(), quick=False):
    use(tree)
    from tone_relay.batch import process_batch
    from tone_relay.color import build_cube
    from tone_relay.exports import export_photo
    found = {}
    with TemporaryDirectory() as folder:
        folder = Path(folder)
        for name, photo, state, formats in cases(folder, raws, quick):
            began, out = time(), folder / 'out'
            for route in ('one', 'batch'):
                out.mkdir()
                if route == 'one':
                    cube = build_cube(state.match, state.tone / 100, state.chroma / 100, state.skin / 100, state.grade, film=state.film)
                    made = export_photo(photo, out, 'photo', formats, cube, state.optics, state.portrait, state.strokes, None, state=state)
                else:
                    result, = process_batch([entry(photo, state, None)], destination=out, suffix='_x', formats=formats)
                    assert not result.problems, (name, result.problems)
                    made = result.outputs
                found[f'{name} · {route}'] = {path.name: sha256(path.read_bytes()).hexdigest() for path in made}
                for path in made:
                    path.unlink()
                out.rmdir()
            print(f'{name}: {time() - began:.1f} s', flush=True)
    Path(target).write_text(json.dumps(found, indent=1))


def compare(released, this):
    before, after = (json.loads(Path(path).read_text()) for path in (released, this))
    shared = [name for name in before if name in after]
    wrong = [name for name in shared if before[name] != after[name]]
    print(f'{len(shared)} exports, {sum(len(before[name]) for name in shared)} files; {len(wrong)} exports differ', *wrong, sep='\n  ')
    return 1 if wrong or not shared else 0


if __name__ == '__main__':
    if sys.argv[1] == 'compare':
        sys.exit(compare(*sys.argv[2:4]))
    rest = sys.argv[4:]
    write(*sys.argv[2:4], [item for item in rest if not item.startswith('--')], '--quick' in rest)
