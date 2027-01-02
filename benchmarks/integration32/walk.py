"""Random use of the whole 3.2 window: `python walk.py SEED STEPS [FOLDER_OF_RAW...]`, one process for each seed.

Each step does what a hand can do at that moment: any enabled entry of the menus, any visible button, slider, list or number, any
key, drags on the photo, choices in the list, a folder, an album, the sky, a trip to Photoshop. Whatever asks is answered
at random. After each step the window is looked at (`look`), every tenth step once all work has ended (`settled`): the picture
is that of the photo and of its settings, undo and redo give the same records. In the middle and at the end the window is closed
and opened again: every record as it was. Prints FAULT lines and a summary."""
from collections import Counter
import faulthandler
from dataclasses import fields
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import mkdtemp
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rig as rigs  # noqa: E402

import numpy as np  # noqa: E402
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent, QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QAbstractItemView, QAbstractSpinBox, QApplication, QComboBox, QDialogButtonBox, QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QSlider, QTextEdit  # noqa: E402

from shiboken6 import isValid  # noqa: E402
from tone_relay import shortcuts  # noqa: E402
from tone_relay.edit_state import EditSettings  # noqa: E402
from tone_relay.preview import PreviewRenderer  # noqa: E402

LEFT, RIGHT, NONE = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier
CTRL, SHIFT, ALT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.AltModifier
# Nothing here has a network; the program's folder list may not wander out of the test's folder.
NOT = re.compile('下載|下载|Download|安裝模型|更新|Update|永久刪除|選擇資料夾|选择文件夹|Choose Folder|上一層|上一层|Parent|自己的檔案視窗|示範')
WEIGHTS = {'button': 22, 'slider': 16, 'menu': 9, 'key': 14, 'canvas': 9, 'choose': 9, 'combo': 6, 'page': 6, 'typed': 3, 'context': 4, 'folder': 1.5, 'sky': 1,
           'photoshop': .7, 'export': 1.2, 'language': .8, 'single': 5, 'undo': 6, 'paste': 3, 'rows': 2, 'reference': 1, 'resize': .7, 'burst': 3}


