"""Two photos side by side (3.2, orders 4-6): docs/studio/COMPARE-3.2.md.

The left one stays, the arrow keys change the right one: a burst is gone through by holding each photo against the best so far, and
the better one is moved to the left. Both are shown as the single view shows them, with their edits; zoom and position go together
until they are taken apart. 比較 in the same row of buttons is another thing: one photo, before and after its edits.

Nothing here says which photo is the better one, or whether an eye is sharp.

`develop`, `enlarge`, `eyes_on` run on worker threads and are plain functions; `CompareView` draws, `Compare` is the window's part.
"""
from collections import OrderedDict
from concurrent.futures import CancelledError
from dataclasses import dataclass, field
import logging
import sys
from threading import Event

import numpy as np
from PySide6.QtCore import QEvent, QItemSelectionModel, QObject, QRect, QRectF, Qt, QThreadPool, QTimer
from PySide6.QtGui import QCursor, QImage, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QMenu, QPushButton, QWidget

from . import colour_range, eyes, touchpad
from .crop import cropped_size, valid
from .edit_state import EditSettings
from .eye_view import GOLD, GROUND, INK, QUIET, _pill, developed_place, places
from .failures import UnsupportedRaw
from .geometry import output_size, unit_matrix
from .i18n import exec_localized, set_text, set_tooltip, tr
from .imaging import load_photo, quick_preview
from .look_thumbnail import _match, shown as as_shown
from .memory_budget import available_bytes, is_memory_error
from .narrow_rows import NarrowRow, SignButton, eye, linked, swap, to_the_left
from .panel_widgets import Segmented
from .scene_effects import facing
from .widgets import photo_image

SIDE = 1560                     # of the frame a photo is first shown with: the editor's preview
ZOOMS = None, .5, 1., 2.        # None: the whole photo; else screen pixels for one pixel of the photo
KEPT = 8                        # photos whose frame of `SIDE` is held (about 16 MB each)
FULL_KEPT, FULL_MEMORY = 3, 512 << 20       # photos held at full size; beside the two on screen only as far as this goes
WORKING = 7                     # RGB16 frames a photo takes while it is developed at full size (measured: 40 MP X-Trans 7.4, 60 MP Bayer 5.2)
SPARE = 512 << 20               # bytes that stay free for everything else
UNUSED = 60_000                 # ms after the comparison was closed: its pictures are given back
FEW = 6_000_000                 # pixels: up to here a picture is made smaller from all of them while it is drawn (some ms, once)

LEFT, RIGHT = 0, 1


# ---- pictures, on worker threads ----------------------------------------------------------------------------------------

def picture(pixels):
    """A finished frame as a `QImage` of 8 bits a channel, with the rounding the canvas has when it draws one."""
    if pixels.dtype == np.uint8:
        pixels = np.ascontiguousarray(pixels)
        return QImage(pixels.data, pixels.shape[1], pixels.shape[0], pixels.strides[0], QImage.Format.Format_RGB888).copy()
    height, width = pixels.shape[:2]
    image = QImage(width, height, QImage.Format.Format_RGB888)
    if image.isNull():
        raise MemoryError('no room for the picture')
    rows = np.lib.stride_tricks.as_strided(np.frombuffer(image.bits(), np.uint8), (height, width * 3), (image.bytesPerLine(), 1))
    for top in range(0, height, 256):               # (in strips: the 64 bit picture of 40 MP would take 320 MB)
        part = photo_image(pixels[top:top + 256]).convertToFormat(QImage.Format.Format_RGB32).convertToFormat(
            QImage.Format.Format_RGB888)
        rows[top:top + part.height()] = np.lib.stride_tricks.as_strided(
            np.frombuffer(part.constBits(), np.uint8), (part.height(), width * 3), (part.bytesPerLine(), 1))
    del rows
    return image


def full_size(size, settings):
    """(width, height) of the finished picture of a photo of `size`: through its geometry, inside its crop."""
    return cropped_size(output_size(settings.geometry, size), settings.crop)


@dataclass(eq=False)
class Developed:
    """One photo with its settings, ready to be rendered at any size."""
    photo: object
    settings: EditSettings
    analysis: object
    match: object
    own: bool = True                    # `photo` was developed for this view, and is not the window's too


def _rendered(developed, native, path, step):
    """The pixels as the single view has them (`MainWindow._start_preview`, `_start_detail`); (they, what was left out)."""
    from .preview import PreviewRenderer
    settings, photo = developed.settings, developed.photo
    portrait = settings.portrait if developed.analysis is not None else type(settings.portrait)(
        v2=settings.portrait.v2, method=settings.portrait.method)
    colour = (developed.match, settings.tone / 100, settings.chroma / 100, settings.skin / 100, settings.grade, settings.match_guard,
              settings.match_regions)
    # (light beams as the file has them, which is what the single view shows once it has settled: rays_final.py)
    optics = colour_range.on_frame(facing(settings.optics, settings.geometry), settings.raw, settings.negative,
                                   colour_range.as_shot_of(photo), path)
    renderer = PreviewRenderer(scopes=False, defer_v2=True, keep_going=True, rays_final=True)
    pixels, _, _, _, mattes = renderer.render(native, colour, optics, portrait, tuple(settings.strokes),
                                              developed.analysis, settings.film, frame_shape=photo.size[::-1], progress=step, lens_path=path,
                                              origin=photo.image)
    return as_shown(pixels, settings.geometry, settings.crop), bool(mattes.get('_skipped'))


