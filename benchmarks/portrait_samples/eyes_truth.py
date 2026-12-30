"""How exactly `eyes_from_other.py` puts eyes back, on photos of real people whose eyes are open: numbers only, no pictures.

    python benchmarks/portrait_samples/eyes_truth.py PHOTO [PHOTO ...] [--json FILE] [--blank]

From each photo a "second photo" is made by calculation: the head turned a few degrees in depth (by the mesh), turned,
scaled and tilted in the frame, other exposure and white balance, light falling off to one side, noise, JPEG. Then its eyes
are put into the photo they came from. The right answer is the photo itself. `--blank` first covers the eyes of the first
photo with the colour of the skin around them (in memory), so that nothing can be found from the eyes themselves."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from common import as_float, lab, meshes, read, resize_photo, srgb_to_linear, to_u16
from eyes_from_other import eye_width, grain, repair
from tone_relay.color import linear_to_srgb
from tone_relay.portrait_v2 import face_topology as T


def turned(face, shape, yaw, pitch):
    """Where each pixel of a photo with the head turned comes from, as a map; smooth, 0 away from the face."""
    mesh = face.mesh[:468].astype(np.float64)
    centre = mesh.mean(0) + (0, 0, .45 * face.size)                     # about the neck, not the nose
    a, b = np.radians(yaw), np.radians(pitch)
    ry = np.array(((np.cos(a), 0, -np.sin(a)), (0, 1, 0), (np.sin(a), 0, np.cos(a))))
    rx = np.array(((1, 0, 0), (0, np.cos(b), np.sin(b)), (0, -np.sin(b), np.cos(b))))
    after = (mesh - centre) @ (rx @ ry).T + centre
    move = (mesh - after)[:, :2]
    move -= np.median(move, axis=0)
    after = after[:, :2] - np.median((after - mesh)[:, :2], axis=0)
    k = 220 / face.size
    size = (max(8, round(shape[1] * k)), max(8, round(shape[0] * k)))
    total, value = np.full(size[::-1], 1e-4, np.float32), np.zeros((*size[::-1], 2), np.float32)
    for sigma, share in ((4., 1.), (10., .02), (26., 4e-4)):
        points, held = np.zeros(size[::-1], np.float32), np.zeros((*size[::-1], 2), np.float32)
        at = np.clip((after * k).round().astype(int), 0, np.array(size) - 1)
        np.add.at(points, (at[:, 1], at[:, 0]), 1), np.add.at(held, (at[:, 1], at[:, 0]), move)
        total += share * cv2.GaussianBlur(points, (0, 0), sigma)
        value += share * cv2.GaussianBlur(held, (0, 0), sigma)
    field = cv2.resize(value / total[..., None], shape[::-1], interpolation=cv2.INTER_CUBIC)
    ys, xs = np.mgrid[:shape[0], :shape[1]].astype(np.float32)
    return np.dstack((xs, ys)).astype(np.float32) + field.astype(np.float32)


def second_photo(image, face, seed):
    """(a made-up second photo, function from points of the first to the second, what was done)."""
    rng = np.random.default_rng(seed)
    h, w = image.shape[:2]
    yaw, pitch = rng.choice((-1, 1)) * rng.uniform(3, 8), rng.uniform(-4, 4)
    roll, scale = rng.uniform(-6, 6), rng.uniform(.8, 1.2)
    back = turned(face, (h, w), yaw, pitch)
    middle = face.mesh[[33, 263], :2].mean(0)
    turn = cv2.getRotationMatrix2D(tuple(map(float, middle)), roll, scale)
    turn[:, 2] += rng.uniform(-.03, .03, 2) * face.size
    tilt = np.eye(3)
    tilt[2, :2] = rng.uniform(-.05, .05, 2) / face.size
    tilt[:, 2] -= tilt @ (*middle, 1) / (tilt @ (*middle, 1))[2] - (*middle, 1)
    whole = tilt @ np.vstack((turn, (0, 0, 1)))
    linear = srgb_to_linear(as_float(image))
    linear = cv2.remap(linear, back[..., 0], back[..., 1], cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    if scale < .95:
        linear = cv2.GaussianBlur(linear, (0, 0), .4 * np.sqrt(1 / scale**2 - 1))
    linear = cv2.warpPerspective(linear, whole, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    stops, warm, fall = rng.uniform(-.5, .5), rng.uniform(-.15, .15), rng.uniform(-.25, .25)
    ramp = (np.arange(w, dtype=np.float32) - middle[0]) / face.size * fall
    gain = np.exp2(stops + ramp[None, :, None] + np.float32((warm, 0, -warm)))
    out = linear_to_srgb(np.clip(np.maximum(linear, 0) * gain, 0, 1))
    noise = rng.uniform(.003, .010)
    out = out + cv2.GaussianBlur(rng.normal(0, noise, out.shape).astype(np.float32), (0, 0), .5) * 1.6
    code = cv2.imencode('.jpg', np.uint8(np.clip(out, 0, 1)[..., ::-1] * 255 + .5), (cv2.IMWRITE_JPEG_QUALITY, 92))[1]
    out = to_u16(as_float(cv2.imdecode(code, cv2.IMREAD_COLOR)[..., ::-1]))

    def follow(points):
        points = np.float32(points)
        at = points.copy()
        for _ in range(30):                                             # the pixel whose source is `points`
            source = np.stack([cv2.remap(back[..., c], at[None, :, 0], at[None, :, 1], cv2.INTER_LINEAR)[0] for c in (0, 1)], 1)
            at = at + (points - source)
        return cv2.perspectiveTransform(np.float64(at)[None], whole)[0]
    return out, follow, dict(turned=[round(float(yaw), 1), round(pitch, 1), round(-roll, 1)], scale=round(scale, 2), stops=round(stops, 2),
                             warm=round(warm, 2), fall=round(fall, 2), noise=round(noise, 4))


def covered(image, face):
    """The photo with both eyes filled from the skin around them."""
    mask = np.zeros(image.shape[:2], np.uint8)
    for side in ('right', 'left'):
        ring = face.mesh[list(T.EYE[side]), :2]
        middle, wide = ring[[0, 8]].mean(0), eye_width(face, side)
        cv2.ellipse(mask, tuple(int(v) for v in middle), (int(.62 * wide), int(.34 * wide)), face.roll, 0, 360, 255, -1)
    x0, y0, x1, y1 = (int(v) for v in np.concatenate((face.box[:2], face.box[2:])))
    x0, y0 = max(0, x0), max(0, y0)
    part = as_float(image[y0:y1, x0:x1])
    hole = mask[y0:y1, x0:x1] > 0
    known = 1 - hole.astype(np.float32)
    value, total = part * known[..., None] * 1e-3, known * 1e-3
    for sigma in (.02, .05, .12):
        s = sigma * face.size
        value = value + cv2.GaussianBlur(part * known[..., None], (0, 0), s) * (.02 / sigma) ** 4
        total = total + cv2.GaussianBlur(known, (0, 0), s) * (.02 / sigma) ** 4
    out = image.copy()
    out[y0:y1, x0:x1][hole] = to_u16(value / total[..., None])[hole]
    return out


def measure(image, blank=False, seed=1):
    face = meshes(image)[0]
    second, follow, how = second_photo(image, face, seed)
    first = covered(image, face) if blank else image
    trace = []
    # (with covered eyes the mesh still has to be found on that picture; the zone is the same)
    out, verdicts = repair(first, second, which=0, trace=trace)
    verdict = verdicts[0] if verdicts else None
    result = dict(how=how, grade=verdict.grade if verdict else '不行', reasons=verdict.reasons if verdict else ['找不到臉'], eyes=[])
    if not trace or result['grade'] == '不行':
        return result, second, out
    truth, got = lab(image), lab(out)
    for one in trace:
        side, wide = one['side'], one['wide']
        points = face.mesh[[T.IRIS[side][0], T.EYE[side][0], T.EYE[side][8], T.EYE[side][4], T.EYE[side][12]], :2]
        want = follow(points)
        found = cv2.transform(np.float64(points)[None], one['to_other'])[0]
        scale = np.sqrt(abs(np.linalg.det(one['to_other'][:, :2])))
        off = np.linalg.norm(want - found, axis=1) / scale
        x0, y0, x1, y1 = one['box']
        a, b = truth[y0:y1, x0:x1], got[y0:y1, x0:x1]
        soft = max(1., .03 * wide)
        colour = 100 * np.linalg.norm(cv2.GaussianBlur(b, (0, 0), soft) - cv2.GaussianBlur(a, (0, 0), soft), axis=-1)
        inside, edge = one['alpha'] > .9, (one['alpha'] > .03) & (one['alpha'] < .97)
        # A seam is a step that the photo itself does not have: the slope of the difference within the edge.
        change = cv2.GaussianBlur(b - a, (0, 0), max(1., .02 * wide))
        slope = np.sqrt(sum(np.square(cv2.Sobel(change[..., c], cv2.CV_32F, *d) / 8) for c in range(3) for d in ((1, 0), (0, 1))))
        s = [as_float(v[y0:y1, x0:x1]) for v in (image, out)]
        g = [grain(v, inside).mean() for v in s]
        result['eyes'].append(dict(
            side=side, eye_px=round(wide), position_px=round(float(off.mean()), 2), position_pct=round(100 * float(off.mean()) / wide, 2),
            iris_px=round(float(off[0]), 2), colour=round(float(colour[inside].mean()), 2), colour_p95=round(float(np.quantile(colour[inside], .95)), 2),
            seam=round(float(100 * .075 * wide * np.quantile(slope[edge], .95)), 2), grain=round(float(g[1] / max(g[0], 1e-6)), 2)))
    result['numbers'] = verdict.numbers
    return result, second, out


def main():
    ask = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ask.add_argument('photos', nargs='+')
    ask.add_argument('--json')
    ask.add_argument('--blank', action='store_true')
    ask.add_argument('--side', type=int, default=2400)
    given = ask.parse_args()
    rows = {}
    for i, path in enumerate(given.photos):
        image = resize_photo(read(path), given.side)
        if not meshes(image):
            print(Path(path).stem, '找不到臉')
            continue
        result, _, _ = measure(image, given.blank, seed=100 + i)
        rows[Path(path).name] = result
        print(Path(path).stem, result['grade'], '；'.join(result['reasons']), result['how'], *result['eyes'], sep='\n   ', flush=True)
    eyes = [eye for one in rows.values() for eye in one['eyes']]
    if eyes:
        print('\n', len(rows), 'photos,', len(eyes), 'eyes')
        for key in ('position_px', 'position_pct', 'iris_px', 'colour', 'colour_p95', 'seam', 'grain'):
            values = [eye[key] for eye in eyes]
            print(f'   {key}: median {np.median(values):.2f}, worst {max(values):.2f}')
    if given.json:
        Path(given.json).write_text(json.dumps(rows, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
