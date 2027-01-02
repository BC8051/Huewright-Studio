"""Random use of the 3.3 window, mostly on the mask page: `python walk33.py SEED STEPS`, one process for each seed.

The walk of 3.2 (`benchmarks/integration32/walk.py`: any button, slider, menu, key, drag, paste, undo, export …) with more
of its steps on the new page: its buttons, rows, menus, 人物, 物件, 顏色範圍, the list pulled out, dragged and put back, names
typed, the wheel with and without a brush and with Shift and Ctrl, 重設所有設定 on the photo. After EVERY step:

    no error in a slot or a thread, no warning of Qt (the rig);
    the sliders of the mask page show the chosen mask of the photo;
    a photo that was neither shown nor selected is as it was (steps of the history and pastes apart);
    the floating list lies inside the window; no field for a name is left behind by a list made again;

every tenth step, with all work ended, what 3.2 looked at (the picture is that of the settings; undo and redo give the same
records), and in the middle and at the end the window is closed and opened again: every record as it was stored.

The persons of a photo and the object model are stood in for (two persons in every photo; a box is what is inside it), as in
tests/test_mask_person33.py and tests/test_object_select33.py: no model file is needed and none is run for them."""
import faulthandler
import os
from pathlib import Path
import shutil
import sys
from tempfile import mkdtemp
from time import monotonic
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'integration32'))
import rig as rigs  # noqa: E402
import walk as walks  # noqa: E402

from PySide6.QtCore import QPoint, QPointF, QRect, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QSlider  # noqa: E402
from shiboken6 import isValid  # noqa: E402

import test_mask_person33 as persons  # noqa: E402
from test_object_select33 import Decoder, Encoder, FILES  # noqa: E402
from tone_relay import object_select  # noqa: E402

LEFT, NONE = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
SHIFT, CTRL, ALT = Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.AltModifier
WEIGHTS = dict(walks.WEIGHTS, mask=60, wheel=6, reset=1.5, name=3, bar=3)
NAMES = ('臉', 'sky 2', '  ', '', 'B', 'L', '遮罩 1', '背景 亮一點', 'x' * 80, '0', '[', 'Delete')


class Models(persons.GivenModels):
    addCleanup = staticmethod(lambda *_: None)


