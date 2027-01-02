"""Edits stored by 3.2.0, with everything that version has in a mask: does 3.3 keep record, XMP and every pixel?

    python old32.py make <tree of 3.2.0> <work folder> <count> <seed> <model store>
    python old32.py write <tree> <work folder> <out.json> <model store> [how many now]    once with each tree, in one boot
    python old32.py compare <a.json> <b.json>

`make` runs with the source of 3.2.0: pictures (generated, or of the program's own demo photo; a RAW written byte by byte) and
records with every kind of mask, the old 聯集 / 交集 / 扣除 with every AI kind, components of every kind and mode, the colour
wheels, 紋理 and 清晰度 of a mask, and beside them what `benchmarks/integration32/one_picture.py` of that tree draws at random
(a replaced sky, scene effects, single persons retouched, a colour template, crop and geometry, film, coloured mist), RAW looks
with a film profile. It stores the record and the `.xmp` that version writes for it.

`write`, for each record: the bytes this tree writes for what it read (record and .xmp), whether they are the stored ones, the
settled preview, a drag frame, the photo at full size (the 100 % view), a region of it as the window asks for one, the file as the
window writes it, the TIFF (16 bit) and the JPEG of a photo nobody opened (the batch).

The model store names the models both trees use (the same files): the scene model and BiRefNet Lite when they are staged there.
The depth model is not in the source package: `depth` of integration32/old_edits.py gives both the same made-up depth."""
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
HERE = Path(__file__).resolve().parent


def use(tree):
    tree = Path(tree).resolve()
    sys.path[:0] = [str(tree), str(tree / 'tests'), str(tree / 'benchmarks' / 'integration32'), str(tree / 'benchmarks' / 'portrait_cosplay')]
    import tone_relay
    assert Path(tone_relay.__file__).resolve().is_relative_to(tree), tone_relay.__file__
    return tree


def digest(image):
    return sha256(str(image.dtype).encode() + str(image.shape).encode() + image.tobytes()).hexdigest()[:20]


def pictures(tree, folder):
    """The photos: one person, two persons, outdoors, turned by its EXIF, a 16-bit TIFF, a RAW."""
    import cv2
    import numpy as np
    from PIL import Image
    import tifffile
    import synthetic_raw301 as raw
    from rig import outdoors
    folder.mkdir(parents=True, exist_ok=True)
    demo = np.asarray(Image.open(tree / 'tone_relay/assets/demo_source.jpg').convert('RGB'))
    large = lambda pixels, times: cv2.resize(pixels, None, fx=times, fy=times, interpolation=cv2.INTER_CUBIC)      # noqa: E731
    save = lambda name, pixels, **more: Image.fromarray(pixels).save(folder / name, quality=94, **more)             # noqa: E731
    save('one.jpg', large(demo, 3.6))
    save('two.jpg', large(np.hstack((demo[:, 30:420], (demo[:, 420:30:-1] * .85).astype(np.uint8))), 2.6))
    save('out.jpg', outdoors(3, (1300, 1900)))
    turned = Image.Exif()
    turned[0x0112] = 6
    save('turned.jpg', outdoors(11, (900, 1350)), exif=turned)
    tifffile.imwrite(folder / 't16.tif', large(outdoors(20), 2.5).astype(np.uint16) * 257, photometric='rgb')
    scene = raw.scene(1800, 1200, seed=5)
    scene[:500] = scene[:500] * .4 + .6 * np.float32((.55, .7, .95))            # (something of a sky)
    raw.write_raw(folder / 'raw.dng', sensor=raw.mosaic(scene), jpeg=raw.jpeg_of(scene))
    return [folder / name for name in ('one.jpg', 'two.jpg', 'out.jpg', 'turned.jpg', 't16.tif', 'raw.dng')]


