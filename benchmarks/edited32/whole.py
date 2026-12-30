"""Photos that were edited before: does a later tree keep their record, their thumbnail and every pixel of their file?

    python whole.py make <earlier tree> <records.json> <records a photo> <photo...>     random edits, stored by the earlier tree
    python whole.py write <tree> <out.json> <records.json>                              once with each tree; goes on where it stopped
    python whole.py compare <a.json> <b.json>

benchmarks/portrait_cosplay/former_edits.py goes into masks, matches and retouching on the ordinary develop. This one goes through what
stands before and after them, on RAW files: the develop's settings (looks, noise, white balance, lens correction, manual distortion), turns,
geometry and crop, film looks, lamps, and the batch that writes the file. For each record: the bytes the tree writes for what it read, the
name and the pixels of the thumbnail, and the pixels of a 16-bit TIFF at full size."""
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


def make(tree, target, each, photos):
    use(tree)
    import numpy as np
    from tone_relay.color import Color
    from tone_relay.edit_state import EditSettings, encode_state
    from tone_relay.film import BUILTINS, Film
    from tone_relay.geometry import Geometry
    from tone_relay.imaging import LightMask, Optics
    from tone_relay.raw_engine import LEGACY
    from tone_relay.relight import StudioLight
    from tone_relay.retouch import Stroke
    random = np.random.default_rng(3203)
    number = lambda low, high: round(float(random.uniform(low, high)), 3)       # noqa: E731
    choose = lambda values: values[int(random.integers(len(values)))]           # noqa: E731
    films = list(BUILTINS.values())
    records = []
    for index in range(each * len(photos)):
        photo = photos[index % len(photos)]
        raw = replace(LEGACY, lens_correction=choose(('embedded', 'embedded', 'always', 'vignetting', 'off')),
                      look=choose(('standard', 'standard', 'adaptive', 'scene', 'camera')), colour_noise=number(0, 1), sharpen=number(0, 1.2))
        if random.random() < .4:
            raw = replace(raw, wb_kelvin=int(random.integers(3200, 8000)))
        if random.random() < .3:
            raw = replace(raw, distortion=number(-40, 40))
        optics = Optics(clarity=number(-.4, .5), vignette=number(-.5, .3), dehaze=number(-.2, .4))
        if random.random() < .6:
            masks = tuple(LightMask(choose(('linear', 'radial')), (number(.1, .9), number(.1, .9)), (number(.1, .9), number(.1, .9)), exposure=number(-1, 1))
                          for _ in range(int(random.integers(1, 3))))
            optics = replace(optics, masks=masks)
        if random.random() < .3:
            optics = replace(optics, studio_lights=(StudioLight(x=number(.2, .8), y=number(.2, .8), use_depth=False),))
        settings = dict(raw=raw, optics=optics, grade=Color(exposure=number(-.5, .5), contrast=number(-.3, .3), warmth=number(-.3, .3)))
        if random.random() < .5:
            left, top = number(0, .3), number(0, .3)
            settings['crop'] = left, top, left + number(.4, .6), top + number(.4, .6)
        if random.random() < .5:
            settings['geometry'] = Geometry(turns=int(random.integers(4)), flip=bool(random.random() < .3), angle=number(-5, 5), vertical=number(-20, 20))
        if random.random() < .4:
            settings['film'] = Film(choose(films), amount=number(.3, 1))
        if random.random() < .3:
            settings['strokes'] = (Stroke('heal', ((number(.2, .8), number(.2, .8)),), .012, .9),)
        records.append({'photo': str(Path(photo).resolve()), 'record': base64.b64encode(encode_state(EditSettings(**settings))).decode()})
    Path(target).write_text(json.dumps(records))
    print(len(records), 'records')


def write(tree, target, records):
    use(tree)
    import inspect
    from tone_relay import look_thumbnail
    from tone_relay.batch import BatchPhoto, process_batch
    from tone_relay.edit_state import decode_state, encode_state, look_digest
    from tone_relay.exports import Formats
    import tifffile
    target = Path(target)
    done = json.loads(target.read_text()) if target.is_file() else {}
    by_photo = 'path' in inspect.signature(encode_state).parameters          # (since 3.2 the record depends on the kind of file)
    for index, item in enumerate(json.loads(Path(records).read_text())):
        if str(index) in done:
            continue
        began, path = time.time(), Path(item['photo'])
        state = decode_state(base64.b64decode(item['record']), path=path)
        again = encode_state(state, path=path) if by_photo else encode_state(state)
        found = {'record': sha256(again).hexdigest()[:20], 'name': look_digest(state, path), 'thumbnail': digest(look_thumbnail.render(path, state))}
        values = {field.name: getattr(state, field.name) for field in fields(BatchPhoto) if hasattr(state, field.name)}
        photo = BatchPhoto(**{**values, 'source': path, 'preview': None, 'analysis': None, 'protect': state.skin / 100,
                              'tone': state.tone / 100, 'chroma': state.chroma / 100})
        with TemporaryDirectory() as folder:
            one, = process_batch([photo], None, destination=folder, suffix='_x', formats=Formats(tiff=True))
            found['file'] = digest(tifffile.imread(one.outputs[0])) if one.outputs else f'{one.problems}'
        done[str(index)] = found
        target.write_text(json.dumps(done, indent=1))
        print(index, path.name, state.raw.lens_correction, state.raw.look, f'{time.time() - began:.1f} s', flush=True)


if __name__ == '__main__':
    if sys.argv[1] == 'make':
        make(sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5:])
    elif sys.argv[1] == 'write':
        write(*sys.argv[2:5])
    else:
        sys.exit(compare(*sys.argv[2:4]))