class Walk(walks.Walk):
    def __init__(self, rig):
        super().__init__(rig)
        self.before = None

    @property
    def mask_page(self):
        return self.w.mask_page

    # ---- steps on the mask page ----
    def mask(self):
        w, chance = self.w, self.random
        if w.gallery_open or w.eyes.single or w.compare.on:
            self.single()
        if w.pages.currentWidget() is not self.mask_page or not w.editor_panel.isVisible():
            self.path.append('  the mask page')
            w.tool_rail.buttons['mask'].click() if chance.random() < .5 else w._open_fine('mask')
            if w.pages.currentWidget() is not self.mask_page:
                w._open_fine('mask')
        page, panel = self.mask_page, self.mask_page.list_panel
        for _ in range(chance.randint(1, 4)):
            kind = chance.choices(('button', 'list', 'slider', 'canvas', 'key', 'typed', 'combo', 'wheel', 'name', 'bar'),
                                  (30, 14, 14, 18, 10, 2, 2, 5, 3, 3))[0]
            if w.pages.currentWidget() is not page or QApplication.activeModalWidget() is not None:
                return
            if kind == 'button':
                self.button(page)
            elif kind == 'list':
                self.button(panel)
            elif kind == 'slider':
                self.slider(page)
            elif kind == 'typed':
                self.typed(page)
            elif kind == 'combo':
                self.combo(page)
            elif kind == 'key':
                self.mask_key()
            else:
                getattr(self, kind)()
            self.rig.turn(chance.choice((0, 0, .01, .05)))

    def mask_key(self):
        key, modifiers = self.random.choice((
            (Qt.Key.Key_B, NONE), (Qt.Key.Key_L, NONE), (Qt.Key.Key_R, NONE), (Qt.Key.Key_O, NONE), (Qt.Key.Key_BracketLeft, NONE),
            (Qt.Key.Key_BracketRight, NONE), (Qt.Key.Key_BraceLeft, SHIFT), (Qt.Key.Key_BraceRight, SHIFT), (Qt.Key.Key_Delete, NONE),
            (Qt.Key.Key_Backspace, NONE), (Qt.Key.Key_Escape, NONE), (Qt.Key.Key_Escape, NONE), (Qt.Key.Key_Return, NONE),
            (Qt.Key.Key_Space, NONE), (Qt.Key.Key_Z, CTRL), (Qt.Key.Key_Y, CTRL), (Qt.Key.Key_S, NONE), (Qt.Key.Key_Backslash, NONE),
            (Qt.Key.Key_F, NONE), (Qt.Key.Key_G, NONE), (Qt.Key.Key_C, NONE), (Qt.Key.Key_Right, NONE), (Qt.Key.Key_Left, NONE)))
        self.path.append(f'  key {Qt.Key(key).name} {modifiers}')
        QTest.keyClick(self.w.windowHandle(), key, modifiers)

    def wheel(self):
        """The wheel over the photo: a notch or part of one, with Shift (also reported sideways), Ctrl, and as a touchpad."""
        w, chance = self.w, self.random
        canvas = w.canvas
        if not canvas.isVisible():
            return
        place = QPointF(canvas.width() * chance.uniform(.1, .9), canvas.height() * chance.uniform(.1, .9))
        delta = chance.choice((120, -120, 240, -240, 15, -30, 60, 360))
        modifiers = chance.choice((NONE, NONE, SHIFT, SHIFT, CTRL, ALT, CTRL | SHIFT))
        phase = chance.choice((Qt.ScrollPhase.NoScrollPhase,) * 5 + (Qt.ScrollPhase.ScrollBegin, Qt.ScrollPhase.ScrollUpdate,
                                                                    Qt.ScrollPhase.ScrollMomentum, Qt.ScrollPhase.ScrollEnd))
        angle = QPoint(delta, 0) if modifiers & SHIFT and chance.random() < .5 else QPoint(0, delta)
        pixels = QPoint(0, delta // 4) if phase != Qt.ScrollPhase.NoScrollPhase else QPoint()
        self.path.append(f'  wheel {delta} {modifiers} {phase.name}')
        for _ in range(chance.randint(1, 4)):
            QApplication.sendEvent(canvas, QWheelEvent(place, QPointF(canvas.mapToGlobal(place.toPoint())), pixels, angle,
                                                       Qt.MouseButton.NoButton, modifiers, phase, False))

    def name(self):
        """A name is typed for a mask and ended with Enter, Esc, a press elsewhere — or by something else happening."""
        w, chance, panel = self.w, self.random, self.mask_page.list_panel
        if w.pages.currentWidget() is not self.mask_page or not panel.isVisible() or not panel.items:
            return
        row = chance.randrange(len(panel.items))
        panel.rename(row)
        editor = QApplication.focusWidget()
        if not isinstance(editor, QLineEdit):
            return
        text = chance.choice(NAMES)
        self.path.append(f'  name of mask {row}: {text!r}')
        if chance.random() < .3:
            editor.insert(text)
        else:
            editor.clear()
            QTest.keyClicks(editor, text)
        end = chance.choice(('enter', 'enter', 'esc', 'away', 'undo', 'photo', 'language', 'left'))
        self.path.append(f'    ended by {end}')
        if end == 'enter':
            QTest.keyClick(w.windowHandle(), Qt.Key.Key_Return)
        elif end == 'esc':
            QTest.keyClick(w.windowHandle(), Qt.Key.Key_Escape)
        elif end == 'away':
            QTest.mouseClick(w.canvas, LEFT, NONE, QPoint(w.canvas.width() // 2, w.canvas.height() // 2))
        elif end == 'undo':
            w.undo_action.trigger()
        elif end == 'photo':
            self.choose()
        elif end == 'language':
            self.language()

    def bar(self):
        """The list held by its bar: pulled out, moved, let go over the photo or over its panel."""
        w, chance, panel = self.w, self.random, self.mask_page.list_panel
        if not panel.isVisible():
            return
        start = panel.bar.mapTo(w, QPoint(30, 8))
        goal = QPoint(chance.randint(2, w.width() - 3), chance.randint(2, w.height() - 3))     # (QTest sends nothing beyond the window)
        self.path.append(f'  the list dragged from {start.x()},{start.y()} to {goal.x()},{goal.y()}')
        handle = w.windowHandle()
        QTest.mousePress(handle, LEFT, NONE, start)
        for part in (.3, .7, 1.):
            QTest.mouseMove(handle, start + (goal - start) * part)
            self.rig.turn(0)
            if chance.random() < .06:
                self.mask_key()
        QTest.mouseRelease(handle, LEFT, NONE, goal)

    def reset(self):
        w = self.w
        if w.current is not None and not w.gallery_open:
            self.path.append('  重設所有設定')
            w._reset_selected_photos()

    # ---- what must hold after every step ----
    def selected(self):
        w = self.w
        return {str(shot.path) for shot in (w.current, *w._selected_photos()) if shot is not None}

    def remember(self):
        """Before a step: every record, what is shown or selected; a step of the history may change any photo."""
        w = self.w
        if getattr(w, '_walk_watched', None) is not self:
            w._walk_watched = self
            for name in ('_step_history', '_go_to_step'):
                def watched(*arguments, _step=getattr(w, name), **named):
                    self.stepped = True
                    return _step(*arguments, **named)
                setattr(w, name, watched)
        self.stepped = False
        self.before = self.rig.records(), self.selected()

    def look(self):
        super().look()
        w, note, page = self.w, self.rig.note, self.mask_page
        panel = page.list_panel
        mask, shot = w._active_light_mask(), w.current
        held = w.drag_edit is not None or any(knob.slider.isSliderDown() for knob in w.light_knobs.values())
        if mask is not None and page.shown() and not held and QApplication.activeModalWidget() is None:
            for key, knob in w.light_knobs.items():
                if abs(knob.value - getattr(mask, key) * 100) > .51 and not knob.box.hasFocus():
                    note('panel', f'{key}: the slider shows {knob.value}, the mask has {getattr(mask, key) * 100:.2f}')
            shape = w._light_shape()
            if shape is not None and abs(w.light_feather.value - shape.feather * 100) > .51 and not w.light_feather.box.hasFocus():
                note('panel', f'feather: the slider shows {w.light_feather.value}, the component has {shape.feather * 100:.2f}')
        if shot is not None and page.shown() and w.light_picker.count() != len(shot.optics.masks):
            note('panel', f'{w.light_picker.count()} masks listed, the photo has {len(shot.optics.masks)}')
        if shot is not None and page.shown() and len(panel.items) != len(shot.optics.masks):
            note('panel', f'{len(panel.items)} rows, the photo has {len(shot.optics.masks)} masks')
        if panel.floating and panel.isVisible() and not QRect(QPoint(0, 0), panel.host().size()).contains(panel.geometry()):
            note('list', f'the floating list at {panel.geometry().getRect()} is not inside {panel.host().size().toTuple()}')
        editor = getattr(panel, 'editor', None)
        if editor is not None and (not isValid(editor) or not editor.isVisible() and panel.isVisible()):
            note('list', 'a field for a name that is gone is still held')
        if page.object_entry.in_hand and (not page.shown() or w.gallery_open):
            note('tool', 'the object tool is in hand off the mask page')
        # An edit that is held (a slider, a stroke, a turn of the wheel) ends: one that is still held three steps later, with
        # no slider down, would keep the preview and the history waiting for ever.
        down = [slider for slider in w.findChildren(QSlider) if slider.isSliderDown()]
        if w.drag_edit is not None and not down and QApplication.mouseButtons() == Qt.MouseButton.NoButton:
            self.held_for = getattr(self, 'held_for', 0) + 1
            if self.held_for == 3:
                gesture, title, change = w.drag_edit
                name = getattr(gesture, 'name', None) or getattr(gesture, 'accessibleName', lambda: '')() or type(gesture).__name__
                note('held', f'an edit is still held: {title!r} by {name}, {sorted(change.after)}')
        else:
            self.held_for = 0
        if self.before is not None:
            former, chosen = self.before
            now = self.rig.records()
            step = self.rig.where.split()[-1]
            allowed = chosen | self.selected()
            for path, record in former.items():
                whole = str(self.rig.top / path)
                if (path in now and now[path] != record and whole not in allowed and not self.stepped
                        and step not in ('undo', 'paste', 'photoshop', 'folder')):
                    note('untouched', f'{path} was neither shown nor selected and changed: {self.apart(record, now[path])}')


def main():
    seed, steps = int(sys.argv[1]), int(sys.argv[2])
    top = Path(mkdtemp(prefix=f'walk33-{seed}-', dir=os.environ.get('TMPDIR', '/tmp'))).resolve()
    faulthandler.dump_traceback_later(int(os.environ.get('WALK_LIMIT', 3000)), exit=True)
    models = Models()
    models.give_models()
    encoder, decoder = Encoder(), Decoder()
    for name, value in (('model_files', lambda: FILES), ('_open', lambda files: (encoder, decoder))):
        patch.object(object_select, name, value).start()
    rig = rigs.Rig(top, seed=seed, styled=False)
    rigs.photos(rig.folder)
    (top / 'other').mkdir()
    (top / 'out').mkdir()
    rigs.Image.fromarray(rigs.outdoors(50, (300, 500))).save(top / 'sky.jpg')
    rig.reference = rigs.ROOT / 'tone_relay/assets/demo_reference.jpg'
    for number in range(3):
        rigs.Image.fromarray(rigs.outdoors(30 + number)).save(top / 'other' / f'Z_{number}.jpg')
    rig.files = {'open': [str(p) for p in (top / 'other').iterdir()], 'folder': [str(top / 'out')], 'save': [str(top / 'out' / 'saved.png')]}
    settings = rig.settings()
    settings.setValue('output_folder', str(top / 'out'))
    if seed % 3 == 0:                       # (the list floats from the start, at a place of a larger window)
        settings.setValue('mask_page/list_floating', True)
        settings.setValue('mask_page/list_place', '1500,900')
    settings.sync()
    rig.stand_in_photoshop()
    rig.known_sky()
    originals = {path: path.read_bytes() for path in rig.folder.iterdir() if not path.is_symlink()}
    walk = Walk(rig)
    rig.open()
    rig.quiet()
    names, weights = zip(*WEIGHTS.items())
    began, compared, memory = monotonic(), 0, []
    for step in range(steps):
        name = rig.random.choices(names, weights)[0]
        rig.where = f'seed {seed} step {step} {name}'
        walk.did[name] += 1
        walk.path.append(f'{step} {name}')
        before = len(rig.faults)
        walk.remember()
        try:
            getattr(walk, name)()
        except RuntimeError as error:
            if 'already deleted' not in str(error):
                raise
            walk.path.append(f'  ({error})')
        except Exception:                       # noqa: BLE001 - an error of the window called by hand
            sys.excepthook(*sys.exc_info())
        rig.turn(rig.random.choice((0, .01, .05, .2)))
        walk.look()
        walk.before = None
        if step % 10 == 9:
            walk.settled()
        if step == steps // 2:
            compared += walk.again()
        if len(rig.faults) > before:
            print('  the way here:\n    ' + '\n    '.join(walk.path[-30:]), flush=True)
        if step % 100 == 0:
            memory.append(int(open('/proc/self/statm').read().split()[1]) * 4096 >> 20)
            print(f'{rig.where}: {monotonic() - began:.0f} s, {memory[-1]} MB', flush=True)
    rig.where = f'seed {seed} the end'
    walk.settled()
    compared += walk.again()
    rig.shut()
    for path, data in originals.items():
        found = path if path.exists() else next((p for p in (top / 'trash').glob(f'*-{path.name}')), None)
        if found is None or found.read_bytes() != data:
            rig.note('original', f'{path.name} is changed')
    print('steps', dict(walk.did))
    for what, count in sorted(walk.asked.items()):
        print(f'  asked {count} x {what!r}')
    for (code, text), where in walk.texts.items():
        print(f'WORDS {code} {text!r} <- {where}')
    print(f'seed {seed}: {steps} steps, {monotonic() - began:.0f} s, {len(rig.faults)} faults, {walk.stale} pictures made again, '
          f'{compared} records read again, memory {memory}')
    shutil.rmtree(top, ignore_errors=True)
    sys.stdout.flush()
    os._exit(0)


if __name__ == '__main__':
    main()
