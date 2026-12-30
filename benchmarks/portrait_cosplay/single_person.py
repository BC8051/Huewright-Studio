"""Retouching one person of several (tone_relay/one_person.py), measured on photos.

    python benchmarks/portrait_cosplay/single_person.py others PHOTO ... [--megapixels 0] [--out RESULT.json]
    python benchmarks/portrait_cosplay/single_person.py same   PHOTO ... [--out RESULT.json]
    python benchmarks/portrait_cosplay/single_person.py time   PHOTO [--megapixels 24] [--persons 3]
    python benchmarks/portrait_cosplay/single_person.py persons PHOTO ... --pictures FOLDER

`others`: everybody has a light retouch; then every person in turn gets strong values of his own: skin, eyes, teeth and
make-up together, and the shape of the face by itself. Told is the largest difference (of 65535, any channel) between the
two pictures at the size of the photo inside what belongs to each of the OTHER persons: the box of the face with the hair
around it (half a face wider on each side, .7 higher), without the same box of the person who was changed; and the face's own contour from the face mesh, where the
two contours do not overlap. Neither is told by the labels under test. Also told: how much of the changed person's own face did change.
`same`: the preview, the view at 100 %, the exported file, and the file of a photo nobody has opened, the last three to
the bit; and the same person after a crop, a quarter turn, a mirror image and a straightening.
`time`: seconds and the peak of the memory, one process per row. No photo belongs into the repository.
"""
import argparse
from dataclasses import replace
import json
from pathlib import Path
import resource
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tone_relay import one_person                                                      # noqa: E402
from tone_relay.color import Color, build_cube                                          # noqa: E402
from tone_relay.edit_state import EditSettings                                          # noqa: E402
from tone_relay.exports import Formats, export_photo                                    # noqa: E402
from tone_relay.film import Film                                                        # noqa: E402
from tone_relay.geometry import Geometry                                                # noqa: E402
from tone_relay.imaging import Optics, load_photo, resize_photo                          # noqa: E402
from tone_relay.preview import PreviewRenderer                                          # noqa: E402
from tone_relay.retouch import Retouch, analyze, render_retouch                          # noqa: E402

SIDE = 1560
LIGHT = Retouch(smooth=.2, redness=.2)
STRONG = dict(smooth=1., skin_even=.8, skin_relief=.3, redness=1., acne=1., shine=.8, cool_skin=1., local_dodge=.8, local_burn=.8,
              eye_light=1., eye_detail=1., eye_white=1., eye_veins=1., under_eye_tone=1., under_eye_relief=.8, redeye=1.,
              teeth_white=1., lips=1., blush=1., eye_makeup=1., hair_light=1.)
SHAPE = dict(jaw=-1., face_width=-1., eyes=1., face_length=.6)
PLAIN = (None, .65, .85, .4, Color())


def edited(place, values, everybody=LIGHT):
    return one_person.kept(everybody, place, replace(one_person.seen(everybody, place), **values))


def reshaped(place, values, everybody=LIGHT):
    seen = one_person.seen(everybody, place)
    return one_person.kept(everybody, place, replace(seen, shape=replace(seen.shape, **values)))


def head_box(face, shape):
    h, w = shape
    x, y, fw, fh = face[:4] * (w, h, w, h)
    return max(0, int(x - .5 * fw)), max(0, int(y - .7 * fh)), min(w, int(x + 1.5 * fw)), min(h, int(y + 1.25 * fh))


def contour(frame, face, shape):
    from tone_relay.skin_steps import FACE_OVAL, _mesh
    points, mask = _mesh(frame, face), np.zeros(shape, np.uint8)
    if points is not None:
        scale = (shape[1] / frame.shape[1], shape[0] / frame.shape[0])
        cv2.fillPoly(mask, [np.round(points[list(FACE_OVAL)] * scale).astype(np.int32)], 1)
    return mask > 0 if points is not None else None


def enlarged(path, megapixels, folder):
    if not megapixels:
        return path
    source = cv2.imread(str(path))
    scale = (megapixels * 1e6 / (source.shape[0] * source.shape[1])) ** .5
    target = Path(folder) / f'{path.stem}_{megapixels:g}.jpg'
    cv2.imwrite(str(target), cv2.resize(source, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA),
                [cv2.IMWRITE_JPEG_QUALITY, 94])
    return target


