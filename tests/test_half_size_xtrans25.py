"""Studio 2.5 (2026-12-22): an X-Trans preview must not turn green when the frame's top-left corner is dark.

Owner report: a night photo (X-T5) was green and darker in the editor while its export was right. The preview is
LibRaw's half-size develop. There one pixel in nine has no red or blue sample, LibRaw fills those from their
neighbours, and it finds where that lattice starts by looking for the first of nine corner pixels whose red and blue
are both zero. In a dark corner a pixel with samples can read zero, the lattice starts in the wrong place, and the
real gaps stay empty over the whole frame. `libraw_threads._half_size_phase` keeps the corner from fooling it.
"""
from contextlib import contextmanager
import os
from pathlib import Path
import unittest

import numpy as np
import rawpy

from tone_relay import libraw_threads as L

QA = Path(os.environ.get('TR_RAW_QA', '/nonexistent'))
R, G, B = 0, 1, 2
XTRANS = np.array([[G, B, G, G, R, G],
                   [R, G, R, B, G, B],
                   [G, B, G, G, R, G],
                   [G, R, G, G, B, G],
                   [B, G, B, R, G, R],
                   [G, R, G, G, B, G]], np.uint8)


class Mosaic:
    """The parts of a RawPy object the guard reads."""
    black_level_per_channel = [1022, 1022, 1022, 1022]

    def __init__(self, pattern=XTRANS, level=1500):
        self.raw_pattern = pattern
        repeat = 24 // pattern.shape[0]
        self.raw_colors_visible = np.tile(pattern, (repeat, repeat))
        self.raw_image_visible = np.full((24, 24), level, np.uint16)


def blocks_without_red_and_blue(mosaic):
    """Half-size pixels of LibRaw's nine-pixel window that would read red = blue = 0."""
    found = []
    for row in range(3):
        for column in range(1, 4):
            ys, xs = slice(2 * row, 2 * row + 2), slice(2 * column, 2 * column + 2)
            colours, values = mosaic.raw_colors_visible[ys, xs].ravel(), mosaic.raw_image_visible[ys, xs].ravel()
            kept = {int(c): int(v) for c, v in zip(colours, values) if c != G}      # the last of each colour wins
            if all(v <= 1022 for v in kept.values()):
                found.append((row, column))
    return found


class Guard(unittest.TestCase):
    def test_the_pattern_has_one_all_green_block_in_the_window(self):
        self.assertEqual(blocks_without_red_and_blue(Mosaic()), [(1, 1)])

    def test_a_bright_corner_is_not_touched(self):
        mosaic = Mosaic()
        before = mosaic.raw_image_visible.copy()
        with L._half_size_phase(mosaic, True):
            np.testing.assert_array_equal(mosaic.raw_image_visible, before)
        np.testing.assert_array_equal(mosaic.raw_image_visible, before)

    def test_a_dark_corner_leaves_only_the_all_green_block_empty_and_is_put_back(self):
        for level in (1022, 1000, 0):
            mosaic = Mosaic(level=level)
            before = mosaic.raw_image_visible.copy()
            self.assertEqual(len(blocks_without_red_and_blue(mosaic)), 9, level)
            with L._half_size_phase(mosaic, True):
                self.assertEqual(blocks_without_red_and_blue(mosaic), [(1, 1)], level)
                changed = np.argwhere(mosaic.raw_image_visible != before)
                self.assertEqual(len(changed), 8)
                self.assertTrue((changed[:, 0] < 6).all() and (changed[:, 1] < 8).all())
                self.assertTrue((mosaic.raw_colors_visible[tuple(changed.T)] != G).all())
                self.assertTrue((mosaic.raw_image_visible[tuple(changed.T)] == 1026).all())
            np.testing.assert_array_equal(mosaic.raw_image_visible, before, str(level))

    def test_only_the_blocks_that_read_zero_are_lifted(self):
        mosaic = Mosaic()
        mosaic.raw_image_visible[0:2, 2:4] = 900            # half-size pixel (0, 1)
        with L._half_size_phase(mosaic, True):
            changed = np.argwhere(mosaic.raw_image_visible != np.where(
                (np.arange(24)[:, None] < 2) & (np.arange(24)[None, :] >= 2) & (np.arange(24)[None, :] < 4), 900, 1500))
            self.assertEqual(len(changed), 1)
            self.assertEqual(blocks_without_red_and_blue(mosaic), [(1, 1)])

    def test_the_values_are_put_back_when_the_develop_fails(self):
        mosaic = Mosaic(level=1000)
        before = mosaic.raw_image_visible.copy()
        with self.assertRaises(RuntimeError):
            with L._half_size_phase(mosaic, True):
                raise RuntimeError('develop failed')
        np.testing.assert_array_equal(mosaic.raw_image_visible, before)

    def test_full_size_and_bayer_are_left_alone(self):
        dark = Mosaic(level=1000)
        before = dark.raw_image_visible.copy()
        with L._half_size_phase(dark, False):
            np.testing.assert_array_equal(dark.raw_image_visible, before)
        bayer = Mosaic(np.array([[R, G], [G, B]], np.uint8), level=1000)
        before = bayer.raw_image_visible.copy()
        with L._half_size_phase(bayer, True):
            np.testing.assert_array_equal(bayer.raw_image_visible, before)

    def test_an_object_without_a_mosaic_is_left_to_libraw(self):
        class Bare:
            raw_pattern = XTRANS
        with L._half_size_phase(Bare(), True):
            pass
        with L.deterministic(Bare(), half_size=True):
            pass


