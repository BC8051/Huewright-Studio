"""The photo grid's cells (Studio 2.5, 2026-12-22).

The stock icon-mode list sizes every item to its own picture and caption and pins it to the top-left corner of its
grid cell. With portrait and landscape photos in one folder the pictures did not line up, the captions sat at two
heights, and a click only counted on the picture or the caption itself: a cell whose thumbnail had not arrived yet
was a strip of text, 15 px high, in an otherwise dead cell (owner's report and screenshot of 2026-12-22).

Here every cell is the whole grid cell: the picture is centred in a fixed box, the caption is on one line at a fixed
height under it, and the whole cell answers the pointer.

2026-12-24 (owner): a photo that has been edited carries a small badge on its picture, in the grid and in the
film strip (`EDITED_ROLE` on the item; `StripCells` is the film strip's painter).
"""
from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen
from PySide6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from .i18n import tr

EDITED_ROLE = Qt.ItemDataRole.UserRole + 41     # True on the item of a photo whose settings are not the plain ones
COPY_ROLE = Qt.ItemDataRole.UserRole + 42       # 3.2: 1, 2 ... on the item of a virtual copy (virtual_copies.py)
GROUP_ROLE = Qt.ItemDataRole.UserRole + 43      # 3.2: (place, how many, folded) on one of several similar photos (group_view.py)
SHUT_ROLE = Qt.ItemDataRole.UserRole + 44       # 3.2: what is said of eyes that may be shut
MISSING_ROLE = Qt.ItemDataRole.UserRole + 45    # 3.2: True on the item of a photo of an album whose file is not there
SIGNS = EDITED_ROLE, COPY_ROLE, GROUP_ROLE, SHUT_ROLE
BADGE = 16          # side of the "edited" badge
BADGE_BACK, BADGE_EDGE, BADGE_MARK = QColor(18, 19, 21, 225), QColor(245, 204, 156, 150), QColor('#f5cc9c')

MARGIN = 6          # between the cell's edge and its highlight
PADDING = 5         # between the highlight's edge and the picture box
CAPTION = 20        # height of the caption line
SELECTED, HOVER = QColor('#42372b'), QColor('#26282b')
TEXT, TEXT_SELECTED = QColor('#d9d9d9'), QColor('#f5cc9c')
EMPTY, EMPTY_EDGE = QColor('#1f2123'), QColor('#2c2e31')


def picture_box(cell):
    """Where a cell's picture may be: the cell less its margins and the caption line."""
    inner = cell.adjusted(MARGIN + PADDING, MARGIN + PADDING, -(MARGIN + PADDING), -(MARGIN + PADDING))
    return QRect(inner.left(), inner.top(), inner.width(), inner.height() - CAPTION)


def caption_box(cell):
    inner = cell.adjusted(MARGIN + PADDING, MARGIN + PADDING, -(MARGIN + PADDING), -(MARGIN + PADDING))
    return QRect(inner.left(), inner.bottom() + 1 - CAPTION, inner.width(), CAPTION)


def fitted(box, size):
    """`size` scaled down (never up) to fit `box`, centred in it."""
    if size.isEmpty():
        return QRect()
    scaled = size.scaled(box.size(), Qt.AspectRatioMode.KeepAspectRatio) if (
        size.width() > box.width() or size.height() > box.height()) else size
    return QRect(box.left() + (box.width() - scaled.width()) // 2, box.top() + (box.height() - scaled.height()) // 2,
                 scaled.width(), scaled.height())


def badge_rect(picture):
    """Where the "edited" badge sits on a picture: inside its lower right corner."""
    return QRect(picture.right() - BADGE - 1, picture.bottom() - BADGE - 1, BADGE, BADGE)     # 2 px from the edges


def draw_edited_badge(painter, picture):
    """A dark tile with two adjustment sliders (the sign Lightroom uses for "has adjustments")."""
    tile = QRectF(badge_rect(picture))
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(BADGE_EDGE, 1))
    painter.setBrush(BADGE_BACK)
    painter.drawRoundedRect(tile.adjusted(.5, .5, -.5, -.5), 3, 3)
    for line, knob in ((5.5, 6.), (10.5, 10.)):
        painter.setPen(QPen(BADGE_MARK, 1.2))
        painter.drawLine(QPointF(tile.left() + 3.5, tile.top() + line), QPointF(tile.left() + 12.5, tile.top() + line))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(BADGE_MARK)
        painter.drawEllipse(QPointF(tile.left() + knob, tile.top() + line), 2., 2.)
        painter.setBrush(BADGE_BACK)
        painter.drawEllipse(QPointF(tile.left() + knob, tile.top() + line), .8, .8)
    painter.restore()