class Walk:
    def __init__(self, rig):
        self.rig, self.random, self.did, self.asked, self.texts = rig, rig.random, Counter(), Counter(), {}
        self.path = []
        self.budget = {}
        rig.hands = self.answer
        self.stale = 0

    @property
    def w(self):
        return self.rig.w

    def read(self, window):
        """The words of a window that are not in the language of the interface."""
        code = self.w.language if self.w is not None else 'zh-Hant'
        if code != 'zh-Hant':
            for where, text in rigs.spoken(window):
                if rigs.foreign(text, code) and (code, text) not in self.texts:
                    self.texts[code, text] = f'{type(window).__name__} {window.windowTitle()} | {where} | {self.rig.where}'

    # ---- what asks ----
    def answer(self, front):
        chance = self.random
        if not isinstance(front, QMenu):
            self.read(front)
        name = type(front).__name__
        if isinstance(front, QMenu):
            able = [a for a in front.actions() if a.isEnabled() and not a.isSeparator() and a.isVisible() and not NOT.search(a.text())]
            self.asked['menu'] += 1
            if not able or chance.random() < .25:
                front.close()
                return
            action = chance.choice(able)
            under = self.under(self.w, front)
            while action in under:
                able = [a for a in under[action].actions() if a.isEnabled() and not a.isSeparator() and not NOT.search(a.text())]
                if not able:
                    front.close()
                    return
                action = chance.choice(able)
            self.path.append(f'  menu: {action.text()}')
            if action in front.actions():
                front.setActiveAction(action)
                QTest.keyClick(front, Qt.Key.Key_Return)
                if front.isVisible():
                    front.close()
            else:
                front.close()
                self.rig.app.processEvents()
                action.trigger()
            return
        left = self.budget.setdefault(id(front), chance.randrange(1, 7))
        self.budget[id(front)] = left - 1
        if isinstance(front, QMessageBox):
            self.asked[f'{name}: {front.windowTitle()} | {front.text()[:60]}'] += 1
            choice = [b for b in front.buttons() if not NOT.search(b.text())]
            self.path.append(f'  message: {front.windowTitle()} | {front.text()[:80]!r}')
            if choice and chance.random() < .9:
                chance.choice(choice).click()
            else:
                front.reject()
            self.budget.pop(id(front), None)
            return
        if left > 0:
            self.poke(front)
            return
        self.budget.pop(id(front), None)
        self.asked[f'{name}: {front.windowTitle()}'] += 1
        self.path.append(f'  window {name} {front.windowTitle()}')
        accept = None
        for box in front.findChildren(QDialogButtonBox):
            for button in box.buttons():
                if box.buttonRole(button) == QDialogButtonBox.ButtonRole.AcceptRole and button.isEnabled():
                    accept = button
        if accept is None:
            accept = next((b for b in front.findChildren(QAbstractButton) if getattr(b, 'isDefault', lambda: False)() and b.isEnabled()), None)
        if self.tries.get(id(front), 0) < 3 and chance.random() < .7 and accept is not None:
            self.tries[id(front)] = self.tries.get(id(front), 0) + 1
            accept.click()
        elif hasattr(front, 'reject'):
            front.reject()
        else:
            front.close()
        self.tries.clear() if not front.isVisible() else None

    tries, dead = {}, set()

    @staticmethod
    def under(*owners):
        """{action: its menu}. (Not `QAction.menu()`: asked from Python, it now and then takes the menu away with it.)"""
        return {menu.menuAction(): menu for owner in owners for menu in owner.findChildren(QMenu)}

    # ---- hands ----
    def there(self, kind, inside=None):
        root = inside or self.w
        window = root.window()
        return [one for one in root.findChildren(kind) if one.isVisible() and one.isEnabled() and one.window() is window and not one.visibleRegion().isEmpty()]

    def poke(self, front):
        kind = self.random.choice(('button', 'slider', 'combo', 'typed', 'text', 'item'))
        if kind == 'text':
            fields_ = self.there(QLineEdit, front) + self.there(QPlainTextEdit, front) + self.there(QTextEdit, front)
            fields_ = [one for one in fields_ if not isinstance(one.parent(), (QAbstractSpinBox, QComboBox)) and not one.isReadOnly()
                       and str(self.rig.top) not in (one.text() if isinstance(one, QLineEdit) else '')]
            if fields_:
                field = self.random.choice(fields_)
                text = self.random.choice(('旅行', 'A b', '', '初音 1/2', 'x' * 90, 'A_0 A_1'))
                field.setText(text) if hasattr(field, 'setText') else field.setPlainText(text)
        elif kind == 'item':
            self.row(front)
        else:
            getattr(self, kind)(front)

    def button(self, inside=None):
        able = [b for b in self.there(QAbstractButton, inside) if not NOT.search(b.text() + b.toolTip()[:12]) and 'Rail' not in type(b).__name__]
        if inside is None:
            tools = self.w.updates
            able = [b for b in able if b is not getattr(tools, 'button', None)]
        else:                           # (its end is for `answer`)
            ends = {b for box in inside.findChildren(QDialogButtonBox) for b in box.buttons()}
            able = [b for b in able if b not in ends]
        if able:
            chosen = self.random.choice(able)
            self.path.append(f'  button {chosen.text() or chosen.accessibleName() or chosen.toolTip()[:30] or type(chosen).__name__}')
            chosen.click()

    def slider(self, inside=None):
        able = self.there(QSlider, inside)
        if not able:
            return
        slider = self.random.choice(able)
        value = self.random.choice((slider.minimum(), slider.maximum(), 0, self.random.randint(slider.minimum(), slider.maximum()), self.random.randint(slider.minimum(), slider.maximum())))
        self.path.append(f'  slider {slider.accessibleName()} -> {value}')
        if self.random.random() < .6:
            slider.setSliderDown(True)
            for part in range(self.random.randint(1, 4)):
                slider.setSliderPosition(self.random.randint(slider.minimum(), slider.maximum()))
                self.rig.turn(self.random.choice((0, .01, .05)))
                if not slider.isSliderDown():
                    return
            slider.setSliderPosition(value)
            if inside is None and self.random.random() < .12:   # (something else happens under the held slider)
                self.key()
                if not rigs.QApplication.activeModalWidget() and slider.isSliderDown():
                    slider.setSliderDown(False)
                return
            slider.setSliderDown(False)
        else:
            slider.setValue(value)

    def typed(self, inside=None):
        able = [one for one in self.there(QAbstractSpinBox, inside) if hasattr(one, 'setValue')]
        if able:
            box = self.random.choice(able)
            value = box.minimum() + self.random.random() * (box.maximum() - box.minimum())
            box.setFocus()
            box.selectAll()
            QTest.keyClicks(box, f'{value:.{getattr(box, "decimals", lambda: 0)()}f}')
            self.path.append(f'  typed {box.accessibleName()} {value:.2f}')
            QTest.keyClick(box, self.random.choice((Qt.Key.Key_Return, Qt.Key.Key_Escape, Qt.Key.Key_Tab)))

    def combo(self, inside=None):
        able = [one for one in self.there(QComboBox, inside) if one.count()]
        if able:
            box = self.random.choice(able)
            index = self.random.randrange(box.count())
            item = box.model().index(index, 0)
            if not item.flags() & Qt.ItemFlag.ItemIsEnabled or NOT.search(box.itemText(index)):
                return
            self.path.append(f'  choice {box.accessibleName()} {box.itemText(index)}')
            box.setCurrentIndex(index)
            box.activated.emit(index)

    def row(self, inside=None):
        w = self.w
        able = [one for one in self.there(QAbstractItemView, inside) if one not in (w.list, w.gallery, w.folder_tree) and one.model() is not None and one.model().rowCount()]
        if able:
            view = self.random.choice(able)
            index = view.model().index(self.random.randrange(view.model().rowCount()), 0)
            view.scrollTo(index)
            at = view.visualRect(index).center()
            self.path.append(f'  row {type(view).__name__} {index.data()!r}')
            if self.random.random() < .15 and inside is None:
                view.customContextMenuRequested.emit(at)
            else:
                QTest.mouseClick(view.viewport(), LEFT, self.random.choice((NONE, NONE, NONE, CTRL)), at)
                if self.random.random() < .2 and view.isVisible():
                    QTest.mouseDClick(view.viewport(), LEFT, NONE, at)

    rows = row

    # ---- the window ----
    def menu(self):
        found, under = [], self.under(self.w)

        def go(menu, way):
            for action in menu.actions():
                if action in under:
                    under[action].aboutToShow.emit()
                    if action.isEnabled():
                        go(under[action], f'{way} › {action.text()}')
                elif action.isEnabled() and action.isVisible() and not action.isSeparator() and not NOT.search(action.text()):
                    found.append((f'{way} › {action.text()}', action))
        for action in self.w.menuBar().actions():
            under[action].aboutToShow.emit()
            go(under[action], action.text())
        way, action = self.random.choice([one for one in found if '語言' not in one[0]])
        self.path.append(f'  {way}')
        action.trigger()

    def key(self):
        keys = [(name, key) for name, _, _, keys, _ in shortcuts.COMMANDS for key in keys if name not in ('zoom_in',)] + [('esc', 'Escape')] * 6 + [('enter', 'Return')] * 2
        name, key = self.random.choice(keys)
        sequence = rigs.QKeySequence(key)[0] if hasattr(rigs, 'QKeySequence') else None
        from PySide6.QtGui import QKeySequence
        sequence = QKeySequence(key)[0]
        target = QApplication.focusWidget() or self.w
        if target.window() is not self.w:
            target = self.w
        self.path.append(f'  key {key} ({name}) on {type(target).__name__}')
        QTest.keyClick(target, sequence.key(), sequence.keyboardModifiers())

    def undo(self):
        for _ in range(self.random.randint(1, 4)):
            (self.w.undo_action if self.random.random() < .6 else self.w.redo_action).trigger()
        self.path.append('  undo / redo')

    def paste(self):
        w = self.w
        self.path.append('  copy, choose, paste')
        if w.current is None:
            return
        (w.copy_action if self.random.random() < .5 else w.copy_some_action).trigger()
        if self.random.random() < .5 and hasattr(w, '_set_even'):
            w._set_even(self.random.random() < .7)
        self.choose()
        if self.random.random() < .4 and len(w.photos) > 2:
            for shot in self.random.sample(w.photos, 2):
                shot.entry.setSelected(True)
        w.paste_action.trigger()

    def choose(self):
        w = self.w
        view = w.gallery if w.gallery_open and w.gallery.isVisible() else w.list
        if not w.photos or not view.isVisible():
            return
        index = view.model().index(self.random.randrange(len(w.photos)), 0)
        view.scrollTo(index)
        how = self.random.choice((NONE, NONE, NONE, NONE, CTRL, CTRL, SHIFT))
        at = view.visualRect(index).center() + QPoint(0, 5)
        self.path.append(f'  photo {index.row()} {how}')
        QTest.mouseClick(view.viewport(), LEFT, how, at)
        if self.random.random() < .1:
            QTest.mouseDClick(view.viewport(), LEFT, NONE, at)

    def single(self):
        w = self.w
        if w.photos and (w.gallery_open or w.eyes.single):
            w.key_actions['detail'].trigger()
            self.path.append('  single view')
        self.rig.wait(lambda: not w.loading, 'the photo is read')

    def page(self):
        from tone_relay.workspace import TOOLS
        w = self.w
        name, _, _ = self.random.choice(TOOLS)
        self.path.append(f'  page {name}')
        w._rail_tool(name)
        folds = [one for one in w.pages.currentWidget().findChildren(rigs.desktop.Fold)]
        for fold in self.random.sample(folds, min(3, len(folds))):
            fold.set_expanded(self.random.random() < .8)
        if folds and hasattr(w.pages.currentWidget(), 'ensureWidgetVisible'):      # (3.3: the mask page scrolls inside itself)
            w.pages.currentWidget().ensureWidgetVisible(self.random.choice(folds), 0, 100)

    def canvas(self):
        w = self.w
        view = w.stage_stack.currentWidget()
        view = w.canvas if view is w.canvas else getattr(w.compare, 'view', None) if w.compare.on else view
        if view is None or not view.isVisible():
            return
        chance, box = self.random, view.rect()
        at = lambda: QPoint(int(box.width() * chance.uniform(.1, .9)), int(box.height() * chance.uniform(.1, .9)))
        kind = chance.choice(('drag', 'drag', 'drag', 'click', 'wheel', 'double', 'right', 'alt'))
        self.path.append(f'  {kind} on {type(view).__name__}')
        target = view.viewport() if hasattr(view, 'viewport') else view
        if kind == 'click':
            QTest.mouseClick(target, LEFT, NONE, at())
        elif kind == 'alt':
            QTest.mouseClick(target, LEFT, ALT, at())
        elif kind == 'double':
            QTest.mouseDClick(target, LEFT, NONE, at())
        elif kind == 'right' and view is w.canvas:
            QTest.mouseClick(target, RIGHT, NONE, at())
        elif kind == 'wheel':
            place = QPointF(at())
            event = QWheelEvent(place, QPointF(target.mapToGlobal(place.toPoint())), QPoint(), QPoint(0, chance.choice((-240, -120, 120, 240))), Qt.MouseButton.NoButton, NONE, Qt.ScrollPhase.NoScrollPhase, False)
            QApplication.sendEvent(target, event)
        elif kind == 'drag':
            start = at()
            QTest.mousePress(target, LEFT, NONE, start)
            for _ in range(chance.randint(1, 6)):
                start = at() if chance.random() < .3 else start + QPoint(chance.randint(-40, 40), chance.randint(-40, 40))
                event = QMouseEvent(QEvent.Type.MouseMove, QPointF(start), QPointF(target.mapToGlobal(start)), Qt.MouseButton.NoButton, LEFT, NONE)
                QApplication.sendEvent(target, event)
                self.rig.turn(chance.choice((0, 0, .02)))
            if chance.random() < .1:
                self.key()
            QTest.mouseRelease(target, LEFT, NONE, start)

    def context(self):
        w = self.w
        view = w.gallery if w.gallery_open and w.gallery.isVisible() else w.list
        if w.photos and view.isVisible():
            at = view.visualRect(view.model().index(self.random.randrange(len(w.photos)), 0)).center()
            self.path.append('  right click in the list')
            view.customContextMenuRequested.emit(at)

    def folder(self):
        w, kind = self.w, self.random.choice(('here', 'here', 'other', 'added', 'add'))
        self.path.append(f'  folder {kind}')
        if kind == 'here':
            w.browse_folder(self.rig.folder)
        elif kind == 'other':
            w.browse_folder(self.rig.top / 'other')
        elif kind == 'added':
            w._show_imported()
        else:
            w.add_files([str(self.random.choice(self.rig.files['open']))])

    def sky(self):
        w = self.w
        w._open_tool('sky')
        self.path.append('  a sky')
        w.sky_panel.add_file(str(self.rig.top / 'sky.jpg'))

    def photoshop(self):
        self.path.append('  Photoshop')
        self.rig.mode = self.random.choice(('swap', 'swap', 'nothing', 'psd', 'other', 'slow'))
        if self.w.photoshop_action.isEnabled():
            self.w.photoshop_action.trigger()

    def export(self):
        self.path.append('  export')
        self.random.choice((self.w._export, self.w._export_batch, self.w._export_previous, lambda: self.w._export_batch(only_selected=True)))()

    def language(self):
        code = self.random.choice(('zh-Hant', 'zh-Hans', 'en'))
        self.path.append(f'  language {code}')
        self.w._select_language(code)

    def reference(self):
        self.path.append('  reference')
        self.w._load_reference(self.rig.reference)

    def resize(self):
        self.path.append('  size')
        self.w.resize(*self.random.choice(((1030, 670), (1380, 865), (1700, 950))))

    def burst(self):
        self.path.append('  fast through the photos')
        for _ in range(self.random.randint(2, 6)):
            self.w.key_actions[self.random.choice(('next', 'next', 'previous'))].trigger()
            self.rig.turn(self.random.choice((0, .02, .1)))

    # ---- what must hold ----
    def look(self):
        w, note = self.w, self.rig.note
        listed = [w.list.item(row) for row in range(w.list.count())]
        if [shot.entry for shot in w.photos] != listed:
            note('list', f'{len(w.photos)} photos, {len(listed)} entries')
        if w.photos:
            if w.current is None:
                note('current', 'none, with photos')
            elif all(w.current is not one for one in w.photos) and not w.compare.on:
                note('current', f'{w.current.title} is not in the list')
            elif not w.compare.on and w.list.currentRow() != next((i for i, s in enumerate(w.photos) if s is w.current), None):
                note('current', f'row {w.list.currentRow()} for {w.current.title}')
        elif w.current is not None:
            note('current', f'{w.current.title} with an empty list')
        if len({shot.path for shot in w.photos}) != len(w.photos):
            note('list', 'a photo twice')
        if any(shot.path not in w.display_paths for shot in w.photos):
            note('list', 'a photo that is not in the display list')
        shown = w.stage_stack.currentWidget()
        if w.gallery_open and not w.compare.on and shown is not w.gallery and w.photos:
            note('stage', f'grid open, {type(shown).__name__} shown')
        if not w.gallery_open and w.photos and shown is w.gallery:
            note('stage', 'single view, the grid shown')
        if w.view_group.checkedId() != (3 if w.compare.on else 0 if w.gallery_open else 2 if w.canvas.mode == 'split' else 1):
            note('switch', f'{w.view_group.checkedId()}')
        gone = [name for owner in (w, w.groups) for name, one in vars(owner).items() if isinstance(one, QObject) and not isValid(one) and name not in self.dead]
        if gone:
            self.dead.update(gone)
            note('deleted', ', '.join(gone))
        if shortcuts.clashes(w):
            note('keys', str(shortcuts.clashes(w)))

    def settled(self):
        """All work has ended: the picture is that of the settings of this photo; undo and redo."""
        w, rig = self.w, self.rig
        if w.isFullScreen():
            w._toggle_full_screen()
        if self.random.random() < .8:
            w.key_actions['detail'].trigger()
        rig.quiet()
        self.look()
        self.read(w)
        shot = w.current
        if shot is not None and shot.photo is not None and not w.gallery_open and not w.preview_failed and w.preview_pixels is not None:
            shown = np.asarray(w.preview_pixels)
            small = lambda pixels: pixels[::max(1, pixels.shape[0] // 60), ::max(1, pixels.shape[1] // 60)].astype(np.float32) / 65535
            before = w.canvas.before
            if not before.isNull() and shot.compare_photo is not None and (before.width(), before.height()) != shot.compare_photo.image.shape[1::-1]:
                rig.note('picture', f'the original on screen is {before.width()} x {before.height()}, that of {shot.title} {shot.compare_photo.image.shape}')
            if w._own_look(shot):
                try:
                    snapshot = w._render_snapshot(shot)
                    fresh = np.asarray(PreviewRenderer(keep_going=True).render(snapshot[0], *snapshot[1:], frame_shape=shot.photo.size[::-1], lens_view=w.lens_panel.view_mode(), lens_path=shot.file)[0])
                except Exception as error:      # noqa: BLE001 - said, with where
                    rig.note('picture', f'rendered again: {type(error).__name__} {error}')
                else:
                    self.stale += 1
                    if fresh.shape != shown.shape:
                        rig.note('picture', f'{shot.title}: {shown.shape} on screen, {fresh.shape} made again')
                    else:
                        apart = np.abs(fresh.astype(np.int32) - shown.astype(np.int32))
                        if apart.max() > 257:
                            rig.note('picture', f'{shot.title}: up to {apart.max() / 257:.1f} of 255 from the one made again, {(apart.max(-1) > 257 * 4).mean():.2%} by more than 4; settings {self.brief(shot)}')
        self.steps()

    @staticmethod
    def apart(first, second):
        if second is None:
            return 'gone'
        one, two = first[0], second[0]
        found = []

        def go(a, b, way):
            if isinstance(a, dict) and isinstance(b, dict):
                for key in a.keys() | b.keys():
                    go(a.get(key), b.get(key), f'{way}.{key}')
            elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
                for number, pair in enumerate(zip(a, b)):
                    go(*pair, f'{way}[{number}]')
            elif a != b:
                found.append(f'{way}: {a!r:.200} -> {b!r:.200}')
        go(one, two, '')
        return '; '.join(found)[:1500] + f' marks {first[1]} -> {second[1]}'

    @staticmethod
    def brief(shot):
        state = EditSettings.from_edit(shot)
        plain = EditSettings()
        return ', '.join(f'{one.name}={getattr(state, one.name)}' for one in fields(state) if getattr(state, one.name) != getattr(plain, one.name))[:1500]

    def steps(self):
        w, rig = self.w, self.rig
        if w.batch_job is not None:
            return
        w._let_go(), w._commit_crop(), w._finish_drag_edit()
        rig.quiet()
        count = min(self.random.choice((1, 3, 12)), len(w.undo_history))
        if not count:
            return
        titles, former = [step.title for step in w.undo_history], rig.records()
        for forward in (False, True):
            for number in range(count):
                w._step_history(forward=forward)
                if self.random.random() < .3:
                    rig.turn(.02)
        rig.quiet()
        now = rig.records()
        if titles != [step.title for step in w.undo_history]:
            rig.note('undo', f'the steps are others: {titles[-count:]} -> {[step.title for step in w.undo_history][-count:]}')
        for path in former.keys() | now.keys():
            if path in former and former[path] != now.get(path):            # (one may come back from Photoshop meanwhile)
                rig.note('undo', f'{path} after {count} steps back and forth ({titles[-count:]}): {self.apart(former[path], now.get(path))}')

    def again(self):
        """Closed and opened: everything stored is what the window had."""
        w, rig = self.w, self.rig
        if w.isFullScreen():
            w._toggle_full_screen()
        rig.quiet()
        while w.batch_job is not None or w.export_job is not None:
            rig.turn(.05)
        w._let_go(), w._commit_crop(), w._finish_drag_edit()
        former = rig.records()
        shown = {str(path) for path in w.photo_index if (path.parent == rig.folder)}
        rig.shut()
        rig.hands = rig.put_away
        w = rig.open(browse=False)
        rig.settings().setValue('delete/confirm', True)
        for _ in range(2):
            rig.browse()
            rig.quiet()
        gone = {str(p) for p in w._deleted_paths()}
        now = rig.records()
        compared = 0
        for path, record in former.items():
            whole = str(rig.top / path)
            if whole not in shown or whole in gone or (path not in now and not os.path.exists(whole.split('#')[0])):
                continue
            compared += 1
            if path in now and now[path] != record:
                rig.note('stored', f'{path}: {self.apart(record, now[path])}')
            elif path not in now and '\0' not in path and os.path.exists(whole):
                rig.note('stored', f'{path} is not there again')
        rig.hands = self.answer
        return compared


def main():
    seed, steps = int(sys.argv[1]), int(sys.argv[2])
    top = Path(mkdtemp(prefix=f'walk{seed}-', dir=os.environ.get('TMPDIR', '/tmp'))).resolve()
    faulthandler.dump_traceback_later(int(os.environ.get('WALK_LIMIT', 3000)), exit=True)
    rig = rigs.Rig(top, seed=seed, styled=False)
    rigs.photos(rig.folder, sys.argv[3:])
    (top / 'other').mkdir()
    (top / 'out').mkdir()
    for number in range(3):
        rigs.Image.fromarray(rigs.outdoors(30 + number)).save(top / 'other' / f'Z_{number}.jpg')
    rigs.Image.fromarray(rigs.outdoors(50, (300, 500))).save(top / 'sky.jpg')
    rig.reference = rigs.ROOT / 'tone_relay/assets/demo_reference.jpg'
    rig.files = {'open': [str(p) for p in (top / 'other').iterdir()], 'folder': [str(top / 'out')], 'save': [str(top / 'out' / 'saved.png')]}
    settings = rig.settings()
    settings.setValue('output_folder', str(top / 'out'))
    settings.sync()
    rig.stand_in_photoshop()
    if seed % 2:
        rig.known_sky()
    originals = {path: path.read_bytes() for path in rig.folder.iterdir() if not path.is_symlink()}
    walk = Walk(rig)
    rig.open()
    rig.quiet()
    names, weights = zip(*WEIGHTS.items())
    began, compared = monotonic(), 0
    memory = []
    for step in range(steps):
        name = rig.random.choices(names, weights)[0]
        rig.where = f'seed {seed} step {step} {name}'
        walk.did[name] += 1
        walk.path.append(f'{step} {name}')
        before = len(rig.faults)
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
        if step % 10 == 9:
            walk.settled()
        if step == steps // 2:
            compared += walk.again()
        if len(rig.faults) > before:
            print('  the way here:\n    ' + '\n    '.join(walk.path[-24:]), flush=True)
        if step % 50 == 0:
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
    for one in rig.said:
        if one[0] == 'alert':
            print('  alert', one[1:])
    print(f'seed {seed}: {steps} steps, {monotonic() - began:.0f} s, {len(rig.faults)} faults, {walk.stale} pictures made again, {compared} records read again, memory {memory}')
    shutil.rmtree(top, ignore_errors=True)
    sys.stdout.flush()
    os._exit(0)


if __name__ == '__main__':
    main()