def make(tree, work, count, seed, models):
    tree, work = use(tree), Path(work).resolve()
    import cv2
    import numpy as np
    import old_edits
    import one_picture
    from test_sky32 import new_sky
    from tone_relay import model_store, sidecar, sky_store
    from tone_relay.ai_masks import AI_MASK_LABELS
    from tone_relay.color import GradeWheel
    from tone_relay.color_gpu import accelerator
    from tone_relay.edit_state import CatalogMark, encode_state
    from tone_relay.film import BUILTINS, Film
    from tone_relay.imaging import MASK_OPERATIONS, MASK_PART_MODES, RAW_EXTS, LightMask, MaskPart, load_photo
    from tone_relay.raw_engine import LEGACY
    from tone_relay.retouch import analyze
    accelerator.set_enabled(False)
    model_store.configure_store(models)
    old_edits.depth()
    one_picture.stand_ins()
    photos = pictures(tree, work / 'photos')
    cv2.imwrite(str(work / 'sky.png'), new_sky()[..., ::-1])
    person = load_photo(tree / 'tone_relay' / 'assets' / 'demo_source.jpg').image
    shared = {'sky': sky_store.add(work / 'sky.png'), 'other': np.ascontiguousarray(person[..., [2, 0, 1]])}
    kinds = ['linear', 'radial', 'brush', *AI_MASK_LABELS]
    ai = list(AI_MASK_LABELS)
    plain, records = {}, []
    for index in range(count):
        path = photos[index % len(photos)]
        random = np.random.default_rng([seed, index])
        number = lambda low, high: round(float(random.uniform(low, high)), 3)       # noqa: E731
        choose = lambda values: values[int(random.integers(len(values)))]           # noqa: E731
        chance = lambda share: random.random() < share                              # noqa: E731
        point = lambda: (number(.1, .9), number(.1, .9))                            # noqa: E731
        strokes = lambda: tuple((number(.02, .12), chance(.3), tuple(point() for _ in range(int(random.integers(1, 4))))) for _ in range(int(random.integers(1, 3))))   # noqa: E731
        if path not in plain:
            photo = load_photo(path, one_picture.SIDE)
            plain[path] = photo, analyze(photo.image)
        about, state = one_picture.settings_for(path, *plain[path], random, shared)
        about = [name for name in about if name != 'masks']

        def part(row):
            kind = kinds[(index * 7 + row * 5 + 1) % len(kinds)] if chance(.7) else choose(kinds)
            return MaskPart(kind, MASK_PART_MODES[(index + row) % 3], point(), point(), number(0, 1), chance(.3), strokes() if kind == 'brush' else ())

        def mask(row):
            kind = kinds[(index * 3 + row) % len(kinds)]
            operation = MASK_OPERATIONS[(index + row) % 4]
            grades = {name: number(-1, 1) for name in ('contrast', 'highlights', 'shadows', 'saturation', 'temperature', 'tint') if chance(.4)}
            if chance(.4):
                grades.update(texture=number(-1, 1))
            if chance(.4):
                grades.update(clarity=number(-1, 1))
            if chance(.4):
                grades.update(wheels=tuple(GradeWheel(number(0, 359), number(0, .8), number(-.5, .5)) for _ in range(4)))
            return LightMask(kind, point(), point(), number(-1.5, 1.5), number(0, 1), chance(.3), operation=operation,
                             operand=ai[(index * 5 + row) % len(ai)] if operation != 'none' else '', strokes=strokes() if kind == 'brush' else (),
                             parts=tuple(part(row * 3 + n) for n in range((index + row) % 3)), **grades)
        masks = tuple(mask(row) for row in range(1 + index % 3))
        state = replace(state, optics=replace(state.optics, masks=masks, texture=number(-.5, .5) if chance(.3) else 0., clarity=number(-.5, .5) if chance(.3) else 0.))
        if path.suffix.lower() in RAW_EXTS and index % 2:
            state = replace(state, raw=replace(state.raw if state.raw != LEGACY else LEGACY, look='adaptive', adaptive=number(.3, 1.8)),
                            film=replace(Film.for_preset(choose(list(BUILTINS.values()))), amount=number(.4, 1)))
            about += ['adaptive look', 'film profile']
        state = one_picture.stored(state, path)
        record = encode_state(state, path=path)
        mark = CatalogMark(index % 6, f'標 {index}', index % 3 - 1)
        packets = {name: sidecar.packet_for(path, state, mark, adobe=adobe) for name, adobe in (('xmp', True), ('xmp edits', False))}
        records.append({'photo': path.name, 'about': about + [f'{m.kind}/{m.operation}:{m.operand}/{"+".join(p.kind + "." + p.mode for p in m.parts)}' for m in masks],
                        'record': base64.b64encode(record).decode(), 'mark': [mark.rating, mark.tag, mark.flag],
                        **{name: base64.b64encode(packet if isinstance(packet, bytes) else packet.encode()).decode() for name, packet in packets.items()}})
        print(index, path.name, *records[-1]['about'], flush=True)
    (work / 'records.json').write_text(json.dumps(records, indent=1, ensure_ascii=False))
    seen = {(mask.split('/')[0]) for item in records for mask in item['about'] if '/' in mask}
    print(len(records), 'records;', 'kinds of masks never made:', sorted(set(kinds) - seen))


