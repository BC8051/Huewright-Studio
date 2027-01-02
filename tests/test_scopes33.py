"""Studio 3.3, scopes (PLAN B).

1. The RGB histogram is filled as Lightroom's: a tint under each channel, grey where the three overlap, the mix
   where two do, the line on top — on the edit page (grade_widgets.ColorScopes) and the match page
   (widgets.Histogram).
2. The scope 明暗分區 (zone_scope): one lightness curve over five zones named as the tone sliders, whose limits are
   what those sliders act on; one sentence that describes; the zone under the pointer is marked on the photo; a tick
   a known face. It follows the picture as the canvas shows it.

All pictures are generated here.
"""
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QImage, QKeySequence, QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import i18n, zone_scope  # noqa: E402
from tone_relay.color import Color, apply_cube, build_cube, rgb_to_lab  # noqa: E402
from tone_relay.geometry import Geometry  # noqa: E402
from tone_relay.grade_widgets import ColorScopes, ScopeData  # noqa: E402
from tone_relay.widgets import Histogram  # noqa: E402

FULL = (0., 0., 1., 1.)
BLACK, SHADOW, MIDDLE, WHITE = 0, 60, 118, 255          # 8-bit greys of the four strips of the test picture


def ramp(top=65535, width=512, height=64, channels=(1, 1, 1)):
    """A picture whose chosen channels run evenly from 0 to `top` from left to right; the others are 0."""
    row = np.linspace(0, top, width).round().astype(np.uint16)
    return np.ascontiguousarray(np.stack([np.tile(row * on, (height, 1)) for on in channels], axis=2).astype(np.uint16))


def two_tone(whole, width=512, height=64):
    """The channels chosen by `whole` run evenly over the whole range, the others over the dark half only."""
    full, half = ramp(width=width, height=height), ramp(top=32767, width=width, height=height)
    return np.ascontiguousarray(np.stack([(full if on else half)[..., 0] for on in whole], axis=2))


def flat(value, width=80, height=60):
    return np.full((height, width, 3), value * 257, np.uint16)