def develop(path, settings, step, held=None):
    """(`Developed`, its picture at `SIDE`, whether an effect was left out) of a photo. `held`: (`Photo`, `Analysis` or None, the
    rendered frame or None) of the window."""
    photo, analysis, pixels = held or (None, None, None)
    if photo is None:
        photo = load_photo(path, SIDE, raw_options=settings.raw, negative=settings.negative, keep_wide=True,
                           progress=lambda *_: step())
    step()
    if settings.portrait.in_use and (analysis is None or settings.portrait.needs_pose and not analysis.pose_checked):
        from .retouch import analyze, analyze_pose
        analysis = analyze(photo.image) if analysis is None else analysis
        step()
        analysis = analyze_pose(photo.image, analysis) if settings.portrait.needs_pose else analysis
    developed = Developed(photo, settings, analysis if settings.portrait.in_use else None, _match(path, settings),
                          held is None)
    step()
    if pixels is not None:
        return developed, picture(as_shown(pixels, settings.geometry, settings.crop)), False
    pixels, skipped = _rendered(developed, photo.image, path, lambda *_: step())
    return developed, picture(pixels), skipped


def widen(path, developed, step):
    """The picture from the half-size frame a RAW's decoder makes anyway (`Photo.wide`): all there is to see at 50 %, and at 100 % a
    good deal more than the small frame has while the full size is developed."""
    return picture(_rendered(developed, developed.photo.wide, path, lambda *_: step())[0])


class NoRoom(Exception):
    """Not enough memory for a photo at full size just now."""


def enlarge(path, developed, step, spare=SPARE):
    """The picture at full size: a pixel of it is one of the photo."""
    width, height = developed.photo.size
    free = available_bytes()
    if free is not None and free < width * height * 6 * WORKING + spare:
        raise NoRoom
    try:
        native = load_photo(path, raw_options=developed.settings.raw, negative=developed.settings.negative,
                            progress=lambda *_: step()).image
        step()
        return picture(_rendered(developed, native, path, lambda *_: step())[0])
    except Exception as error:
        if is_memory_error(error):
            raise NoRoom from error
        raise


def quick(path, settings):
    """The camera's own JPEG, turned and cropped as the photo is, to look at meanwhile; None: there is none that is quick to read."""
    pixels = quick_preview(path, 1600)
    return picture(as_shown(pixels, settings.geometry, settings.crop)) if pixels is not None else None


def eyes_on(path, signature, image, settings, kept, stopped):
    """Where the eyes to look at are in the finished picture, the main face's first, in fractions of it; () when none was found.
    `image`: the developed frame; `kept`: `Eyes._kept`, which asks the store."""
    known = kept('get', path, signature) if signature is not None else None
    if known is not None and min(known.size) <= 0:
        known = None
    if known is None:
        known = eyes.find(path, cancelled=stopped)
        if known is not None and signature is not None:
            kept('put', path, signature, known)
    there = eyes.find_in(image, known)
    found = known or there
    if found is None or found.source != 'user' and not (found.source in ('faces', 'camera') and found.faces and found.faces[0].eyes):
        return ()
    points = [developed_place(place, known, there) for place in places(found)] if known is not None else places(found)
    height, width = image.shape[:2]
    matrix, (left, top, right, bottom) = unit_matrix(settings.geometry, width, height), valid(settings.crop)
    out = []
    for x, y in points:
        x, y, w = matrix @ (x, y, 1.)
        if w > 1e-6:
            x, y = (x / w - left) / (right - left), (y / w - top) / (bottom - top)
            if 0 <= x <= 1 and 0 <= y <= 1:
                out.append((float(x), float(y)))
    return tuple(out)


# ---- what is held of a photo ------------------------------------------------------------------------------------------

@dataclass(eq=False)
class Entry:
    stamp: int                          # `Edit.edit_stamp` of the settings it was made with
    file: object = None                 # what was read: two versions of a photo have an entry each and one file
    size: tuple | None = None           # of the finished picture at full size
    quick: QImage | None = None
    small: QImage | None = None
    wide: QImage | None = None
    full: QImage | None = None
    developed: Developed | None = None
    eyes: tuple | None = None           # None: not looked for yet
    failed: set = field(default_factory=set)    # the kinds of work that ended with an error
    note: str = ''
    fitted: tuple | None = None         # ((picture, width, height), the picture made that small)
    ahead: bool = False                 # there was no room for it at full size ahead of time

    def best(self, width=None):
        """The smallest picture that has `width` pixels across, else the largest there is."""
        there = [image for image in (self.quick if self.small is None else self.small, self.wide, self.full) if image is not None]
        return next((image for image in there if width is not None and image.width() >= width), there[-1] if there else None)


@dataclass(eq=False)
class Pane:
    shot: object = None
    zoom: float | None = None
    centre: tuple = (.5, .5)            # the place of the picture in the middle of the pane, in fractions
    moved: bool = False                 # by hand, since it was brought to the eye


@dataclass(eq=False)
class Work:
    kind: str
    shot: object
    stop: Event


# ---- the picture on the stage ---------------------------------------------------------------------------------------------

