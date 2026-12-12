"""Shape-preserving point curves in a normalized input/output domain."""
from dataclasses import dataclass

import numpy as np

IDENTITY = ((0., 0.), (1., 1.))
CHANNELS = ('luma', 'rgb', 'red', 'green', 'blue')


@dataclass(frozen=True)
class Curves:
    luma: tuple = IDENTITY
    rgb: tuple = IDENTITY
    red: tuple = IDENTITY
    green: tuple = IDENTITY
    blue: tuple = IDENTITY


@dataclass(frozen=True)
class Levels:
    black: float = 0.
    white: float = 1.
    gamma: float = 1.
    output_black: float = 0.
    output_white: float = 1.


def evaluate_levels(levels, values):
    if levels == Levels():
        return values
    normalized = np.clip((values - levels.black) / (levels.white - levels.black), 0, 1)
    return levels.output_black + normalized ** (1. / levels.gamma) * (levels.output_white - levels.output_black)


def evaluate_curve(points, values):
    if points == IDENTITY:
        return values
    x, y = np.asarray(points, dtype=np.float32).T
    width = np.diff(x)
    secant = np.diff(y) / width
    slopes = np.zeros_like(x)
    slopes[0], slopes[-1] = secant[0], secant[-1]

    left, right = secant[:-1], secant[1:]
    aligned = (left * right) > 0
    w1, w2 = 2 * width[1:] + width[:-1], width[1:] + 2 * width[:-1]
    slopes[1:-1][aligned] = ((w1[aligned] + w2[aligned])
                             / (w1[aligned] / left[aligned] + w2[aligned] / right[aligned]))

    values = np.clip(values, x[0], x[-1])
    interval = np.searchsorted(x[1:-1], values)
    t = (values - x[interval]) / width[interval]
    start, stop = y[interval], y[interval + 1]
    a, b = slopes[interval] * width[interval], slopes[interval + 1] * width[interval]
    adjusted = start + t * (a + t * (3 * (stop - start) - 2 * a - b
                                       + t * (2 * (start - stop) + a + b)))
    # Bound each segment by its two control points, including deliberate inversions.
    return np.clip(adjusted, np.minimum(start, stop), np.maximum(start, stop))