def others(options):
    rows = []
    for path in options.photos:
        full, small = load_photo(path).image, load_photo(path, SIDE).image
        analysis = analyze(small)
        people, shape = one_person.of(analysis), full.shape[:2]
        faces = [(number, analysis.faces[person.face]) for number, person in enumerate(people.persons) if person.face is not None]
        boxes = {number: head_box(face, shape) for number, face in faces}
        rims = {number: contour(small, face, shape) for number, face in faces}
        before = render_retouch(full, LIGHT, (), analysis)
        row = {'photo': path.name, 'megapixels': round(full.shape[0] * full.shape[1] / 1e6, 1), 'persons': len(people.persons), 'changed': []}
        for number, person in enumerate(people.persons):
            for kind, cfg in (('skin', edited(person.place, STRONG)), ('shape', reshaped(person.place, SHAPE))):
                if kind == 'shape' and person.face is None:
                    continue
                after = render_retouch(full, cfg, (), analysis)
                apart = np.abs(after.astype(np.int32) - before).max(-1)
                worst = {}
                for other, (x0, y0, x1, y1) in boxes.items():
                    if other == number:
                        continue
                    part = apart[y0:y1, x0:x1].copy()
                    if number in boxes:             # (what lies in both boxes may be either's hair)
                        a, b, c, d = boxes[number]
                        part[max(0, b - y0):max(0, d - y0), max(0, a - x0):max(0, c - x0)] = 0
                    rim = rims[other]
                    if rim is not None and rims.get(number) is not None:
                        rim = rim & ~rims[number]
                    worst[other + 1] = int(part.max()) if part.size else 0, int(apart[rim].max()) if rim is not None and rim.any() else 0
                own = rims.get(number)
                row['changed'].append({'person': number + 1, 'what': kind, 'face': person.face is not None,
                                       'others (box, contour)': worst,
                                       'own face changed %': round(100 * float((apart[own] > 257).mean()), 1) if own is not None else None})
        flat = [value for item in row['changed'] for pair in item['others (box, contour)'].values() for value in pair]
        row['worst'] = max(flat, default=0)
        rows.append(row)
        print(json.dumps(row), flush=True)
    print('worst of all:', max(row['worst'] for row in rows), 'in', len(rows), 'photos,', sum(len(row['changed']) for row in rows), 'edits')
    if options.out:
        options.out.write_text(json.dumps(rows, indent=1))


def shown(image, cfg, analysis, frame, geometry=None, **more):
    return PreviewRenderer(gpu=False, scopes=False).render(image, PLAIN, Optics(), cfg, (), analysis, Film(), origin=frame, **more)[0]


def same(options):
    rows = []
    for path in options.photos:
        full, small = load_photo(path).image, load_photo(path, SIDE).image
        analysis = analyze(small)
        people = one_person.of(analysis)
        number = max(range(len(people.persons)), key=lambda i: people.persons[i].size[0] if people.persons[i].face is not None else 0)
        place = people.persons[number].place
        cfg = edited(place, {name: value * .7 for name, value in STRONG.items()})
        cfg = replace(cfg, shape=reshaped(place, {'jaw': -.5}).shape)
        cube, state = build_cube(*PLAIN), EditSettings(portrait=cfg)
        with TemporaryDirectory() as folder:
            opened, = export_photo(path, Path(folder), 'opened', Formats(tiff=True), cube, Optics(), cfg, (), analysis, state=state)
            unseen, = export_photo(path, Path(folder), 'unseen', Formats(tiff=True), cube, Optics(), cfg, (), None, state=state)
            opened, unseen = (load_photo(file).image for file in (opened, unseen))
        preview, detail = shown(small, cfg, analysis, small), shown(full, cfg, analysis, small)
        reduced = resize_photo(detail, SIDE)
        row = {'photo': path.name, '100 % view = file': bool(np.array_equal(detail, opened)),
               'never opened = file': bool(np.array_equal(unseen, opened)),
               'preview and file, > 4 of 255, %': round(100 * float((np.abs(preview.astype(np.int32) - reduced).max(-1) > 4 * 257).mean()), 3)}
        plain = render_retouch(full, LIGHT, (), analysis)
        # The finished picture turned, mirrored, straightened and cropped: the same person, wherever he lies now.
        from tone_relay.geometry import apply_pixels
        for name, shape in (('turned', Geometry(turns=1)), ('mirrored', Geometry(flip=True)), ('straightened', Geometry(angle=4.))):
            a, b = apply_pixels(opened, shape), apply_pixels(plain, shape)
            changed = np.abs(a.astype(np.int32) - b).max(-1) > 257
            own = apply_pixels(np.repeat(cv2.resize((people.labels == number + 1).astype(np.uint16) * 65535, full.shape[1::-1])[..., None], 3, -1), shape)
            row[name + ': changed pixels that are his, %'] = round(100 * float((own[..., 0][changed] > 0).mean()), 1)
        rows.append(row)
        print(json.dumps(row), flush=True)
    if options.out:
        options.out.write_text(json.dumps(rows, indent=1))


