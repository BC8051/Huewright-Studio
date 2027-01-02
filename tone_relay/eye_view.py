"""The window's side of looking at the eyes (3.1, culling part A): docs/studio/CULLING-3.1.md.

`Eyes`       what the window has of it (`MainWindow.eyes`): the two modes, the work in the background, the keys.
             `only`: the grid shows the eye of each photo in place of the photo. `single`: one photo at its eye,
             from the camera's JPEG, before and without the develop.
`EyeCells`   paints the grid's cells while `only` is on (the normal delegate is not touched and is put back).
`EyeView`    the single view.

Finding and cutting (`eyes.py`) run on threads of their own, a few at a time: what is on the screen first, and only
while one of the two modes is on. The interface thread opens no photo file and decodes nothing. Nothing here changes a
photo, an edit or a rating, and nothing here says how good a photo is.

Positions: `Found` has them in fractions of the camera's JPEG as the camera turned it. When the user has turned or
mirrored the photo, what is shown is turned likewise; "seen" below is after that, and `Turn` goes between the two.
"""
from collections import OrderedDict
from dataclasses import dataclass, replace
import logging
import math
import os
import sys
from threading import Event, Lock

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QThreadPool, QTimer
from PySide6.QtGui import QColor, QCursor, QIcon, QImage, QPainter, QPen
from PySide6.QtWidgets import QApplication, QHBoxLayout, QMenu, QPushButton, QScrollBar, QStyle, QWidget

from . import eyes, photo_grid, touchpad
from .edit_state import file_signature
from .photo_copies import file_of
from .geometry import Geometry, apply_pixels
from .i18n import exec_localized, set_text, set_tooltip, tr
from .imaging import RAW_EXTS, quick_preview
from .panel_widgets import Segmented
from .photo_filter import Elided
from .widgets import label

# The picture's box of a cell in the grid (logical pixels): the three sizes the user can choose.
SIZES = (('small', '小', QSize(190, 143)), ('medium', '中', QSize(260, 195)), ('large', '大', QSize(400, 300)))
ZOOMS = (.5, 1., 2.)
MB = 2 ** 20
CELL_MEMORY, VIEW_MEMORY, WHOLE_MEMORY = 96 * MB, 96 * MB, 128 * MB
REST = 350                  # ms on a photo before it is opened (developed small) and its whole JPEG is read
UNUSED = 60_000             # ms after the eyes were last looked at: their pictures are given back (up to 290 MB)
AHEAD, BEHIND = 3, 1        # photos cut in advance in the single view, in the direction of travel and against it
MARGIN = .25                # how much more than the view is cut when it is moved beyond what is there
OVERVIEW = 384              # longer side of the small whole picture of the single view
NEAR = .05                  # the developed frame lies at most this far from the JPEG (lens correction)

INK, GOLD, QUIET, SHADE = QColor('#e9e4dc'), QColor('#f5cc9c'), QColor('#b9bcbe'), QColor(14, 15, 17, 185)
GROUND = QColor('#101113')

FOCUS, NO_EYES, BY_HAND = '對焦點', '沒有找到眼睛', '你指定的位置'
SEARCHING, NO_JPEG, NO_FILE, UNREADABLE = '尋找眼睛…', '沒有相機 JPEG', '找不到檔案', '無法讀取'
STATES = {'bare': NO_JPEG, 'missing': NO_FILE, 'failed': UNREADABLE}
CELL_SIGNS = {'focus': FOCUS, 'none': NO_EYES}
VIEW_SIGNS = {'focus': '沒有找到眼睛，這裡是對焦點', 'none': '沒有找到眼睛，這裡是照片中央', 'user': BY_HAND}


# ---- positions -------------------------------------------------------------------------------------------------------

def turn_of(geometry):
    """The quarter turns and the mirror of a photo's geometry alone."""
    return Geometry(turns=geometry.turns % 4, flip=bool(geometry.flip))


def seen(point, turn):
    """A position of the camera's picture (fractions) in the picture as the user has turned it."""
    x, y = point
    if turn.flip:
        x = 1 - x
    for _ in range(turn.turns):
        x, y = 1 - y, x
    return x, y


def camera(point, turn):
    """The way back from `seen`."""
    x, y = point
    for _ in range(turn.turns):
        x, y = y, 1 - x
    return (1 - x, y) if turn.flip else (x, y)


def seen_size(size, turn):
    return (size[1], size[0]) if turn.turns % 2 else (size[0], size[1])


def places(found):
    """The places to look at in turn (fractions of the camera's picture): the one that was found, then the other faces."""
    result = [tuple(found.point)]
    by_hand, (x, y) = found.source == 'user', found.point
    for index, face in enumerate(found.faces):
        if face.box[0] <= x <= face.box[2] and face.box[1] <= y <= face.box[3] if by_hand else index == 0:
            continue                            # (`point` is on this face: an eye of the main one, or said by hand)
        if face.eyes:
            eye = max(face.eyes, key=lambda eye: eye.radius)
            result.append((eye.x, eye.y))
        else:
            left, top, right, bottom = face.box
            result.append(((left + right) / 2, top + (bottom - top) * .42))
    return result


def within(rect, size):
    """A rectangle (left, top, width, height) in whole pixels, moved into a picture of `size` where it fits, and cut
    to it where it does not."""
    out = []
    for start, length, whole in ((rect[0], rect[2], size[0]), (rect[1], rect[3], size[1])):
        length = min(int(length), int(whole))
        out.append((min(max(int(start), 0), int(whole) - length), length))
    return out[0][0], out[1][0], out[0][1], out[1][1]


def around(centre, width, height, size, step=1):
    """The part of a picture of `size`, `width` x `height` large (made a multiple of `step`), about `centre` (pixels)."""
    width, height = (math.ceil(length / step) * step + (step if step > 1 else 0) for length in (width, height))
    left, top, width, height = within((round(centre[0] - width / 2), round(centre[1] - height / 2), width, height), size)
    if step > 1:                                # (a picture at half size is cut on whole pixels of its own)
        left, top = left // step * step, top // step * step
        width, height = max(step, width // step * step), max(step, height // step * step)
    return left, top, width, height


# ---- pictures --------------------------------------------------------------------------------------------------------

@dataclass(eq=False)
class Piece:
    """A part of the camera's JPEG: `rect` (left, top, width, height) in its pixels as seen, drawn at `scale`."""
    rect: tuple
    scale: float
    image: QImage
    pixels: object = None       # what `image` looks at, when it has no copy of its own

    @property
    def bytes(self):
        return self.image.sizeInBytes()

    def covers(self, rect):
        x, y, w, h = self.rect
        return x <= rect[0] and y <= rect[1] and x + w >= rect[0] + rect[2] and y + h >= rect[1] + rect[3]


def cut(path, size, turn, rect, scale=1., keep=False):
    """The `Piece` of a photo's camera JPEG at `rect`, or None. `size`: the picture's as seen. On a worker thread.
    `keep`: hold the pixels as they are (a whole picture: three bytes a pixel) in place of a copy ready to be drawn."""
    left, top, width, height = rect
    point = camera(((left + width / 2) / size[0], (top + height / 2) / size[1]), turn)
    out = max(1, round(width * scale)), max(1, round(height * scale))
    pixels = eyes.crop(path, point, *(out[::-1] if turn.turns % 2 else out), scale)
    if pixels is None:
        return None
    pixels = np.ascontiguousarray(apply_pixels(pixels, turn))
    image = QImage(pixels.data, pixels.shape[1], pixels.shape[0], pixels.strides[0], QImage.Format.Format_RGB888)
    return Piece(rect, scale, image, pixels) if keep else Piece(rect, scale, image.convertToFormat(QImage.Format.Format_RGB32))


def whole_small(path, size, turn):
    """The whole of a photo's camera JPEG, small (`OVERVIEW`), or None. On a worker thread."""
    pixels = quick_preview(path, OVERVIEW)          # (decoded small from the start; `cut` would take it in full first)
    height, width = pixels.shape[:2] if pixels is not None else (1, 0)
    if abs(width * size[turn.turns % 2 ^ 1] - height * size[turn.turns % 2]) > .02 * height * size[turn.turns % 2]:
        return cut(path, size, turn, (0, 0, *size), min(1., OVERVIEW / max(size)))      # (another picture, or none)
    pixels = np.ascontiguousarray(apply_pixels(pixels, turn))
    image = QImage(pixels.data, pixels.shape[1], pixels.shape[0], pixels.strides[0], QImage.Format.Format_RGB888)
    return Piece((0, 0, *size), pixels.shape[1] / size[0], image.convertToFormat(QImage.Format.Format_RGB32))


class Held:
    """Pictures by key, the ones looked at last kept, up to `limit` bytes."""

    def __init__(self, limit):
        self.limit, self.bytes = limit, 0
        self.items = OrderedDict()

    def get(self, key):
        piece = self.items.get(key)
        if piece is not None:
            self.items.move_to_end(key)
        return piece

    def __contains__(self, key):
        return key in self.items

    def put(self, key, piece):
        self.drop(key)
        self.items[key] = piece
        self.bytes += piece.bytes
        while self.bytes > self.limit and len(self.items) > 1:
            self.drop(next(iter(self.items)))

    def drop(self, key):
        piece = self.items.pop(key, None)
        if piece is not None:
            self.bytes -= piece.bytes

    def full(self, share=1.):
        return self.bytes >= self.limit * share

    def clear(self):
        self.items.clear()
        self.bytes = 0


@dataclass
class Record:
    """What is known of a photo: `state` 'found', 'bare' (no JPEG in it), 'missing' (no file) or 'failed'."""
    state: str
    found: object = None
    signature: tuple | None = None      # of the photo in the list when it was looked at


@dataclass(eq=False)
class Work:
    """A job under way. `kind`: 'cell' (for the grid), 'view' (find a photo for the single view, and cut it), 'piece' (a
    part of one whose eye is known), 'whole' (its whole JPEG)."""
    kind: str
    path: object
    stop: Event


# ---- the grid --------------------------------------------------------------------------------------------------------

def _pill(painter, text, *, left=None, right=None, top=None, bottom=None, ink=QUIET, room=None, back=SHADE):
    """A line of text on a dark tile at a corner; the tile's rectangle."""
    metrics = painter.fontMetrics()
    if room is not None:
        text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(8, int(room) - 14))
    box = QRect(0, 0, metrics.horizontalAdvance(text) + 14, metrics.height() + 6)
    box.moveLeft(left) if left is not None else box.moveRight(right)
    box.moveTop(top) if top is not None else box.moveBottom(bottom)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(back)
    painter.drawRoundedRect(box, 4, 4)
    painter.setPen(ink)
    painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
    return box


