"""3.3: the scope 明暗分區 — one lightness curve over five zones named as the tone sliders (黑色 陰影 中間調 亮部 白色).

For somebody who does not read a histogram yet: which slider holds which part of the picture, how much of the
picture lies there, and one sentence that says what is pure black or pure white. It describes; it never judges.

Where the zones end
-------------------
The sliders 黑色, 陰影, 亮部 and 白色 act on the OKLab lightness L of a colour (`color._cube_points`), each by a
weight of L; `EFFECTS` repeats those four weights (tests/test_scopes33.py measures the sliders through
`color.build_cube` and compares, so the two cannot drift apart unnoticed). The curve is drawn over L, so a zone
is a straight piece of it. A lightness belongs to the slider that moves it most, every slider measured against
the most it moves anything (its own peak):

    黑色 | 陰影      where 黑色 and 陰影 are equally strong, each against its peak          L = 0.187
    陰影 | 中間調    where 陰影 falls below `MIDDLE` (nine tenths) of its peak              L = 0.415
    中間調 | 亮部    where 亮部 reaches nine tenths of its peak                             L = 0.641
    亮部 | 白色      where 亮部 and 白色 are equally strong, each against its peak          L = 0.838

The tone code has no slider of the middle, and 陰影 and 亮部 meet at L = 0.533 with half their strength each: the
middle is where neither of them is at its strongest, and 曝光度 and 對比 are the sliders for it. The nine tenths
are the owner's choice (2027-01-02: wider than the three quarters of the first version, L 0.467 to 0.594, so that
the five zones are more even; docs/studio/SCOPES-3.3.md).
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPen, QPolygonF

from .color import LAB, LMS, smoothstep, srgb_to_linear
from .crop import crop_pixels
from .geometry import apply_pixels
from .i18n import tr

ZONES = ('黑色', '陰影', '中間調', '亮部', '白色')
MIDDLE = .9                     # 陰影 and 亮部 below this share of their peak: the middle
COVER_SIDE = 750                # the marking on the photo is worked out on a copy of at most this size
FEW = .001                      # a share below a thousandth is "almost none"
BINS = 256

# (the weight of L in color._cube_points, with the factor it is multiplied by)
EFFECTS = {
    '黑色': lambda l: .14 * (1 - smoothstep(.02, .49, l)),
    '陰影': lambda l: .23 * (1 - smoothstep(.18, .70, l)) * np.clip(l, 0, 1),
    '亮部': lambda l: .24 * smoothstep(.38, .88, l) * (1 - np.clip(l, 0, 1)),
    '白色': lambda l: .15 * smoothstep(.53, .99, l),
}


def zone_limits(effects=None, middle=MIDDLE, steps=100001):
    """The four lightnesses between the five zones, from the sliders' weights (see the module's text)."""
    l = np.linspace(0., 1., steps)
    black, shadow, light, white = ((effects or EFFECTS)[name](l) for name in ('黑色', '陰影', '亮部', '白色'))
    black, shadow, light, white = (curve / curve.max() for curve in (black, shadow, light, white))
    top_shadow, top_light = int(shadow.argmax()), int(light.argmax())
    first = int(np.argmax(shadow[:top_shadow] >= black[:top_shadow]))               # 陰影 overtakes 黑色
    second = top_shadow + int(np.argmax(shadow[top_shadow:] < middle))              # 陰影 has fallen
    third = int(np.argmax(light[:top_light] >= middle))                             # 亮部 has risen
    fourth = top_light + int(np.argmax(white[top_light:] >= light[top_light:]))     # 白色 overtakes 亮部
    return tuple(float(l[index]) for index in (first, second, third, fourth))


LIMITS = zone_limits()
_LINEAR = srgb_to_linear(np.arange(65536, dtype=np.float32) / 65535.).astype(np.float32)
_LMS = (LMS.T * 1.).astype(np.float32)
_L = LAB[0].astype(np.float32)
_ROOT = np.cbrt(np.arange(65537, dtype=np.float32) / 65536.)      # (np.cbrt itself took 4 of 10 ms of a count)


def lightness(pixels):
    """OKLab L (float32, 0 to 1) of RGB16 display pixels (..., 3): what the four sliders weigh. By two tables;
    within 0.0003 of color.rgb_to_lab from L = 0.1 up, within 0.02 below (all of it 黑色)."""
    cones = _LINEAR[pixels.reshape(-1, 3)] @ _LMS
    cones *= 65536.
    cones += .5
    return (_ROOT[cones.astype(np.int32)] @ _L).reshape(pixels.shape[:-1])


def zone_of(l):
    """The zone (0 to 4) of a lightness, or of an array of them."""
    return np.searchsorted(LIMITS, l, side='right')


def percent(share):
    return f'{share:.0%}' if share >= .00995 else f'{share:.1%}'


@dataclass(frozen=True)
class ZoneData:
    """`counts`: pixels by lightness (BINS bins); `shares`: of the five zones; `black`: the share of pixels with all
    three channels at 0, `white`: with all three at the limit, `topped`: with any channel at the limit (`black`
    and `topped` are ScopeData.blacks / .whites, of the part of the picture that is shown); `faces`: the median
    lightness of each known face that is in the picture as shown."""
    counts: np.ndarray
    shares: tuple
    black: float
    white: float
    topped: float
    faces: tuple = ()

    @classmethod
    def of(cls, shown, faces=()):
        l = lightness(shown).ravel()
        red, green, blue = (shown[..., channel].ravel() for channel in range(3))
        top = red == 65535, green == 65535, blue == 65535
        pixels = max(1, l.size)
        below = [0, *(int(np.count_nonzero(l < limit)) for limit in LIMITS), l.size]
        return cls(np.bincount(np.minimum(BINS - 1, (l * BINS).astype(np.int32)), minlength=BINS),
                   tuple((np.diff(below) / pixels).tolist()),
                   np.count_nonzero((red == 0) & (green == 0) & (blue == 0)) / pixels,
                   np.count_nonzero(top[0] & top[1] & top[2]) / pixels,
                   np.count_nonzero(top[0] | top[1] | top[2]) / pixels, tuple(faces))

    @property
    def most(self):
        return int(np.argmax(self.shares))


def sentence(data):
    """One sentence that describes the picture's ends (never a judgement), in the language of the interface."""
    black, white, topped = data.black, data.white, data.topped
    if black >= FEW and white >= FEW:
        return tr('畫面有 {black} 已經全黑，{white} 已經全白，都沒有細節。').format(black=percent(black), white=percent(white))
    if black >= FEW and topped >= FEW:
        return tr('畫面有 {black} 已經全黑，另有 {white} 的地方有顏色到頂。').format(black=percent(black), white=percent(topped))
    if black >= FEW:
        return tr('畫面有 {black} 已經全黑，沒有細節。').format(black=percent(black))
    if white >= FEW:
        return tr('畫面有 {white} 已經全白，沒有細節。').format(white=percent(white))
    if topped >= FEW:
        return tr('畫面有 {white} 的地方有顏色到頂，還不是全白。').format(white=percent(topped))
    text = '幾乎沒有全黑或全白的地方，畫面最多的是{zone}（{share}）。' if black or topped else '沒有全黑或全白的地方，畫面最多的是{zone}（{share}）。'
    return tr(text).format(zone=tr(ZONES[data.most]), share=percent(data.shares[data.most]))