def draw_copy_badge(painter, picture, number):
    """A dark tile in the lower left corner: a page whose corner is turned, and which copy it is."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    font = painter.font()
    font.setPixelSize(10)
    font.setBold(True)
    painter.setFont(font)
    text = str(number)
    tile = QRectF(picture.left() + 2, picture.bottom() - BADGE - 1,
                  BADGE + painter.fontMetrics().horizontalAdvance(text) + 2, BADGE)
    painter.setPen(QPen(BADGE_EDGE, 1))
    painter.setBrush(BADGE_BACK)
    painter.drawRoundedRect(tile.adjusted(.5, .5, -.5, -.5), 3, 3)
    painter.setPen(QPen(BADGE_MARK, 1.2))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    left, top = tile.left() + 4, tile.top() + 3.5
    painter.drawPolygon([QPointF(left, top), QPointF(left + 7, top), QPointF(left + 7, top + 6), QPointF(left + 4, top + 9),
                         QPointF(left, top + 9)])
    painter.drawPolyline([QPointF(left + 7, top + 6), QPointF(left + 4, top + 6), QPointF(left + 4, top + 9)])
    painter.drawText(tile.adjusted(BADGE - 3, 0, -2, 0), Qt.AlignmentFlag.AlignCenter, text)
    painter.restore()


def _small(painter):
    font = painter.font()
    font.setPixelSize(10)
    font.setBold(True)
    painter.setFont(font)
    return painter.fontMetrics()


def group_badge_rect(picture, group, metrics, low=False):
    """Where the badge of a group sits: in the upper right corner; `low`: at the bottom, left of the "edited" badge."""
    place, count, folded = group
    width = BADGE + metrics.horizontalAdvance(str(count) if folded else f'{place}/{count}') + 5
    return QRect(picture.right() - width - (BADGE + 4 if low else 1), picture.bottom() - BADGE - 1 if low else picture.top() + 2, width, BADGE)


def draw_group_badge(painter, picture, group, low=False):
    """A dark tile with two sheets, one behind the other: how many photos lie folded under this one, or which of how many it is.
    -> its rectangle"""
    place, count, folded = group
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    tile = QRectF(group_badge_rect(picture, group, _small(painter), low))
    painter.setPen(QPen(BADGE_EDGE, 1))
    painter.setBrush(BADGE_MARK if folded else BADGE_BACK)
    painter.drawRoundedRect(tile.adjusted(.5, .5, -.5, -.5), 3, 3)
    ink = BADGE_BACK if folded else BADGE_MARK
    ink = QColor(ink.red(), ink.green(), ink.blue())
    painter.setPen(QPen(ink, 1.2))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    left, top = tile.left() + 4, tile.top() + 4
    painter.drawRect(QRectF(left, top + 2.5, 6, 5.5))
    painter.drawPolyline([QPointF(left + 2.5, top), QPointF(left + 8.5, top), QPointF(left + 8.5, top + 5.5)])
    painter.drawText(tile.adjusted(BADGE - 2, 0, -2, 0), Qt.AlignmentFlag.AlignCenter, str(count) if folded else f'{place}/{count}')
    painter.restore()
    return tile.toRect()


def draw_shut_badge(painter, picture, text, group=None):
    """What is said of the eyes, in the upper left corner; under the badge of the group (`group`: its rectangle) where the picture is
    too narrow for both. -> its rectangle"""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    metrics = _small(painter)
    tile = QRectF(picture.left() + 2, picture.top() + 2, min(metrics.horizontalAdvance(text) + 9, picture.width() - 4), BADGE)
    if group is not None and tile.right() + 2 > group.left():
        tile.moveTop(tile.top() + BADGE + 2)
    painter.setPen(QPen(BADGE_EDGE, 1))
    painter.setBrush(BADGE_BACK)
    painter.drawRoundedRect(tile.adjusted(.5, .5, -.5, -.5), 3, 3)
    painter.setPen(BADGE_MARK)
    painter.drawText(tile, Qt.AlignmentFlag.AlignCenter, metrics.elidedText(text, Qt.TextElideMode.ElideRight, int(tile.width()) - 4))
    painter.restore()
    return tile.toRect()


def draw_badges(painter, picture, index):
    """What the item says of its photo, on its picture."""
    if index.data(EDITED_ROLE):
        draw_edited_badge(painter, picture)
    if index.data(COPY_ROLE):
        draw_copy_badge(painter, picture, index.data(COPY_ROLE))
    group = draw_group_badge(painter, picture, index.data(GROUP_ROLE)) if index.data(GROUP_ROLE) else None
    if index.data(SHUT_ROLE):
        draw_shut_badge(painter, picture, index.data(SHUT_ROLE), group)


def draw_missing(painter, box):
    """找不到, across the middle of where the picture is."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    font = painter.font()
    font.setPixelSize(11)
    painter.setFont(font)
    text = tr('找不到')
    size = QSize(min(painter.fontMetrics().horizontalAdvance(text) + 14, box.width()), 20)
    tile = QRect(box.center().x() - size.width() // 2, box.center().y() - 10, size.width(), size.height())
    painter.setPen(QPen(BADGE_EDGE, 1))
    painter.setBrush(BADGE_BACK)
    painter.drawRoundedRect(QRectF(tile).adjusted(.5, .5, -.5, -.5), 4, 4)
    painter.setPen(BADGE_MARK)
    painter.drawText(tile, Qt.AlignmentFlag.AlignCenter, painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, tile.width() - 6))
    painter.restore()


