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

EDITED_ROLE = Qt.ItemDataRole.UserRole + 41     # True on the item of a photo whose settings are not the plain ones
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


class StripCells(QStyledItemDelegate):
    """The film strip's cells: the stock painting, and the badge on the picture of an edited photo."""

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
        if index.data(EDITED_ROLE):
            picture = self.picture_rect(option, index)
            if not picture.isEmpty():
                draw_edited_badge(painter, picture)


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
            if index.data(EDITED_ROLE):
                draw_edited_badge(painter, target)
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

