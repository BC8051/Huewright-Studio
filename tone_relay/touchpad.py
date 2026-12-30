"""Two fingers on a touchpad: spread or pinched they zoom, moved they take the photo along (owner, 2026-12-30).

Qt reports a slide of two fingers as a wheel, and the views zoomed with it. What tells the two apart (Qt 6.10.2, the
sources of its Cocoa and Windows plug-ins):

    macOS    a pinch is a `ZoomNativeGesture`; a slide is a wheel event with a phase (begin, update, momentum, end), the
             wheel of a mouse has none. The surface of a Magic Mouse is reported like a touchpad.
    Wayland  the same.
    Windows  a pinch arrives as the wheel with Ctrl held, a slide exactly like the wheel of a mouse: it cannot be told
             from one, so there it goes on zooming.

With Ctrl held (Command on a Mac) a slide zooms as the wheel does, for a Magic Mouse, which knows no pinch.
"""
from PySide6.QtCore import QEvent, QPointF, Qt

STEP = 1.25             # how far the fingers have to be spread for one step where a view has fixed sizes only


def slide(event):
    """How far two fingers moved the photo (QPointF, in the widget's pixels), or None: it is a wheel, and zooms."""
    if event.phase() == Qt.ScrollPhase.NoScrollPhase or event.modifiers() & Qt.KeyboardModifier.ControlModifier:
        return None
    # (Without pixels: 8 units a degree, a quarter of a degree a pixel, as the Cocoa plug-in has it.)
    return QPointF(event.pixelDelta()) if not event.pixelDelta().isNull() else QPointF(event.angleDelta()) / 2


def pinch(widget, event):
    """(how much larger, where in the widget) when an event is a step of a pinch, else None."""
    if event.type() != QEvent.Type.NativeGesture or event.gestureType() != Qt.NativeGestureType.ZoomNativeGesture:
        return None
    # `position` of the event is that in the window, whichever widget gets it.
    return min(max(1 + event.value(), .2), 5.), widget.mapFromGlobal(event.globalPosition())


def owned(event):
    """Whether an event belongs to a pinch: its begin and end have to be taken too, or the rest goes to the parent."""
    return event.type() == QEvent.Type.NativeGesture and event.gestureType() in (
        Qt.NativeGestureType.BeginNativeGesture, Qt.NativeGestureType.EndNativeGesture, Qt.NativeGestureType.ZoomNativeGesture)


def held_back(offset, step, length, view, margin=16.):
    """The new offset from the middle, on one axis, of a photo `length` long in a view: it follows the fingers as far as its
    edge and no further (after a flick the slide goes on by itself, and the photo was gone). Where the photo lies beyond that
    already (zoomed at its corner) it does not jump back, it only goes no further. A photo that fits stays where it is."""
    most = max(0., (length - view) / 2 + margin)
    return min(max(offset + step, min(-most, offset)), max(most, offset))
