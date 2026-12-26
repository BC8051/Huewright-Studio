"""3.0 audit (2026-12-26): the hot-site repair looks for its candidates in stripes of a fixed size.

A frame with a large region below black (a RAW file that was not copied whole, before 2.8 refused those; a sensor
dump with a wrong black level) made every site there a candidate of the cheap first pass, and the list of places
took about 100 bytes a site: 2.3 GB at 24 MP, measured. The stripes change no value: checked here against one
band for the whole frame, and on the three RAW fixtures of the work environment (same bytes, 2026-12-26).
"""
import tracemalloc
import unittest
from unittest.mock import patch

import numpy as np

from tone_relay import raw_clean
from test_raw_clean25 import BAYER, BLACK, XTRANS, Sensor


def frame(pattern, shape, seed):
    """A dark textured frame with hot sites of every strength and its lower third below black."""
    raw = Sensor(pattern, shape=shape, iso=3200, seed=seed)
    rng = np.random.default_rng(seed)
    field = rng.normal(BLACK + 40, 8, shape) + 300 * (np.sin(np.arange(shape[1]) / 37.) > .3)
    count = shape[0] * shape[1] // 400
    rows, cols = rng.integers(0, shape[0], count), rng.integers(0, shape[1], count)
    field[rows, cols] += rng.integers(100, 9000, count)
    field[2 * shape[0] // 3:] = rng.integers(0, 700, (shape[0] - 2 * shape[0] // 3, shape[1]))
    raw.raw_image_visible = np.clip(field, 0, 65535).astype(np.uint16)
    return raw


class Stripes(unittest.TestCase):
    def test_the_stripes_give_the_values_one_band_gave(self):
        for pattern in (XTRANS, BAYER):
            for strength in (raw_clean.DEFAULT_AMOUNT, 1.):
                with self.subTest(pattern=pattern.shape, strength=strength):
                    results = []
                    for stripe in (1 << 40, 1 << 13, 257, 1):       # one band, several, one row at a time
                        raw = frame(pattern, (203, 257), seed=11)
                        with patch.object(raw_clean, 'OUTLIER_STRIPE', stripe):
                            results.append((raw_clean.repair_outliers(raw, strength), raw.raw_image_visible))
                    self.assertGreater(results[0][0], 20)
                    for count, values in results[1:]:
                        self.assertEqual(count, results[0][0])
                        np.testing.assert_array_equal(values, results[0][1])

    def test_a_line_with_too_many_candidates_is_dropped_as_before(self):
        # One site in sixteen stands far above its neighbours: more than a fiftieth of the frame, nothing is repaired.
        for stripe in (1 << 40, 1 << 12):
            raw = Sensor(shape=(240, 320), iso=3200)
            raw.raw_image_visible[::4, ::4] += 6000
            before = raw.raw_image_visible.copy()
            with patch.object(raw_clean, 'OUTLIER_STRIPE', stripe):
                self.assertEqual(raw_clean.repair_outliers(raw), 0)
            np.testing.assert_array_equal(raw.raw_image_visible, before)

    def test_a_frame_below_black_does_not_take_memory_by_its_size(self):
        raw = Sensor(shape=(96, 120))
        shape = 2400, 3000
        raw.raw_colors_visible = np.tile(XTRANS, (400, 500))
        raw.raw_image_visible = np.zeros(shape, np.uint16)
        with patch.object(raw_clean, 'workers', return_value=2):
            tracemalloc.start()
            try:
                self.assertEqual(raw_clean.repair_outliers(raw), 0)
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
        # (About 100 bytes for each site of a stripe, two stripes at a time; it was that for each of 7.2 million sites.)
        self.assertLess(peak, 250 * 2 ** 20)


if __name__ == '__main__':
    unittest.main()