def zone_tip(data, zone):
    return tr('{zone}：畫面的 {share}').format(zone=tr(ZONES[zone]), share=percent(data.shares[zone]))


def face_tip(data, index):
    return tr('臉 {n} 的亮度落在{zone}').format(n=index + 1, zone=tr(ZONES[int(zone_of(data.faces[index]))]))


# ---- the photo ---------------------------------------------------------------------------------------------------------

def cover(pixels, zone, size):
    """Where a finished frame (RGB16) lies in `zone`: 0 or 1, float32, (height, width) = `size`."""
    step = max(1, -(-max(pixels.shape[:2]) // COVER_SIDE))
    inside = (zone_of(lightness(pixels[::step, ::step])) == zone).astype(np.float32)
    return cv2.resize(inside, (size[1], size[0]), interpolation=cv2.INTER_LINEAR)


class Faces:
    """The places of the known faces in the picture as it is shown (geometry, crop), kept while neither changes:
    a drag brings new pixels many times a second, the places stay."""
    MOST = 8
    INNER = .6                  # of a face's box: cheeks, nose and forehead without hair and background

    def __init__(self):
        self.key = self.held = None
        self.places = ()

    def lightness(self, faces, shape, geometry, crop, shown):
        """The median lightness of each face of `faces` (rows x, y, width, height in fractions of the frame, as
        retouch.Analysis has them) of which more than half is inside `shown`, the frame's sample as it is shown."""
        if faces is None or not len(faces):
            return ()
        key = shape[:2], geometry, tuple(crop)
        if self.held is not faces or self.key != key:
            self.held, self.key = faces, key
            self.places = tuple(self._place(face, shape, geometry, crop) for face in faces[:self.MOST])
        light = lightness(shown) if any(place is not None for place in self.places) else None
        return tuple(float(np.median(light[place])) for place in self.places if place is not None)

    def _place(self, face, shape, geometry, crop):
        height, width = shape[:2]
        x, y, w, h = (float(value) for value in face[:4])
        rim = (1 - self.INNER) / 2
        left, right = round((x + w * rim) * width), round((x + w * (1 - rim)) * width)
        top, bottom = round((y + h * rim) * height), round((y + h * (1 - rim)) * height)
        left, top = max(0, left), max(0, top)
        right, bottom = min(width, max(right, left + 1)), min(height, max(bottom, top + 1))
        if right <= left or bottom <= top:
            return None
        mark = np.zeros((height, width), np.uint8)
        mark[top:bottom, left:right] = 255
        there = crop_pixels(apply_pixels(mark, geometry, fill=0), crop) > 127
        return there if there.sum() * 2 > (right - left) * (bottom - top) else None


# ---- the drawing -------------------------------------------------------------------------------------------------------

STRIP, NAMES, LINES = 5., 15., 2                  # the grey strip, the row of names, the lines kept for the sentence
GRAPH = 48.                     # the graph keeps this height when a long sentence takes more lines than LINES
SIZES = 12, 11, 10              # the sentence is written as large as its place lets it be, in pixels
WRAPPED = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap
TONES = ('#050505', '#3a3a3a', '#808080', '#c4c4c4', '#fafafa')


def _font(painter, pixels):
    font = QFont(painter.font())
    font.setPixelSize(pixels)
    return font


def _sized(font, pixels):
    font = QFont(font)
    font.setPixelSize(pixels)
    return font


def _tall(font, pixels, width, words):
    """How tall `words` are, wrapped in `width`, in `font` at that size."""
    return QFontMetricsF(_sized(font, pixels)).boundingRect(QRectF(0, 0, width, 100000), WRAPPED, words).height()


def layout(rect, font, data=None):
    """(the graph, the strip of greys, the row of names, the sentence) inside the widget's `rect`. The sentence has two lines
    of common letters. Where the letters of the computer are wider (another system's fonts, a language with long words) its
    smallest size needs more lines: the place gets them and the graph is that much lower, down to GRAPH."""
    line = QFontMetricsF(_sized(font, SIZES[0])).lineSpacing()
    place = LINES * line + 2
    if data is not None:
        need = _tall(font, SIZES[-1], rect.width() - 20, sentence(data))
        if need > place + 1:
            place = max(place, min(need, rect.height() - 8 - GRAPH - STRIP - NAMES - 6))
    box = QRectF(rect).adjusted(10, 8, -10, -(STRIP + NAMES + place - 2 + 6))
    strip = QRectF(box.left(), box.bottom() + 1, box.width(), STRIP)
    names = QRectF(box.left(), strip.bottom(), box.width(), NAMES)
    return box, strip, names, QRectF(box.left(), names.bottom() + 1, box.width(), place)


def written(rect, font, data):
    """(pixel size, words) of the sentence as it is painted: the largest size at which it is whole; at the smallest one what
    is too much for the place ends in an ellipsis (`cut` says so, and the tip then has the whole sentence)."""
    below, words = layout(rect, font, data)[3], sentence(data)
    for size in SIZES:
        if _tall(font, size, below.width(), words) <= below.height() + 1:
            return size, words
    low, high = 0, len(words)                               # the longest beginning that fits with the ellipsis
    while low < high:
        middle = (low + high + 1) // 2
        if _tall(font, size, below.width(), words[:middle].rstrip() + '…') <= below.height() + 1:
            low = middle
        else:
            high = middle - 1
    return size, words[:low].rstrip() + '…'


def cut(rect, font, data):
    """Whether the sentence is not whole in its place."""
    return data is not None and written(rect, font, data)[1] != sentence(data)


def sentence_at(rect, font, data, position):
    """Whether `position` is on the sentence."""
    return data is not None and layout(rect, font, data)[3].contains(position)


def edges(box):
    """The six columns between and around the five zones."""
    return [box.left() + limit * box.width() for limit in (0., *LIMITS, 1.)]


def zone_at(rect, font, position, data=None):
    """The zone under `position` (over the graph, the strip or the names), or None."""
    box, _, names, _ = layout(rect, font, data)
    if not (box.left() <= position.x() <= box.right() and box.top() <= position.y() <= names.bottom()):
        return None
    return min(4, int(zone_of((position.x() - box.left()) / max(1., box.width()))))


def face_at(rect, font, data, position):
    """The face whose tick is under `position`, or None."""
    box = layout(rect, font, data)[0]
    if data is None or not box.top() <= position.y() <= box.bottom():
        return None
    near = [(abs(box.left() + l * box.width() - position.x()), index) for index, l in enumerate(data.faces)]
    return min(near)[1] if near and min(near)[0] <= 5 else None


def fitted_name(painter, name, room):
    """A zone's name in the language of the interface, set in the painter's font as large as `room` lets it be;
    the middle zone is the narrowest and has a short name for a language whose word does not fit (English)."""
    for word in (tr(name), *((tr('中間'),) if name == '中間調' else ())):
        for size in (11, 10, 9):
            painter.setFont(_font(painter, size))
            metrics = QFontMetricsF(painter.font())
            if metrics.horizontalAdvance(word) <= room - 2:
                return word
    return metrics.elidedText(word, Qt.TextElideMode.ElideRight, room - 1)


def paint(painter, rect, data, hover):
    box, strip, names, below = layout(rect, painter.font(), data)
    plain = QFont(painter.font())
    columns = edges(box)
    for zone in range(5):                                   # the zones behind the curve
        area = QRectF(columns[zone], box.top(), columns[zone + 1] - columns[zone], box.height())
        painter.fillRect(area, QColor('#2b3135' if zone == hover else '#1b1e20' if zone % 2 else '#15181a'))
        painter.fillRect(QRectF(area.left(), strip.top(), area.width(), strip.height()), QColor(TONES[zone]))
    if data is not None:
        pairs = np.sqrt(data.counts.reshape(BINS // 2, 2).sum(axis=1))
        pairs = pairs / max(1., float(pairs.max())) * .96
        x = np.linspace(box.left(), box.right(), len(pairs))
        y = box.bottom() - pairs * box.height()
        points = [QPointF(a, b) for a, b in zip(x.tolist(), y.tolist())]
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(150, 154, 158, 150))
        painter.drawPolygon(QPolygonF([QPointF(box.left(), box.bottom()), *points, QPointF(box.right(), box.bottom())]))
        painter.setPen(QPen(QColor('#f0efeb'), 1.4))
        painter.drawPolyline(points)
        many = len(data.faces) > 1
        painter.setFont(_font(painter, 10))
        for index, l in enumerate(data.faces):              # a tick a face: a line with a head on it
            column = box.left() + l * box.width()
            painter.setPen(QPen(QColor('#e7b678'), 1.3))
            painter.drawLine(QPointF(column, box.top() + 11), QPointF(column, box.bottom()))
            painter.setBrush(QColor('#111315'))
            painter.drawEllipse(QPointF(column, box.top() + 6), 4.2, 4.2)
            if many:
                painter.drawText(QRectF(column + 6, box.top(), 12, 12), Qt.AlignmentFlag.AlignLeft
                                 | Qt.AlignmentFlag.AlignVCenter, str(index + 1))
    painter.setPen(QPen(QColor('#3d4347'), 1))
    for column in columns[1:-1]:
        painter.drawLine(QPointF(column, box.top()), QPointF(column, strip.bottom()))
    for zone, name in enumerate(ZONES):                     # the names, each as large as its zone lets it be
        room = QRectF(columns[zone], names.top(), columns[zone + 1] - columns[zone], names.height())
        word = fitted_name(painter, name, room.width())
        painter.setPen(QColor('#f0efeb' if zone == hover else '#aab6ba'))
        painter.drawText(room, Qt.AlignmentFlag.AlignCenter, word)
    if data is not None:
        size, words = written(rect, plain, data)
        painter.setFont(_sized(plain, size))
        painter.setPen(QColor('#d5dadc'))
        painter.drawText(below, WRAPPED, words)
