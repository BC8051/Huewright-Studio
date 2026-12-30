"""The manual vignetting slider (編輯 › 細節 › 鏡頭校正): lifts or lowers the light towards the corners of any photo (3.2).

For a lens nobody has numbers of. The lost light comes back as a factor in linear light, `STOPS` at the corner for 100, by the
radius to a power that the midpoint chooses. The frame is a finished picture, not the sensor's data: a factor alone would push light
parts over the limit (a bright sky in the corners went to plain white, and turned cyan before that). So the lift gives way where a
pixel comes near white, by its largest channel, and all three channels are multiplied alike: the hue stays, and what was below
white stays below it.

`shade` works on the loaded frame (`imaging.load_photo`), after the manual distortion: preview, 100 % view, file and thumbnail go
through it. `Held` is for the canvas while the slider is held."""
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

STOPS = 2.                  # at the corner, for 100
KNEE = .7                   # of the light: above it the lift gives way
STEPS = 4096                # entries of the table over the squared radius
ROWS = 32                   # a stripe: small enough for the processor's cache
_TABLES = None              # (sRGB code of 16 bits -> linear light, the root of linear light in 65535 steps -> code)


def _factors(amount, midpoint):
    """The factor on the light by the squared radius (0 to 1: the corner), as a table."""
    radius = np.sqrt(np.linspace(0., 1., STEPS))
    power = 2. * 4. ** ((midpoint - 50.) / 50.)         # 0.5, 2 (as the light of a plain lens falls off) and 8
    return 2. ** (STOPS * amount / 100. * radius ** power)


def _tables():
    global _TABLES
    if _TABLES is None:
        code = np.arange(65536, dtype=np.float64) / 65535
        light = np.where(code <= .04045, code / 12.92, ((code + .055) / 1.055) ** 2.4)
        root = np.square(code)
        back = np.where(root <= .0031308, root * 12.92, 1.055 * np.maximum(root, 1e-12) ** (1 / 2.4) - .055)
        _TABLES = light.astype(np.float32), np.rint(back * 65535).astype(np.uint16)
    return _TABLES


def _lifted(most, factor):
    """What the largest channel of a pixel becomes. Above KNEE it is read as light that was already held back: taken to what it
    stands for, multiplied, and held back again. So 1 stays 1, what is below stays below, and a factor of 1 changes nothing."""
    room = 1 - KNEE
    over = np.maximum(most - KNEE, 0.)
    scene = np.minimum(most, KNEE) + over * room / np.maximum(room - over, 1e-6)
    scene *= factor
    over = np.maximum(scene - KNEE, 0.)
    return np.minimum(scene, KNEE) + room * over / (over + room)


def _shaded(image, factors, workers=1):
    if np.all(np.abs(factors - 1) < 1e-9):
        return image
    decode, encode = _tables()
    height, width = image.shape[:2]
    factors = factors.astype(np.float32)
    lifts = bool(factors.max() > 1)
    x = np.square(np.arange(width, dtype=np.float32) - np.float32((width - 1) / 2))
    per = np.float32((STEPS - 1) / max(((width - 1) / 2) ** 2 + ((height - 1) / 2) ** 2, 1.))
    out = np.empty_like(image)

    def stripe(top):
        rows = image[top:top + ROWS]
        y = np.square(np.arange(top, top + len(rows), dtype=np.float32) - np.float32((height - 1) / 2))
        share = np.take(factors, ((y[:, None] + x[None, :]) * per + np.float32(.5)).astype(np.int32), mode='clip')
        light = np.take(decode, rows)
        if lifts:
            most = np.maximum(light.max(-1), np.float32(1e-7))
            share = np.where(share > 1, np.minimum(_lifted(most, share), 1.) / most, share)
        light *= share[..., None]
        out[top:top + len(rows)] = np.take(encode, (np.sqrt(light) * np.float32(65535) + np.float32(.5)).astype(np.int32), mode='clip')

    starts = range(0, height, ROWS)
    if workers > 1:
        with ThreadPoolExecutor(workers, thread_name_prefix='tonerelay-shade') as pool:
            for _ in pool.map(stripe, starts):
                pass
    else:
        for top in starts:
            stripe(top)
    return out


def shade(image, amount, midpoint=50., workers=1):
    """A frame (rows, columns, 3; 16 bits, sRGB) with its corners lighter (`amount` 0 to 100) or darker (to -100); itself at 0."""
    return _shaded(image, _factors(amount, midpoint), workers) if amount else image


class Held:
    """The picture on the canvas while a slider is held: `picture` (16 bits) was made with `shown` (amount, midpoint); `as_with`
    gives it about as it is with other values (the edit lies over it, and light is taken for a plain power of the code). Ten
    milliseconds: the largest channel and the place decide about one factor, which comes from a small table."""
    LEVELS = 256

    def __init__(self, picture, shown):
        self.shown, self.picture = shown, picture
        red, green, blue = cv2.split(picture)
        most = (cv2.max(cv2.max(red, green), blue) >> 8).astype(np.int32)
        height, width = most.shape
        y, x = (np.square(np.arange(side, dtype=np.float32) - np.float32((side - 1) / 2)) for side in (height, width))
        share = (y[:, None] + x[None, :]) / max(((width - 1) / 2) ** 2 + ((height - 1) / 2) ** 2, 1.)
        self.place = np.rint(share * (self.LEVELS - 1)).astype(np.int32) * 256 + most

    def as_with(self, wanted):
        steps = np.rint(np.linspace(0, STEPS - 1, self.LEVELS)).astype(int)
        factors = (_factors(*wanted) / _factors(*self.shown))[steps][:, None]
        most = np.maximum(_tables()[0][np.arange(256) * 257], 1e-5)[None, :]
        share = np.where(factors > 1, np.minimum(_lifted(np.broadcast_to(most, (self.LEVELS, 256)), factors), 1.) / most, factors)
        turned = np.take(np.rint(share ** (1 / 2.4) * 4096).astype(np.uint16).ravel(), self.place)      # (integers: 20 times faster)
        return cv2.multiply(self.picture, cv2.merge((turned, turned, turned)), scale=1 / 4096, dtype=cv2.CV_16U)