def time_one(path, kind, persons):
    def timed(work):
        start = time.perf_counter()
        result = work()
        return result, round(time.perf_counter() - start, 3)
    seconds, small = {}, load_photo(path, SIDE).image
    analysis, seconds['analysis'] = timed(lambda: analyze(small))
    values = dict(smooth=.6, redness=.5, acne=.6, eye_white=.4, lips=.3)
    everybody = replace(Retouch(), **values)
    cfg = everybody
    if kind != 'everybody':
        people, seconds['telling them apart'] = timed(lambda: one_person.of(analysis))
        with_face = [person for person in people.persons if person.face is not None][:persons]
        for step, person in enumerate(with_face if kind == 'persons' else with_face[:1]):
            cfg = one_person.kept(cfg, person.place, replace(one_person.seen(cfg, person.place), smooth=.1 * step + .15, lips=.6 + .1 * step))
    settled, live = PreviewRenderer(gpu=False), PreviewRenderer(live=True)
    output, seconds['preview'] = timed(lambda: settled.render(small, PLAIN, Optics(), cfg, (), analysis, Film()))
    drags = []
    for step in range(12):
        moved = replace(cfg, smooth=.3 + step / 50) if kind == 'everybody' else one_person.kept(
            cfg, with_face[0].place, replace(one_person.seen(cfg, with_face[0].place), smooth=.3 + step / 50))
        drags.append(timed(lambda: live.render(small, PLAIN, Optics(), moved, (), analysis, Film(), cached_ai=output[4], workers=2))[1])
    seconds['drag frame'] = float(np.median(drags[2:]))
    full = load_photo(path).image
    _, seconds['100 % view'] = timed(lambda: shown(full, cfg, analysis, small))
    del full
    with TemporaryDirectory() as folder:
        _, seconds['export'] = timed(lambda: export_photo(path, Path(folder), 'x', Formats(jpeg=True), build_cube(*PLAIN), Optics(), cfg, (), analysis,
                                                          state=EditSettings(portrait=cfg)))
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 if sys.platform != 'darwin' else 1 << 20)
    print(json.dumps({'kind': kind, **seconds, 'peak MB': round(peak)}), flush=True)


def time_all(options):
    if options.one:
        return time_one(options.photos[0], options.one, options.persons)
    with TemporaryDirectory() as folder:
        for path in options.photos:
            source = enlarged(path, options.megapixels, folder)
            for kind in ('everybody', 'one', 'persons'):
                print(path.name, end=' ', flush=True)
                subprocess.run([sys.executable, __file__, 'time', str(source), '--one', kind, '--persons', str(options.persons)], check=True)


def persons(options):
    colours = np.array([(0, 0, 0), (80, 80, 255), (80, 255, 80), (255, 120, 60), (60, 230, 255), (255, 80, 255), (255, 255, 80), (160, 160, 255),
                        (120, 255, 200), (0, 120, 255), (200, 80, 120)] * 4, np.float32)
    options.pictures.mkdir(parents=True, exist_ok=True)
    for path in options.photos:
        small = load_photo(path, SIDE).image
        analysis = analyze(small)
        people = one_person.of(analysis)
        picture = (resize_photo(small, one_person.SIDE) >> 8).astype(np.float32)[..., ::-1].copy()
        there = people.labels > 0
        picture[there] = picture[there] * .6 + colours[people.labels[there]] * .4
        h, w = picture.shape[:2]
        for number, person in enumerate(people.persons, 1):
            at = int(person.place[0] * w) - 12, int(person.place[1] * h) + 12
            for colour, width in (((0, 0, 0), 7), ((255, 255, 255), 3)):
                cv2.putText(picture, f'{number}' + ('' if person.face is not None else '-'), at, 0, 1.4, colour, width)
        cv2.imwrite(str(options.pictures / f'{path.stem}.jpg'), picture.astype(np.uint8))
        print(path.name, len(analysis.faces), 'faces', len(people.persons), 'persons')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('others', 'same', 'time', 'persons'))
    parser.add_argument('photos', type=Path, nargs='+')
    parser.add_argument('--megapixels', type=float, default=24)
    parser.add_argument('--persons', type=int, default=3)
    parser.add_argument('--pictures', type=Path, default=Path('persons'))
    parser.add_argument('--out', type=Path)
    parser.add_argument('--one', help=argparse.SUPPRESS)
    options = parser.parse_args()
    {'others': others, 'same': same, 'time': time_all, 'persons': persons}[options.command](options)


if __name__ == '__main__':
    main()
