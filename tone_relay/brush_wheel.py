"""3.3: the size and the feather of the brush that is held, with the wheel and with `[` `]`, as in Lightroom.

The brushes that paint on the photo, and the sliders they have:

    the mask brush (遮罩 › 筆刷 › 塗抹)             筆刷大小, 羽化 (of the brush component: a setting of the photo)
    the portrait brushes (人像 › 筆刷: AI 污點移除, 去雜毛保護, 修復, 仿製, 去紅眼, 提亮, 壓暗, 牙齒美白, 液化)
                                                   筆刷半徑, no feather
    AI 移除, its form 筆刷 (not 方框 / 套索)          筆刷半徑, 向內羽化 (of the selection)
    鏡頭模糊 › 清晰 / 模糊 / 擦除 (not 範圍)           筆刷大小, 羽化

While one of them is held: the wheel over the photo is its size, Shift+wheel its feather where it has one. Ctrl (Command
on a Mac) + wheel zooms as always, and so does the wheel when no brush is held. Two fingers slid on a Mac touchpad still
move the photo (`touchpad.slide`, asked before this in `Canvas.wheelEvent`); on Windows a slide cannot be told from a
wheel and changes the size. 換天空's 補天空 and 只修一個人 point at places (a click), they have no brush.

The feather of the mask brush belongs to the photo's record: the notches of one turn of the wheel are one step of the
history (recorded shortly after the last notch, or by whatever changes the photo next), never one each.
"""
from PySide6.QtCore import Qt, QTimer

SIZE_STEP = .12         # of the size, a notch or a key press (2.8: what `[` `]` did for the mask brush)
SETTLE = 450            # ms without a notch: the turn of the wheel is over


class _Turn:
    """What a turn of the wheel changes in the photo's record is one edit (`MainWindow.drag_edit`)."""


TURN = _Turn()


def held(window):
    """(name, size knob, feather knob or None, feather step) of the brush that is held on the photo, or None."""
    canvas, lens, removal = window.canvas, window.lens_panel, window.removal
    if lens.tool in ('focus', 'blur', 'erase') and lens.isVisible() and lens.isEnabled():
        return 'lens', lens.params['size'], lens.params['feather'], 5
    if removal.active and removal.overlay.shape == 'brush' and _usable(window, removal.radius):
        return 'removal', removal.radius, removal.feather if _usable(window, removal.feather) else None, 1
    if canvas.brush == 'light':
        return 'mask', window.light_brush_size, window.light_feather if window.light_feather.isEnabled() else None, 5
    if canvas.brush:
        return 'portrait', window.brush_radius, None, 0
    return None


def _usable(window, knob):
    return knob.isVisibleTo(window) and knob.isEnabled()


def _move(window, knob, steps):
    before = knob.slider.value()
    if steps:
        knob.slider.setValue(before + steps)            # (as a hand on the slider: the field and the outline follow)
        window.canvas.update()                          # (鏡頭模糊 draws its outline from the slider)
    return knob.slider.value() != before


def size(window, direction, brush=None):
    """One step larger or smaller. False: no brush is held."""
    brush = brush or held(window)
    if brush is None:
        return False
    knob = brush[1]
    _move(window, knob, direction * max(1, round(knob.value * SIZE_STEP)))
    return True


def feather(window, direction, brush=None, turn=False):
    """One step more or less feather. False: no brush is held, or it has none. `turn`: a notch of the wheel."""
    brush = brush or held(window)
    if brush is None or brush[2] is None:
        return False
    window.wheel_gesture = TURN if turn and brush[0] == 'mask' else None
    try:
        _move(window, brush[2], direction * brush[3])
    finally:
        window.wheel_gesture = None
    if window.drag_edit is not None and window.drag_edit[0] is TURN:
        _settle_later(window)
    return True


def _settle_later(window):
    timer = getattr(window, '_wheel_settle', None)
    if timer is None:
        timer = window._wheel_settle = QTimer(window)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: settle(window))
    timer.start(SETTLE)


def settle(window):
    """The turn of the wheel is over: its change of the record becomes one step of the history."""
    if window.drag_edit is not None and window.drag_edit[0] is TURN:
        window._finish_drag_edit()


def wheel(window, event):
    """A wheel event of the canvas (not a touchpad slide, not with Ctrl). True: a brush took it."""
    brush = held(window)
    if brush is None or window.eyes.single:
        return False
    delta = event.angleDelta()
    # (With Shift, and on some systems with Alt, the turn is reported sideways.)
    turned, rest = delta.y() or delta.x(), getattr(window, '_wheel_rest', 0)
    if turned * rest < 0:
        rest = 0        # (turned back: what was left of a part of a notch the other way does not swallow the next notch)
    window._wheel_rest = rest + turned
    notches = int(window._wheel_rest / 120)
    window._wheel_rest -= notches * 120
    if abs(notches) > 20:
        notches = 20 if notches > 0 else -20
    shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
    for _ in range(abs(notches)):
        direction = 1 if notches > 0 else -1
        if shift:
            feather(window, direction, brush, turn=True)       # (a brush without feather: Shift+wheel does nothing)
        else:
            size(window, direction, brush)
    return True
