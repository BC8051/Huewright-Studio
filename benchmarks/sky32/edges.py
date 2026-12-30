"""How clean the edges of 換天空 are, against the right answer.

    python benchmarks/sky32/edges.py MATTES SKIES [--models FOLDER] [--limit N] [--json FILE] [--pictures FOLDER]

MATTES: pictures `x.jpg` with their opacity `x_a.png` (P3M-500, AIM-500: datasets with alpha mattes). SKIES: sky photos. Each
cutout is put in front of a sky, in linear light, and the program changes that sky for another one. The right answer is the
same cutout in front of the other sky. Everything is in the loop: the networks have to find the sky themselves.

Measured where the cutout is partly transparent (hair, leaves), in OKLab x 100: `fringe`, how much lighter than the answer
(the mean of what is lighter; dark edges do not make up for it), and `error`, the distance. Beside it the usual way, for
comparison: the same selection of the sky, softened, faded over the photo without taking the old sky out."""
import argparse
import json
from pathlib import Path
import sys

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tone_relay import ai_masks, model_store, sky                                               # noqa: E402
from tone_relay.color import as_float, linear_to_lab, linear_to_srgb, srgb_to_linear, to_u16      # noqa: E402

SIDE = 1500


def picture(path, side=None):
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)[..., ::-1]
    if side and max(image.shape[:2]) > side:
        k = side / max(image.shape[:2])
        image = cv2.resize(image, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    return np.ascontiguousarray(image)


def own_colours(image, alpha):
    """The cutout's own colours (linear) where it is partly transparent: from what is solid beside it."""
    a = alpha[..., None]
    front = back = image
    for r in (45, 9):
        blur = lambda v: cv2.blur(v, (2 * r + 1, 2 * r + 1))                                    # noqa: E731
        share = blur(alpha)[..., None]
        f = blur(front * a) / np.maximum(share, 1e-4)
        b = blur(back * (1 - a)) / np.maximum(1 - share, 1e-4)
        front = np.clip(f + a * (image - a * f - (1 - a) * b), 0, 1)
        back = b
    return front


def scene_of(image, alpha, behind):
    """The cutout in front of a sky, at the size of the cutout: (linear picture, a function for another sky)."""
    front = own_colours(srgb_to_linear(as_float(image)), alpha)
    h, w = alpha.shape

    def before(linear):
        return front * alpha[..., None] + linear * (1 - alpha[..., None])
    ph, pw = behind.shape[:2]
    k = max(w / pw, h / ph)
    laid = cv2.resize(behind, (round(pw * k), round(ph * k)), interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)[:h, :w]
    return before(srgb_to_linear(as_float(laid))), before


def lab(linear):
    return linear_to_lab(np.clip(linear, 0, 1).astype(np.float32)) * 100


def measure(got, truth, band):
    """(how much lighter, distance) in the band."""
    a, b = lab(got)[band], lab(truth)[band]
    return float(np.maximum(a[:, 0] - b[:, 0], 0).mean()), float(np.linalg.norm(a - b, axis=1).mean())


def main():
    ask = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ask.add_argument('mattes'), ask.add_argument('skies', nargs='+')
    ask.add_argument('--models', default=str(ROOT / 'models')), ask.add_argument('--limit', type=int, default=999)
    ask.add_argument('--json'), ask.add_argument('--pictures')
    given = ask.parse_args()
    model_store.configure_store(given.models)
    skies = [picture(path) for path in given.skies]
    kept = Path(given.json) if given.json else None         # (a run that was stopped goes on from there)
    rows = json.loads(kept.read_text()) if kept and kept.is_file() else []
    for index, path in enumerate(sorted(Path(given.mattes).glob('*_a.png'))[:given.limit]):
        if any(row['name'] == path.stem[:-2] for row in rows):
            continue
        alpha = cv2.imread(str(path), 0).astype(np.float32) / 255
        image = picture(path.with_name(path.name.replace('_a.png', '.jpg')))
        old, new = skies[index % len(skies)], skies[(index + 1) % len(skies)]
        linear, before = scene_of(image, alpha, old)
        photo = to_u16(linear_to_srgb(linear))
        area = sky.look(photo)
        edit = sky.SkyEdit('0' * 64, follow=0.)
        painter = sky.Painter(area, new, edit)
        laid = painter.rows(alpha.shape, 0, len(alpha))
        truth = before(laid)
        got = srgb_to_linear(as_float(sky.lay(area, photo, new, edit)))
        matte = ai_masks.resolve_ai_mattes(photo, (sky._REQUEST,), {}, gpu=False)['sky']
        matte = cv2.GaussianBlur(cv2.resize(matte, alpha.shape[::-1]), (0, 0), 1.5)[..., None]
        faded = srgb_to_linear(linear_to_srgb(linear) * (1 - matte) + linear_to_srgb(laid) * matte)
        band = (alpha > .04) & (alpha < .96)
        found = float((area.share, (alpha < .5).mean())[0] / max((alpha < .5).mean(), 1e-6))
        row = dict(name=path.stem[:-2], sky=index % len(skies), found=round(found, 2), new=measure(got, truth, band), faded=measure(faded, truth, band))
        for name, limit in (('solid', alpha > .99), ('open', alpha < .01)):
            row[name] = measure(got, truth, limit)[1]
        rows.append(row)
        if kept:
            kept.write_text(json.dumps(rows, indent=1))
        print(row['name'], row['sky'], 'found', row['found'], 'fringe %.2f / %.2f' % (row['new'][0], row['faded'][0]),
              'error %.2f / %.2f' % (row['new'][1], row['faded'][1]), 'solid %.2f open %.2f' % (row['solid'], row['open']), flush=True)
        if given.pictures:
            Path(given.pictures).mkdir(parents=True, exist_ok=True)
            show = [linear_to_srgb(np.clip(v, 0, 1)) for v in (linear, truth, got, faded)]
            cv2.imwrite(str(Path(given.pictures) / f'{row["name"]}.jpg'), np.uint8(np.concatenate(show, 1)[..., ::-1] * 255), [1, 90])
    good = [row for row in rows if row['found'] > .8]
    print(len(rows), 'pictures; the sky was found on', len(good))
    for name, part in (('all', rows), ('found', good)):
        for i, what in enumerate(('fringe', 'error')):
            a, b = (np.array([row[key][i] for row in part]) for key in ('new', 'faded'))
            print(f'{name:6} {what}: median {np.median(a):.2f} against {np.median(b):.2f}, worst {a.max():.2f} against {b.max():.2f}, '
                  f'better on {(a < b).sum()} of {len(a)}')


if __name__ == '__main__':
    main()