def strips(width=600, height=400):
    """Four upright strips: pure black, a shadow, a middle grey, pure white (8-bit)."""
    picture = np.empty((height, width, 3), np.uint8)
    for index, grey in enumerate((BLACK, SHADOW, MIDDLE, WHITE)):
        picture[:, index * width // 4:(index + 1) * width // 4] = grey
    return picture


def place_colours(width=600, height=400):
    """Red grows to the right, green downwards, blue is 128: the colour of a point says where it is."""
    y, x = np.mgrid[0:height, 0:width]
    return np.stack([x * 255 // (width - 1), y * 255 // (height - 1), np.full_like(x, 128)], axis=2).astype(np.uint8)


def pixels_of(widget):
    """The widget as it paints itself: (height, width, 3) of 8-bit RGB."""
    image = widget.grab().toImage().convertToFormat(QImage.Format.Format_RGB888)
    rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    return rows[:, :image.width() * 3].reshape(image.height(), image.width(), 3).astype(np.int32)


class App(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)


# ---- 1: the filled histogram -------------------------------------------------------------------------------------------

class FilledHistogram(App):
    BACK = (0x11, 0x13, 0x15)

    def scopes(self, picture, mode='histogram'):
        widget = ColorScopes()
        self.addCleanup(widget.deleteLater)
        widget.resize(300, 160)
        widget.set_data(ScopeData.sample(picture))
        widget.set_mode(mode)
        return widget

    def at(self, widget, x, y):
        """The pixel at the fractions (x from the left, y from the bottom) of the edit page's graph."""
        left, top, right, bottom = 24, 8, widget.width() - 10, widget.height() - 10
        return pixels_of(widget)[round(bottom - y * (bottom - top)), round(left + x * (right - left))]

    def test_grey_where_the_three_channels_overlap_and_nothing_where_there_are_no_pixels(self):
        widget = self.scopes(ramp(top=32767))                   # all three channels alike, in the dark half only
        red, green, blue = self.at(widget, .3, .5)
        self.assertLess(max(red, green, blue) - min(red, green, blue), 8)           # grey
        self.assertGreater(red, self.BACK[0] + 60)                                  # and well above the background
        self.assertEqual(tuple(self.at(widget, .65, .4)), self.BACK)                # no pixels that light: not filled

    def test_the_mix_where_two_overlap_and_the_channel_alone(self):
        widget = self.scopes(two_tone((1, 1, 0)))           # red and green everywhere, blue in the dark half only
        red, green, blue = self.at(widget, .7, .4)          # the light half: red and green: yellow
        self.assertLess(abs(red - green), 8)
        self.assertGreater(red - blue, 30)
        red, green, blue = self.at(widget, .3, .4)          # the dark half: all three: grey
        self.assertLess(max(red, green, blue) - min(red, green, blue), 8)
        red, green, blue = self.at(widget, .3, .85)         # over red and green there: blue alone
        self.assertGreater(blue - red, 30)
        self.assertLess(abs(red - green), 8)
        red, green, blue = self.at(self.scopes(two_tone((1, 0, 0))), .7, .4)        # red alone
        self.assertGreater(red - green, 30)
        self.assertLess(abs(green - blue), 8)
        self.assertGreater(red, self.BACK[0] + 40)

    def test_the_line_is_on_top_of_the_fill(self):
        widget = self.scopes(ramp(top=65534))
        column = pixels_of(widget)[:, round(24 + .4 * (widget.width() - 34))]
        rows = np.flatnonzero(column.max(axis=1) > 170)                             # the light line (three lines on each other)
        self.assertTrue(len(rows) and len(rows) <= 4, rows)
        below = column[rows[-1] + 3]
        self.assertLess(below.max(), 140)                                           # the fill is darker than its line
        self.assertGreater(below.min(), self.BACK[0] + 60)
        self.assertEqual(tuple(column[rows[0] - 3]), self.BACK)                     # nothing over the line

    def test_the_match_page_histogram_is_filled_too(self):
        widget = Histogram()
        self.addCleanup(widget.deleteLater)
        widget.resize(300, 76)
        back = (0x14, 0x16, 0x17)
        widget.set_values(ramp(top=32767))
        picture = pixels_of(widget)
        red, green, blue = picture[60, 60]
        self.assertLess(max(red, green, blue) - min(red, green, blue), 8)
        self.assertGreater(red, back[0] + 60)
        self.assertEqual(tuple(picture[40, 200]), back)
        widget.set_values(two_tone((0, 1, 1)))                                      # green and blue: cyan
        red, green, blue = pixels_of(widget)[60, 220]
        self.assertLess(abs(green - blue), 8)
        self.assertGreater(green - red, 30)
        widget.set_values(None)
        self.assertEqual(tuple(pixels_of(widget)[60, 120]), back)

    def test_the_fill_adds_no_colour_of_its_own(self):
        """Three channels alike give the same grey under the curve wherever it is looked at."""
        picture = pixels_of(self.scopes(ramp()))
        patch_ = picture[100:140, 40:280]
        inside = patch_[(np.abs(patch_ - patch_[20, 0]).max(axis=2) < 8)]
        self.assertGreater(len(inside), patch_.shape[0] * patch_.shape[1] * .85)    # all but the grid lines

    def test_the_other_scopes_are_painted_as_before(self):
        """Waveform, parade and vectorscope do not look at what 3.3 added to the widget."""
        picture = two_tone((1, 1, 0))
        for mode in ('waveform', 'parade', 'vector'):
            widget = self.scopes(picture, mode)
            before = pixels_of(widget)
            widget.set_shown(picture, Geometry(), FULL, picture, np.array([[.4, .4, .2, .2]], np.float32))
            widget.hover = 2
            self.assertTrue((pixels_of(widget) == before).all(), mode)
            self.assertIsNone(widget.zones, mode)               # and nothing was counted for a scope that is not shown
            self.assertIsNone(widget.marked(), mode)
            self.assertEqual(widget.minimumHeight(), 140)
            self.assertGreater((before != before[0, 0]).any(axis=2).sum(), 200, mode)       # (something is drawn)


class Triangles(App):
    """3: the corner triangles of the histogram say whether anything is pure black or at the limit, and toggle 亮暗溢位."""

    def scopes(self, picture):
        widget = ColorScopes()
        self.addCleanup(widget.deleteLater)
        widget.resize(300, 160)
        widget.set_data(ScopeData.sample(picture))
        return widget

    def lit(self, widget):
        picture = pixels_of(widget)
        return [int(picture[round(square.top()):round(square.bottom()), round(square.left()):round(square.right())].max())
                for square in widget.corners()]

    def test_lit_when_the_picture_has_such_pixels(self):
        middle = flat(MIDDLE, 100, 100)
        dark, light = middle.copy(), middle.copy()
        dark[:5] = 0
        light[:5, :, 1] = 65535
        for picture, black, white in ((middle, False, False), (dark, True, False), (light, False, True)):
            black_lit, white_lit = self.lit(self.scopes(picture))
            self.assertEqual((black_lit > 200, white_lit > 200), (black, white))
            self.assertGreater(min(black_lit, white_lit), 60)               # a dim triangle is still to be seen

    def test_a_press_asks_for_the_warning_and_the_frame_shows_that_it_is_on(self):
        widget = self.scopes(flat(MIDDLE))
        asked = []
        widget.clip_clicked.connect(lambda: asked.append(1))
        for square in widget.corners():
            QTest.mouseClick(widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, square.center().toPoint())
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, widget.rect().center())
        QTest.mouseClick(widget, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier,
                         widget.corners()[0].center().toPoint())
        self.assertEqual(len(asked), 2)
        before = pixels_of(widget)
        widget.set_clip_shown(True)
        framed = (pixels_of(widget) != before).any(axis=2)
        self.assertTrue(40 < framed.sum() < 200)
        rows, columns = np.nonzero(framed)
        self.assertLess(rows.max(), 8 + 2 + widget.CORNER + 3)             # only at the two corners
        widget.set_clip_shown(False)
        self.assertTrue((pixels_of(widget) == before).all())
        for mode in ('waveform', 'parade', 'vector', 'zones'):             # the other scopes have no triangles
            widget.set_mode(mode)
            QTest.mouseClick(widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                             widget.corners()[0].center().toPoint())
        self.assertEqual(len(asked), 2)
        empty = ColorScopes()
        self.addCleanup(empty.deleteLater)
        empty.resize(300, 160)
        QTest.mouseClick(empty, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, empty.corners()[0].center().toPoint())
        pixels_of(empty)

    def test_the_tip_in_three_languages(self):
        widget = self.scopes(flat(MIDDLE))
        for language, tips in (('zh-Hant', ('全黑的地方：按一下，在照片上標出亮暗溢位。', '到頂的地方：按一下，在照片上標出亮暗溢位。')),
                               ('en', ('Pure black areas. Click to mark clipping on the photo.',
                                       'Areas at the limit. Click to mark clipping on the photo.')),
                               ('zh-Hans', ('全黑的地方：点一下，在照片上标出亮暗溢出。', '到顶的地方：点一下，在照片上标出亮暗溢出。'))):
            i18n.set_language(language)
            for square, tip in zip(widget.corners(), tips):
                at = square.center()
                self.app.sendEvent(widget, QMouseEvent(QEvent.Type.MouseMove, at, widget.mapToGlobal(at), Qt.MouseButton.NoButton,
                                                       Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
                self.assertEqual(widget.toolTip(), tip)
        at = QPointF(widget.rect().center())
        self.app.sendEvent(widget, QMouseEvent(QEvent.Type.MouseMove, at, widget.mapToGlobal(at), Qt.MouseButton.NoButton,
                                               Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(widget.toolTip(), '')


# ---- 2: the zones --------------------------------------------------------------------------------------------------------

class Limits(unittest.TestCase):
    def measured(self, name):
        """How far the slider `name` at +1 moves each grey, by the cube the program renders with."""
        size = 129                                          # the greys are points of the cube: nothing is interpolated
        grey = np.repeat(np.linspace(0, 65535, size).round().astype(np.uint16)[None, :, None], 3, axis=2)
        before = rgb_to_lab(grey / 65535.)[0, :, 0]
        after = rgb_to_lab(apply_cube(grey, build_cube(fine=Color(**{name: 1.}), size=size)))[0, :, 0]
        return before, after - before

    def test_the_weights_are_those_of_the_tone_sliders(self):
        for field, name in (('blacks', '黑色'), ('shadows', '陰影'), ('highlights', '亮部'), ('whites', '白色')):
            l, moved = self.measured(field)
            free = (l + moved < .995) & (l > .005)                              # (where the result is not cut at white)
            expected = zone_scope.EFFECTS[name](l)
            self.assertLess(np.abs(moved - expected)[free].max(), .004, name)   # of a lightness of 0 to 1
            self.assertGreater(expected.max(), .05, name)

    def test_the_limits_come_out_of_the_measured_sliders(self):
        curves = {}
        for field, name in (('blacks', '黑色'), ('shadows', '陰影'), ('highlights', '亮部'), ('whites', '白色')):
            l, moved = self.measured(field)
            curves[name] = lambda at, l=l, moved=moved: np.interp(at, l, moved)
        # 白色 at +1 is cut at white near the top, which flattens its measured peak a little: three hundredths there.
        for measured, stated, near in zip(zone_scope.zone_limits(curves), zone_scope.LIMITS, (.012, .012, .012, .03)):
            self.assertAlmostEqual(measured, stated, delta=near)

    def test_the_limits(self):
        for limit, expected in zip(zone_scope.LIMITS, (.187, .415, .641, .838)):
            self.assertAlmostEqual(limit, expected, delta=.001)
        self.assertEqual(zone_scope.zone_of(np.array([0., .1, .2, .4, .45, .6, .65, .8, .85, 1.])).tolist(),
                         [0, 0, 1, 1, 2, 2, 3, 3, 4, 4])
        self.assertEqual(len(zone_scope.ZONES), 5)

    def test_lightness_is_the_lightness_the_sliders_weigh(self):
        rng = np.random.default_rng(5)
        picture = rng.integers(0, 65536, (90, 120, 3)).astype(np.uint16)
        exact = rgb_to_lab(picture / 65535.)[..., 0]
        quick = zone_scope.lightness(picture)
        self.assertLess(np.abs(quick - exact)[exact >= .1].max(), 3e-4)
        self.assertLess(np.abs(quick - exact).max(), .02)
        self.assertEqual(quick.shape, (90, 120))


class Counted(App):
    def test_each_grey_lies_in_its_zone(self):
        for grey, zone in ((0, 0), (16, 0), (40, 1), (SHADOW, 1), (100, 2), (MIDDLE, 2), (150, 3), (190, 3), (215, 4), (255, 4)):
            data = zone_scope.ZoneData.of(flat(grey))
            self.assertEqual(data.shares[zone], 1., grey)
            self.assertEqual(data.most, zone)
            self.assertEqual(int(data.counts.sum()), 80 * 60)

    def test_the_ends_are_counted_as_the_scopes_count_them(self):
        picture = flat(MIDDLE, 100, 100)
        picture[:10] = 0                                    # 10 % pure black
        picture[10:13] = 65535                              # 3 % pure white
        picture[13:15] = (65535, 30000, 20000)              # 2 % with one channel at the limit
        data, whole = zone_scope.ZoneData.of(picture), ScopeData.sample(picture)
        self.assertAlmostEqual(data.black, .10)
        self.assertAlmostEqual(data.white, .03)
        self.assertAlmostEqual(data.topped, .05)
        self.assertAlmostEqual(data.black, whole.blacks)
        self.assertAlmostEqual(data.topped, whole.whites)
        self.assertAlmostEqual(sum(data.shares), 1.)

    def sentence(self, picture, language=None):
        i18n.set_language(language or i18n.DEFAULT_LANGUAGE)
        return zone_scope.sentence(zone_scope.ZoneData.of(picture))

    def pictures(self):
        middle = flat(MIDDLE, 100, 100)
        both, dark, light, topped, dark_topped, few = (middle.copy() for _ in range(6))
        both[:10], both[10:13] = 0, 65535
        dark[:25] = 0
        light[:3] = 65535
        topped[:4] = (65535, 30000, 20000)
        dark_topped[:2], dark_topped[2:9] = 0, (20000, 65535, 20000)
        few[0, :5] = 0                                      # 5 of 10 000 pixels
        return {'both': both, 'dark': dark, 'light': light, 'topped': topped, 'dark_topped': dark_topped, 'few': few,
                'none': middle, 'shadows': flat(SHADOW)}

    def test_the_sentence_describes(self):
        pictures = self.pictures()
        self.assertEqual(self.sentence(pictures['both']), '畫面有 10% 已經全黑，3% 已經全白，都沒有細節。')
        self.assertEqual(self.sentence(pictures['dark']), '畫面有 25% 已經全黑，沒有細節。')
        self.assertEqual(self.sentence(pictures['light']), '畫面有 3% 已經全白，沒有細節。')
        self.assertEqual(self.sentence(pictures['topped']), '畫面有 4% 的地方有顏色到頂，還不是全白。')
        self.assertEqual(self.sentence(pictures['dark_topped']), '畫面有 2% 已經全黑，另有 7% 的地方有顏色到頂。')
        self.assertEqual(self.sentence(pictures['few']), '幾乎沒有全黑或全白的地方，畫面最多的是中間調（100%）。')
        self.assertEqual(self.sentence(pictures['none']), '沒有全黑或全白的地方，畫面最多的是中間調（100%）。')
        self.assertEqual(self.sentence(pictures['shadows']), '沒有全黑或全白的地方，畫面最多的是陰影（100%）。')
        small = flat(MIDDLE, 100, 100)
        small[0, :40] = 65535                               # 0.4 %
        self.assertEqual(self.sentence(small), '畫面有 0.4% 已經全白，沒有細節。')

    def test_the_sentence_never_judges(self):
        for language in ('zh-Hant', 'zh-Hans', 'en'):
            for name, picture in self.pictures().items():
                words = self.sentence(picture, language)
                for word in ('太', '過曝', '过曝', '曝光不足', '應該', '应该', '建議', '建议', '不好', '錯', '错',
                             'too ', 'should', 'over', 'under', 'bad', 'wrong', 'lost', 'blown'):
                    self.assertNotIn(word, words.lower(), (language, name))

    def test_three_languages(self):
        pictures = self.pictures()
        self.assertEqual(self.sentence(pictures['both'], 'en'),
                         '10% of the picture is pure black and 3% is pure white, with no detail in either.')
        self.assertEqual(self.sentence(pictures['none'], 'en'),
                         'Nothing is pure black or pure white; most of the picture is in Midtones (100%).')
        self.assertEqual(self.sentence(pictures['both'], 'zh-Hans'), '画面有 10% 已经全黑，3% 已经全白，都没有细节。')
        self.assertEqual(self.sentence(pictures['shadows'], 'zh-Hans'), '没有全黑或全白的地方，画面最多的是阴影（100%）。')
        han = i18n.re.compile('[\u3400-\u9fff]')
        for name, picture in pictures.items():
            self.assertIsNone(han.search(self.sentence(picture, 'en')), name)
            self.assertNotEqual(self.sentence(picture, 'zh-Hans'), self.sentence(picture, 'zh-Hant'), name)
        data = zone_scope.ZoneData.of(pictures['none'], faces=(.9,))
        for language, tip, face, names in (
                ('en', 'Midtones: 100% of the picture', 'Face 1 lies in Whites',
                 ['Blacks', 'Shadows', 'Midtones', 'Highlights', 'Whites']),
                ('zh-Hans', '中间调：画面的 100%', '脸 1 的亮度落在白色', ['黑色', '阴影', '中间调', '高光', '白色']),
                ('zh-Hant', '中間調：畫面的 100%', '臉 1 的亮度落在白色', list(zone_scope.ZONES))):
            i18n.set_language(language)
            self.assertEqual(zone_scope.zone_tip(data, 2), tip)
            self.assertEqual(zone_scope.face_tip(data, 0), face)
            self.assertEqual([i18n.tr(name) for name in zone_scope.ZONES], names)
            self.assertEqual(i18n.tr('明暗分區'), {'en': 'Tonal Zones', 'zh-Hans': '明暗分区', 'zh-Hant': '明暗分區'}[language])

    def test_the_marking_is_where_the_zone_is(self):
        picture = strips().astype(np.uint16) * 257
        for zone, strip in ((0, 0), (1, 1), (2, 2), (4, 3)):
            mark = zone_scope.cover(picture, zone, picture.shape[:2])
            self.assertEqual(mark.shape, (400, 600))
            for other in range(4):
                middle = mark[:, other * 150 + 20:other * 150 + 130]
                self.assertTrue((middle == (1. if other == strip else 0.)).all(), (zone, other))
        self.assertFalse(zone_scope.cover(picture, 3, (400, 600)).any())            # nothing of it is a highlight
        large = np.repeat(np.repeat(picture, 4, axis=0), 4, axis=1)                 # larger than the copy it is made on
        mark = zone_scope.cover(large, 1, large.shape[:2])
        self.assertEqual(mark.shape, (1600, 2400))
        self.assertTrue((mark[:, 700:1100] == 1).all() and not mark[:, :500].any())

    def test_a_face_is_where_it_is_shown(self):
        picture = strips().astype(np.uint16) * 257
        sample = np.ascontiguousarray(picture[::4, ::4])
        faces = np.zeros((2, 15), np.float32)
        faces[0, :4] = .05, .3, .15, .3                     # in the black strip
        faces[1, :4] = .55, .3, .15, .3                     # in the middle grey strip
        finder = zone_scope.Faces()
        light = finder.lightness(faces, sample.shape, Geometry(), FULL, sample)
        self.assertEqual([int(zone_scope.zone_of(l)) for l in light], [0, 2])
        places = finder.places
        self.assertIs(finder.lightness(faces, sample.shape, Geometry(), FULL, sample) and finder.places, places)   # kept
        # Cropped to the right half: the first face is not in the picture any more.
        crop = (.5, 0., 1., 1.)
        shown = sample[:, sample.shape[1] // 2:]
        light = finder.lightness(faces, sample.shape, Geometry(), crop, shown)
        self.assertEqual([int(zone_scope.zone_of(l)) for l in light], [2])
        # Turned a quarter: the faces are found in the turned picture.
        turned = Geometry(turns=1)
        shown = np.ascontiguousarray(np.rot90(sample, -1))
        light = finder.lightness(faces, sample.shape, turned, FULL, shown)
        self.assertEqual([int(zone_scope.zone_of(l)) for l in light], [0, 2])
        # Straightened (resampled): still there.
        from tone_relay import look_thumbnail
        tilted = replace(Geometry(), **{'rotate' if hasattr(Geometry(), 'rotate') else 'angle': 3.}) \
            if hasattr(Geometry(), 'rotate') or hasattr(Geometry(), 'angle') else None
        if tilted is not None:
            shown = look_thumbnail.shown(sample, tilted, FULL)
            light = finder.lightness(faces, sample.shape, tilted, FULL, shown)
            self.assertEqual([int(zone_scope.zone_of(l)) for l in light], [0, 2])
        self.assertEqual(finder.lightness(None, sample.shape, Geometry(), FULL, sample), ())
        self.assertEqual(finder.lightness(np.zeros((0, 15), np.float32), sample.shape, Geometry(), FULL, sample), ())


class ZoneWidget(App):
    def widget(self, picture, faces=None, width=300):
        widget = ColorScopes()
        self.addCleanup(widget.deleteLater)
        widget.set_mode('zones')
        widget.resize(width, widget.minimumHeight())
        widget.set_data(ScopeData.sample(picture))
        sample = np.ascontiguousarray(picture[::4, ::4])
        widget.set_shown(sample, Geometry(), FULL, sample, faces)
        return widget

    def boxes(self, widget):
        return zone_scope.layout(widget.rect(), widget.font(), widget.zone_data())     # (the sentence takes the lines it needs)

    def test_the_curve_is_filled_where_the_picture_is(self):
        widget = self.widget(flat(MIDDLE, 400, 300))        # every pixel one grey: one peak, in the middle zone
        box, strip, names, below = self.boxes(widget)
        picture = pixels_of(widget)
        light = float(zone_scope.lightness(flat(MIDDLE, 1, 1))[0, 0])
        column = round(box.left() + light * box.width())
        peak = picture[round(box.center().y()), column - 3:column + 4]
        self.assertGreater(peak.max(), 150)                                 # the curve, with its fill
        self.assertLess(np.ptp(peak[peak.sum(axis=1).argmax()]), 12)        # grey
        for zone in (0, 1, 3, 4):                                           # no pixels there: only the zone's background
            edges = zone_scope.edges(box)
            middle = picture[round(box.center().y()), round((edges[zone] + edges[zone + 1]) / 2)]
            self.assertLess(middle.max(), 50, zone)
        # The strip under it runs from black to white.
        greys = [int(picture[round(strip.center().y()), round((a + b) / 2)].mean())
                 for a, b in zip(zone_scope.edges(box)[:-1], zone_scope.edges(box)[1:])]
        self.assertEqual(greys, sorted(greys))
        self.assertLess(greys[0], 12)
        self.assertGreater(greys[-1], 240)
        # Names and the sentence are written (light pixels in their rows).
        self.assertGreater((picture[round(names.top()) + 1:round(names.bottom()), :].max(axis=2) > 120).sum(), 80)
        self.assertGreater((picture[round(below.top()):round(below.bottom()), :].max(axis=2) > 150).sum(), 120)

    def test_the_zone_under_the_pointer(self):
        widget = self.widget(flat(MIDDLE, 400, 300))
        box, strip, names, below = self.boxes(widget)
        edges = zone_scope.edges(box)
        for zone in range(5):
            x = (edges[zone] + edges[zone + 1]) / 2
            for y in (box.top() + 2, box.center().y(), strip.center().y(), names.center().y()):
                self.assertEqual(zone_scope.zone_at(widget.rect(), widget.font(), QPointF(x, y), widget.zone_data()), zone)
        self.assertIsNone(zone_scope.zone_at(widget.rect(), widget.font(), QPointF(box.center().x(), below.center().y()), widget.zone_data()))
        self.assertIsNone(zone_scope.zone_at(widget.rect(), widget.font(), QPointF(2, box.center().y()), widget.zone_data()))
        before = pixels_of(widget)
        seen = []
        widget.zone_hovered.connect(lambda: seen.append(widget.marked()))
        widget.show()
        self.app.processEvents()
        at = QPointF((edges[3] + edges[4]) / 2, box.center().y())
        QTest.mouseMove(widget, at.toPoint())
        self.app.sendEvent(widget, QMouseEvent(QEvent.Type.MouseMove, at, widget.mapToGlobal(at), Qt.MouseButton.NoButton,
                                               Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
        self.assertEqual((widget.hover, widget.marked(), seen), (3, 3, [3]))
        self.assertEqual(widget.toolTip(), '亮部：畫面的 0.0%')
        after = pixels_of(widget)
        row, column = round(box.top() + 20), round(at.x())
        self.assertGreater(after[row, column].sum(), before[row, column].sum())         # the zone is lit
        self.app.sendEvent(widget, QEvent(QEvent.Type.Leave))
        self.assertEqual((widget.hover, seen), (None, [3, None]))
        self.assertTrue((pixels_of(widget) == before).all())
        widget.hover = 2                                    # another scope marks nothing
        widget.set_mode('histogram')
        self.assertIsNone(widget.marked())
        self.assertIsNone(widget.hover)

    def test_a_tick_for_each_face(self):
        picture = strips().astype(np.uint16) * 257
        faces = np.zeros((2, 15), np.float32)
        faces[0, :4] = .30, .3, .15, .3                     # in the shadow strip
        faces[1, :4] = .80, .3, .15, .3                     # in the white strip
        bare, ticked = self.widget(picture), self.widget(picture, faces)
        data = ticked.zone_data()
        self.assertEqual([int(zone_scope.zone_of(l)) for l in data.faces], [1, 4])
        self.assertEqual(bare.zone_data().faces, ())
        box = self.boxes(ticked)[0]
        changed = (pixels_of(bare) != pixels_of(ticked)).any(axis=2)
        columns = np.flatnonzero(changed[round(box.center().y())])
        for light in data.faces:                            # a line at each face's lightness, and nowhere else
            self.assertTrue((np.abs(columns - (box.left() + light * box.width())) <= 2).any(), light)
        self.assertTrue(all(min(abs(column - (box.left() + light * box.width())) for light in data.faces) <= 2
                            for column in columns))
        at = QPointF(box.left() + data.faces[1] * box.width(), box.center().y())
        self.assertEqual(zone_scope.face_at(ticked.rect(), ticked.font(), data, at), 1)
        self.assertIsNone(zone_scope.face_at(ticked.rect(), ticked.font(), data, QPointF(box.center().x(), box.center().y())))

    def test_nothing_is_cut_off_in_any_language_at_the_narrowest_panel(self):
        from PySide6.QtGui import QFont, QFontMetricsF
        pictures = Counted.pictures(self)
        for language in ('zh-Hant', 'zh-Hans', 'en'):
            i18n.set_language(language)
            for name, picture in pictures.items():
                widget = self.widget(picture, width=250)
                below = self.boxes(widget)[3]
                font = QFont(widget.font())
                font.setPixelSize(10)                       # the smallest the sentence is written in
                flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap
                needed = QFontMetricsF(font).boundingRect(below, flags, zone_scope.sentence(widget.zone_data()))
                self.assertLessEqual(needed.height(), below.height() + 1, (language, name))
                pixels_of(widget)                           # (and it paints)

    def test_no_photo_no_zones(self):
        widget = self.widget(flat(MIDDLE))
        self.assertIsNotNone(widget.zone_data())
        widget.set_data(None)
        self.assertIsNone(widget.zone_data())
        self.assertIsNone(widget.marked())
        pixels_of(widget)


# ---- the window ----------------------------------------------------------------------------------------------------------

class WindowCase(App):
    """The real window with three generated photos; no tests of its own."""

    def wait(self, predicate, message, seconds=120):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def spin(self, seconds=.15):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            sleep(.004)

    def settled(self):
        w = self.w
        self.wait(lambda: (w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                           and not w.preview_running and w.last_preview == w.preview_revision), 'settled preview')

    def setUp(self):
        super().setUp()
        import tone_relay.desktop as desktop
        self.desktop = desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        names = []
        for index, picture in enumerate((strips(), np.full((400, 600, 3), 150, np.uint8), place_colours())):
            Image.fromarray(np.ascontiguousarray(picture)).save(self.folder / f'p{index}.png')
            names.append(str(self.folder / f'p{index}.png'))
        self.detections = []
        watcher = patch.object(desktop, 'analyze', side_effect=lambda *a, **k: self.detections.append(a) or self.fail('a detection'))
        watcher.start()
        self.addCleanup(watcher.stop)
        self.w = w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                        data_dir=folder.name)
        w.background_looks = False
        w._alert = lambda title, error: self.fail(f'{title}: {error}')
        w.show()
        self.addCleanup(self.close_window)
        w.add_files(names)
        self.wait(lambda: len(w.photos) == 3, 'photos listed')
        self.show(0)
        w._open_fine('light')
        self.spin()

    def show(self, row):
        w = self.w
        w.list.setCurrentRow(row)
        self.wait(lambda: w.current is w.photos[row], 'photo shown')
        self.settled()
        self.spin()

    def close_window(self):
        w = self.w
        w._finish_drag_edit()
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def zones(self):
        w = self.w
        w.scope_picker.setCurrentIndex(w.scope_picker.findData('zones'))
        self.spin(.05)
        self.assertEqual(w.scopes.mode, 'zones')
        return w.scopes

    def point(self, zone):
        scopes = self.w.scopes
        box = zone_scope.layout(scopes.rect(), scopes.font(), scopes.zone_data())[0]
        edges = zone_scope.edges(box)
        return QPoint(round((edges[zone] + edges[zone + 1]) / 2), round(box.center().y()))

    def hover(self, zone):
        """The pointer over a zone, by a mouse event in the window."""
        w = self.w
        w.pages.currentWidget().ensureWidgetVisible(w.scopes, 0, 0)
        self.spin(.05)
        at = self.point(zone)
        inside = w.scopes.mapTo(w, at)
        self.assertIs(w.childAt(inside), w.scopes)
        QTest.mouseMove(w.windowHandle(), inside)
        self.app.sendEvent(w.scopes, QMouseEvent(QEvent.Type.MouseMove, QPointF(at), QPointF(w.scopes.mapToGlobal(at)),
                                                 Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                                                 Qt.KeyboardModifier.NoModifier))
        self.spin(.05)

    def overlay(self):
        """The marking over the photo: its opacity, (height, width), 0 to 255; None when there is none."""
        tint = self.w.canvas.grade_overlay
        if tint.isNull():
            return None
        image = tint.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
        return rows[:, :image.width() * 4].reshape(image.height(), image.width(), 4)[..., 3].copy()


class Window(WindowCase):
    def test_the_picker_offers_the_zones_in_three_languages(self):
        w = self.w
        index = w.scope_picker.findData('zones')
        self.assertEqual(index, 4)
        self.assertEqual([w.scope_picker.itemData(n) for n in range(4)], ['histogram', 'waveform', 'parade', 'vector'])
        self.assertEqual(w.scopes.mode, 'histogram')                    # what opens is as before
        for language, name in (('en', 'Tonal Zones'), ('zh-Hans', '明暗分区'), ('zh-Hant', '明暗分區')):
            w._select_language(language)
            self.assertEqual(w.scope_picker.itemText(index), name)
        scopes = self.zones()
        self.assertTrue(scopes.isVisible())
        self.assertGreaterEqual(scopes.height(), 196)
        w.scope_picker.setCurrentIndex(0)
        self.assertEqual((scopes.mode, scopes.minimumHeight()), ('histogram', 140))
        self.assertEqual(self.detections, [])

    def test_the_zones_are_of_the_photo_and_follow_another_photo(self):
        scopes = self.zones()
        data = scopes.zone_data()
        for share, expected in zip(data.shares, (.25, .25, .25, 0., .25)):
            self.assertAlmostEqual(share, expected, delta=.01)
        self.assertAlmostEqual(data.black, .25, delta=.01)
        self.assertAlmostEqual(data.white, .25, delta=.01)
        self.assertEqual(zone_scope.sentence(data), '畫面有 25% 已經全黑，25% 已經全白，都沒有細節。')
        self.show(1)                                        # an even grey of 150
        data = scopes.zone_data()
        self.assertEqual(data.shares[3], 1.)
        self.assertEqual(zone_scope.sentence(data), '沒有全黑或全白的地方，畫面最多的是亮部（100%）。')

    def test_the_zones_follow_the_crop(self):
        w, scopes = self.w, self.zones()
        w.key_actions['crop'].trigger()
        self.spin(.05)
        self.assertIsNotNone(w.canvas.crop_edit)
        w.canvas.edit_crop((0., 0., .5, 1.))                # the black and the shadow strip
        self.spin(.05)
        for share, expected in zip(scopes.zone_data().shares, (.5, .5, 0., 0., 0.)):        # while it is drawn
            self.assertAlmostEqual(share, expected, delta=.02)
        w._finish_crop(True, leave=True)
        self.spin()
        data = scopes.zone_data()
        for share, expected in zip(data.shares, (.5, .5, 0., 0., 0.)):
            self.assertAlmostEqual(share, expected, delta=.02)
        self.assertRegex(zone_scope.sentence(data), '^畫面有 (49|50|51)% 已經全黑，沒有細節。$')
        self.assertEqual(self.w.histogram.counts.shape, (3, 64))        # (the match page's histogram counts the same picture)

    def test_a_zone_under_the_pointer_is_marked_on_the_photo(self):
        w = self.w
        self.zones()
        self.assertIsNone(self.overlay())
        height, width = w.current.photo.image.shape[:2]
        for zone, strip in ((1, 1), (4, 3), (0, 0)):
            self.hover(zone)
            self.assertEqual(w.scopes.marked(), zone)
            mark = self.overlay()
            self.assertEqual(mark.shape, (height, width))
            for other in range(4):
                inside = mark[:, other * width // 4 + 20:(other + 1) * width // 4 - 20]
                self.assertTrue((inside > 100).all() if other == strip else not inside.any(), (zone, other))
        self.hover(3)                                       # no highlights in this photo: nothing marked
        self.assertFalse(self.overlay().any())
        self.app.sendEvent(w.scopes, QEvent(QEvent.Type.Leave))
        self.spin(.05)
        self.assertIsNone(self.overlay())
        # With 亮暗溢位 on, the warning stays and the zone comes over it.
        w.clipping_toggle.setChecked(True)
        self.spin(.05)
        warned = self.overlay()
        self.assertTrue(warned[:, 20:width // 4 - 20].all() and not warned[:, width // 4 + 20:width // 2 - 20].any())
        self.hover(1)
        both = self.overlay()
        self.assertTrue(both[:, 20:width // 4 - 20].all() and both[:, width // 4 + 20:width // 2 - 20].all())
        w.clipping_toggle.setChecked(False)
        # Another scope: the mark goes.
        w.scope_picker.setCurrentIndex(0)
        self.spin(.05)
        self.assertIsNone(self.overlay())

    def test_a_triangle_of_the_histogram_toggles_the_clipping_warning(self):
        w = self.w
        self.assertEqual(w.scopes.mode, 'histogram')
        w.pages.currentWidget().ensureWidgetVisible(w.scopes, 0, 0)
        self.spin(.05)
        self.assertFalse(w.clipping_toggle.isChecked() or w.scopes.clip_shown)
        self.assertIsNone(self.overlay())
        black, white = (w.scopes.mapTo(w, square.center().toPoint()) for square in w.scopes.corners())
        QTest.mouseClick(w.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, white)
        self.spin(.05)
        self.assertTrue(w.clipping_toggle.isChecked() and w.scopes.clip_shown)
        width = w.current.photo.image.shape[1]
        warned = self.overlay()                             # the black and the white strip are marked
        self.assertTrue(warned[:, 20:width // 4 - 20].all() and warned[:, -width // 4 + 20:-20].all())
        self.assertFalse(warned[:, width // 4 + 20:3 * width // 4 - 20].any())
        QTest.mouseClick(w.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, black)
        self.spin(.05)
        self.assertFalse(w.clipping_toggle.isChecked() or w.scopes.clip_shown)
        self.assertIsNone(self.overlay())
        w.clipping_toggle.setChecked(True)                  # the box itself: the triangles follow
        self.assertTrue(w.scopes.clip_shown)
        w.clipping_toggle.setChecked(False)

    def test_ctrl_0_hides_all_of_it(self):
        w = self.w
        self.zones()
        self.hover(1)
        self.assertIsNotNone(self.overlay())
        self.assertIn(QKeySequence('Ctrl+0'), w.key_actions['histogram'].shortcuts())
        QTest.keyClick(w.windowHandle(), Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
        self.spin(.05)
        self.assertFalse(w.scopes.isVisible() or w.scope_picker.isVisible() or w.capture_line.isVisible())
        self.assertIsNone(self.overlay())                   # and what it marked on the photo
        self.assertIsNone(w.scopes.marked())
        QTest.keyClick(w.windowHandle(), Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
        self.spin(.05)
        self.assertTrue(w.scopes.isVisible() and w.scope_picker.isVisible())
        self.assertEqual(w.scopes.mode, 'zones')
        self.assertIsNotNone(w.scopes.zone_data())

    def test_faces_only_from_an_analysis_that_exists(self):
        from tone_relay.retouch import Analysis
        w, scopes = self.w, self.zones()
        self.assertIsNone(w.current.analysis)
        self.assertEqual(scopes.zone_data().faces, ())
        self.assertEqual((self.detections, len(w.detecting)), ([], 0))      # looking at the zones looks for nobody
        faces = np.zeros((2, 15), np.float32)
        faces[0, :4] = .30, .3, .15, .3                     # in the shadow strip
        faces[1, :4] = .80, .3, .15, .3                     # in the white strip
        w.current.analysis = Analysis(faces, None)
        w._show_histogram(w.current, w.histogram_frame[1])  # (as the next preview does)
        self.assertEqual([int(zone_scope.zone_of(l)) for l in scopes.zone_data().faces], [1, 4])
        w.key_actions['crop'].trigger()                     # cropped to the left half: the second face is not in it
        self.spin(.05)
        w.canvas.edit_crop((0., 0., .5, 1.))
        w._finish_crop(True, leave=True)
        self.spin()
        self.assertEqual([int(zone_scope.zone_of(l)) for l in scopes.zone_data().faces], [1])
        self.assertEqual(self.detections, [])

    def test_the_zones_are_live_while_a_slider_is_held(self):
        from tone_relay.widgets import Knob
        w, scopes = self.w, self.zones()
        self.show(1)
        first = scopes.zone_data()
        slider = next(k for k in w.findChildren(Knob) if k.name == '曝光度' and k.isEnabled()).slider
        slider.setSliderDown(True)
        seen = []
        for step in range(2):
            slider.setValue(slider.value() - 100)
            revision = w.preview_revision
            self.wait(lambda: w.live_revision >= revision, f'drag frame {step}')
            self.assertIsNotNone(w.drag_edit)
            self.assertNotEqual(w.last_preview, w.preview_revision)         # no settled preview has come in between
            seen.append(scopes.zone_data())
        slider.setSliderDown(False)
        slider.sliderReleased.emit()
        self.settled()
        self.spin()
        mean = [float((data.counts * np.arange(256)).sum() / data.counts.sum()) for data in (first, *seen, scopes.zone_data())]
        self.assertLess(mean[1], mean[0] - 3)
        self.assertLess(mean[2], mean[1] - 3)
        self.assertAlmostEqual(mean[3], mean[2], delta=1.5)                 # the settled one is the last drag frame's


class PointerRGB(WindowCase):
    """R G B of the point under the pointer, in the line under the histogram, as the canvas shows the picture."""

    def setUp(self):
        super().setUp()
        self.show(2)
        self.w._open_fine('light')
        self.spin()

    def move(self, x, y):
        """The pointer to the fractions (x, y) of the canvas, by a mouse move in the window. Returns the position in the canvas."""
        w = self.w
        at = QPoint(round(x * w.canvas.width()), round(y * w.canvas.height()))
        QTest.mouseMove(w.windowHandle(), w.canvas.mapTo(w, at))
        self.spin(.03)
        return at

    def drawn(self, at):
        """What the canvas has painted at a position: 8-bit (r, g, b)."""
        self.w.canvas.update()
        self.spin(.03)
        return pixels_of(self.w.canvas)[at.y(), at.x()]

    def agrees(self, x, y, slack=3):
        w = self.w
        at = self.move(x, y)
        value = w.pointer_rgb.value
        self.assertIsNotNone(value, (x, y))
        self.assertLessEqual(np.abs(np.array(value) - self.drawn(at)).max(), slack, (x, y, value))
        readout = w.pointer_rgb.readouts[0]
        self.assertTrue(readout.isVisible())
        self.assertEqual(readout.text(), 'R {}    G {}    B {}'.format(*value))
        return value

    def test_the_values_are_those_of_the_point_and_go_when_the_pointer_leaves(self):
        w = self.w
        readout = w.pointer_rgb.readouts[0]
        self.assertIs(readout.parentWidget(), w.capture_line)
        self.assertFalse(readout.isVisible())
        left, right = self.agrees(.3, .5), self.agrees(.7, .5)
        self.assertGreater(right[0], left[0] + 60)                      # red grows to the right
        top, bottom = self.agrees(.5, .3), self.agrees(.5, .7)
        self.assertGreater(bottom[1], top[1] + 60)                      # green grows downwards
        self.assertTrue(all(abs(value[2] - 128) <= 1 for value in (left, right, top, bottom)))
        self.assertEqual(readout.geometry().topLeft(), QPoint(0, 0))    # over the line's row of four
        self.assertEqual(readout.width(), w.capture_line.width())
        self.move(.002, .002)                                           # in the canvas, beside the photo
        self.assertIsNone(w.pointer_rgb.value)
        self.assertFalse(readout.isVisible())
        self.agrees(.5, .5)
        QTest.mouseMove(w.windowHandle(), w.scope_picker.mapTo(w, QPoint(5, 5)))       # out of the canvas
        self.app.sendEvent(w.canvas, QEvent(QEvent.Type.Leave))
        self.spin(.03)
        self.assertIsNone(w.pointer_rgb.value)
        self.assertFalse(readout.isVisible())

    def test_zoomed_in_and_moved(self):
        w = self.w
        w.canvas.zoom_to(3.)
        self.spin()
        for x, y in ((.3, .4), (.6, .6)):
            self.agrees(x, y)
        first = self.agrees(.5, .5)
        w.canvas.pan = w.canvas.pan + QPointF(140, -90)
        w.canvas.update()
        self.spin()
        second = self.agrees(.5, .5)
        self.assertLess(second[0], first[0] - 8)                        # the picture went right: a point further left
        self.assertGreater(second[1], first[1] + 8)
        w.canvas.fit()
        self.spin()

    def test_cropped_and_turned(self):
        w = self.w
        w.key_actions['crop'].trigger()
        self.spin(.05)
        w.canvas.edit_crop((.5, .5, 1., 1.))                            # the lower right quarter
        w._finish_crop(True, leave=True)
        self.settled()
        self.spin()
        value = self.agrees(.5, .5)
        self.assertGreater(value[0], 160)
        self.assertGreater(value[1], 160)
        w.key_actions['rotate_right'].trigger()
        self.settled()
        self.spin()
        for x, y in ((.45, .4), (.55, .6)):
            self.agrees(x, y)
        low, high = self.agrees(.5, .3), self.agrees(.5, .7)
        self.assertGreater(abs(high[0] - low[0]), 20)                   # red now runs up and down

    def test_the_edit_and_the_original_in_the_three_views(self):
        from tone_relay.widgets import Knob
        w = self.w
        plain = self.agrees(.6, .5)
        knob = next(k for k in w.findChildren(Knob) if k.name == '曝光度' and k.isEnabled())
        knob.slider.setValue(knob.slider.value() - 150)
        self.settled()
        self.spin()
        edited = self.agrees(.6, .5)                                    # the pointer rested: the value followed the edit
        self.assertLess(edited[0], plain[0] - 15)
        w.modes.button(0).click()                                       # 原圖
        self.spin()
        self.assertEqual(w.canvas.mode, 'before')
        self.assertEqual(self.agrees(.6, .5), plain)
        w.modes.button(1).click()                                       # 比較: the original left of the line
        self.spin()
        self.assertEqual(w.canvas.mode, 'split')
        box, split = w.canvas.photo_rect(), w.canvas.split
        line = (box.x() + box.width() * split) / w.canvas.width()
        before, after = self.agrees(line - .08, .5), self.agrees(line + .08, .5)
        w.modes.button(2).click()
        self.spin()
        self.assertEqual(w.canvas.mode, 'after')
        self.assertLessEqual(max(abs(a - b) for a, b in zip(after, self.agrees(line + .08, .5))), 1)
        w.modes.button(0).click()
        self.spin()
        self.assertLessEqual(max(abs(a - b) for a, b in zip(before, self.agrees(line - .08, .5))), 1)
        w.modes.button(2).click()

    def test_nothing_is_rendered_or_read_for_it(self):
        w = self.w
        previews = []
        start, live = w._start_preview, w._start_live_preview
        w._start_preview = lambda: (previews.append('settled'), start())[1]
        w._start_live_preview = lambda *a, **k: (previews.append('live'), live(*a, **k))[1]
        with patch('builtins.open', side_effect=AssertionError('a file was opened')):
            for step in range(12):
                at = self.move(.3 + step * .03, .5)
                self.assertIsNotNone(w.pointer_rgb.at(QPointF(at)))
        self.assertEqual((previews, len(w.jobs)), ([], 0))

    def test_hidden_with_the_line_and_no_text_to_translate(self):
        w = self.w
        value = self.agrees(.5, .5)
        for language in ('en', 'zh-Hans', 'zh-Hant'):
            w._select_language(language)
            self.spin(.05)
            value = w.pointer_rgb.value             # (the panel is another width in another language: the photo moved a little)
            self.assertEqual(w.pointer_rgb.readouts[0].text(), 'R {}    G {}    B {}'.format(*value))
            self.assertRegex(w.pointer_rgb.readouts[0].text(), r'^R \d+    G \d+    B \d+$')
        w._toggle_histogram()                                           # Ctrl+0
        self.move(.4, .5)
        self.assertFalse(w.pointer_rgb.readouts[0].isVisible() or w.capture_line.isVisible())
        w._toggle_histogram()
        self.agrees(.5, .5)
        second = w.pointer_rgb.show_on(w.scope_picker)                  # another place (the mask page) shows it too
        self.addCleanup(second.deleteLater)
        self.agrees(.45, .5)
        self.assertEqual(second.text(), w.pointer_rgb.readouts[0].text())
        self.assertTrue(second.isVisible())


if __name__ == '__main__':
    unittest.main()
