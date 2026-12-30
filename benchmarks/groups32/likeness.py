"""How far bursts and different pictures lie apart for `photo_groups`, and what becomes of whole shootings (3.2, orders 4-10).

    python benchmarks/groups32/likeness.py <folder with different pictures> [videos ...]

Bursts are made: a picture moved by up to 6 % of its side, turned by up to 2 degrees, 5 % nearer or farther, up to 1.5 stops lighter or
darker, with noise, as a thumbnail of 168 pixels and JPEG. A video is a real sequence; a hard cut in it begins another picture. Measured for
the account with the pictures of scikit-image and scikit-learn and the videos of scikit-video (free, nothing of them is in the repository)."""
from datetime import datetime, timedelta
from itertools import combinations
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tone_relay.photo_groups import LIMITS, Shot, grouped, likeness, look        # noqa: E402

rng = np.random.default_rng(32)


def thumb(image, side=168):
    scale = side / max(image.shape[:2])
    small = cv2.resize(image, (max(1, round(image.shape[1] * scale)), max(1, round(image.shape[0] * scale))), interpolation=cv2.INTER_AREA)
    return cv2.imdecode(cv2.imencode('.jpg', small, [cv2.IMWRITE_JPEG_QUALITY, 88])[1], cv2.IMREAD_COLOR)


def moved(image, dx=0., dy=0., zoom=1., turn=0., stops=0.):
    """The picture taken once more; 1.18 nearer than it is, so that something is there to come in at the edges."""
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), turn, zoom * 1.18)
    matrix[:, 2] += dx * width, dy * height
    out = cv2.warpAffine(image, matrix, (width, height), borderMode=cv2.BORDER_REFLECT_101) / 255.
    out = np.clip(out ** 2.2 * 2. ** stops, 0, 1) ** (1 / 2.2) * 255 + rng.normal(0, 2, out.shape)
    return np.rint(out.clip(0, 255)).astype(np.uint8)


def again(image, stops=True):
    return moved(image, *rng.uniform(-.06, .06, 2), rng.uniform(.95, 1.05), rng.uniform(-2, 2), rng.choice((-1.5, -.7, 0, 0, .7, 1.5)) if stops else 0.)


def pictures(folder):
    found = {}
    for path in sorted(Path(folder).iterdir()):
        try:
            with Image.open(path) as image:
                image = np.asarray(image.convert('RGB'))[..., ::-1]
        except (OSError, ValueError):
            continue
        if min(image.shape[:2]) >= 200:
            scale = 420 / max(image.shape[:2])
            found[path.name] = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    return found


def said(name, values):
    values = np.array(values)
    print(f'  {name} ({len(values)}): ' + ', '.join(f'{p} % {np.percentile(values, p):.2f}' for p in (0, 1, 5, 50, 95, 99, 100)))


def shootings(source, runs=20):
    """Whole shootings of 40 motifs: what belongs together is known. Splits: neighbours of one motif that were parted; joins: of two motifs."""
    names = list(source)
    for title, framings in (('every motif another picture', False), ('the next motif is often another framing of the same scene', True)):
        together = splits = apart = joins = 0
        for _ in range(runs):
            moment, shots, motif = datetime(2026, 12, 15, 10), [], {}
            name = None
            for number in range(40):
                if name is None or not framings or rng.random() < .4:
                    name = rng.choice([other for other in names if other != name])      # (never the same picture as another motif)
                    frame = (0., 0., 1.)
                else:
                    frame = (*rng.uniform(-.25, .25, 2), rng.uniform(1.2, 1.9))
                base = moved(source[name], *frame) if frame[2] != 1. else source[name]
                quick = rng.random() < .5
                for _ in range(rng.integers(1, 9)):
                    path = len(shots)
                    motif[path] = number
                    shots.append(Shot(path, moment.isoformat(timespec='microseconds'), look(thumb(again(base)))))
                    moment += timedelta(seconds=float(rng.uniform(.1, .5) if quick else rng.uniform(1, 12)))
                moment += timedelta(seconds=float(rng.uniform(3, 90)))
            group = {path: at for at, members in enumerate(grouped(shots)) for path in members}
            for a, b in zip(range(len(shots)), range(1, len(shots))):
                joined = group.get(a, -1) == group.get(b, -2)
                if motif[a] == motif[b]:
                    together += 1
                    splits += not joined
                else:
                    apart += 1
                    joins += joined
        print(f'  {title}: {splits} of {together} neighbours that belong together were parted ({100 * splits / together:.1f} %), '
              f'{joins} of {apart} that do not were joined ({100 * joins / apart:.1f} %)')


def main(folder, *videos):
    source = pictures(folder)
    looks = {name: look(thumb(image)) for name, image in source.items()}
    print(f'{len(source)} pictures; the limits: {LIMITS}')
    said('one picture, taken twice', [likeness(look(thumb(moved(image))), look(thumb(again(image)))) for image in source.values() for _ in range(10)])
    pairs = {pair: likeness(looks[pair[0]], looks[pair[1]]) for pair in combinations(looks, 2)}
    said('two different pictures', list(pairs.values()))
    print('    the nearest:', ', '.join(f'{a} + {b} {value:.2f}' for (a, b), value in sorted(pairs.items(), key=lambda pair: -pair[1])[:4]))
    said('another framing of one picture', [likeness(look(thumb(moved(image))), look(thumb(moved(image, dx, 0, zoom))))
                                            for image in source.values() for zoom, dx in ((1.5, 0), (1., .3), (1.8, .1))])
    for video in videos:
        capture, frames = cv2.VideoCapture(video), []
        rate = capture.get(cv2.CAP_PROP_FPS)
        while (read := capture.read())[0]:
            frames.append(thumb(read[1]))
        cuts = [0, *(at + 1 for at, (a, b) in enumerate(zip(frames, frames[1:])) if np.abs(a.astype(int) - b).mean() > 25), len(frames)]
        kept = [look(frame) for frame in frames]
        print(f'  {Path(video).name}: {len(frames)} frames, {len(cuts) - 2} cuts')
        for pause in (.1, .33, 1., 2.):
            step = max(1, round(pause * rate))
            pairs = [likeness(kept[at], kept[at + step]) for begin, end in zip(cuts, cuts[1:]) for at in range(begin, end - step)]
            if pairs:
                said(f'  frames {pause} s apart', pairs)
        for every in (.1, .33):
            step, begun = max(1, round(every * rate)), datetime(2026, 12, 15)
            shots = [Shot(at, (begun + timedelta(seconds=at / rate, microseconds=1)).isoformat(timespec='microseconds'), kept[at])
                     for at in range(0, len(kept), step)]
            scene = lambda at: sum(at >= cut for cut in cuts)
            found = grouped(shots)
            inside = {at: number for number, members in enumerate(found) for at in members}
            parted = sum(scene(a.path) == scene(b.path) and inside.get(a.path, -1) != inside.get(b.path, -2) for a, b in zip(shots, shots[1:]))
            joined = sum(scene(a.path) != scene(b.path) and inside.get(a.path, -1) == inside.get(b.path, -2) for a, b in zip(shots, shots[1:]))
            print(f'    as a burst of {1 / every:.0f} a second: {len(shots)} photos, {len(cuts) - 1} scenes, {parted} parted, {joined} joined over a cut')
    shootings(source)


if __name__ == '__main__':
    main(*sys.argv[1:])