class CompareView(QWidget):
    """Both photos. A click makes one the active one (gold frame): stars and flags go to it. Dragging moves both, with Shift
    the one under the pointer; the wheel goes between the sizes; a double click to 100 % there and back."""

    def __init__(self, compare):
        super().__init__()
        self.wheel_here = True          # (widgets.WheelGuard)
        self.compare = compare
        self.setObjectName('Pane')
        self.setAccessibleName('兩張並排比較')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(340, 240)
        self.setCursor(QCursor(Qt.CursorShape.OpenHandCursor))
        self.drag, self.wheel, self.spread = None, 0, 1.        # (`spread`: how far two fingers were spread since the last step)

    # where things are, in device pixels
    def boxes(self):
        """The two panes (logical pixels)."""
        half = (self.width() - 4) // 2
        return QRect(0, 0, half, self.height()), QRect(self.width() - half, 0, half, self.height())

    def room(self, side):
        """(width, height) of a pane in device pixels, without its frame."""
        dpr, box = self.devicePixelRatioF(), self.boxes()[side]
        return max(1, round((box.width() - 4) * dpr)), max(1, round((box.height() - 4) * dpr))

    def scale(self, side):
        """Screen pixels for one pixel of the photo; None while its size is not known."""
        pane = self.compare.panes[side]
        size = self.compare.size_of(pane.shot)
        if size is None:
            return None
        whole = min(1., *(room / length for room, length in zip(self.room(side), size)))
        return whole if pane.zoom is None or pane.zoom < whole else pane.zoom

    def origin(self, side):
        """Where (device pixels of the pane) the upper left corner of the picture is."""
        size, scale = self.compare.size_of(self.compare.panes[side].shot), self.scale(side)
        return tuple(round((room - length * scale) / 2 if length * scale <= room else room / 2 - at * length * scale)
                     for room, length, at in zip(self.room(side), size, self.compare.panes[side].centre))

    def side_at(self, pos):
        return LEFT if pos.x() < self.width() / 2 else RIGHT

    def inside(self, side, pos):
        """A position of the widget in device pixels of a pane."""
        dpr, box = self.devicePixelRatioF(), self.boxes()[side]
        return (pos.x() - box.left() - 2) * dpr, (pos.y() - box.top() - 2) * dpr

    # drawing
    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), GROUND)
        font = painter.font()
        font.setPixelSize(11)
        painter.setFont(font)
        for side, box in enumerate(self.boxes()):
            painter.save()
            painter.setClipRect(box)
            self._paint(painter, side, box)
            painter.restore()
            active = side == self.compare.active and self.compare.panes[side].shot is not None
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(GOLD if active else QUIET.darker(260), 2))
            painter.drawRect(box.adjusted(1, 1, -1, -1))

    def _paint(self, painter, side, box):
        compare, pane = self.compare, self.compare.panes[side]
        shot = pane.shot
        area = box.adjusted(9, 9, -9, -9)
        if shot is None:
            painter.setPen(QUIET)
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, tr('沒有其他照片'))
            return
        entry = compare.entries.get(shot.path)
        image = entry.best() if entry is not None else None
        scale = self.scale(side)
        if image is not None and scale is not None:
            self._draw(painter, side, box, entry, scale)
        else:
            self._draw_waiting(painter, box, shot, image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        right = area.right()
        if scale is not None and entry.developed is not None:
            right = _pill(painter, f'{scale:.0%}', right=right, top=area.top()).left() - 6
        top = _pill(painter, compare.role(side), left=area.left(), top=area.top(), ink=INK, room=right - area.left()).bottom() + 5
        note = compare.note(side)
        if note:
            _pill(painter, tr(note), left=area.left(), top=top, room=area.width())
        mark = shot.catalog_mark
        parts = [part for part in ({1: '⚑', -1: '✕'}.get(mark.flag, ''), '★' * mark.rating) if part]
        left = area.left()
        if parts:
            left = _pill(painter, ' '.join(parts), left=left, bottom=area.bottom(), ink=GOLD).right() + 6
        _pill(painter, shot.title, left=left, bottom=area.bottom(), room=max(30, area.right() - left))

    def _draw(self, painter, side, box, entry, scale):
        """The picture at its place: pixel for pixel at 100 %, made smaller from all of its pixels below."""
        dpr, size, origin = self.devicePixelRatioF(), entry.size, self.origin(side)
        image = entry.best(size[0] * scale)
        painter.save()
        painter.translate(box.left() + 2, box.top() + 2)
        painter.scale(1 / dpr, 1 / dpr)
        room = self.room(side)
        painter.setClipRect(QRect(0, 0, *room), Qt.ClipOperation.IntersectClip)
        width, height = max(1, round(size[0] * scale)), max(1, round(size[1] * scale))
        if width <= room[0] and height <= room[1] and image.width() * image.height() <= FEW:
            key = image, width, height
            if entry.fitted is None or entry.fitted[0] != key:
                entry.fitted = key, (image if image.width() == width and image.height() == height else image.scaled(
                    width, height, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation))
            painter.drawImage(origin[0], origin[1], entry.fitted[1])
        else:
            across, down = image.width() / width, image.height() / height
            exact = image.width() == width and image.height() == height
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, not exact)
            x0, y0 = max(0, -origin[0]), max(0, -origin[1])
            x1, y1 = min(width, room[0] - origin[0]), min(height, room[1] - origin[1])
            if x1 > x0 and y1 > y0:
                painter.drawImage(QRectF(origin[0] + x0, origin[1] + y0, x1 - x0, y1 - y0), image,
                                  QRectF(x0 * across, y0 * down, (x1 - x0) * across, (y1 - y0) * down))
        painter.restore()

    def _draw_waiting(self, painter, box, shot, image):
        """Until anything was read: the photo's thumbnail."""
        pixmap = self.compare.window._first_look(shot) if image is None else None
        source = pixmap if image is None else image
        if source is None or source.isNull():
            return
        size = source.size().scaled(box.size() - box.size() / 24, Qt.AspectRatioMode.KeepAspectRatio)
        place = QRect(box.x() + (box.width() - size.width()) // 2, box.y() + (box.height() - size.height()) // 2,
                      size.width(), size.height())
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(place, source) if image is None else painter.drawImage(place, source)

    # the mouse
    def mousePressEvent(self, event):
        side = self.side_at(event.position())
        if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton):
            self.compare.activate(side)
        if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton):
            self.drag = side, event.position()
            self.setCursor(QCursor(Qt.CursorShape.ClosedHandCursor))

    def mouseMoveEvent(self, event):
        if self.drag is None:
            return
        side, last = self.drag
        dpr, pos = self.devicePixelRatioF(), event.position()
        self.drag = side, pos
        self.compare.move(side, (pos.x() - last.x()) * dpr, (pos.y() - last.y()) * dpr,
                          alone=bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))

    def mouseReleaseEvent(self, _event):
        self.drag = None
        self.setCursor(QCursor(Qt.CursorShape.OpenHandCursor))

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            side = self.side_at(event.position())
            self.compare.toggle_zoom(side, self.inside(side, event.position()))

    def wheelEvent(self, event):
        slid = touchpad.slide(event)
        if slid is not None:                    # two fingers on a touchpad take the picture along, as in the single view (touchpad.py)
            dpr = self.devicePixelRatioF()
            self.compare.move(self.side_at(event.position()), slid.x() * dpr, slid.y() * dpr,
                              alone=bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            event.accept()
            return
        self.wheel += event.angleDelta().y()
        if abs(self.wheel) >= 120:
            side = self.side_at(event.position())
            self.compare.zoom_step(1 if self.wheel > 0 else -1, side, self.inside(side, event.position()))
            self.wheel = 0
        event.accept()

    def contextMenuEvent(self, event):
        self.drag = None
        self.compare.menu(event.globalPos())

    # the keys that are of this view alone (the others: `Compare.takes`)
    def event(self, event):
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            self.compare.activate(1 - self.compare.active)
            return True
        if event.type() == QEvent.Type.DevicePixelRatioChange:
            self.compare.feed()
        elif touchpad.owned(event):             # there are fixed sizes: the fingers go from one to the next (as in eye_view.py)
            spread = touchpad.pinch(self, event)
            self.spread = self.spread * spread[0] if spread is not None else 1.
            if not 1 / touchpad.STEP < self.spread < touchpad.STEP:
                side = self.side_at(spread[1])
                self.compare.zoom_step(1 if self.spread > 1 else -1, side, self.inside(side, spread[1]))
                self.spread = 1.
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Up:
            self.compare.promote()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.compare.window._show_single()
        elif event.key() == Qt.Key.Key_Escape:
            self.compare.leave()
        else:
            super().keyPressEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.compare.feed()


# ---- the window's part ------------------------------------------------------------------------------------------------------

class Compare(QObject):
    """While it is open the window is as in the grid (`gallery_open`): no photo is opened, and what the panels, the menus and
    the keys do goes to the active photo, which is the current one of the list."""

    def __init__(self, window):
        super().__init__(window)
        self.window, self.on = window, False
        self.panes, self.active = (Pane(), Pane()), RIGHT
        self.among = None               # the photos that were selected, when there were more than two; None: the whole list
        self.at = 0                     # the place of the right photo among those that can be there
        self.linked, self.to_eyes, self.face = True, False, 0
        self.back, self.selection = 'grid', ()
        self.entries = OrderedDict()    # `Edit.path` -> Entry: a virtual copy has its own
        self.ready = {}                 # path -> what the window has of a photo, for `develop`
        self.heavy = self.light = None  # the Work under way: developing (one at a time, for the memory's sake), camera JPEGs
        self.pools = {}
        for name in ('heavy', 'light'):
            pool = self.pools[name] = QThreadPool(self)
            pool.setMaxThreadCount(1)
            if sys.platform == 'darwin':
                pool.setStackSize(8 * 1024 * 1024)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._feed)
        self.unused = QTimer(self)
        self.unused.setSingleShot(True)
        self.unused.setInterval(UNUSED)
        self.unused.timeout.connect(self._give_back)
        self.view = self.bar = None

    # ---- the controls
    def build_view(self):
        self.view = CompareView(self)
        return self.view

    def build_bar(self):
        """The row under the two photos."""
        self.bar = QWidget()
        row = QHBoxLayout(self.bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)

        def make(text, action, tip, checkable=False, role='Quiet', sign=None):
            button = SignButton(text, sign) if sign is not None else QPushButton(text)
            if role:
                button.setObjectName(role)
            button.setCheckable(checkable)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            button.clicked.connect(action)
            set_tooltip(button, tip)
            row.addWidget(button)
            return button
        self.keep_button = make('換到左邊', lambda: self.promote(), '右邊的照片換到左邊留著比，右邊換成下一張（↑）', sign=to_the_left)
        self.swap_button = make('左右互換', lambda: self.swap(), '兩張照片左右互換', sign=swap)
        row.addStretch(1)
        self.link_button = make('連動', lambda on: self.set_linked(on), '放大和移動時兩張一起動；按住 Shift 拖曳只移動一張', True, 'Tab', sign=linked)
        self.eyes_button = make('對齊眼睛', lambda on: self.set_to_eyes(on), '兩張都移到自己的眼睛，同樣的放大倍率（Y）；N 換下一張臉', True, 'Tab', sign=eye)
        self.zoom_choice = Segmented(['全圖', '50%', '100%', '200%'], '顯示比例')
        for button in self.zoom_choice.findChildren(QPushButton):
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.zoom_choice.changed.connect(lambda index: self.zoom_to(ZOOMS[index]))
        row.addWidget(self.zoom_choice)
        self.back_button = make('返回', lambda: self.leave(), '回到原來的檢視（Esc）', role='')
        self.fit = NarrowRow(self.bar, row, (self.swap_button, self.keep_button, self.link_button, self.eyes_button))
        self._sync_bar()
        return self.bar

    def _sync_bar(self):
        if self.bar is None:
            return
        both = self.panes[RIGHT].shot is not None
        for button in (self.keep_button, self.swap_button):
            button.setEnabled(both)
        self.link_button.setChecked(self.linked)
        self.eyes_button.setChecked(self.to_eyes)
        zoom = self.panes[self.active].zoom
        self.zoom_choice.set_index(ZOOMS.index(zoom) if zoom in ZOOMS else 0)

    def sync_workspace(self):
        """At the end of `MainWindow._sync_workspace`."""
        self.bar.setVisible(self.on)
        if self.on:
            self.window.catalog_bar.setVisible(False)   # (the room is for the photos; the filters are those of the grid)

    def retranslate(self):
        self.view.update()

    # ---- in and out
    def toggle(self):
        self.leave() if self.on else self.enter()

    def enter(self):
        window = self.window
        if self.on or window.closing:
            return
        photos, selected = window.photos, window._selected_photos()
        if len(photos) < 2:
            window._message('兩張並排需要至少兩張照片。')
            window._sync_view_switch()
            return
        window._cancel_grade_tool()                     # (as for the eye: a tool for the photo that is not shown now took Esc first)
        if window.lens_panel.tool is not None:
            window.lens_panel.choose(None)
        current = window.current if window.current in photos else photos[max(0, window.list.currentRow())]
        self.among = selected if len(selected) > 2 else None
        if len(selected) > 1:
            left, right = selected[:2]
        else:
            row = photos.index(current)
            left, right = (current, photos[row + 1]) if row + 1 < len(photos) else (photos[row - 1], current)
        self.back, self.selection = 'grid' if window.gallery_open else 'single', selected
        self.ready.clear()
        if (not window.gallery_open and window.current is not None and window.current.photo is not None and window.drag_edit is None
                and window.current.decoded_options == (window.current.raw, window.current.negative)):
            shot = window.current
            settled = (window.preview_pixels if window.last_preview == window.preview_revision and not window.preview_running
                       and window._own_look(shot) and not window.display_ai_mattes.get('_skipped')
                       and '_rays_waiting' not in window.display_ai_mattes else None)
            self.ready[shot.path] = shot.edit_stamp, (shot.photo, shot.analysis, settled)
        window._set_gallery(True)
        self.on = True
        self.unused.stop()
        self.face = 0
        for entry in self.entries.values():
            entry.failed.clear()                        # (a file may be back)
        for pane, shot in zip(self.panes, (left, right)):
            pane.shot, pane.moved = shot, False
        self.at = self._candidates().index(right)
        self.active = RIGHT if self.among is not None or right is current else LEFT
        window.stage_stack.setCurrentWidget(self.view)
        window._sync_workspace()
        self._sync_bar()
        self.view.setFocus()
        self._follow()
        self.feed()

    def leave(self):
        """Back to where it was opened: the grid, or the active photo alone."""
        if not self.on:
            return
        if self.back == 'single':
            self.window._set_gallery(False)
        else:
            self.end()

    def end(self):
        """It is over (`MainWindow._set_gallery`, whatever the stage shows next)."""
        if not self.on:
            return
        window, self.on = self.window, False
        self._stop_all()
        self.timer.stop()
        self.unused.start()
        for entry in self.entries.values():
            self._make_small(entry)
        window.stage_stack.setCurrentWidget(window.gallery)
        self._select_again()
        window._sync_workspace()
        window.gallery.setFocus()

    def _select_again(self):
        """The photos that were selected are selected again, the active one is the current one."""
        window = self.window
        chosen = set(self.selection) if len(self.selection) > 1 else set()
        if self.panes[self.active].shot not in chosen:
            return
        for shot in chosen:
            if shot.entry.listWidget() is window.list and not shot.entry.isSelected():
                shot.entry.setSelected(True)

    def escape(self):
        """Esc, wherever the keyboard is. True: it was for this view."""
        if not self.on:
            return False
        self.leave()
        return True

    def stop(self):
        """The window closes."""
        self._stop_all()
        self.timer.stop()
        self.unused.stop()

    def _stop_all(self):
        for work in (self.heavy, self.light):
            if work is not None:
                work.stop.set()

    def _give_back(self):
        if self.on:
            return
        self.entries.clear()
        self.ready.clear()

    # ---- which photos
    def _candidates(self):
        """The photos that can be on the right, in the order of the list."""
        photos, among = self.window.photos, set(self.among) if self.among is not None else None
        left = self.panes[LEFT].shot
        return [shot for shot in photos if shot is not left and (among is None or shot in among)]

    def step(self, direction):
        """The next or the last photo on the right."""
        there, now = self._candidates(), self.panes[RIGHT].shot
        if not there:
            return
        if now in there:
            row = there.index(now) + direction
        else:                                           # (it has left the list: the next one has moved to its place)
            row = self.at if direction > 0 else self.at - 1
        if not 0 <= row < len(there):
            self.window._message('沒有下一張照片了。' if direction > 0 else '這是第一張。')
            return
        self.at = row
        self._show(RIGHT, there[row])
        self.activate(RIGHT, again=True)

    def _show(self, side, shot):
        pane = self.panes[side]
        pane.shot, pane.moved = shot, False
        if self.to_eyes:
            self._bring_to_eye(side)
        self._sync_bar()
        self.view.update()
        self.feed()

    def promote(self):
        """The photo on the right is the one to hold the others against: to the left, and the next one comes."""
        right = self.panes[RIGHT].shot
        if right is None:
            return
        before = self._candidates()
        row = before.index(right) if right in before else self.at
        following = next((shot for shot in before[row + 1:]), None) or next(iter(reversed(before[:row])), None)
        former, (left, other) = self.panes[LEFT].shot, self.panes
        left.shot, left.zoom, left.centre, left.moved = right, other.zoom, other.centre, other.moved
        there = self._candidates()
        following = following or (former if former in there else None)
        self.at = there.index(following) if following in there else 0
        self._show(RIGHT, following)
        self.activate(RIGHT if following is not None else LEFT, again=True)

    def swap(self):
        left, right = self.panes
        if right.shot is None:
            return
        self.panes = right, left
        there = self._candidates()
        self.at = there.index(left.shot) if left.shot in there else 0
        self.activate(1 - self.active, again=True)
        self.view.update()

    def activate(self, side, again=False):
        if self.panes[side].shot is None or side == self.active and not again:
            return
        self.active = side
        self._sync_bar()
        self._follow()
        self.view.update()

    def _follow(self):
        """The active photo is the current one of the list: the panels and the menus are about it."""
        window, shot = self.window, self.panes[self.active].shot
        if shot is not None and shot.entry.listWidget() is window.list and (window.current is not shot
                                                                          or len(window.list.selectedItems()) != 1):
            window.list.setCurrentItem(shot.entry, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        elif shot is not None and window.current is not shot:
            window.capture_line.show_photo(shot.file)   # (a filter has taken it out of the list: its numbers all the same)
            set_text(window.file_status, shot.title)

    def marking(self):
        """The photos stars and flags go to, or None when it is the selected ones as ever."""
        shot = self.panes[self.active].shot if self.on else None
        return [shot] if shot is not None else None

    # ---- kept in step with the window
    def sync(self):
        """Settings may have changed (an undo, a paste, a slider)."""
        shot = self.panes[self.active].shot if self.on else None
        if shot is not None and self.window.current is not shot:        # (taken out of the list, see `_follow`)
            set_text(self.window.file_status, shot.title)
        if self.on and any(pane.shot is not None and self._stale(pane.shot) for pane in self.panes):
            self.feed()

    def update(self):
        if self.on:
            self.view.update()

    def list_changed(self):
        """The list was put together again. A photo a filter has taken away because of the stars just given stays where it is; one
        that was deleted or removed makes room."""
        if not self.on:
            return
        window, here = self.window, set(self.window.display_paths)
        gone = [pane.shot is not None and (pane.shot.path not in here or window.photo_index.get(pane.shot.path) is not pane.shot)
                for pane in self.panes]
        if any(gone):
            there = [shot for shot in window.photos if (self.among is None or shot in self.among)
                     and shot not in [pane.shot for pane, lost in zip(self.panes, gone) if not lost]]
            following = there[min(self.at, len(there) - 1):] + there[:self.at][::-1] if there else []
            shots = [None if lost else pane.shot for pane, lost in zip(self.panes, gone)]
            if shots[LEFT] is None:
                shots = [shots[RIGHT], None]
            shots = [shot or (following.pop(0) if following else None) for shot in shots]
            if shots[LEFT] is None:
                self.end()
                return
            for pane, shot in zip(self.panes, shots):
                if pane.shot is not shot:
                    pane.shot, pane.moved = shot, False
            if self.panes[self.active].shot is None:
                self.active = LEFT
            there = self._candidates()
            self.at = there.index(shots[RIGHT]) if shots[RIGHT] in there else 0
        self._sync_bar()
        QTimer.singleShot(0, self, lambda: self._follow() if self.on else None)     # (the list is being shown just now)
        self.view.update()
        self.feed()

    # ---- size and place
    def size_of(self, shot):
        entry = self.entries.get(shot.path) if shot is not None else None
        return entry.size if entry is not None else None

    def _sides(self, side, alone=False):
        return (side,) if alone or not self.linked else (LEFT, RIGHT)

    def move(self, side, across, down, alone=False):
        """By so many screen pixels; the other one goes along by as many."""
        for each in self._sides(side, alone):
            pane, size, scale = self.panes[each], self.size_of(self.panes[each].shot), self.view.scale(each)
            if scale is None:
                continue
            room = self.view.room(each)
            step = [0. if length * scale <= wide else by / (length * scale)
                    for by, length, wide in zip((across, down), size, room)]
            if any(step):
                pane.centre = tuple(min(max(at - by, 0.), 1.) for at, by in zip(pane.centre, step))
                pane.moved = True
        self.view.update()

    def zoom_to(self, zoom, side=None, at=None):
        """`at`: the place of the pane `side` (device pixels) that stays where it is, in both of them; else the middle."""
        side = self.active if side is None else side
        for each in self._sides(side):
            pane, size, before = self.panes[each], self.size_of(self.panes[each].shot), self.view.scale(each)
            if size is not None and at is not None:
                origin = self.view.origin(each)
                place = [(where - start) / (length * before) for where, start, length in zip(at, origin, size)]
                pane.zoom = zoom
                after, room = self.view.scale(each), self.view.room(each)
                pane.centre = tuple(min(max(point - (where - wide / 2) / (length * after), 0.), 1.)
                                    for point, where, wide, length in zip(place, at, room, size))
                pane.moved = True
            pane.zoom = zoom
        self._sync_bar()
        self.view.update()
        self.feed()

    def zoom_step(self, direction, side=None, at=None):
        side = self.active if side is None else side
        now = self.view.scale(side)
        if now is None:
            return
        whole = self.panes[side].zoom is None
        steps = [zoom for zoom in ZOOMS[1:] if (zoom > now * 1.01 if direction > 0 else zoom < now * .99)]
        if direction > 0 and steps:
            self.zoom_to(steps[0], side, at)
        elif direction < 0 and not whole:
            smallest = min(1., *(room / length for room, length in zip(self.view.room(side), self.size_of(self.panes[side].shot))))
            self.zoom_to(steps[-1] if steps and steps[-1] > smallest else None, side, at)

    def toggle_zoom(self, side=None, at=None):
        side = self.active if side is None else side
        self.zoom_to(1. if self.panes[side].zoom is None else None, side, at)

    def set_linked(self, on):
        self.linked = bool(on)
        if self.linked:                                 # (the same size again; where each one is stays)
            self.panes[1 - self.active].zoom = self.panes[self.active].zoom
        self._sync_bar()
        self.view.update()
        self.feed()

    # ---- the eyes
    def set_to_eyes(self, on):
        self.to_eyes = bool(on)
        if self.to_eyes:
            for side, pane in enumerate(self.panes):
                pane.moved = False
                if pane.zoom is None:
                    pane.zoom = 1.
                self._bring_to_eye(side)
        self._sync_bar()
        self.view.update()
        self.feed()

    def _bring_to_eye(self, side):
        pane = self.panes[side]
        entry = self.entries.get(pane.shot.path) if pane.shot is not None else None
        if entry is not None and entry.eyes and not pane.moved:
            pane.centre = entry.eyes[self.face % len(entry.eyes)]

    def next_face(self):
        if self.to_eyes:
            self.face += 1
            for side, pane in enumerate(self.panes):
                pane.moved = False
                self._bring_to_eye(side)
            self.view.update()

    # ---- keys, as `shortcuts.COMMANDS` names what they do
    def takes(self, name):
        """What a key of the table does while the two photos are shown. False: what it does everywhere."""
        if not self.on:
            return False
        own = {'previous': lambda: self.step(-1), 'next': lambda: self.step(1), 'zoom_toggle': self.toggle_zoom,
               'zoom_in': lambda: self.zoom_step(1), 'zoom_out': lambda: self.zoom_step(-1),
               'eyes': lambda: self.set_to_eyes(not self.to_eyes), 'next_face': self.next_face}.get(name)
        if own is None:
            return False
        own()
        return True

    def menu(self, position):
        window = self.window
        menu = QMenu(self.view)
        for name in ('pick', 'reject', 'unflag'):
            menu.addAction(window.key_actions[name])
        menu.addAction(window.rating_menu.menuAction())     # (not `addMenu`: the menu would go with this one)
        menu.addSeparator()
        for title, action in (('換到左邊', self.promote), ('左右互換', self.swap), ('單張檢視', window._show_single)):
            menu.addAction(title).triggered.connect(lambda _=False, action=action: action())
        exec_localized(menu, position)

    # ---- words
    def role(self, side):
        if side == LEFT:
            return tr('固定')
        there = self._candidates()
        shot = self.panes[side].shot
        return tr(f'候選 {there.index(shot) + 1} / {len(there)}') if shot in there else tr('候選')

    def note(self, side):
        """What is to be said about the picture: that a better one is coming, or that none is."""
        pane = self.panes[side]
        entry = self.entries.get(pane.shot.path)
        if entry is None:
            return '讀取照片…'
        if entry.note and entry.small is None:
            return entry.note
        if entry.small is None:
            return '相機 JPEG，正在顯影…' if entry.quick is not None else '讀取照片…'
        if self._lacks(side):
            return entry.note or '讀取原尺寸…'
        if self.to_eyes:
            if entry.eyes is None and 'eyes' not in entry.failed:
                return '尋找眼睛…'
            if not entry.eyes:
                return '沒有找到眼睛'
        return entry.note

    # ---- the work in the background
    def _stale(self, shot):
        entry = self.entries.get(shot.path)
        return entry is not None and entry.stamp != shot.edit_stamp

    def _lacks(self, side):
        """The larger pictures the pane needs and has not, in the order they are made: 'wide', 'full'."""
        pane, scale = self.panes[side], self.view.scale(side)
        entry = self.entries.get(pane.shot.path)
        if entry is None or entry.small is None or scale is None:
            return ()
        # (the whole photo a tenth larger than its frame is no reason to develop it anew; at 100 % every pixel is its own)
        need, photo = entry.size[0] * scale * (.9 if pane.zoom is None else 1), entry.developed.photo
        if entry.small.width() >= need or entry.full is not None:
            return ()
        half = entry.size[0] * photo.wide_shape[1] / photo.size[0] if entry.wide is not None or photo.wide is not None else 0
        return (*(('wide',) if entry.wide is None and photo.wide is not None and half > entry.small.width() else ()),
                *(('full',) if half < need * .99 else ()))

    def feed(self):
        """Look for work in a moment, once however often it is asked for."""
        if self.on and not self.timer.isActive():
            self.timer.start(0)

    def _wanted(self):
        """The photos in the order they are needed: the two that are shown, the active one first; the next one, the last one."""
        shown = [self.panes[side].shot for side in (self.active, 1 - self.active) if self.panes[side].shot is not None]
        there, right = self._candidates(), self.panes[RIGHT].shot
        row = there.index(right) if right in there else self.at - 1
        near = [there[at] for at in (row + 1, row - 1) if 0 <= at < len(there)]
        return shown, [shot for shot in near if shot not in shown]

    def _next_heavy(self):
        """(kind, photo) of the developing that comes next, or None."""
        shown, near = self._wanted()
        have = lambda shot, kind: self.entries.get(shot.path) is not None and (                             # noqa: E731
            kind in self.entries[shot.path].failed or getattr(self.entries[shot.path], kind) is not None)
        for shot in shown:
            if not have(shot, 'small') or self._stale(shot) and 'small' not in self.entries[shot.path].failed:
                return 'small', shot
        if self.to_eyes:
            for shot in shown:
                if not have(shot, 'eyes') and self.entries[shot.path].developed is not None:
                    return 'eyes', shot
        for side in (self.active, 1 - self.active):
            shot = self.panes[side].shot
            for kind in self._lacks(side) if shot is not None else ():
                if kind not in self.entries[shot.path].failed:
                    return kind, shot
        for shot in near:
            if not have(shot, 'small') or self._stale(shot) and 'small' not in self.entries[shot.path].failed:
                return 'small', shot
            if self.to_eyes and not have(shot, 'eyes') and self.entries[shot.path].developed is not None:
                return 'eyes', shot
        # At 100 % the next one is made large ahead of time, when there is room for it.
        right = self.panes[RIGHT]
        entry = self.entries[near[0].path] if near and right.shot is not None and right.zoom is not None else None
        if (entry is not None and entry.developed is not None and not entry.ahead and entry.full is None and 'full' not in entry.failed
                and entry.small.width() < entry.size[0] * right.zoom):
            return 'full', near[0]
        return None

    def _next_light(self):
        shown, near = self._wanted()
        for shot in (*shown, *near):
            entry = self.entries.get(shot.path)
            if shot.path not in self.ready and (
                    entry is None or entry.quick is None and entry.small is None and 'quick' not in entry.failed):
                return 'quick', shot
        return None

    def _feed(self):
        if not self.on or self.window.closing or self.window.closed:
            return
        shown, near = self._wanted()
        for name, choose in (('light', self._next_light), ('heavy', self._next_heavy)):
            work = getattr(self, name)
            if work is not None:
                if work.shot not in shown and work.shot not in near or self._stale(work.shot) and work.kind != 'quick':
                    work.stop.set()                     # (it ends at its next step; then the next one is chosen)
                continue
            following = choose()
            if following is not None:
                self._start(name, *following)

    def _entry(self, shot):
        entry = self.entries.get(shot.path)
        if entry is None:
            entry = self.entries[shot.path] = Entry(shot.edit_stamp, shot.file)
        self.entries.move_to_end(shot.path)
        return entry

    def _start(self, name, kind, shot):
        window, entry, stamp = self.window, self._entry(shot), shot.edit_stamp
        path, signature, stop = shot.file, shot.signature, Event()
        settings = EditSettings.from_edit(shot) if shot.settings_ready else None
        held = self.ready.pop(shot.path, None) if kind == 'small' else None
        held = held[1] if held is not None and held[0] == stamp else None
        if kind == 'small' and held is None and settings is not None:
            held = self._developed_alike(path, settings)
        shared = held is not None and any(other.developed is not None and other.developed.photo is held[0]
                                          for other in self.entries.values())
        developed, closing, kept = entry.developed, window.close_stop, window.eyes._kept
        shown = shot in (self.panes[LEFT].shot, self.panes[RIGHT].shot)
        stopped = lambda: stop.is_set() or closing.is_set()                                                   # noqa: E731

        def step():
            if stopped():
                raise CancelledError('stopped')

        def run(_report):
            asked = settings
            if asked is None:                           # (a photo that was never opened: what its file brings along)
                asked = window._settings_brought(path) or EditSettings()
            step()
            if kind == 'quick':
                return quick(path, asked)
            if kind == 'small':
                try:
                    made = develop(path, asked, step, held)
                    made[0].own |= shared
                    return made
                except UnsupportedRaw as reason:
                    return reason
            if kind == 'eyes':
                return eyes_on(path, signature, developed.photo.image, developed.settings, kept, stopped)
            if kind == 'wide':
                return widen(path, developed, step)
            try:
                return enlarge(path, developed, step, SPARE if shown else 2 * SPARE)
            except NoRoom:
                return NoRoom

        work = Work(kind, shot, stop)
        setattr(self, name, work)

        def done(result, error):
            setattr(self, name, None)
            if not stop.is_set() and self.entries.get(shot.path) is entry:
                self._take(kind, shot, entry, stamp, result, error)
            self.feed()
        window._job(run, done, busy=False, pool=self.pools[name])

    def _developed_alike(self, path, settings):
        """A photo beside a virtual copy of itself: one file, and as long as the two are developed alike, one frame."""
        for other in self.entries.values():
            made = other.developed
            if (made is not None and other.file == path and (made.settings.raw, made.settings.negative) == (settings.raw, settings.negative)
                    and made.settings.lens_kept == settings.lens_kept):
                return made.photo, made.analysis, None
        return None

    def _take(self, kind, shot, entry, stamp, result, error):
        """What a worker has made of a photo."""
        if error:
            logging.info('Side by side: %s of %s: %s', kind, shot.title, error[:200])
            entry.failed.add(kind)
            if kind == 'small':
                entry.stamp, entry.note = stamp, '無法讀取'
        elif kind == 'quick':
            entry.quick = result
            if result is None:
                entry.failed.add('quick')
            elif entry.size is None:
                entry.size = result.width(), result.height()        # (until the photo's own is known)
        elif kind == 'small':
            entry.stamp = stamp
            entry.failed.discard('small')
            if isinstance(result, UnsupportedRaw):
                entry.failed.add('small')
                entry.note = '相機 JPEG，不能當 RAW 編輯'
            else:
                entry.developed, entry.small, skipped = result
                entry.size = full_size(entry.developed.photo.size, entry.developed.settings)
                entry.quick = entry.wide = entry.full = entry.fitted = entry.eyes = None
                entry.failed.clear()
                entry.note = '有效果沒有套用（缺少模型）' if skipped else ''
        elif kind == 'eyes':
            entry.eyes = result
            if self.to_eyes:
                for side, pane in enumerate(self.panes):
                    if pane.shot is shot:
                        self._bring_to_eye(side)
        elif result is NoRoom:
            if shot in (self.panes[LEFT].shot, self.panes[RIGHT].shot):
                entry.failed.add('full')
                entry.note = '記憶體不足，顯示較小的畫面'
            else:
                entry.ahead = True
        elif kind == 'wide':
            entry.wide = result
        else:
            entry.full, entry.fitted, entry.size = result, None, (result.width(), result.height())
        self._trim()
        self.view.update()

    def _trim(self):
        """What is held: the two photos on screen always, of the others the ones looked at last."""
        shown = {pane.shot.path for pane in self.panes if pane.shot is not None}
        for path in [path for path in self.entries if path not in shown][:max(0, len(self.entries) - KEPT)]:
            del self.entries[path]
        large = [(path, entry) for path, entry in reversed(self.entries.items()) if entry.full is not None]
        room, left = FULL_MEMORY, FULL_KEPT
        for path, entry in sorted(large, key=lambda item: item[0] not in shown):
            room, left = room - entry.full.sizeInBytes(), left - 1
            if path not in shown and (room < 0 or left < 0):
                entry.full, entry.ahead = None, True
        near = {shot.path for shot in self._wanted()[1]}        # (they keep their half-size frames: one of them is shown soon)
        for path, entry in self.entries.items():
            if path in shown:
                entry.ahead = False
            elif entry.full is None and path not in near and (entry.developed is None or not any(
                    other.developed is not None and other.developed.photo is entry.developed.photo
                    for name, other in self.entries.items() if name in shown | near)):
                self._make_small(entry)

    @staticmethod
    def _make_small(entry):
        """The large pictures of a photo are given back."""
        entry.wide = entry.full = entry.fitted = None
        if entry.developed is not None and entry.developed.own:
            entry.developed.photo.wide = None           # (60 MB for 40 MP)