class StripCells(QStyledItemDelegate):
    """The film strip's cells: the stock painting, and the badges on the picture of an edited photo and of a copy."""

    def picture_rect(self, option, index):
        """The rectangle, in view coordinates, of the item's picture (empty without one)."""
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if not isinstance(icon, QIcon) or icon.isNull():
            return QRect()
        item = QStyleOptionViewItem(option)
        self.initStyleOption(item, index)
        style = item.widget.style() if item.widget is not None else QApplication.style()
        box = style.subElementRect(QStyle.SubElement.SE_ItemViewItemDecoration, item, item.widget)
        return fitted(box, icon.actualSize(box.size()))

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        if any(index.data(role) for role in SIGNS):
            picture = self.picture_rect(option, index)
            if not picture.isEmpty():
                draw_badges(painter, picture, index)
        if index.data(MISSING_ROLE):
            draw_missing(painter, option.rect.adjusted(4, 4, -4, -CAPTION - 4))


class PhotoCells(QStyledItemDelegate):
    """Paints one photo per grid cell of the list view it is installed on."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view

    def sizeHint(self, option, index):
        return QSize(self.view.gridSize())

    def picture_rect(self, cell, icon):
        """The rectangle, in view coordinates, where `icon` is drawn in `cell` (empty without a picture)."""
        box = picture_box(cell)
        if icon is None or icon.isNull():
            return QRect()
        return fitted(box, icon.actualSize(box.size()))

    def paint(self, painter, option, index):
        cell = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        painter.save()
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(SELECTED if selected else HOVER)
            painter.drawRoundedRect(cell.adjusted(MARGIN, MARGIN, -MARGIN, -MARGIN), 5, 5)
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        icon = icon if isinstance(icon, QIcon) else None
        target = self.picture_rect(cell, icon)
        if target.isEmpty():
            box = picture_box(cell)
            painter.setPen(QPen(EMPTY_EDGE, 1))
            painter.setBrush(EMPTY)
            painter.drawRoundedRect(fitted(box, QSize(box.height() * 3 // 2, box.height())).adjusted(0, 0, -1, -1),
                                    3, 3)
        else:
            ratio = painter.device().devicePixelRatioF()
            painter.drawPixmap(target, icon.pixmap(target.size(), ratio))
            draw_badges(painter, target, index)
        if index.data(MISSING_ROLE):
            draw_missing(painter, picture_box(cell))
        text = index.data(Qt.ItemDataRole.DisplayRole) or ''
        label = caption_box(cell)
        painter.setFont(option.font)
        painter.setPen(TEXT_SELECTED if selected else TEXT)
        painter.drawText(label, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                         option.fontMetrics.elidedText(str(text), Qt.TextElideMode.ElideMiddle, label.width()))
        painter.restore()


def install(view):
    """Give `view` (an icon-mode QListView with a grid size) whole-cell items. Returns the delegate."""
    cells = PhotoCells(view)
    view.setItemDelegate(cells)
    view.setUniformItemSizes(True)
    view.setMouseTracking(True)
    view.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
    return cells

