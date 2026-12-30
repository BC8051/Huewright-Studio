"""Photos of one shooting for the tests of 3.2 (`even_faces`), made from the one portrait that comes with the program (a
NASA portrait, public domain): other framings, exposures and white balances, set in linear light. Nothing of it is in
the repository."""
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

import synthetic_raw301
from tone_relay import cameras
from tone_relay.color import linear_to_srgb, srgb_to_linear
from tone_relay.imaging import kelvin_matrix

PERSON = Path(cameras.__file__).with_name('assets') / 'demo_source.jpg'
MODELS = all(PERSON.with_name(name).is_file() for name in ('face.onnx', 'face_mesh_v2.onnx', 'demo_source.jpg'))
FACE = .351, .123, .174, .218           # of the main face in it: left, top, width, height
SRGB_TO_XYZ = np.array([[.4124564, .3575761, .1804375], [.2126729, .7151522, .0721750], [.0193339, .1191920, .9503041]])


def person():
    """The portrait in linear light, float32, two thirds of a stop darker than it is: it is a very light one, and half a stop
    more would leave no colour in the face."""
    with Image.open(PERSON) as image:
        return srgb_to_linear(np.asarray(image.convert('RGB'), np.float32) / 255) * np.float32(.62)


def framed(linear, window=(0., 0., 1., 1.), side=1200, mirrored=False):
    """A part of it (fractions), enlarged: another framing of the same scene."""
    h, w = linear.shape[:2]
    x0, y0, x1, y1 = (round(v * n) for v, n in zip(window, (w, h, w, h)))
    part = linear[y0:y1, x0:x1]
    scale = side / max(part.shape[:2])
    part = cv2.resize(part, (round(part.shape[1] * scale / 2) * 2, round(part.shape[0] * scale / 2) * 2),
                      interpolation=cv2.INTER_CUBIC).clip(0, 1)
    return np.ascontiguousarray(part[:, ::-1]) if mirrored else part


def taken(linear, stops=0., light=5500, noise=.002, seed=3):
    """The scene exposed by so many stops more, in light of another colour temperature than the 5500 K the camera was set
    to; what is too light for the file is cut off."""
    matrix = kelvin_matrix(light, 5500)
    out = linear * 2. ** stops
    if matrix is not None:
        out = out @ matrix.T
    return (out + np.random.default_rng(seed).normal(0, noise, out.shape)).clip(0, 1).astype(np.float32)


def save(path, linear, quality=93):
    Image.fromarray(np.rint(linear_to_srgb(linear) * 255).astype(np.uint8)).save(path, quality=quality, subsampling=0)
    return Path(path)


def painted(linear, colour, strength=.85):
    """The face (and only it) under paint of a colour (sRGB, 0 to 1), its light and shade kept."""
    h, w = linear.shape[:2]
    x, y, fw, fh = FACE
    mask = np.zeros((h, w), np.float32)
    cv2.ellipse(mask, (round((x + fw / 2) * w), round((y + fh * .52) * h)), (round(fw * .56 * w), round(fh * .60 * h)), 0, 0, 360, 1., -1)
    skin = linear @ np.float32((.2126, .7152, .0722))
    # (the eyes and the lips are not painted: what is much darker or redder than the skin around it)
    mask *= (skin > .10) & (linear[..., 0] < 4.5 * linear[..., 2] + .02)
    mask = cv2.GaussianBlur(mask, (0, 0), 1.2)[..., None] * strength
    middle = np.median(skin[mask[..., 0] > .5])
    paint = srgb_to_linear(np.asarray(colour, np.float32)) * (skin / middle)[..., None]
    return (linear * (1 - mask) + paint * mask).clip(0, 1).astype(np.float32)


def raw(path, linear, stated=(1., 1.), noise=8, seed=4):
    """A camera's RAW of the scene (a small Bayer DNG with a Sony's colour matrix). `stated`: how far the white balance the
    file states for red and blue is off."""
    matrix = np.asarray(cameras.data()['averages']['Sony'], np.float64).reshape(3, 3) / 10000
    white = matrix @ SRGB_TO_XYZ @ np.ones(3)
    camera = (linear @ (matrix @ SRGB_TO_XYZ).T / white).clip(0, 1).astype(np.float32)
    neutral = tuple(white / white[1])
    with patch.object(synthetic_raw301, 'NEUTRAL', neutral):
        sensor = synthetic_raw301.mosaic(camera, span=14500, noise=noise, seed=seed)
    said = neutral[0] * stated[0], neutral[1], neutral[2] * stated[1]
    with patch.object(synthetic_raw301, 'NEUTRAL', said):
        return synthetic_raw301.write_raw(path, sensor=sensor, matrix=tuple(round(v * 10000) for v in matrix.ravel()),
                                          jpeg=synthetic_raw301.jpeg_of(linear))


# (name, framing, mirrored, stops, light): one scene, one person
SET = (('a', (0., 0., 1., 1.), False, 0., 5500), ('b', (.1, 0., .9, .8), False, -1., 5500),
       ('c', (.15, .02, .8, .67), True, .55, 5500), ('d', (.05, 0., 1., .95), False, -.5, 4500),
       ('e', (.2, .02, .75, .6), False, .3, 6800), ('f', (0., 0., .9, .9), True, -.7, 6200))