def draw_exact(painter, image, corner):
    """`image` one to one on the device pixels, its upper left corner at `corner` (logical pixels of the painter)."""
    dpr = painter.device().devicePixelRatioF()
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
    painter.scale(1 / dpr, 1 / dpr)
    painter.drawImage(QPoint(round(corner.x() * dpr), round(corner.y() * dpr)), image)
    painter.restore()


class EyeCells(photo_grid.PhotoCells):
    """The grid's cells while it shows the eyes only: the eye at 100 % of the camera's JPEG, the whole photo small in the
    lower left corner, and below it the caption as in the normal cells."""

    def __init__(self, view, eyes_):
        super().__init__(view)
        self.eyes = eyes_

    def corner_box(self, box):
        """Where the small whole photo goes."""
        width, height = box.width() * 27 // 100, box.height() * 32 // 100
        return QRect(box.left(), box.bottom() + 1 - height, width, height)

    def paint(self, painter, option, index):
        shot = self.eyes.shot_at(index.row())
        piece, record = self.eyes.cell(shot) if shot is not None else (None, None)
        if piece is None:
            super().paint(painter, option, index)       # the normal cell while its eye is looked for
        else:
            self._paint_eye(painter, option, index, piece)
        self._paint_signs(painter, photo_grid.picture_box(option.rect), record, piece is not None)

    def _paint_eye(self, painter, option, index, piece):
        cell, box = option.rect, photo_grid.picture_box(option.rect)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        painter.save()
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(photo_grid.SELECTED if selected else photo_grid.HOVER)
            m = photo_grid.MARGIN
            painter.drawRoundedRect(cell.adjusted(m, m, -m, -m), 5, 5)
        dpr = painter.device().devicePixelRatioF()
        width, height = piece.image.width() / dpr, piece.image.height() / dpr
        painter.save()
        painter.setClipRect(box, Qt.ClipOperation.IntersectClip)
        draw_exact(painter, piece.image, QPointF(box.left() + (box.width() - width) / 2,
                                                 box.top() + (box.height() - height) / 2))
        painter.restore()
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(icon, QIcon) and not icon.isNull():
            corner = self.corner_box(box)
            size = icon.actualSize(QSize(1000, 1000)).scaled(corner.size(), Qt.AspectRatioMode.KeepAspectRatio)
            small = QRect(corner.left(), corner.bottom() + 1 - size.height(), size.width(), size.height())
            painter.fillRect(small.adjusted(0, -2, 2, 0), GROUND)
            painter.drawPixmap(small, icon.pixmap(small.size(), dpr))
        if index.data(photo_grid.EDITED_ROLE):
            photo_grid.draw_edited_badge(painter, box)
        if index.data(photo_grid.GROUP_ROLE):               # (3.2: above are the words of this view and the number of faces)
            photo_grid.draw_group_badge(painter, box, index.data(photo_grid.GROUP_ROLE), low=True)
        if index.data(photo_grid.SHUT_ROLE):
            photo_grid.draw_shut_badge(painter, box, index.data(photo_grid.SHUT_ROLE))
        text, line = index.data(Qt.ItemDataRole.DisplayRole) or '', photo_grid.caption_box(cell)
        painter.setFont(option.font)
        painter.setPen(photo_grid.TEXT_SELECTED if selected else photo_grid.TEXT)
        painter.drawText(line, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                         option.fontMetrics.elidedText(str(text), Qt.TextElideMode.ElideMiddle, line.width()))
        painter.restore()

    def _paint_signs(self, painter, box, record, shown):
        """What is not an eye, or not there yet, in quiet words; how many faces there are when there are several."""
        text = (SEARCHING if record is None else STATES.get(record.state)
                or (CELL_SIGNS.get(record.found.source) if shown else SEARCHING))
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = painter.font()
        font.setPixelSize(11)
        painter.setFont(font)
        left = box.left() + 4
        if text:
            left = _pill(painter, tr(text), left=left, top=box.top() + 4, room=box.width() - 8).right() + 6
        count = len(record.found.faces) if record is not None and record.found is not None else 0
        if shown and count > 1:
            self._paint_count(painter, box, count)
        painter.restore()

    @staticmethod
    def _paint_count(painter, box, count):
        """A small head and the number of faces, at the upper right."""
        metrics = painter.fontMetrics()
        tile = QRect(0, 0, metrics.horizontalAdvance(str(count)) + 28, metrics.height() + 6)
        tile.moveTopRight(box.topRight() + QPoint(-4, 4))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(SHADE)
        painter.drawRoundedRect(tile, 4, 4)
        painter.setBrush(QUIET)
        x, y = tile.left() + 12., tile.center().y() + .5
        painter.drawEllipse(QPointF(x, y - 2.6), 2.6, 2.6)
        painter.setClipRect(QRectF(x - 6, y - 6, 12, 10.6), Qt.ClipOperation.IntersectClip)
        painter.drawEllipse(QPointF(x, y + 5.2), 5., 4.4)
        painter.setClipping(False)
        painter.setPen(QUIET)
        painter.drawText(tile.adjusted(20, 0, -7, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, str(count))


# ---- the single view -------------------------------------------------------------------------------------------------

class EyeView(QWidget):
    """One photo at its eye, from the camera's JPEG. Everything on it is drawn here; what the mouse does: drag moves, the
    wheel goes between 50, 100 and 200 %, a click in the small picture goes there, Alt and a click (or a click after
    設定位置) says where the eye is."""

    def __init__(self, eyes_):
        super().__init__()
        self.wheel_here = True          # (widgets.WheelGuard)
        self.eyes = eyes_
        self.setObjectName('Pane')
        self.setAccessibleName('相機 JPEG 的眼睛')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumSize(340, 240)
        self.zoom = 1.                  # screen pixels for one pixel of the JPEG; stays from photo to photo
        self.shot = None
        self.record = None
        self.turn = Geometry()
        self.face = 0                   # which of `places` is looked at
        self.centre = None              # the position in the middle of the view, in pixels of the JPEG as seen
        self.moved = False              # ... was moved away from that place by hand
        self.setting = False            # the next click says where the eye is
        self.drag = None                # ('pan' or 'map', ...) while the mouse is held
        self.face_box = self.map_box = QRect()
        self.wheel = 0
        self.spread = 1.                # how far two fingers were spread since the last step
        self.lines = '', ''             # the caption as drawn (and read out)

    # what is shown
    @property
    def found(self):
        return self.record.found if self.record is not None else None

    @property
    def size_seen(self):
        """(width, height) of the JPEG as it is shown, or None while it is not known."""
        found = self.found
        return seen_size(found.size, self.turn) if found is not None else None

    def device(self):
        """(width, height) of the view in device pixels."""
        dpr = self.devicePixelRatioF()
        return max(1, round(self.width() * dpr)), max(1, round(self.height() * dpr))

    def take(self, shot, record):
        """Show another photo."""
        self.shot, self.turn = shot, turn_of(shot.geometry) if shot is not None else Geometry()
        self.face, self.centre, self.moved, self.drag = 0, None, False, None
        self.set_setting(False)
        self.learn(record)

    def learn(self, record):
        """What was found for the photo (None: it is being looked for)."""
        self.record = record
        if self.found is None:
            self.centre = None
        elif self.centre is None:
            self._land()
        self._describe()
        self.update()

    def _land(self):
        """To the place that is looked at."""
        found, size = self.found, self.size_seen
        there = places(found)
        self.face = min(self.face, len(there) - 1)
        x, y = seen(there[self.face], self.turn)
        self.centre, self.moved = (x * size[0], y * size[1]), False

    def follow(self, geometry):
        """The photo was turned or mirrored: what is shown turns with it."""
        turn = turn_of(geometry)
        if turn == self.turn:
            return
        if self.centre is not None:
            width, height = self.size_seen
            place = camera((self.centre[0] / width, self.centre[1] / height), self.turn)
            self.turn = turn
            width, height = self.size_seen
            x, y = seen(place, turn)
            self.centre = x * width, y * height
        self.turn = turn
        self.update()

    def go(self, face):
        """Look at another of the places (faces)."""
        if self.found is not None:
            self.face = face % len(places(self.found))
            self._land()
            self._describe()
            self.update()

    def aim(self):
        """The position in the middle of the view, in fractions of the camera's picture; None while nothing was found."""
        if self.centre is None:
            return None
        if not self.moved:
            return places(self.found)[self.face]
        width, height = self.size_seen
        return camera((self.centre[0] / width, self.centre[1] / height), self.turn)

    def set_setting(self, on):
        self.setting = bool(on)
        self.setCursor(QCursor(Qt.CursorShape.CrossCursor if self.setting else Qt.CursorShape.OpenHandCursor))
        self.eyes.sync_controls()
        self._describe()
        self.update()

    # geometry: device pixels of the view and pixels of the JPEG as seen
    def origin(self, zoom=None, centre=None):
        """Where (device pixels) the upper left corner of the JPEG is drawn. A picture that fits is in the middle."""
        zoom, centre = self.zoom if zoom is None else zoom, self.centre if centre is None else centre
        out = []
        for view, whole, at in zip(self.device(), self.size_seen, centre):
            out.append(round((view - whole * zoom) / 2 if whole * zoom <= view else view / 2 - at * zoom))
        return tuple(out)

    def visible(self, margin=0.):
        """The part of the JPEG in the view: (left, top, width, height) in its pixels, inside the picture; None when
        there is nothing to show."""
        if self.centre is None:
            return None
        size, origin = self.size_seen, self.origin()
        out = []
        for view, whole, start in zip(self.device(), size, origin):
            low, high = (0 - start) / self.zoom, (view - start) / self.zoom
            more = (high - low) * margin
            low, high = max(0, math.floor(low - more)), min(whole, math.ceil(high + more))
            out.append((low, high - low))
        if out[0][1] <= 0 or out[1][1] <= 0:
            return None
        return out[0][0], out[1][0], out[0][1], out[1][1]

    def jpeg_pos(self, pos):
        """The pixel of the JPEG under a widget position."""
        dpr, origin = self.devicePixelRatioF(), self.origin()
        return (pos.x() * dpr - origin[0]) / self.zoom, (pos.y() * dpr - origin[1]) / self.zoom

    def place_at(self, pos):
        """That position in fractions of the camera's picture, or None outside the picture."""
        if self.centre is None:
            return None
        size, (x, y) = self.size_seen, self.jpeg_pos(pos)
        if not (0 <= x < size[0] and 0 <= y < size[1]):
            return None
        return camera((x / size[0], y / size[1]), self.turn)

    def move_to(self, x, y):
        if self.centre is None:
            return
        width, height = self.size_seen
        self.centre, self.moved = (min(max(x, 0.), width), min(max(y, 0.), height)), True
        self.eyes.feed()
        self.update()

    def zoom_to(self, zoom, pos=None):
        """`pos`: the widget position that stays where it is (else the middle)."""
        zoom = min(ZOOMS, key=lambda value: abs(value - zoom))
        if zoom == self.zoom:
            return
        if self.centre is not None and pos is not None:
            x, y = self.jpeg_pos(pos)
            dpr, (width, height) = self.devicePixelRatioF(), self.device()
            self.centre = x - (pos.x() * dpr - width / 2) / zoom, y - (pos.y() * dpr - height / 2) / zoom
            size = self.size_seen
            self.centre = tuple(min(max(at, 0.), float(whole)) for at, whole in zip(self.centre, size))
            self.moved = True
        self.zoom = zoom
        self.eyes.asked.clear()
        self.eyes.sync_controls()
        self._describe()
        self.eyes.feed()
        self.update()

    def zoom_step(self, direction, pos=None):
        self.zoom_to(ZOOMS[min(max(ZOOMS.index(self.zoom) + (1 if direction > 0 else -1), 0), len(ZOOMS) - 1)], pos)

    # words
    def _describe(self):
        """The caption: what is shown, at which size, and why this place."""
        shot, found = self.shot, self.found
        first = second = ''
        if shot is not None:
            if found is not None:
                kind = 'JPEG' if shot.path.suffix.lower() in ('.jpg', '.jpeg') else shot.path.suffix[1:].upper()
                zoom = f'{self.zoom:.0%}'
                first = tr(f'相機 JPEG {zoom}') if shot.path.suffix.lower() in RAW_EXTS else f'{kind} {zoom}'
                size, raw = seen_size(found.size, self.turn), self.eyes.raw_size(shot)
                first += f' · {size[0]} × {size[1]}'
                if raw is not None and max(raw) > max(size) * 1.02:
                    raw = (min(raw), max(raw)) if size[0] < size[1] else (max(raw), min(raw))
                    first += tr(f'（RAW 是 {raw[0]} × {raw[1]}）')
            state = self.record.state if self.record is not None else None
            second = ('點一下眼睛的位置，按 Esc 取消' if self.setting and found is not None else
                      SEARCHING if self.record is None else STATES.get(state) or
                      (VIEW_SIGNS.get(found.source, '') if self.face == 0 and not self.moved else ''))
            second = tr(second) if second else ''
        if (first, second) != self.lines:
            self.lines = first, second
            self.setAccessibleDescription(' '.join(filter(None, self.lines)))

    def retranslate(self):
        self._describe()
        self.update()

    # drawing
    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), GROUND)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.face_box = self.map_box = QRect()
        if self.shot is None:
            return
        self._describe()
        visible = self.visible()
        pieces = self.eyes.pieces_of(self.shot, self.turn) if visible is not None else []
        if pieces:
            self._draw_pieces(painter, pieces, visible)
        else:
            self._draw_waiting(painter)
        font = painter.font()
        font.setPixelSize(11)
        painter.setFont(font)
        area = self.rect().adjusted(12, 12, -12, -12)
        room = area.width()
        if self.found is not None and (count := len(places(self.found))) > 1:
            self.face_box = _pill(painter, f"{tr('臉')} {self.face + 1} / {count}  ›", right=area.right(), top=area.top(), ink=INK)
            room -= self.face_box.width() + 10
        top = area.top()
        for text, ink in zip(self.lines, (INK, QUIET)):
            if text:
                top = _pill(painter, text, left=area.left(), top=top, ink=ink, room=room).bottom() + 5
        if pieces:
            self._draw_map(painter, area, pieces, visible)
        self._draw_marks(painter, area)

    def _draw_waiting(self, painter):
        """The small picture of the photo until its eye is there (and for a photo that has no JPEG to look at)."""
        pixmap = self.eyes.window._first_look(self.shot)
        area = self.rect().adjusted(24, 24, -24, -24)
        if pixmap is None or pixmap.isNull() or area.width() < 10 or area.height() < 10:
            return
        size = pixmap.size().scaled(area.size(), Qt.AspectRatioMode.KeepAspectRatio)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setOpacity(.55)
        painter.drawPixmap(QRect(area.x() + (area.width() - size.width()) // 2,
                                 area.y() + (area.height() - size.height()) // 2, size.width(), size.height()), pixmap)
        painter.setOpacity(1.)

    def _draw_pieces(self, painter, pieces, visible):
        """The coarse picture first and the sharp parts over it; only the sharp one when it is enough."""
        whole = next((piece for piece in reversed(pieces) if piece.scale >= min(1., self.zoom) and piece.covers(visible)), None)
        dpr, origin = self.devicePixelRatioF(), self.origin()
        painter.save()
        painter.scale(1 / dpr, 1 / dpr)
        for piece in (pieces if whole is None else (whole,)):
            left, top, width, height = piece.rect
            x0, y0 = max(left, visible[0]), max(top, visible[1])
            x1, y1 = min(left + width, visible[0] + visible[2]), min(top + height, visible[1] + visible[3])
            if x1 <= x0 or y1 <= y0:
                continue
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, piece.scale != self.zoom)
            across, down = piece.image.width() / width, piece.image.height() / height
            painter.drawImage(QRectF(origin[0] + x0 * self.zoom, origin[1] + y0 * self.zoom,
                                     (x1 - x0) * self.zoom, (y1 - y0) * self.zoom), piece.image,
                              QRectF((x0 - left) * across, (y0 - top) * down, (x1 - x0) * across, (y1 - y0) * down))
        painter.restore()

    def _draw_map(self, painter, area, pieces, visible):
        """The whole picture small at the lower right, with the part that is shown."""
        size = self.size_seen
        if visible[2] >= size[0] and visible[3] >= size[1]:
            return
        side = min(170, area.width() // 3, area.height() // 2)
        across, down = (side, side * size[1] / size[0]) if size[0] >= size[1] else (side * size[0] / size[1], side)
        box = QRect(0, 0, max(1, round(across)), max(1, round(down)))
        box.moveBottomRight(area.bottomRight())
        whole = next((piece for piece in pieces if piece.covers((0, 0, *size))), None)
        painter.fillRect(box.adjusted(-2, -2, 2, 2), SHADE)
        if whole is not None:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(QRectF(box), whole.image, QRectF(whole.image.rect()))
        scale = box.width() / size[0]
        shown = QRectF(box.left() + visible[0] * scale, box.top() + visible[1] * scale,
                       max(3., visible[2] * scale), max(3., visible[3] * scale)).intersected(QRectF(box))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for color, width in ((QColor(0, 0, 0, 160), 3.), (GOLD, 1.4)):
            painter.setPen(QPen(color, width))
            painter.drawRect(shown)
        self.map_box = box

    def _draw_marks(self, painter, area):
        """Flag, rating and name of the photo, and which one of how many it is."""
        mark, window = self.shot.catalog_mark, self.eyes.window
        flag = {1: '⚑', -1: '✕'}.get(mark.flag, '')
        parts = [part for part in (flag, '★' * mark.rating) if part]
        room = area.width() - (self.map_box.width() + 14 if not self.map_box.isEmpty() else 0)
        left = area.left()
        if parts:
            left = _pill(painter, ' '.join(parts), left=left, bottom=area.bottom(), ink=GOLD).right() + 6
        try:
            count = f'   {window.photos.index(self.shot) + 1} / {len(window.photos)}'
        except ValueError:
            count = ''
        _pill(painter, self.shot.title + count, left=left, bottom=area.bottom(), ink=QUIET,
              room=max(40, area.left() + room - left))

    # the mouse
    def mousePressEvent(self, event):
        if event.buttons() & ~event.button():
            return
        pos = event.position()
        if event.button() == Qt.MouseButton.LeftButton:
            if (self.setting or event.modifiers() & Qt.KeyboardModifier.AltModifier) and self.centre is not None:
                place = None if self.map_box.contains(pos.toPoint()) else self.place_at(pos)
                if place is not None:
                    self.eyes.choose(self.shot, place)
                    return
            if self.face_box.contains(pos.toPoint()):
                self.eyes.next_face()
                return
            if self.map_box.contains(pos.toPoint()):
                self.drag = 'map', None
                self._to_map(pos)
                return
        if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton) and self.centre is not None:
            self.drag = 'pan', (pos, self.centre)
            self.setCursor(QCursor(Qt.CursorShape.ClosedHandCursor))

    def _to_map(self, pos):
        size, box = self.size_seen, self.map_box
        if not box.isEmpty():
            self.move_to((pos.x() - box.left()) / box.width() * size[0], (pos.y() - box.top()) / box.height() * size[1])

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self.drag is None:
            if not self.setting:
                over = self.face_box.contains(pos.toPoint()) or self.map_box.contains(pos.toPoint())
                self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor if over else Qt.CursorShape.OpenHandCursor))
            return
        kind, start = self.drag
        if kind == 'map':
            self._to_map(pos)
        elif self.centre is not None:
            step = self.devicePixelRatioF() / self.zoom
            self.move_to(start[1][0] - (pos.x() - start[0].x()) * step, start[1][1] - (pos.y() - start[0].y()) * step)

    def mouseReleaseEvent(self, _event):
        if self.drag is not None:
            self.drag = None
            self.setCursor(QCursor(Qt.CursorShape.CrossCursor if self.setting else Qt.CursorShape.OpenHandCursor))
            self.eyes.feed()

    def wheelEvent(self, event):
        slid = touchpad.slide(event)
        if slid is not None:
            self._slide(slid)
            event.accept()
            return
        self.wheel += event.angleDelta().y()
        if abs(self.wheel) >= 120:
            self.zoom_step(self.wheel, event.position())
            self.wheel = 0
        event.accept()

    def _slide(self, step):
        """Two fingers on a touchpad take the picture along (touchpad.py)."""
        if self.centre is not None and self.drag is None:
            per = self.devicePixelRatioF() / self.zoom
            self.move_to(self.centre[0] - step.x() * per, self.centre[1] - step.y() * per)

    def contextMenuEvent(self, event):
        if self.shot is not None:
            self.drag = None
            self.eyes.view_menu(self.place_at(QPointF(event.pos())), event.globalPos())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.eyes.asked.clear()
        self.eyes.feed()

    def event(self, event):
        if event.type() == QEvent.Type.DevicePixelRatioChange:
            self.eyes.feed()
        elif touchpad.owned(event):         # there are three sizes: the fingers go from one to the next
            spread = touchpad.pinch(self, event)
            self.spread = self.spread * spread[0] if spread is not None else 1.
            if not 1 / touchpad.STEP < self.spread < touchpad.STEP:
                self.zoom_step(1 if self.spread > 1 else -1, spread[1])
                self.spread = 1.
            event.accept()
            return True
        return super().event(event)


