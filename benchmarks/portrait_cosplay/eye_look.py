"""眼影、眼線、睫毛、虹膜顏色 (tone_relay/eye_look.py): what is painted that should not be, and how long it takes.

    python eye_look.py spill FOLDER A ...     photos by the beginning of their names; every effect alone at full strength
    python eye_look.py time FOLDER A ...      seconds at the preview's size and at full size
    python eye_look.py same FOLDER A ...      100 % view, file, file of a photo never opened; turned and mirrored

Counted are pixels that change by more than 4 of 255 in a channel, of those that another part of the program knows as
    white   the white of an eye (`eye_veins.white_of`, sure of it)
    hair    hair (`match_region`, over .9)
    rims    the rims of glasses, drawn by hand (RIMS below)
Photos are not part of the program."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tone_relay import eye_look, eye_veins, match_region  # noqa: E402
from tone_relay.color import Color, as_float, build_cube, srgb_to_linear  # noqa: E402
from tone_relay.imaging import Optics, load_photo  # noqa: E402
from tone_relay.retouch import Retouch, analyze, render_retouch  # noqa: E402

EFFECTS = {'shadow': dict(eye_shadow=1., eye_shadow_size=1.), 'liner': dict(eye_liner=1., eye_liner_length=1.), 'lashes': dict(eye_lashes=1.),
           'iris': dict(iris_tint=1.)}
# {photo: [(points on the frame of 1560 px, width in pixels: a little less than the rim has)]}
RIMS = {'u_gJ5A': [([(544, 731), (559, 714), (577, 706), (598, 703), (620, 705), (638, 711)], 4), ([(549, 754), (559, 779), (577, 793), (594, 796), (618, 790), (636, 771), (643, 752), (643, 733)], 1)],
        'u_-RTT': [([(446, 546), (476, 556), (513, 576), (553, 603), (580, 623), (597, 633), (633, 637), (667, 650), (714, 672), (757, 693)], 7), ([(446, 630), (466, 650), (496, 666), (523, 670), (546, 660), (570, 635)], 3), ([(601, 652), (604, 685), (617, 712), (637, 731)], 4)]}


def whites(image, analysis):
    h, w = image.shape[:2]
    mask = np.zeros((h, w), bool)
    for (x, y), radius, outline in eye_veins.find_eyes(image, analysis):
        size = np.array((w, h), np.float64)
        centre, outline, radius = np.array((x, y)) * size - .5, np.array(outline) * size - .5, radius * w
        if radius < 5:
            continue
        x0, y0 = np.maximum(np.floor(outline.min(0) - 2.2 * radius), 0).astype(int)
        x1, y1 = np.minimum(np.ceil(outline.max(0) + 2.2 * radius), size).astype(int)
        logs = np.log2(srgb_to_linear(as_float(image[y0:y1, x0:x1])) + np.float32(eye_veins.FLOOR))
        found = eye_veins.white_of(logs, centre - (x0, y0), radius, outline - (x0, y0))
        if found is not None:
            mask[y0:y1, x0:x1] |= found[0] > .9
    return mask


def path_of(folder, name):
    return next(path for path in sorted(folder.iterdir()) if path.name.startswith(name) and path.suffix != '.json')


def spill(folder, names):
    total = {}
    for name in names:
        image = load_photo(path_of(folder, name), 1560).image
        analysis = analyze(image)
        parts = match_region.look(image)
        areas = {'white': whites(image, analysis)}
        if 'hair' in parts.outlines:
            areas['hair'] = cv2.resize(parts.share('hair'), image.shape[1::-1]) > .9
        rims = [lines for key, lines in RIMS.items() if name.startswith(key)]
        if rims:
            drawn = np.zeros(image.shape[:2], np.uint8)
            for points, wide in rims[0]:
                cv2.polylines(drawn, [np.array(points, np.int32)], False, 1, wide)
            areas['rims'] = drawn > 0
        row = {'photo': name, 'eyes': [('shut' if eye.closed else 'open') + ('' if eye.iris or eye.closed else ', no iris') for eye in
                                       eye_look._found(analysis, 'eye_look', image, eye_look.find).eyes], 'why': analysis.found['eye_look'][1].why}
        for effect, settings in EFFECTS.items():
            done = render_retouch(image, Retouch(**settings), (), analysis)
            changed = np.abs(done.astype(np.int32) - image).max(-1) > 4 * 257
            row[effect] = {'all': int(changed.sum()), **{key: f'{int((changed & area).sum())}/{int(area.sum())}' for key, area in areas.items()}}
            for key, area in areas.items():
                sums = total.setdefault((effect, key), [0, 0, 0])
                sums[0] += int((changed & area).sum())
                sums[1] += int(area.sum())
                sums[2] += bool((changed & area).any())
        print(json.dumps(row, ensure_ascii=False), flush=True)
    for key, value in total.items():
        print(*key, 'changed', value[0], 'of', value[1], 'on', value[2], 'photos')


def timing(folder, names):
    full = dict(eye_shadow=.7, eye_liner=.8, eye_lashes=.6, iris_tint=.7)
    for name in names:
        path = path_of(folder, name)
        small, large = load_photo(path, 1560).image, load_photo(path).image
        analysis = analyze(small)
        times = []
        for image in (small, small, large, large):
            begin = time.perf_counter()
            render_retouch(image, Retouch(**full), (), analysis)
            times.append(round(time.perf_counter() - begin, 2))
        print(name, large.shape[1], 'x', large.shape[0], 'preview first, again; full size first, again:', *times, flush=True)


def same(folder, names):
    from tone_relay.edit_state import EditSettings
    from tone_relay.exports import Formats, export_photo
    from tone_relay.preview import PreviewRenderer
    from tone_relay.film import Film
    colour = None, .65, .85, .4, Color()
    cfg = Retouch(eye_shadow=.7, eye_liner=.8, eye_lashes=.6, iris_tint=.7)
    for name in names:
        path = path_of(folder, name)
        full, small = load_photo(path).image, load_photo(path, 1560).image
        analysis = analyze(small)
        view = PreviewRenderer(gpu=False, scopes=False).render(full, colour, Optics(), cfg, (), analysis, Film(), origin=small)[0]
        with TemporaryDirectory() as target:
            files = [load_photo(export_photo(path, Path(target), kind, Formats(tiff=True), build_cube(*colour), Optics(), cfg, (), known,
                                             state=EditSettings(portrait=cfg))[0]).image for kind, known in (('opened', analysis), ('unseen', None))]
        preview = PreviewRenderer(gpu=False, scopes=False).render(small, colour, Optics(), cfg, (), analysis, Film())[0]
        reduced = cv2.resize(view, small.shape[1::-1], interpolation=cv2.INTER_AREA)
        row = {'photo': name, '100 % = file': bool(np.array_equal(view, files[0])), 'never opened = file': bool(np.array_equal(files[1], files[0])),
               'preview and file, > 4 of 255, %': round(100 * float((np.abs(preview.astype(np.int32) - reduced).max(-1) > 4 * 257).mean()), 3)}
        plain = np.abs(render_retouch(small, cfg, (), analysis).astype(np.int32) - small).max(-1) > 4 * 257
        for kind, there, back in (('turned', lambda a: np.rot90(a), lambda a: np.rot90(a, -1)), ('mirrored', lambda a: a[:, ::-1], lambda a: a[:, ::-1])):
            other = np.ascontiguousarray(there(small))
            changed = back(np.abs(render_retouch(other, cfg, (), analyze(other)).astype(np.int32) - other).max(-1) > 4 * 257)
            row[f'{kind}: painted in both / in either'] = round(float((changed & plain).sum() / max(1, (changed | plain).sum())), 2)
        print(json.dumps(row), flush=True)


if __name__ == '__main__':
    {'spill': spill, 'time': timing, 'same': same}[sys.argv[1]](Path(sys.argv[2]), sys.argv[3:])
