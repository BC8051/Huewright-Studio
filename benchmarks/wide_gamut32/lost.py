"""How much colour the develop leaves behind when it brings a RAW photo into sRGB, and how much of that a wider space would keep.

    python lost.py <RAW file>... [--maps <folder>]

The tone step (`raw_develop._standard_stripe`) is the first to do it: it has every colour as light around its luminance and pulls it toward
grey until it fits. Here both are looked at, the colour as it was and as it became; and the same rule with the limits of Display P3 and of
Adobe RGB in place of those of sRGB. Differences are CIEDE2000. Frames of the preview's size (long side 2000)."""
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tone_relay import colour_spaces, raw_develop  # noqa: E402
from tone_relay.imaging import load_photo, resize_photo  # noqa: E402

D65 = np.array([.95047, 1., 1.08883])
SPACES = 'srgb', 'p3', 'adobe'
TO = {key: np.linalg.solve(colour_spaces.to_xyz(colour_spaces.SPACES[key]), colour_spaces.to_xyz(colour_spaces.SPACES['srgb'])) for key in SPACES}


def lab(linear):
    """CIELAB of linear sRGB, also beyond it."""
    xyz = linear @ colour_spaces.to_xyz(colour_spaces.SPACES['srgb']).T / D65
    f = np.where(xyz > 216 / 24389, np.cbrt(np.maximum(xyz, 1e-9)), (24389 / 27 * xyz + 16) / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def ciede2000(one, two):
    (l1, a1, b1), (l2, a2, b2) = np.moveaxis(one, -1, 0), np.moveaxis(two, -1, 0)
    mean = ((np.hypot(a1, b1) + np.hypot(a2, b2)) / 2) ** 7
    g = .5 * (1 - np.sqrt(mean / (mean + 25. ** 7)))
    a1, a2 = a1 * (1 + g), a2 * (1 + g)
    c1, c2 = np.hypot(a1, b1), np.hypot(a2, b2)
    h1, h2 = np.degrees(np.arctan2(b1, a1)) % 360, np.degrees(np.arctan2(b2, a2)) % 360
    turn = (h2 - h1 + 180) % 360 - 180
    turn = np.where(c1 * c2 == 0, 0, turn)
    dl, dc, dh = l2 - l1, c2 - c1, 2 * np.sqrt(c1 * c2) * np.sin(np.radians(turn / 2))
    l, c = (l1 + l2) / 2, (c1 + c2) / 2
    h = np.where(c1 * c2 == 0, h1 + h2, (h1 + turn / 2) % 360)
    t = (1 - .17 * np.cos(np.radians(h - 30)) + .24 * np.cos(np.radians(2 * h)) + .32 * np.cos(np.radians(3 * h + 6)) - .2 * np.cos(np.radians(4 * h - 63)))
    sl, sc, sh = 1 + .015 * (l - 50) ** 2 / np.sqrt(20 + (l - 50) ** 2), 1 + .045 * c, 1 + .015 * c * t
    rt = -2 * np.sqrt(c ** 7 / (c ** 7 + 25. ** 7)) * np.sin(np.radians(60 * np.exp(-((h - 275) / 25) ** 2)))
    return np.sqrt((dl / sl) ** 2 + (dc / sc) ** 2 + (dh / sh) ** 2 + rt * dc / sc * dh / sh)


def fitted(linear, key):
    """The rule of the tone step with the limits of a space: toward the grey of the same luminance until it is inside. In linear sRGB."""
    there = linear @ TO[key].T
    light = np.clip(there @ np.linalg.solve(TO[key].T, raw_develop.LUMA_SRGB)[:, None], 0, 1)
    colour = there - light
    low, high = np.maximum(-colour.min(-1, keepdims=True), 1e-8), np.maximum(colour.max(-1, keepdims=True), 1e-8)
    return (light + colour * np.minimum(1, np.minimum(light / low, (1 - light) / high))) @ np.linalg.inv(TO[key]).T


def toned(path):
    """(the colours before they are brought into sRGB, and after), linear sRGB, at the preview's size."""
    before, after = {}, {}
    real = raw_develop._standard_stripe
    base = []

    def watched(stripe, tables, lift=None, start=0):
        light_of, scale_of, shift_of = tables
        linear = raw_develop.cv2.transform(stripe.astype(np.float32), raw_develop._TO_LINEAR)
        index = np.clip(raw_develop.cv2.transform(linear, raw_develop._TO_INDEX), 0, 65535)
        index = (index + .5).astype(np.uint16)
        light = light_of[index]
        whole = linear * scale_of[index][..., None] + shift_of[index][..., None] + light[..., None]
        real(stripe, tables, lift, start)
        before[start], after[start] = whole, stripe.copy()
        base.append(start)
    raw_develop._standard_stripe = watched
    workers, raw_develop.raw_clean.workers = raw_develop.raw_clean.workers, lambda *_: 1
    try:
        load_photo(path, 2000)
    finally:
        raw_develop._standard_stripe, raw_develop.raw_clean.workers = real, workers
    if not before:
        raise ValueError('another look than the standard one')
    rows = sorted(before)
    return np.concatenate([before[row] for row in rows]), np.concatenate([after[row] for row in rows])


raw_develop.LUMA_SRGB = colour_spaces.to_xyz(colour_spaces.SPACES['srgb'])[1]


def reduced(image, side=1600):
    step = max(1, max(image.shape[:2]) // side)
    return image[::step, ::step]


def main(paths, maps=None):
    """Two things put a colour outside: it is so strong that a channel would have to be negative, or so bright that one is above
    white. A wider space has room for the first. White is white in all of them."""
    print(f'{"":20s} {"changed by dE>2 because":^27s} | {"of the strong ones a file would keep":^38s} | {"a P3 file shows dE>2":^21s} | strongest')
    print(f'{"file":20s} {"too bright":>13s} {"too strong":>13s} | {"Display P3":>18s} {"Adobe RGB":>18s} | {"of the whole photo":>21s} | change (p99.99)')
    for path in map(Path, paths):
        try:
            whole, made = map(reduced, toned(path))
        except ValueError as error:
            print(f'{path.name:20s} {error}')
            continue
        whole = whole.astype(np.float64)
        now, wanted = colour_spaces.decode(made / 65535), lab(whole)
        apart = {'now': ciede2000(wanted, lab(now)), **{key: ciede2000(wanted, lab(fitted(whole, key))) for key in ('p3', 'adobe')}}
        changed = apart['now'] > 2
        strong = changed & (whole.min(-1) < -2e-3)
        bright = changed & ~strong
        rule = np.abs(colour_spaces.encode(np.clip(fitted(whole, 'srgb'), 0, 1)) - made / 65535).max(-1)
        assert np.quantile(rule, .999) * 255 < .1, 'the rule here is not that of the program'
        gain = ciede2000(lab(fitted(whole, 'p3')), lab(now)) > 2
        share, kept = lambda mask: f'{100 * mask.mean():.2f}%', lambda key: f'{100 * (apart[key][strong] <= 2).mean():.0f}%' if strong.any() else '-'
        print(f'{path.name:20s} {share(bright):>13s} {share(strong):>13s} | {kept("p3"):>18s} {kept("adobe"):>18s} | {share(gain):>21s} | {np.quantile(apart["now"], .9999):.1f}', flush=True)
        if maps:
            np.savez_compressed(Path(maps) / (path.stem + '.npz'), made=(made >> 8).astype(np.uint8), strong=strong, bright=bright, gain=gain, lab=wanted.astype(np.float16))


if __name__ == '__main__':
    given = sys.argv[1:]
    folder = given[given.index('--maps') + 1] if '--maps' in given else None
    main([item for item in given if item != '--maps' and item != folder], folder)