# ---- the window's object ---------------------------------------------------------------------------------------------

class Eyes(QObject):
    def __init__(self, window, folder):
        """`folder`: where what was found is kept (made and read on worker threads only, and not before it is needed)."""
        super().__init__(window)
        self.window, self.folder = window, folder
        self.only = False               # the grid shows the eyes only
        self.single = False             # the single view shows the eye
        self.opened = None              # the photo the canvas has (it was loaded and shown there)
        self.records = {}               # path -> Record
        self.stamps = {}                # path -> count of what the user said about it (older answers are dropped)
        self.again = set()              # paths whose place by hand is taken back with the next search
        self.raw_sizes = {}             # path -> (width, height) of the developed photo, once it was loaded
        self.chosen = {}                # path -> the place the user said in this session
        self.cells, self.pieces = Held(CELL_MEMORY), Held(VIEW_MEMORY)
        self.shown_cell = {}            # path -> the key of the cell picture it was last drawn with
        self.whole = None               # (path, turn, Piece): the whole JPEG of the photo that is looked at
        self.failed_whole = None
        self.asked = set()              # the pieces asked for since the view was changed: none is asked for twice
        self.running = []
        self.pool = QThreadPool(self)
        # A few threads of its own; the thumbnails and the editor keep theirs.
        self.pool.setMaxThreadCount(max(1, min(3, (os.cpu_count() or 2) // 2)))
        if sys.platform == 'darwin':
            self.pool.setStackSize(8 * MB)
        self.limit = self.pool.maxThreadCount() + 1     # what runs, and one that waits: all the rest is chosen later
        # The rows of the grid that are still to be looked at, in the order they are wanted (None: to be made again).
        self.order, self.rows, self.in_view = None, {}, range(0)
        self.passed = False             # a row was passed over because its photo is in work
        self.direction = 1
        self.scrolled_to = 0
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._feed)
        self.rest = QTimer(self)
        self.rest.setSingleShot(True)
        self.rest.setInterval(REST)
        self.rest.timeout.connect(self._rested)
        self.unused = QTimer(self)
        self.unused.setSingleShot(True)
        self.unused.setInterval(UNUSED)
        self.unused.timeout.connect(self._give_back)
        self.target = None              # (photo, position or None) to be shown developed at 100 % when it is there
        self.aiming = None
        self.pressed = None             # where the right button went down on the photo
        self._lock, self._writing, self._store = Lock(), Lock(), None
        self.view = self.grid_bar = self.view_bar = None
        self.delegate = self.normal = None      # the eye cells, and what the grid has without them

    # ---- the controls, made while the window is built
    def build_grid_bar(self):
        """Beside the photo count of the grid: the switch, the size of the cells, and what is in them."""
        self.grid_bar = QWidget()
        row = QHBoxLayout(self.grid_bar)
        row.setContentsMargins(0, 0, 8, 0)
        row.setSpacing(8)
        self.note = Elided('相機 JPEG 100%')
        self.size_choice = Segmented([title for _, title, _ in SIZES], '眼睛格子')
        stored = self.window.settings.value('grid/eye_size', 'medium', type=str)
        self.size_choice.set_index(next((n for n, (name, _, _) in enumerate(SIZES) if name == stored), 1))
        self.size_choice.changed.connect(self._size_chosen)
        self.only_button = QPushButton('只看眼睛')
        self.only_button.setObjectName('Quiet')
        self.only_button.setCheckable(True)
        self.only_button.clicked.connect(self.set_only)
        set_tooltip(self.only_button, '每格顯示照片裡的眼睛（相機 JPEG 的 100%），左下角是整張照片（Y）')
        for item in (self.note, self.size_choice, self.only_button):
            row.addWidget(item)
        self._sync_grid_bar()
        return self.grid_bar

    def build_view(self):
        self.view = EyeView(self)
        return self.view

    def build_view_bar(self):
        """The row under the single eye view, in the place of the photo's own."""
        self.view_bar = QWidget()
        row = QHBoxLayout(self.view_bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)

        def make(text, action, role='Quiet', tip='', checkable=False):
            button = QPushButton(text)
            if role:
                button.setObjectName(role)
            button.setCheckable(checkable)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            button.clicked.connect(action)
            if tip:
                set_tooltip(button, tip)
            row.addWidget(button)
            return button
        self.place_button = make('設定位置', lambda on: self.view.set_setting(on), checkable=True,
                                 tip='按下後點一下照片，指定眼睛的位置（也可以按住 Alt 點照片）')
        self.again_button = make('重新尋找', lambda: self.search_again(self.window.current),
                                 tip='取消指定的位置，重新尋找眼睛')
        row.addStretch(1)
        self.zoom_choice = Segmented([f'{zoom:.0%}' for zoom in ZOOMS], '顯示比例')
        self.zoom_choice.set_index(1)
        self.zoom_choice.changed.connect(lambda index: self.view.zoom_to(ZOOMS[index]))
        row.addWidget(self.zoom_choice)
        self.developed_button = make('顯影後 100%', lambda: self.show_developed(), role='',
                                     tip='在同一個位置看顯影後的照片，每個原始像素對應一個螢幕像素（Shift+Y）')
        self.back_button = make('回到照片', lambda: self.leave(), role='', tip='回到單張檢視（Y 或 Esc）')
        return self.view_bar

    def _sync_grid_bar(self):
        with_eyes = self.only
        self.only_button.setChecked(with_eyes)
        self.note.setVisible(with_eyes)
        self.size_choice.setVisible(with_eyes)

    def sync_controls(self):
        if self.view_bar is None or self.view is None:
            return
        view, found = self.view, self.view.found
        self.place_button.setChecked(view.setting)
        self.place_button.setEnabled(found is not None)
        self.again_button.setVisible(found is not None and found.source == 'user')
        self.zoom_choice.set_index(ZOOMS.index(view.zoom))
        shot = view.shot
        self.developed_button.setEnabled(shot is not None and shot.path not in self.window.unsupported)

    # ---- the grid
    def toggle(self):
        """The key: in the grid the eyes only and back, in the single view to the eye and back."""
        if self.window.gallery_open:
            self.set_only(not self.only)
        elif self.single:
            self.leave()
        else:
            self.enter()

    def open_grid(self):
        """The tool search's way: the grid with the eyes only."""
        self.window._set_gallery(True)
        self.set_only(True)

    def picture_size(self):
        return SIZES[self.size_choice.index()][2]

    def set_only(self, on):
        on = bool(on) and (bool(self.window.photos) or bool(self.window.display_paths))
        if on != self.only:
            self.only = on
            gallery = self.window.gallery
            if on:
                self.normal = gallery.itemDelegate(), gallery.gridSize()
                if self.delegate is None:
                    self.delegate = EyeCells(gallery, self)
                gallery.setItemDelegate(self.delegate)
                self._set_grid(self._cell_size())
                self.failures_forgotten()
            else:
                gallery.setItemDelegate(self.normal[0])
                self._set_grid(self.normal[1])
                self._stop(lambda work: work.kind == 'cell')
                self.timer.stop()
                self.unused.start()
        self._sync_grid_bar()
        self.reorder()

    def _cell_size(self):
        size, edge = self.picture_size(), 2 * (photo_grid.MARGIN + photo_grid.PADDING)
        return QSize(size.width() + edge, size.height() + edge + photo_grid.CAPTION)

    def _set_grid(self, size):
        gallery = self.window.gallery
        gallery.setGridSize(size)
        gallery.doItemsLayout()
        gallery.scrollTo(gallery.currentIndex())
        gallery.viewport().update()

    def _size_chosen(self, index):
        self.window.settings.setValue('grid/eye_size', SIZES[index][0])
        if self.only:
            self._set_grid(self._cell_size())
            self.reorder()

    def shot_at(self, row):
        photos = self.window.photos
        return photos[row] if 0 <= row < len(photos) else None

    def known(self, shot):
        """The `Record` of a photo, or None. What was found in an earlier state of the file is forgotten."""
        record = self.records.get(shot.path)
        node = lambda signature: getattr(signature, 'node', '')         # (3.2: another file of the same size and time under this name)
        if record is not None and (record.signature != shot.signature or node(record.signature) != node(shot.signature)):
            for held in (self.cells, self.pieces):
                for key in [key for key in held.items if key[0] == shot.path]:
                    held.drop(key)
            for known in (self.records, self.shown_cell, self.raw_sizes):
                known.pop(shot.path, None)
            return None
        return record

    def _device_size(self):
        """(width, height) of a cell's picture in device pixels."""
        dpr, size = self.window.gallery.devicePixelRatioF(), self.picture_size()
        return int(size.width() * dpr), int(size.height() * dpr)

    def _cell_key(self, shot, found):
        return shot.path, turn_of(shot.geometry), self._device_size(), tuple(found.point)

    def cell(self, shot):
        """(the picture of the photo's eye for its cell or None, what is known of the photo or None), for painting."""
        record = self.known(shot)
        if record is None or record.state != 'found':
            return None, record
        key = self._cell_key(shot, record.found)
        piece = self.cells.get(key)
        if piece is not None:
            self.shown_cell[shot.path] = key
            return piece, record
        former = self.shown_cell.get(shot.path)         # (of another size or place: until the new one is there)
        if former is not None and former[1] == key[1]:
            return self.cells.get(former), record
        return None, record

    def scrolled(self, value):
        if value != self.scrolled_to:
            self.direction = 1 if value > self.scrolled_to else -1
            self.scrolled_to = value
        if self.only and self.window.gallery_open:
            self.reorder()

    def reorder(self):
        """The list, the view or what is wanted has changed: what comes next is chosen again."""
        self.order = None
        self.feed()

    def feed(self):
        """Look for work in a moment (once, however often it is asked for meanwhile)."""
        if (self.only and self.window.gallery_open or self.single) and not self.timer.isActive():
            self.timer.start(15)

    def visible_rows(self):
        """(first, last) row of the grid that is in view, (0, -1) without one."""
        gallery, count = self.window.gallery, len(self.window.photos)
        if not count or not gallery.isVisible():
            return 0, -1
        model, height = gallery.model(), gallery.viewport().height()

        def bound(above):
            low, high = 0, count
            while low < high:
                middle = (low + high) // 2
                rect = gallery.visualRect(model.index(middle, 0))
                if above(rect):
                    low = middle + 1
                else:
                    high = middle
            return low
        first = bound(lambda rect: rect.bottom() < 0)
        return first, min(count, bound(lambda rect: rect.top() < height)) - 1

    def _start_order(self):
        """The rows in the order they are wanted: those in view in reading order, then on in the direction of scrolling,
        then the rest, always the nearest first."""
        first, last = self.visible_rows()
        after, before = range(last + 1, len(self.window.photos)), range(first - 1, -1, -1)
        rows = [*range(first, last + 1), *((*after, *before) if self.direction > 0 else (*before, *after))]
        self.rows = {shot.path: row for row, shot in enumerate(self.window.photos)}
        self.in_view = range(first, last + 1)
        if self.cells.full(.75):
            # Room for what comes: the pictures farthest from the view go.
            middle = (first + last) / 2
            far = sorted(self.cells.items, key=lambda key: -abs(self.rows.get(key[0], 1e9) - middle))
            for key in far:
                if not self.cells.full(.5) or self.rows.get(key[0], -1) in self.in_view:
                    break
                self.cells.drop(key)
        self.order, self.passed = iter(rows), False

    def _next_cell(self):
        """(photo, whether its picture is wanted too) of the next thing to do for the grid, or None."""
        if self.order is None:
            self._start_order()
        busy = {work.path for work in self.running}
        for row in self.order:
            shot = self.shot_at(row)
            if shot is None:
                continue
            if shot.path in busy:
                self.passed = True                      # (looked at again when that work is done)
                continue
            record, room = self.known(shot), row in self.in_view or not self.cells.full(.75)
            if record is None:
                return shot, room
            if record.state == 'found' and room and self._cell_key(shot, record.found) not in self.cells:
                return shot, True
        return None

    # ---- the single view
    def enter(self):
        """To the eye of the photo that is shown."""
        window = self.window
        shot = window.current
        if self.single or shot is None or window.gallery_open:
            return
        window._let_go()
        if window.crop_page:
            window._finish_crop(True, leave=True)
        window._cancel_grade_tool()
        if window.lens_panel.tool is not None:
            window.lens_panel.choose(None)
        window.detail_timer.stop()
        window.warm_timer.stop()
        self.single = True
        self.failures_forgotten()
        QApplication.instance().installEventFilter(self)        # (a press in the tools leaves this view: eventFilter)
        window.stage_stack.setCurrentWidget(self.view)
        self.view.setFocus()
        self._look_at(shot)
        window._sync_workspace()

    def leave(self):
        """Back to the photo, as it was left; a photo that was not opened yet is opened now."""
        if not self.single:
            return
        self.end_single()
        window = self.window
        window._sync_workspace()
        window._refresh_info()
        if window.current is None:
            window.stage_stack.setCurrentIndex(0)
        elif self.opened is window.current:
            window.stage_stack.setCurrentWidget(window.canvas)
            window.canvas.setFocus()                    # (else a field of the panel could get the keys)
            window._show_file_status(window.current)
            window._zoom_changed(window.canvas.zoom)
        else:
            window.stage_stack.setFocus()
            window._select(window.list.currentRow())

    def grid_opens(self, opens):
        """The window goes to the grid or away from it."""
        self.end_single()
        if not opens:
            self._stop(lambda work: work.kind == 'cell')
            if self.only:
                self.unused.start()

    def end_single(self):
        """The single eye view is over; what the stage shows is the caller's."""
        if not self.single:
            return
        self.single = False
        QApplication.instance().removeEventFilter(self)
        self.rest.stop()
        self.timer.stop()
        self._stop(lambda work: work.kind != 'cell')
        self.view.set_setting(False)
        self.whole = self.failed_whole = None
        self.pieces.clear()
        self.unused.start()

    def _give_back(self):
        """The eyes have not been looked at for a while (`UNUSED`; not at once: the key goes to and fro between the photo and
        its eye). Their pictures are cut again from the photos when they are wanted."""
        if self.single or self.only and self.window.gallery_open:
            return
        if self.running:                                # (one that is stopped still puts its picture there)
            self.unused.start()
            return
        self.cells.clear()
        self.shown_cell.clear()
        eyes.release()

    def selected(self, shot):
        """`MainWindow._select` has another photo. True: the eye is shown and the photo is opened later, once the user
        stays on it (`_rested`)."""
        self.opened = None
        if self.target is not None and self.target[0] is not shot:
            self.target = None
        if not self.single:
            return False
        if shot is None or self.window.gallery_open:
            self.end_single()
            self.window._sync_workspace()
            return False
        self._look_at(shot)
        return True

    def _look_at(self, shot):
        window, former = self.window, self.view.shot
        if former is not None and former is not shot:
            old, new = self.rows_of(former), self.rows_of(shot)
            if old is not None and new is not None and old != new:
                self.direction = 1 if new > old else -1
        self.whole = self.failed_whole = None
        self.asked.clear()
        window.stage_stack.setCurrentWidget(self.view)
        set_text(window.file_status, shot.title)
        self.view.take(shot, self.known(shot))
        self.sync_controls()
        near = {near.path for near in self._neighbours()} | {shot.path}
        self._stop(lambda work: work.kind != 'cell' and (work.path not in near or work.kind == 'whole'))
        self.rest.start()
        self._feed()

    def rows_of(self, shot):
        try:
            return self.window.photos.index(shot)
        except ValueError:
            return None

    def _neighbours(self):
        """The photos that are looked at next, probably; not more than there is memory for."""
        row, photos = self.rows_of(self.view.shot), self.window.photos
        if row is None:
            return []
        width, height = self.view.device()
        most = max(1, int(self.pieces.limit * .7 / (width * height * 4 / max(1., self.view.zoom) ** 2)) - 1)
        steps = [*(n * self.direction for n in range(1, AHEAD + 1)), *(-n * self.direction for n in range(1, BEHIND + 1))]
        return [photos[row + step] for step in steps if 0 <= row + step < len(photos)][:most]

    def flipping(self):
        """The user goes through the photos in the eye view: nothing is developed ahead of him."""
        return self.single and self.rest.isActive()

    def _rested(self):
        """The user stays on this photo: it is opened as in the normal view, in the background, unless two photos are
        being opened already (then a little later: no queue of photos that were only passed)."""
        window, shot = self.window, self.view.shot
        if not self.single or window.closing or window.closed or window.current is not shot:
            return
        self._feed()                                    # (the whole JPEG, to be moved about)
        if self.opened is shot or shot in window.loading:
            return
        if len(window.loading) >= window.pool.maxThreadCount():
            self.rest.start()
            return
        window._open_photo(shot)

    def raw_size(self, shot):
        """(width, height) the photo is developed at, once that is known."""
        if shot.photo is not None:
            self.raw_sizes[shot.path] = tuple(shot.photo.size)
        return self.raw_sizes.get(shot.path) if shot.path.suffix.lower() in RAW_EXTS else None

    def next_face(self):
        if self.single and self.view.found is not None:
            self.view.go(self.view.face + 1)
            self.feed()

    def pieces_of(self, shot, turn):
        """The parts of the photo's JPEG that are there, the coarse ones first."""
        keys = [key for key in self.pieces.items if key[0] == shot.path and key[1] == turn]
        found = [self.pieces.get(key) for key in keys]
        if self.whole is not None and self.whole[:2] == (shot.path, turn):
            found.append(self.whole[2])
        return sorted(found, key=lambda piece: (piece.scale, piece.rect[2] * piece.rect[3]))

    def _landing(self):
        """What to cut for a photo that comes to the view: a function of what is found in it, since that is not known
        yet. It runs on the worker and takes along what it needs."""
        zoom, (width, height) = self.view.zoom, self.view.device()
        scale = min(1., zoom)

        def cuts(found, turn):
            size = seen_size(found.size, turn)
            x, y = seen(found.point, turn)
            return [(around((x * size[0], y * size[1]), width / zoom + 2, height / zoom + 2, size, round(1 / scale)), scale)]
        return cuts

    def _lacking(self, shot, turn, cuts):
        """Those of `cuts` that are not there and were not asked for either. A scale of 0: the small whole picture."""
        held = self.pieces_of(shot, turn)
        return [(rect, scale) for rect, scale in cuts if (shot.path, turn, rect, scale) not in self.asked
                and not any(piece.scale >= scale and piece.covers(rect) for piece in held)]

    def _next_view(self):
        """The next work for the single view, (kind, photo, cuts), or None: the photo that is shown, the ones that come
        next; the whole JPEG of the shown one once the user stays on it."""
        view, shot = self.view, self.view.shot
        if shot is None:
            return None
        busy = {(work.kind, work.path) for work in self.running if not work.stop.is_set()}
        for near in (shot, *self._neighbours()):
            record, turn = self.known(near), turn_of(near.geometry)
            if record is None:
                if ('view', near.path) not in busy:
                    return 'view', near, self._landing()
            elif record.state == 'found' and ('piece', near.path) not in busy:
                small = (0, 0, *seen_size(record.found.size, turn)), 0
                if near is not shot:
                    cuts = [*self._landing()(record.found, turn), small]
                elif (visible := view.visible()) is not None:
                    cuts = [(visible, min(1., view.zoom)), small]
                else:
                    cuts = ()
                if cuts := self._lacking(near, turn, cuts):
                    if near is shot and cuts[0][0] == visible:
                        # (moved beyond what is there: some more is cut at once)
                        x, y, width, height = view.visible(MARGIN if view.moved else 0.)
                        cuts[0] = around((x + width / 2, y + height / 2), width, height, view.size_seen,
                                         round(1 / cuts[0][1])), cuts[0][1]
                        self.asked.add((shot.path, turn, *cuts[0]))
                        self.asked.add((shot.path, turn, visible, cuts[0][1]))
                    self.asked.update((near.path, turn, *each) for each in cuts)
                    return 'piece', near, cuts
            if near is shot and not self.rest.isActive() and self._whole_wanted(shot, turn) and ('whole', shot.path) not in busy:
                return 'whole', shot, [((0, 0, *view.size_seen), 1.)]
        return None

    def _whole_wanted(self, shot, turn):
        size = self.view.size_seen
        return (size is not None and size[0] * size[1] * 3 <= WHOLE_MEMORY and self.failed_whole != (shot.path, turn)
                and not any(piece.scale >= 1 and piece.covers((0, 0, *size)) for piece in self.pieces_of(shot, turn)))

    # ---- the work in the background
    def failures_forgotten(self):
        """What could not be read is tried again when one of the modes is opened (the file may be back)."""
        for path in [path for path, record in self.records.items() if record.state != 'found']:
            del self.records[path]

    def _stop(self, which):
        for work in self.running:
            if which(work):
                work.stop.set()

    def stop(self):
        """The window closes: nothing of what runs is wanted any more."""
        QApplication.instance().removeEventFilter(self)
        self.timer.stop()
        self.rest.stop()
        self.unused.stop()
        self._stop(lambda work: True)

    def list_changed(self):
        """The photos in the list are others (folder, filter, removed): work for those that left is stopped."""
        if not self.running and not (self.only or self.single):
            return
        here = {shot.path for shot in self.window.photos}
        self._stop(lambda work: work.path not in here)
        if self.only and not self.window.display_paths:
            self.set_only(False)
        if self.single:
            self.view.update()                          # (which one of how many)
        self.reorder()

    def store(self):
        """What is kept between sessions. On worker threads only."""
        with self._lock:
            if self._store is None:
                self._store = eyes.EyeStore(self.folder)
                self._store.shares = self.window.thumb_cache.shares     # (3.2: which photos size and time do not tell apart)
            return self._store

    def _feed(self):
        """Start what comes next, as long as there is room. Not more than that is ever asked for in advance: what is
        wanted can be something else a moment later."""
        window = self.window
        if window.closing or window.closed:
            return
        while len(self.running) < self.limit:
            if self.single and not window.gallery_open:
                wanted = self._next_view()
                if wanted is None:
                    return
                self._start(*wanted)
            elif self.only and window.gallery_open:
                wanted = self._next_cell()
                if wanted is None:
                    return
                shot, picture = wanted
                self._start('cell', shot, self._cell_cuts() if picture else None)
            else:
                return

    def _cell_cuts(self):
        width, height = self._device_size()

        def cuts(found, turn):
            size = seen_size(found.size, turn)
            x, y = seen(found.point, turn)
            return [(within((round(x * size[0] - width / 2), round(y * size[1] - height / 2), width, height), size), 1.)]
        return cuts

    def _start(self, kind, shot, cuts):
        path, turn, stamp, signature = shot.path, turn_of(shot.geometry), self.stamps.get(shot.path, 0), shot.signature
        record, again, by_hand = self.known(shot), path in self.again, self.chosen.get(path)
        found = record.found if record is not None else None
        room = self._device_size()
        self.again.discard(path)
        work = Work(kind, path, Event())
        closing = self.window.close_stop

        def run(_report):
            return self._look(path, turn, found, again, by_hand, cuts, kind == 'whole',
                              lambda: work.stop.is_set() or closing.is_set())

        def done(answer, error):
            self.running.remove(work)
            current = self.stamps.get(path, 0) == stamp
            if work.stop.is_set():
                if again and current:
                    self.again.add(path)                # (the place by hand may still be kept)
            elif current:
                if answer is not None:
                    answer[0].signature = signature
                self._learn(kind, shot, turn, room, answer, error)
            if self.passed:
                self.order = None
            self._feed()
        self.running.append(work)
        self.window._job(run, done, busy=False, pool=self.pool)

    def _look(self, path, turn, found, again, by_hand, cuts, whole, stopped):
        """On a worker: find the eye if it is not known, cut the pictures. (Record, [Piece]) or None when stopped.
        `again`: a place that was said by hand is taken back first; `by_hand`: one that was said just now."""
        path = file_of(path)                    # (3.2: the eyes of a virtual copy are those of its photo)
        if stopped():
            return None
        if found is None:
            try:
                signature = file_signature(path)
            except OSError:
                return Record('missing'), []
            found = self._kept('get', path, signature) if not again else self._kept('forget', path)
            if found is not None and min(found.size) <= 0:
                # (said by hand before the photo was ever searched: the place alone is kept)
                by_hand, found = by_hand or found.point, None
            if found is None:
                found = eyes.find(path, cancelled=stopped)
                if stopped():
                    return None
                if found is not None and by_hand is None:
                    self._kept('put', path, signature, found)
            if found is not None and by_hand is not None and tuple(found.point) != tuple(by_hand):
                found = self._kept('choose', path, signature, by_hand, found) or replace(found, source='user', point=by_hand)
        if found is None or min(found.size) <= 0:
            return Record('bare'), []
        pieces = []
        for rect, scale in (cuts(found, turn) if callable(cuts) else cuts or ()):
            if stopped():
                return None
            size = seen_size(found.size, turn)
            piece = cut(path, size, turn, rect, scale, keep=whole) if scale else whole_small(path, size, turn)
            if piece is None:
                return Record('bare' if os.path.exists(path) else 'missing'), []
            pieces.append(piece)
        return Record('found', found), pieces

    def _kept(self, name, *arguments):
        """Ask the store; what cannot be read or written there is searched again another time."""
        try:
            return getattr(self.store(), name)(*arguments)
        except Exception as error:      # noqa: BLE001 - a full disk or a damaged file must not end the search
            logging.info('Eyes: the store does not answer (%s): %s', name, error)
            return None

    def _learn(self, kind, shot, turn, room, answer, error):
        """On the interface thread: what a worker found. `room`: the size the cell's picture was cut to."""
        path = shot.path
        if answer is None:
            if not error:
                return
            logging.info('Eyes of %s: %s', path.name, error[:200])
            answer = Record('failed', signature=shot.signature), []
        record, pieces = answer
        if kind == 'whole':
            if record.state != 'found' or not self.single or self.view.shot is not shot:
                self.failed_whole = path, turn          # (what is there already stays; it is not read again and again)
                return
            self.whole = path, turn, pieces[0]
            self.view.update()
            return
        self.records[path] = record
        if kind == 'cell':
            if pieces:
                self.cells.put((path, turn, room, tuple(record.found.point)), pieces[0])
            self._draw_cell(path)
            return
        for piece in pieces:
            self.pieces.put((path, turn, piece.rect, piece.scale), piece)
        if self.view.shot is shot and self.single:
            if self.view.found is None or record.found is not self.view.found:
                self.view.learn(record)
            self.sync_controls()
            self.view.update()

    def _draw_cell(self, path):
        row, gallery = self.rows.get(path), self.window.gallery
        if row is not None and self.window.gallery_open:
            gallery.viewport().update(gallery.visualRect(gallery.model().index(row, 0)))

    # ---- the place, said by the user
    def choose(self, shot, place):
        """`place` (fractions of the camera's picture) is where the eye is, from now on."""
        path = shot.path
        stamp = self.stamps[path] = self.stamps.get(path, 0) + 1
        self.again.discard(path)
        record = self.known(shot)
        former = record.found if record is not None else None
        place = self.chosen[path] = tuple(min(max(float(value), 0.), 1.) for value in place)
        if former is not None:
            self._place(shot, replace(former, source='user', point=place))

        def keep(_report):
            signature = file_signature(path)
            with self._writing:
                if self.stamps.get(path) != stamp:
                    return None                         # (said again, or taken back, meanwhile)
                before = former if former is not None else self._kept('get', file_of(path), signature)
                return self._kept('choose', file_of(path), signature, place, before)

        self.window._job(keep, lambda _found, _error: None, busy=False, pool=self.pool)
        self.window._message('已記住眼睛的位置，可用「重新尋找」取消')

    def _place(self, shot, found):
        """Another place for a photo whose JPEG is known: shown wherever the photo is."""
        self.records[shot.path] = record = Record('found', found, shot.signature)
        if self.view.shot is shot and self.single:
            self.view.face, self.view.centre = 0, None
            self.view.set_setting(False)
            self.view.learn(record)
            self.sync_controls()
        self._draw_cell(shot.path)
        self.reorder()

    def search_again(self, shot):
        """The place said by the user does not hold any more: the photo is searched as if it were new."""
        if shot is None:
            return
        path = shot.path
        self.stamps[path] = self.stamps.get(path, 0) + 1
        self.records.pop(path, None)
        self.chosen.pop(path, None)
        self.again.add(path)
        if self.view.shot is shot and self.single:
            self.view.face, self.view.centre = 0, None
            self.view.learn(None)
            self.sync_controls()
        self._draw_cell(path)
        self.reorder()
        if not (self.single or self.only and self.window.gallery_open):
            # (nothing is searched now: the place alone is taken back)
            self.again.discard(path)
            self.window._job(lambda _: self._kept('forget', file_of(path)), lambda _result, _error: None, busy=False, pool=self.pool)
        self.window._message('已取消指定的位置')

    # ---- the developed photo at the same place
    def show_developed(self):
        """The developed photo at 100 %, the eye (or what the eye view shows) in the middle."""
        window, shot = self.window, self.window.current
        if shot is None:
            return
        if shot.path in window.unsupported:
            window._message('相機 JPEG，不能當 RAW 編輯')
            return
        place = self.view.aim() if self.single else None
        if window.gallery_open:
            window._set_gallery(False)
        elif window.crop_page:
            window._finish_crop(True, leave=True)
        self.target = shot, place
        self.leave()
        if self.opened is shot:
            self._aim()

    def photo_shown(self, shot):
        """`MainWindow._show_photo` has put the photo on the canvas."""
        self.opened = shot
        if self.target is not None and self.target[0] is shot:
            QTimer.singleShot(0, self, self._aim)       # (when the crop and the turns are in step too)
        if self.single:
            self.view.update()                          # (the RAW's size is known now)

    def _aim(self):
        window, target = self.window, self.target
        shot = window.current
        if target is None or target[0] is not shot or self.opened is not shot or self.single or window.gallery_open:
            return
        self.target = None
        place, record, path = target[1], self.known(shot), shot.file
        found = record.found if record is not None else None
        if place is None and found is not None:
            place = tuple(found.point)
        if window.canvas.mode != 'after':
            window._set_view(2)
        if place is not None:
            self._centre(place)
        token = self.aiming = object()
        seen_as = self._canvas_state()
        image, stopped = shot.photo.image, window.close_stop.is_set

        def look(_report):
            known = found
            if known is None:
                try:
                    known = self._kept('get', path, file_signature(path))
                except OSError:
                    known = None
                known = known or eyes.find(path, cancelled=stopped)
            return known, eyes.find_in(image, known)

        def looked(answer, error):
            if self.aiming is not token or window.current is not shot or self.opened is not shot or self.single:
                return
            if (window.gallery_open or window.stage_stack.currentWidget() is not window.canvas
                    or self._canvas_state() != seen_as):
                return                                  # (the user has moved on)
            known, there = answer if answer is not None else (found, None)
            if error:
                logging.info('Eyes in the developed photo %s: %s', path.name, error[:200])
            self._centre(developed_place(place, known, there))
        window._job(look, looked, busy=False, pool=self.pool)

    def _canvas_state(self):
        """What changes when the user moves or zooms the photo (and not when the window is laid out again)."""
        canvas = self.window.canvas
        return canvas.one_to_one or canvas.zoom, canvas.pan.x(), canvas.pan.y()

    def _centre(self, place):
        """The canvas at 100 % with a position of the developed frame in the middle, through its crop and geometry."""
        window, canvas = self.window, self.window.canvas
        if canvas.before.isNull():
            return
        canvas.actual_size()
        spot = canvas._guide_pos(place)
        shown = canvas.crop_rect()
        if shown.contains(spot):
            canvas.pan = canvas.pan + QPointF(canvas.width() / 2, canvas.height() / 2) - spot
        else:
            canvas.pan = QPointF()                      # (without a shift the crop is in the middle)
            window._message('眼睛在裁切範圍外，這裡是裁切後的中央')
        canvas.update()
        window._zoom_changed(canvas.zoom)

    # ---- menus, the mouse and keys of the window
    def view_menu(self, place, position):
        """The menu of the single eye view."""
        window, shot, menu = self.window, self.view.shot, QMenu(self.view)
        if place is not None:
            menu.addAction('眼睛在這裡', lambda: self.choose(shot, place))
        if self.view.found is not None and self.view.found.source == 'user':
            menu.addAction('重新尋找', lambda: self.search_again(shot))
        if self.view.found is not None and len(places(self.view.found)) > 1:
            menu.addAction(window.key_actions['next_face'])
        menu.addSeparator()
        if shot.path not in window.unsupported:
            menu.addAction(window.key_actions['eye_developed'])
        menu.addAction('回到照片', self.leave)
        menu.addSeparator()
        menu.addAction(window.rating_menu.menuAction())     # (not `addMenu`: the menu would go with this one)
        for name in ('pick', 'reject', 'unflag'):
            menu.addAction(window.key_actions[name])
        exec_localized(menu, position)

    def canvas_pressed(self, event):
        self.pressed = event.position() if event.button() == Qt.MouseButton.RightButton else None

    def canvas_released(self, event):
        """The right button went up on the photo where it went down (a drag moves the photo): its menu."""
        pressed, self.pressed = self.pressed, None
        window, canvas = self.window, self.window.canvas
        if (pressed is None or event.button() != Qt.MouseButton.RightButton
                or (event.position() - pressed).manhattanLength() > QApplication.startDragDistance()
                or canvas.guide_draw or canvas.crop_edit is not None or canvas.brush or canvas.pick_color
                or canvas.draw_light or window.lens_panel.tool is not None or window.current is None
                or window.current.photo is None or self.opened is not window.current):
            return
        place = canvas.image_point(event.position())
        if place is not None:
            where = event.globalPosition().toPoint()
            QTimer.singleShot(0, self, lambda: self.canvas_menu(place, where))      # (the canvas has its release first)

    def canvas_menu(self, place, position):
        """The menu of the photo in the normal single view. (The developed frame and the camera's JPEG are the same
        picture but for the lens correction: a position is taken over as it is.)"""
        window, shot = self.window, self.window.current
        if shot is None or self.single or window.gallery_open:
            return
        record, menu = self.known(shot), QMenu(window.canvas)
        menu.addAction('眼睛在這裡', lambda: self.choose(shot, place))
        if record is not None and record.found is not None and record.found.source == 'user':
            menu.addAction('重新尋找', lambda: self.search_again(shot))
        menu.addSeparator()
        menu.addAction(window.key_actions['eyes'])
        menu.addAction(window.key_actions['eye_developed'])
        menu.addSeparator()
        window._sync_photo_menu()                           # (3.3: the count in its text, and whether it can be done now)
        menu.addAction(window.reset_photo_action)           # 重設所有設定, as on the film strip and the grid
        exec_localized(menu, position)

    def cell_actions(self, menu, index, position):
        """What the grid's menu has more while it shows the eyes: `position` is in the grid's viewport."""
        shot = self.shot_at(index.row()) if index.isValid() else None
        piece, record = self.cell(shot) if self.only and shot is not None else (None, None)
        if piece is None or record is None:
            return
        gallery = self.window.gallery
        place = self.cell_place(shot, piece, photo_grid.picture_box(gallery.visualRect(index)), position)
        if place is not None:
            menu.addAction('眼睛在這裡', lambda: self.choose(shot, place))
        if record.found.source == 'user':
            menu.addAction('重新尋找', lambda: self.search_again(shot))
        if menu.actions():
            menu.addSeparator()

    def cell_place(self, shot, piece, box, position):
        """The position of the camera's picture (fractions) under a point of the cell's picture `box`, or None."""
        found, turn = self.records[shot.path].found, turn_of(shot.geometry)
        dpr = self.window.gallery.devicePixelRatioF()
        x = piece.rect[0] + (position.x() - box.left() - (box.width() - piece.image.width() / dpr) / 2) * dpr / piece.scale
        y = piece.rect[1] + (position.y() - box.top() - (box.height() - piece.image.height() / dpr) / 2) * dpr / piece.scale
        size = seen_size(found.size, turn)
        inside = box.contains(position) and 0 <= x < size[0] and 0 <= y < size[1]
        return camera((x / size[0], y / size[1]), turn) if inside else None

    def escape(self):
        """Esc: the click that is waited for first, then the view. False: nothing here wants the key."""
        if not self.single:
            return False
        if self.view.setting:
            self.view.set_setting(False)
        else:
            self.leave()
        return True

    def eventFilter(self, watched, event):
        """While the eye view is open: a press on a tool of the panel goes back to the photo, where it can be seen what
        the tool does. The press itself goes on to the tool."""
        if (event.type() == QEvent.Type.MouseButtonPress and self.single and isinstance(watched, QWidget)
                and not isinstance(watched, QScrollBar) and self.window.editor_panel.isAncestorOf(watched)):
            self.leave()
        return False

    # ---- kept in step with the window
    def sync(self):
        """The photos' settings may have changed (`MainWindow._sync`)."""
        if self.single:
            shot = self.window.current
            if shot is self.view.shot and shot is not None and turn_of(shot.geometry) != self.view.turn:
                self.view.follow(shot.geometry)
                self.feed()
            self.sync_controls()
        elif self.only and self.window.gallery_open:
            self.reorder()

    def marks_changed(self):
        if self.single:
            self.view.update()

    def retranslate(self):
        if self.view is not None:
            self.view.retranslate()
        if self.only:
            self.window.gallery.viewport().update()


def _middle(face):
    left, top, right, bottom = face.box
    return (left + right) / 2, (top + bottom) / 2


def developed_place(place, known, there):
    """Where `place` (fractions of the camera's JPEG; None: the place that was found) lies in the developed frame.
    `known`: what was found in the JPEG, `there`: what `eyes.find_in` found in the developed frame. The two frames
    differ by the lens correction, a few hundredths at most: the same face in both says how much, and what is farther
    apart is another face."""
    if known is None:
        return tuple(place or (there.point if there is not None else (.5, .5)))
    place, own = tuple(place or known.point), ('camera', 'faces')
    if there is None:
        return place
    if place == tuple(known.point) and known.source in own and there.source in own:
        a, b = there.point, known.point
    elif known.faces and there.faces:
        a, b = _middle(there.faces[0]), _middle(known.faces[0])
    else:
        return place
    shift = a[0] - b[0], a[1] - b[1]
    if max(map(abs, shift)) > NEAR:
        return place
    return tuple(min(max(at + by, 0.), 1.) for at, by in zip(place, shift))