def write(tree, work, target, models, at_most=10 ** 9):
    tree, work = use(tree), Path(work).resolve()
    import numpy as np
    from PIL import Image
    import tifffile
    import old_edits
    import one_picture
    from tone_relay import model_store, scene_effects, sidecar
    from tone_relay.batch import as_edited, process_batch
    from tone_relay.color_gpu import accelerator
    from tone_relay.edit_state import CatalogMark, decode_state, encode_state
    from tone_relay.exports import Formats, Target, export_targets
    from tone_relay.imaging import load_photo
    from tone_relay.look_thumbnail import shown
    from tone_relay.preview import PreviewRenderer
    from tone_relay.retouch import analyze, analyze_pose
    accelerator.set_enabled(False)
    model_store.configure_store(models)
    old_edits.depth()
    one_picture.stand_ins()
    target = Path(target)
    done = json.loads(target.read_text()) if target.is_file() else {}
    for index, item in enumerate(json.loads((work / 'records.json').read_text())):
        if str(index) in done or at_most <= 0:
            continue
        at_most -= 1
        began, path = time.time(), work / 'photos' / item['photo']
        record = base64.b64decode(item['record'])
        notes = {}
        state = decode_state(record, notes, path=path)
        again = encode_state(state, path=path)
        found = {'record': sha256(again).hexdigest()[:20], 'record as stored': again == record, 'notes': str(sorted(notes.items()))}
        mark = CatalogMark(*item['mark'])
        for name, adobe in (('xmp', True), ('xmp edits', False)):
            packet = base64.b64decode(item[name])
            contents = sidecar.read(packet, path)
            made = sidecar.packet_for(path, contents.state, contents.mark(), adobe=adobe)
            made = made if isinstance(made, bytes) else made.encode()
            over = sidecar.packet_for(path, contents.state, contents.mark(), old=packet, adobe=adobe)
            over = over if isinstance(over, bytes) else over.encode()
            found[name] = sha256(made).hexdigest()[:20]
            found[f'{name} as stored'] = made == packet and contents.mark() == mark and not contents.newer
            found[f'{name} over itself'] = over == packet
            found[f'{name} says the record'] = encode_state(contents.state, path=path) == record
        photo = load_photo(path, one_picture.SIDE, raw_options=state.raw, negative=state.negative, keep_wide=True)
        analysis = analyze(photo.image) if state.portrait.in_use else None
        if analysis is not None and state.portrait.needs_pose:
            analysis = analyze_pose(photo.image, analysis)
        native = load_photo(path, raw_options=state.raw, negative=state.negative).image
        colour = state.match, state.tone / 100, state.chroma / 100, state.skin / 100, state.grade, state.match_guard, state.match_regions
        settings = colour, scene_effects.facing(state.optics, state.geometry), state.portrait, tuple(state.strokes), analysis, state.film
        common = dict(frame_shape=photo.size[::-1], lens_path=path, origin=photo.image)
        renderer = PreviewRenderer(keep_going=True, scopes=False)
        settled, _, _, _, mattes = renderer.render(photo.image, *settings, **common)
        found['preview'] = digest(settled)
        found['left out'] = str(sorted((mattes.get('_skipped') or {}).items())) + str(sorted((mattes.get('_failed') or {}).items()))
        found['coarse'] = str(sorted(mattes.get('_coarse', ())))
        try:
            found['drag'] = digest(PreviewRenderer(live=True).render(photo.image, *settings, cached_ai=mattes, base=renderer.base, **common)[0])
        except Exception as error:      # noqa: BLE001 - both trees have to say the same
            found['drag'] = f'{type(error).__name__} {error}'[:120]
        large = PreviewRenderer(scopes=False, defer_v2=True, keep_going=True, rays_final=True)
        full, _, _, _, other = large.render(native, *settings, **common)
        found['100 %'] = digest(shown(full, state.geometry, state.crop))
        h, w = full.shape[:2]
        x, y = w // 5, h // 6
        region = x, y, x + min(w - x, 700), y + min(h - y, 540)
        try:
            tile = PreviewRenderer(live=True).render(native, *settings, cached_ai=other, frame_shape=photo.size[::-1], base=large.base, region=region, workers=2)[0]
            found['region'] = digest(tile)
            found['region against the 100 % view'] = str(bool(np.array_equal(tile, full[region[1]:region[3], region[0]:region[2]])))     # (a drag frame: the effect maps are of a smaller frame)
        except ValueError as error:     # (a region is not made with lens blur, rays, the guard: the window shows the whole frame then)
            found['region'] = f'{error}'[:120]
        values = one_picture.batch_photo(path, state)
        cube, _ = as_edited(values)
        taken = {}
        outcome, = export_targets(path, (Target(None, '', Formats(tiff=True), take=lambda image: taken.update(file=image.copy())),), cube,
                                  state.optics, state.portrait, state.strokes, analysis, state=state, developed=lambda: native, light_frame=photo.image)
        found['the file'] = repr(outcome.error)[:200] if outcome.error is not None else digest(taken['file'])
        if outcome.error is None:
            found['the file is the 100 % view'] = bool(np.array_equal(taken['file'], shown(full, state.geometry, state.crop)))
        with TemporaryDirectory() as folder:
            one, = process_batch([values], None, destination=folder, suffix='_x', formats=Formats(tiff=True, jpeg=True))
            for name, ending in (('tiff', '.tif'), ('jpeg', '.jpg')):
                file = next((file for file in one.outputs if Path(file).suffix == ending), None)
                found[name] = (f'{one.problems}'[:200] if file is None else digest(tifffile.imread(file)) if name == 'tiff' else digest(np.asarray(Image.open(file))))
                if file is not None and name == 'tiff' and outcome.error is None:
                    found['nobody opened is the file'] = bool(np.array_equal(tifffile.imread(file), taken['file']))
        done[str(index)] = found
        target.write_text(json.dumps(done, indent=1, ensure_ascii=False))
        wrong = [name for name, value in found.items() if value is False]
        print(index, path.name, *item['about'][-3:], '|', found['left out'], found['coarse'], '|', *(f'NOT: {name}' for name in wrong), f'{time.time() - began:.0f} s', flush=True)


def compare(first, second):
    a, b = (json.loads(Path(path).read_text()) for path in (first, second))
    shared = [key for key in a if key in b]
    other = [(key, view) for key in shared for view in a[key] if a[key][view] != b[key].get(view)]
    false = {name: [key for key in one if one[key].get(view) is False] for name, one in (('first', a), ('second', b)) for view in sorted({v for item in one.values() for v in item})
             for name in [f'{name}: not "{view}"']}
    print(f'{len(shared)} records, {sum(len(a[key]) for key in shared)} readings and pictures; {len(other)} differ')
    for item in other[:60]:
        print('  ', *item, a[item[0]][item[1]], b[item[0]].get(item[1]))
    for name, keys in false.items():
        if keys:
            print(f'   {name}: {len(keys)}', keys[:12])
    left = sorted({a[key]['left out'] for key in shared} - {'[][]'})
    print('   left out (both):', left[:6])
    return 1 if other or not shared else 0


if __name__ == '__main__':
    if sys.argv[1] == 'make':
        make(sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5]), sys.argv[6])
    elif sys.argv[1] == 'write':
        write(*sys.argv[2:6], *map(int, sys.argv[6:7]))
    else:
        sys.exit(compare(*sys.argv[2:4]))
