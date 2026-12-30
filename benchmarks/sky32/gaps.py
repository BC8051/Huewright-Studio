"""Gaps the network took for part of the person (換天空), against the right answer, on the cutouts of edges.py.

    python benchmarks/sky32/gaps.py MATTES SKIES [--models FOLDER] [--json FILE]

`clicks`: somebody points at the largest missed gaps, three at most: fringe and error in the partly transparent places before
and after. `alone`: what a rule without clicks would take for sky (inside the person, enclosed, smooth, nearly the colour of the
sky beside it), and how much of that is the person: white clothes, flowers, skin. That is why there is no such rule."""
import argparse
import json
from pathlib import Path
import sys

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from edges import ROOT, measure, picture, scene_of                                              # noqa: E402
from tone_relay import model_store, sky                                                         # noqa: E402
from tone_relay.color import as_float, linear_to_srgb, srgb_to_linear, to_u16                   # noqa: E402


def missed(alpha, share):
    """The middles of the largest places where the sky is seen and nothing was changed."""
    gone = ((alpha < .1) & (share < .2)).astype(np.uint8)
    inner = cv2.distanceTransform(cv2.copyMakeBorder(gone, 1, 1, 1, 1, cv2.BORDER_CONSTANT), cv2.DIST_L2, 5)[1:-1, 1:-1]
    _, pieces, boxes, _ = cv2.connectedComponentsWithStats(gone)
    found = []
    for index in np.argsort(-boxes[1:, 4])[:3] + 1:
        if boxes[index, 4] >= 25:
            y, x = np.unravel_index(int(np.where(pieces == index, inner, 0).argmax()), gone.shape)
            found.append((float((x + .5) / gone.shape[1]), float((y + .5) / gone.shape[0])))
    return tuple(found)


def alone(area, share, near=.03, calm=.008):
    """What could be taken for a gap without being told: [mask, ...]."""
    colours = as_float(area.given[0])
    h, w = colours.shape[:2]
    old = np.dstack([np.asarray(plane.resize((w, h))) for plane in area.old])
    gray = cv2.cvtColor(colours, cv2.COLOR_RGB2GRAY)
    smooth = cv2.GaussianBlur(gray, (0, 0), 2)
    rough = np.sqrt(np.maximum(cv2.GaussianBlur(gray * gray, (0, 0), 2) - smooth * smooth, 0))
    like = (np.abs(colours - linear_to_srgb(old)).max(-1) < near + min(area.grain, .02)) & (rough < calm + area.grain) & (share < .2)
    _, pieces, boxes, _ = cv2.connectedComponentsWithStats(like.astype(np.uint8))
    beside = cv2.dilate((share > .5).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    touched = set(np.unique(pieces[beside]))
    return [pieces == index for index in range(1, len(boxes)) if boxes[index, 4] >= 60 and index not in touched]


def main():
    ask = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ask.add_argument('mattes'), ask.add_argument('skies', nargs='+')
    ask.add_argument('--models', default=str(ROOT / 'models')), ask.add_argument('--json')
    given = ask.parse_args()
    model_store.configure_store(given.models)
    skies = [picture(path) for path in given.skies]
    kept = Path(given.json) if given.json else None
    rows = json.loads(kept.read_text()) if kept and kept.is_file() else []
    for index, path in enumerate(sorted(Path(given.mattes).glob('*_a.png'))):
        if any(row['name'] == path.stem[:-2] for row in rows):
            continue
        alpha = cv2.imread(str(path), 0).astype(np.float32) / 255
        old, new = skies[index % len(skies)], skies[(index + 1) % len(skies)]
        linear, before = scene_of(picture(path.with_name(path.name.replace('_a.png', '.jpg'))), alpha, old)
        photo, edit = to_u16(linear_to_srgb(linear)), sky.SkyEdit('0' * 64, follow=0.)
        area = sky.look(photo)
        truth = before(sky.Painter(area, new, edit).rows(alpha.shape, 0, len(alpha)))
        band = (alpha > .04) & (alpha < .96)
        share, _ = area.rows(area.given[0], 0, area.shape[0])
        a = cv2.resize(alpha, area.shape[::-1], interpolation=cv2.INTER_AREA)
        places = missed(a, share)
        row = dict(name=path.stem[:-2], sky=index % len(skies), clicks=len(places))
        for name, one in (('before', area), ('after', area.opened(places))):
            got = srgb_to_linear(as_float(sky.lay(one, photo, new, edit)))
            row[name] = measure(got, truth, band)
            row[name + ' solid'] = measure(got, truth, alpha > .99)[1]
            row[name + ' open'] = measure(got, truth, alpha < .01)[1]
        for name, limits in (('strict', (.015, .004)), ('usual', (.03, .008))):
            regions = alone(area, share, *limits)
            row[name] = [(int(region.sum()), round(float(a[region].mean()), 2)) for region in regions]
        rows.append(row)
        if kept:
            kept.write_text(json.dumps(rows, indent=1))
        print({key: np.round(value, 2).tolist() if isinstance(value, tuple) else value for key, value in row.items()}, flush=True)
    some = [row for row in rows if row['clicks']]
    print(len(rows), 'pictures,', len(some), 'with a gap that was missed')
    for i, what in enumerate(('fringe', 'error')):
        a, b = (np.array([row[key][i] for row in some]) for key in ('before', 'after'))
        print(f'{what}: median {np.median(a):.2f} -> {np.median(b):.2f}, worst {a.max():.2f} -> {b.max():.2f}, better on {(b < a).sum()}')
    for name in ('open', 'solid'):
        a, b = (np.array([row[f'{key} {name}'] for row in some]) for key in ('before', 'after'))
        print(f'{name}: median {np.median(a):.2f} -> {np.median(b):.2f}, worst {a.max():.2f} -> {b.max():.2f}')
    for name in ('strict', 'usual'):
        found = [(row['name'], *one) for row in rows for one in row[name]]
        print(f'alone, {name}: {len(found)} regions; {sum(one[2] < .1 for one in found)} are sky, '
              f'{sum(one[2] > .5 for one in found)} are the person ({len({one[0] for one in found if one[2] > .5})} pictures)')


if __name__ == '__main__':
    main()