def darken_corner(raw):
    """Make the first 12 x 16 samples of the mosaic read as black, as a night photo's corner does."""
    raw.raw_image_visible[:12, :16] = int(max(raw.black_level_per_channel)) - 3


@contextmanager
def untouched(raw, half_size):
    yield


def half_size(path, guard, dark):
    """One thread (`deterministic`): LibRaw's half-size X-Trans develop differs from run to run on several."""
    real = L._half_size_phase
    L._half_size_phase = real if guard else untouched
    try:
        with rawpy.imread(str(path)) as raw:
            raw.unpack()
            if dark:
                darken_corner(raw)
            with L.deterministic(raw, half_size=True):
                return raw.postprocess(no_auto_bright=True, use_camera_wb=True, output_bps=16, half_size=True,
                                       gamma=(1., 1.), output_color=rawpy.ColorSpace.raw,
                                       highlight_mode=rawpy.HighlightMode.Blend)
    finally:
        L._half_size_phase = real


def empty_lattice(image):
    """Largest share, over the nine lattice positions, of pixels whose red and blue are both zero."""
    empty = (image[..., 0] == 0) & (image[..., 2] == 0)
    return max(float(empty[r::3, c::3].mean()) for r in range(3) for c in range(3))


@unittest.skipUnless((QA / 'X-T5.RAF').is_file(), 'needs TR_RAW_QA/X-T5.RAF (scripts/fetch_raw_qa.py)')
class Develop(unittest.TestCase):
    """LibRaw's half-size develop of the public X-T5 sample, with its corner darkened in memory."""
    path = QA / 'X-T5.RAF'

    def test_libraw_alone_leaves_the_lattice_empty_when_the_corner_is_dark(self):
        """The fault being guarded against; if a LibRaw update stops showing it, the guard can go."""
        self.assertGreater(empty_lattice(half_size(self.path, guard=False, dark=True)), .95)

    def test_the_guard_fills_the_lattice(self):
        bright = half_size(self.path, guard=False, dark=False)
        guarded = half_size(self.path, guard=True, dark=True)
        self.assertLess(empty_lattice(bright), .05)
        self.assertLess(empty_lattice(guarded), .05)
        # Away from the darkened corner the two frames are the same picture.
        np.testing.assert_array_equal(guarded[64:], bright[64:])

    def test_a_file_with_a_bright_corner_gives_the_same_pixels_as_before(self):
        np.testing.assert_array_equal(half_size(self.path, guard=True, dark=False),
                                      half_size(self.path, guard=False, dark=False))

    def test_the_editor_preview_keeps_its_colour(self):
        """`load_photo` at preview size, the path the editor shows: with a dark corner the frame used to lose a
        ninth of its red and blue."""
        from tone_relay.imaging import load_photo
        real = L._half_size_phase

        @contextmanager
        def dark_then(guard, raw, half):
            if half:
                darken_corner(raw)
            with (real if guard else untouched)(raw, half):
                yield

        def preview(patch):
            L._half_size_phase = patch
            try:
                return load_photo(self.path, 1560).image.astype(np.float64)
            finally:
                L._half_size_phase = real

        reference = preview(real)
        guarded = preview(lambda raw, half: dark_then(True, raw, half))
        broken = preview(lambda raw, half: dark_then(False, raw, half))

        def red_and_blue(image):
            return image[40:, :, 0].mean() / image[40:, :, 1].mean(), image[40:, :, 2].mean() / image[40:, :, 1].mean()

        for got, expected in zip(red_and_blue(guarded), red_and_blue(reference)):
            self.assertAlmostEqual(got / expected, 1., delta=.005)
        self.assertLess(red_and_blue(broken)[0] / red_and_blue(reference)[0], .97)


if __name__ == '__main__':
    unittest.main()
