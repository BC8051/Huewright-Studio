"""Borders, wider sheets, collages and before-and-after pictures (3.2): `social_layout`, functions on finished pictures."""
import itertools
import os
from pathlib import Path
import random
import sys
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402

from tone_relay import social_layout as layout  # noqa: E402
from tone_relay.color import linear_to_srgb, srgb_to_linear, to_u16  # noqa: E402
from tone_relay.output_finish import Sharpening, Watermark, finish_output, resize_output  # noqa: E402
from tone_relay.social_layout import Cell, Collage, Frame, Pair  # noqa: E402

SIZES = (7752, 5178), (5178, 7752), (6000, 4000), (4240, 2832), (3000, 3000), (640, 481), (97, 1300), (5, 3), (1, 1)
EDGES = 0, 1080, 1350, 1920, 2047, 2048, 4096


def scene(width, height, seed=1):
    noise = np.random.default_rng(seed).integers(8000, 52000, (max(2, height // 9), max(2, width // 9), 3), np.uint16)
    return noise.repeat(9, 0).repeat(9, 1)[:height, :width] if noise.shape[0] * 9 >= height and noise.shape[1] * 9 >= width \
        else np.resize(noise, (height, width, 3))


class Borders(unittest.TestCase):
    def test_the_sheet_and_the_photo_on_it(self):
        for (width, height), edge, ratio, border in itertools.product(SIZES, EDGES, (layout.PHOTO, *layout.RATIOS), (0., .03, .25)):
            frame = Frame(border, ratio)
            if not frame.active:
                continue
            (wide, high), (left, top, photo_wide, photo_high) = layout.frame_plan(width, height, frame, edge)
            what = (width, height), edge, ratio, border
            self.assertTrue(left >= 0 and top >= 0 and left + photo_wide <= wide and top + photo_high <= high, what)
            self.assertLessEqual(abs((wide - photo_wide) - 2 * left), 1, what)              # in the middle
            self.assertLessEqual(abs((high - photo_high) - 2 * top), 1, what)
            self.assertLessEqual(abs(photo_wide - photo_high * width / height), 1.01 * max(1, width / height), what)
            if edge and max(wide, high) >= edge:
                self.assertEqual(max(wide, high), edge, what)                               # the file is as large as was asked for
            if ratio in layout.RATIOS:
                across, down = layout.RATIOS[ratio]
                self.assertLessEqual(abs(wide - high * across / down), 1, what)
            else:
                self.assertEqual((left, top), (wide - photo_wide - left, high - photo_high - top), what)    # the same on all four sides
            if border == 0:
                self.assertTrue(photo_wide == wide or photo_high == high, what)             # (no line of paper beside it)

    def test_sizes_people_ask_for(self):
        self.assertEqual(layout.frame_plan(6000, 4000, Frame(.04, '4:5'), 1350)[0], (1080, 1350))
        self.assertEqual(layout.frame_plan(4000, 6000, Frame(.04, '9:16'), 1920)[0], (1080, 1920))
        self.assertEqual(layout.frame_plan(4000, 6000, Frame(0, '1:1'), 1080)[0], (1080, 1080))

    def test_a_border_looks_the_same_at_every_size(self):
        shares = []
        for edge in (600, 1080, 2048, 4096, 0):
            (wide, high), (left, top, _, _) = layout.frame_plan(6000, 4000, Frame(.05, '1:1'), edge)
            shares.append((left / wide, top / high))
        for share in shares:
            np.testing.assert_allclose(share, shares[-1], atol=1.5 / 600)

    def test_the_pixels(self):
        """Paper of exactly the colour asked for; the photo with every step an export without a border takes."""
        image, mark = scene(600, 400), np.zeros((20, 60, 4), np.uint8)
        mark[4:16, 5:55] = 255
        keep = image.copy()
        sheet = layout.framed(image, Frame(.05, '4:5', '#1a2B3c'), 300, Watermark(mark), sharpening=Sharpening('screen', .6))
        (wide, high), (left, top, photo_wide, photo_high) = layout.frame_plan(600, 400, Frame(.05, '4:5'), 300)
        self.assertEqual(sheet.shape, (high, wide, 3))
        paper = np.ones((high, wide), bool)
        paper[top:top + photo_high, left:left + photo_wide] = False
        np.testing.assert_array_equal(np.unique(sheet[paper], axis=0), [[0x1a * 257, 0x2b * 257, 0x3c * 257]])
        np.testing.assert_array_equal(sheet[top:top + photo_high, left:left + photo_wide],
                                      finish_output(image, photo_wide, Watermark(mark), sharpening=Sharpening('screen', .6)))
        np.testing.assert_array_equal(image, keep)
        whole = layout.framed(image, Frame(.05))                                    # at full size not one pixel of the photo changes
        np.testing.assert_array_equal(whole[20:420, 20:620], image)

    def test_colours_and_stored_frames(self):
        np.testing.assert_array_equal(layout.colour_of('#FFffff'), [65535] * 3)
        self.assertEqual(layout.colour_name('red'), layout.WHITE)
        frame = Frame(.05, '4:5', '#102030', {'corner': 3})
        self.assertEqual(Frame.from_data(frame.to_data()), frame)
        self.assertEqual(Frame.from_data({'border': 'x', 'ratio': 5, 'colour': '#12'}), Frame())
        self.assertEqual(Frame.from_data({'border': 7}).border, layout.WIDEST)
        self.assertEqual(Frame.from_data({'border': float('nan')}).border, 0)
        later = Frame.from_data({'ratio': '3:4'})
        self.assertEqual((later.active, later.to_data()['ratio']), (False, '3:4'))
        self.assertIsNone(Frame.from_data([]))


class Collages(unittest.TestCase):
    def test_every_arrangement_fills_the_sheet(self):
        for count, arrangements in layout.ARRANGEMENTS.items():
            for rows, ratio, gap, margin, edge in itertools.product(arrangements, layout.SHEETS, (0., .015, .25), (0., .02, .25), (60, 1350, 2048)):
                self.assertEqual(sum(rows), count)
                collage = Collage(rows, (Cell(),) * count, ratio, gap, margin)
                width, height = layout.sheet_size(ratio, edge)
                self.assertEqual(max(width, height), edge)
                seen = np.zeros((height, width), np.uint8)
                found = layout.boxes(collage, width, height)
                self.assertEqual(len(found), count)
                for left, top, wide, high in found:
                    self.assertTrue(wide > 0 and high > 0 and left >= 0 and top >= 0 and left + wide <= width and top + high <= height)
                    seen[top:top + high, left:left + wide] += 1
                self.assertLessEqual(seen.max(), 1)                                 # none lies on another
                if not gap and not margin:
                    self.assertEqual(seen.min(), 1)                                 # and no paper shows between them
                rights = {left + wide for left, _, wide, _ in found if left + wide == max(l + w for l, _, w, _ in found)}
                self.assertEqual(len(rights), 1)

    def test_filled_and_whole(self):
        box = 10, 20, 300, 400
        taken, place = layout.part((6000, 4000), box, Cell())
        self.assertEqual((taken, place), ((1500, 0, 3000, 4000), box))              # the middle
        self.assertEqual(layout.part((6000, 4000), box, Cell(True, 0, 1))[0], (0, 0, 3000, 4000))
        self.assertEqual(layout.part((6000, 4000), box, Cell(True, 1, 0))[0], (3000, 0, 3000, 4000))
        self.assertEqual(layout.part((6000, 4000), box, Cell(False)), ((0, 0, 6000, 4000), (10, 120, 300, 200)))
        numbers = random.Random(3)
        for _ in range(3000):
            size, box = (numbers.randint(1, 900), numbers.randint(1, 900)), (*numbers.choices(range(50), k=2), numbers.randint(1, 500), numbers.randint(1, 500))
            (left, top, wide, high), (x, y, width, height) = layout.part(size, box, Cell(numbers.random() < .5, numbers.random(), numbers.random()))
            self.assertTrue(0 <= left and 0 <= top and wide > 0 and high > 0 and left + wide <= size[0] and top + high <= size[1])
            self.assertTrue(box[0] <= x and box[1] <= y and width > 0 and height > 0 and x + width <= box[0] + box[2] and y + height <= box[1] + box[3])

    def test_pulled_with_the_pointer(self):
        box = 0, 0, 300, 400
        cell = layout.moved(Cell(), (6000, 4000), box, (30, 10))                    # to the right: more of its left side shows
        self.assertAlmostEqual(cell.x, .5 - 30 / 300)
        self.assertEqual(cell.y, .5)                                                # (nothing sticks out there)
        self.assertEqual(layout.moved(Cell(), (6000, 4000), box, (9999, 0)).x, 0)
        self.assertEqual(layout.moved(Cell(False), (6000, 4000), box, (30, 10)), Cell(False))
        self.assertEqual(layout.reordered('abcd', 0, 2), tuple('bcad'))

    def test_the_photos_lie_where_they_should(self):
        width, height = layout.sheet_size('1:1', 300)
        collage = Collage((1, 2), (Cell(), Cell(False), Cell()), '1:1', .02, .03, '#808080')
        sheet = layout.blank(width, height, collage.colour)
        photos = [scene(900, 600, 1), scene(400, 700, 2), scene(90, 60, 3)]
        for box, cell, photo in zip(layout.boxes(collage, width, height), collage.cells, photos):
            layout.put(sheet, box, photo, cell)
        first, second, third = layout.boxes(collage, width, height)
        grey = np.array([0x80 * 257] * 3)
        self.assertFalse((sheet[first[1]:first[1] + first[3], first[0]:first[0] + first[2]] == grey).all(-1).any())
        _, (x, y, wide, high) = layout.part((400, 700), second, Cell(False))
        np.testing.assert_array_equal(sheet[y:y + high, x:x + wide], layout.resized(photos[1], wide, high))
        self.assertTrue((sheet[y:y + high, second[0]:x] == grey).all())             # paper beside the photo that is whole
        self.assertTrue((sheet[:first[1]] == grey).all())
        self.assertFalse((sheet[third[1]:third[1] + third[3], third[0]:third[0] + third[2]] == grey).all(-1).any())     # (a small photo is enlarged)

    def test_light_is_averaged_and_not_its_code(self):
        """Lines of black and white give the grey of half the light (188), not of half the number (128)."""
        lines = np.zeros((400, 400, 3), np.uint16)
        lines[::2] = 65535
        grey = to_u16(linear_to_srgb(np.float32([.5])))[0]
        self.assertTrue((np.abs(layout.resized(lines, 100, 100).astype(int) - grey) <= 1).all())
        image = scene(500, 300)
        np.testing.assert_array_equal(layout.resized(image, 200, 120), resize_output(image, 200))       # the reduction of every export
        self.assertIs(layout.resized(image, 500, 300), image)
        self.assertGreater(float(srgb_to_linear(np.float32(grey / 65535))), .49)

    def test_what_is_no_collage(self):
        for broken in (dict(rows=(2, 2)), dict(rows=(1,), cells=(Cell(),)), dict(rows=(5, 5), cells=(Cell(),) * 10), dict(ratio='2:1'), dict(gap=.3), dict(margin=-.1),
                       dict(rows=(2, 0))):
            with self.assertRaises(ValueError):
                Collage(**broken)


class BeforeAndAfter(unittest.TestCase):
    def test_two_of_one_size_side_by_side(self):
        for (width, height), beside, ratio, gap, margin, edge in itertools.product(SIZES[:7], (True, False), (layout.PHOTO, *layout.SHEETS), (0., .02), (0., .05), EDGES):
            pair = Pair(beside, ratio, gap, margin)
            (wide, high), (first, second) = layout.pair_plan(width, height, pair, edge)
            what = (width, height), pair, edge
            self.assertEqual(first[2:], second[2:], what)
            for left, top, across, down in (first, second):
                self.assertTrue(left >= 0 and top >= 0 and left + across <= wide and top + down <= high, what)
            self.assertTrue(first[0] + first[2] <= second[0] if beside else first[1] + first[3] <= second[1], what)
            if edge:
                self.assertLessEqual(max(wide, high), edge, what)
                self.assertGreaterEqual(max(wide, high), min(edge, max(width, height)) - 3, what)
                if max(layout.pair_plan(width, height, pair)[0]) > edge:        # the long side is what was asked for; two equal
                    apart = second[0] - first[0] - first[2] if beside else second[1] - first[1] - first[3]      # ones cannot fill
                    self.assertGreaterEqual(max(wide, high), edge - (not apart), what)                          # an odd number
            if ratio == layout.PHOTO and not margin:
                self.assertEqual((first[0], first[1]), (0, 0), what)
                self.assertEqual((second[0] + second[2], second[1] + second[3]), (wide, high), what)     # no line of paper at the end
            self.assertLessEqual(abs(first[2] - first[3] * width / height), 1.5 * max(1, width / height), what)
        self.assertEqual(layout.pair_plan(6000, 4000, Pair(False), 2048), ((1525, 2048), ((0, 0, 1525, 1016), (0, 1032, 1525, 1016))))


if __name__ == '__main__':
    unittest.main()
