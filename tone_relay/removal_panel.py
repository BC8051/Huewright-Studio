"""Removal workspace. Suggestions are temporary, confirmation creates one undoable region."""
from dataclasses import replace
from pathlib import Path
from threading import Event

import cv2
import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QFileDialog, QHBoxLayout,
                               QPushButton, QScrollArea, QTabBar, QVBoxLayout, QWidget)

from . import file_dialogs, light_scene
from .i18n import set_text, set_tooltip, tr
from .imaging import load_photo, resize_photo
from .removal import (LIMIT, Selection, close_along_edge, compose_mask, dust_candidates, paint_selection_brush,
                      select_at, write_cutout)
from .retouch import Stroke
from .widgets import Knob, label


def _button(text, action, role=''):
    widget = QPushButton(text)
    widget.setObjectName(role)
    widget.clicked.connect(action)
    return widget


def _row(layout, *controls):
    row = QHBoxLayout()
    row.setSpacing(5)
    for widget in controls:
        row.addWidget(widget, 1)
    layout.addLayout(row)


def _combo(items):
    combo = QComboBox()
    for name, value in items:
        combo.addItem(name, value)
    return combo


class _Overlay(QWidget):
    """Use the native canvas transform, drawing only detached display data."""
    def __init__(self, canvas):
        super().__init__(canvas)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(canvas.rect())
        self.image = QImage()
        self.pins = []
        self.path = []
        self.shape = ''
        self.sample = self.cursor_point = None
        self.radius = 0
        self.hide()

    def paintEvent(self, event):
        canvas = self.parent()
        if canvas.mode != 'after' or canvas.before.isNull():
            return
        box = canvas.photo_rect()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            warp = canvas._warp()
            if warp is not None:                    # the photo is drawn through its geometry: so is this
                p.setClipRect(canvas.crop_rect())
                p.setWorldTransform(warp, True)
            p.setClipRect(box, Qt.ClipOperation.IntersectClip if warp is not None else Qt.ClipOperation.ReplaceClip)
            if not self.image.isNull():
                p.drawImage(box, self.image)
            for item, pin, keep in self.pins:
                position = canvas._view_point(pin, box)
                p.setBrush(QColor('#126e63' if keep else '#b83240'))
                p.setPen(QPen(QColor('white'), 1.5))
                p.drawEllipse(position, 12, 12)
                x, y = position.x(), position.y()
                p.drawText(QRectF(x-12, y-12, 24, 24), Qt.AlignmentFlag.AlignCenter, str(item))
            p.setBrush(Qt.BrushStyle.NoBrush)
            if self.sample:
                p.setPen(QPen(QColor('#6ef9de'), 2))
                p.drawEllipse(canvas._view_point(self.sample, box), 6, 6)
            if self.path:
                points = [canvas._view_point(v, box) for v in self.path]
                p.setPen(QPen(QColor('#fee2b7'), 1.6, Qt.PenStyle.DashLine))
                if self.shape == 'box':
                    p.drawRect(QRectF(points[0], points[-1]).normalized())
                elif self.shape == 'lasso':
                    p.drawPolygon(points)
                else:
                    radius = self.radius * min(box.width(), box.height())
                    p.setPen(QPen(QColor(244, 190, 113, 150), max(2., radius*2),
                                  Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                    p.drawPolyline(points)
            if self.cursor_point and self.shape == 'brush':
                radius = self.radius * min(box.width(), box.height())
                for line, size in [('#101113', 3), ('#fff4de', 1)]:
                    p.setPen(QPen(QColor(line), size))
                    p.drawEllipse(self.cursor_point, radius, radius)


class RemovalPanel(QScrollArea):
    def __init__(self, window):
        super().__init__()
        self.editor = window
        self.overlay = _Overlay(window.canvas)
        self.cancel = None
        self.repairing = False
        self.photo = self.source = self.mask = None
        self.people, self.keep, self.pinned = [], set(), set()
        self.active = False
        self._outside = []
        self._from_outside = None
        self.picked = False             # a region of 已套用區域 was chosen by the user: Delete is for it
        self.tint = QColor('#ff475b')
        self.solid = QColor('#e8dfd2')
        self.anchor = self.clone = None
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        self.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(14, 14, 14, 16)
        layout.setSpacing(8)
        layout.addWidget(label('AI 移除與修復', 'Heading', True))
        self.tabs = QTabBar()
        self.tabs.setObjectName('FineTabs')
        for title in ('路人移除', '物件與污點', '去背'):
            self.tabs.addTab(title)
        layout.addWidget(self.tabs)
        self.hint = label('', 'Muted', True)
        layout.addWidget(self.hint)
        self.sections = []
        for _ in range(3):
            page = QWidget()
            box = QVBoxLayout(page)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(7)
            self.sections.append(box)
            layout.addWidget(page)
        people, objects, background = self.sections
        self.detect = _button('自動辨識人物', self._detect)
        people.addWidget(self.detect)
        self.individual = QComboBox()
        self.toggle = _button('切換保留／移除', self._toggle_current)
        people.addWidget(self.individual)
        people.addWidget(self.toggle)
        self.all = _button('全選可移除者', lambda: self._mark('all'))
        self.none = _button('全部保留', lambda: self._mark('none'))
        self.restore = _button('保留主角', lambda: self._mark('main'))
        _row(people, self.all, self.none, self.restore)
        self.method = _combo([('AI 修復筆刷 · LaMa', 'lama'), ('污點與灰塵 · 傳統修復', 'heal'),
                              ('仿製圖章', 'clone')])
        objects.addWidget(self.method)
        self.auto_dust = _button('找出疑似灰塵', self._dust)
        self.pick = _button('AI 點選物件', self._picking)
        self.pick.setCheckable(True)
        _row(objects, self.pick, self.auto_dust)
        self.bg_source = _combo([('一般主體', 'subject'), ('人像髮絲 · MODNet（實驗）', 'portrait')])
        background.addWidget(self.bg_source)
        self.select_bg = _button('AI 選取背景', self._detect)
        background.addWidget(self.select_bg)
        self.bg_method = _combo([('輸出透明 PNG', 'transparent'), ('模糊背景', 'blur'),
                                 ('替換純色背景', 'solid'), ('套用背景照片並輸出 PNG', 'photo')])
        background.addWidget(self.bg_method)
        self.choose_color = _button('背景顏色…', self._color)
        background.addWidget(self.choose_color)
        self.message = label('', 'Meta', True)
        layout.addWidget(self.message)
        self.stop = _button('停止辨識', self._stop)
        layout.addWidget(self.stop)
        # 3.0: a repair that another photo interrupted is offered again on its photo (it was dropped without a word).
        self.asked = self.interrupted = None
        # 3.0 (owner, 2026-12-26): a repair whose photo or page was left goes on, and is applied when done.
        self.detached = {}                  # its Event -> what was asked (as `asked`)
        self.resume = _button('再修復一次', self._resume)
        self.resume.hide()
        layout.addWidget(self.resume)
        self.form = _combo([('筆刷', 'brush'), ('矩形框選', 'box'), ('套索', 'lasso')])
        self.subtract = QCheckBox('扣除選區')
        _row(layout, self.form, self.subtract)
        self.radius = Knob('筆刷半徑', 1, 130, 15, divisor=10, suffix='%')
        self.strength = Knob('修復強度', 1, 100, 100, suffix='%')
        layout.addWidget(self.radius)
        layout.addWidget(self.strength)
        self.apply = _button('確認移除', self._commit, 'Primary')
        layout.addWidget(self.apply)
        self.clear = _button('清除選區', self._reset)
        self.compare = _button('比較原圖', self._compare)
        _row(layout, self.clear, self.compare)
        self.advanced = _button('遮罩選項', lambda: self.options.setVisible(self.advanced.isChecked()), 'Tab')
        self.advanced.setCheckable(True)
        layout.addWidget(self.advanced)
        self.options = QWidget()
        controls = QVBoxLayout(self.options)
        controls.setContentsMargins(0, 0, 0, 0)
        self.grow = Knob('擴張／收縮', -20, 20, 2, suffix=' px')
        self.feather = Knob('向內羽化', 0, 16, 2, suffix=' px')
        self.opacity = Knob('遮罩透明度', 0, 100, 43, suffix='%')
        for knob in (self.grow, self.feather, self.opacity):
            controls.addWidget(knob)
            knob.changed.connect(self._refresh)
        controls.addWidget(_button('選區顏色…', lambda: self._color(True)))
        layout.addWidget(self.options)
        self.options.hide()
        layout.addWidget(label('已套用區域', 'Section'))
        self.history = QComboBox()
        self.retry = _button('重新修補', self._retry)
        self.delete = _button('刪除區域', self._delete)
        self.candidates = QComboBox()
        self.candidates.activated.connect(self._candidate)
        self.mix = _button('套用目前強度至此區域', self._mix)
        layout.addWidget(self.history)
        layout.addWidget(self.candidates)
        layout.addWidget(self.mix)
        _row(layout, self.retry, self.delete)
        layout.addStretch()
        self.history.currentIndexChanged.connect(self._history)
        self.history.activated.connect(lambda _: setattr(self, 'picked', True))
        self.radius.changed.connect(self._cursor)
        self.form.currentIndexChanged.connect(self._cursor)
        self.method.currentIndexChanged.connect(self._tools)
        self.bg_method.currentIndexChanged.connect(self._tools)
        self.tabs.currentChanged.connect(self._tab)
        window.canvas.installEventFilter(self)
        self._tab(0)

    def choose(self, key):
        self.tabs.setCurrentIndex({'people': 0, 'background': 2}.get(key, 1))
        self.form.setCurrentIndex(max(0, self.form.findData(key)))
        self.method.setCurrentIndex(max(0, self.method.findData(key)))
        self.verticalScrollBar().setValue(0)
        self._after()

    def _after(self):
        self.editor.modes.button(2).setChecked(True)
        self.editor._set_view(2)

    def _compare(self):
        index = 2 if self.editor.canvas.mode == 'split' else 1
        self.editor.modes.button(index).setChecked(True)
        self.editor._set_view(index)

    def _tab(self, index):
        for row, group in enumerate(self.sections):
            group.parentWidget().setVisible(index == row)
        self.grow.set_value((2, 0, 0)[index])
        self.feather.set_value((2, 1, 0)[index])
        self._reset()
        self._tools()

    def _tools(self):
        tab = self.tabs.currentIndex()
        if tab == 0:
            hint = '點選編號切換，綠色保留，紅色待移除。也可以用筆刷畫一圈，圈住要移除的人。確認前不會更動照片。'
            action = '確認移除'
        elif tab == 1:
            hint = ('按住 Alt／Option 點選來源，再刷過要替換的範圍。' if self.method.currentData() == 'clone'
                    else '用筆刷塗過，或畫一圈圍住，放開後圈內全部選取，頭尾留一點縫也可以。')
            action = '套用修復'
        else:
            hint = '先選取背景，再用筆刷修正邊緣。透明 PNG 會保留主體。'
            action = '另存 PNG…' if self.bg_method.currentData() in ('transparent', 'photo') else '套用背景'
        self.strength.setVisible(action != '另存 PNG…' or self.history.count() > 0)
        self.choose_color.setVisible(self.bg_method.currentData() == 'solid')
        self.choose_color.setStyleSheet('border-left: 15px solid ' + self.solid.name())
        set_text(self.hint, hint)
        set_text(self.apply, action)
        self.overlay.sample = self.clone if tab == 1 and self.method.currentData() == 'clone' else None
        self.pick.setVisible(self.method.currentData() != 'clone')
        if self.method.currentData() == 'clone':
            self.pick.setChecked(False)
        self.overlay.update()

    def sync(self):
        shot = self.editor.current
        photo = shot.photo if shot else None
        active = self.editor.pages.currentWidget() is self and photo is not None
        self.widget().setEnabled(photo is not None)
        if self.active != active or (active and self.photo is not photo):
            if self.repairing and self.asked is not None:
                self._detach()                      # (it goes on: the next photo's preview no longer waits for it)
            self._cancel()
            self.photo = photo if active else None
            self.source = resize_photo(photo.image, LIMIT) if active else None
            self.clone = self.overlay.sample = None     # (another photo, or the page was left)
            self.picked = False
            self._reset()
            self._offer_again()
            if active:
                self._attach()
                if self.detached and not self.repairing and self.resume.isHidden():
                    # (said here too: the status line is taken by the photo that loads)
                    set_text(self.message, '修復會在背景繼續，完成後自動套用。')
        if active and not self.active:
            self._after()
        self.active = active
        self.overlay.setVisible(active)
        if active:
            self.overlay.setGeometry(self.editor.canvas.rect())
            self._history_items()

    def _detach(self):
        """The repair that runs goes on without the panel: its photo, or this page, was left."""
        self.detached[self.cancel] = self.asked
        self.cancel = self.asked = None
        self.repairing = False
        self.message.clear()
        self._controls()
        self._history()
        self._refresh()
        self.editor._message('修復會在背景繼續，完成後自動套用。')

    def _attach(self):
        """Back on a photo whose repair still runs: the panel shows it again (progress, 取消修復)."""
        shot = self.editor.current
        event = next((event for event, asked in self.detached.items() if asked[0] is shot), None)
        if event is None or self.cancel is not None:
            return
        self.asked = self.detached.pop(event)
        self.cancel = event
        self.repairing = True
        self.resume.hide()
        self._controls()
        self._history()
        self.apply.setEnabled(False)
        set_text(self.message, '這張照片的修復還在計算，完成後會自動套用。')

    def _ended_away(self, asked, error):
        """A repair has ended while its photo (or this page) was not shown."""
        name = asked[0].title
        if error:
            self.interrupted = asked            # offered again on its photo
            said = f'「{name}」的修復沒有套用，回到這張照片可以再修復一次。'
        else:
            said = f'「{name}」的修復已在背景完成並套用，可復原。'
        self.editor._message(said)
        if self.active and not self.repairing:
            set_text(self.message, said)
            if self.editor.current is asked[0]:
                self._history_items()
                self._after()
                self._offer_again()

    def stop_for(self, shots):
        """These photos are put back to how they came: a repair that still runs for one of them is not applied to it
        afterwards (it was, when nothing else had been changed on the photo)."""
        for event in [event for event, asked in self.detached.items() if asked[0] in shots]:
            event.set()
            del self.detached[event]
        if self.repairing and self.asked is not None and self.asked[0] in shots:
            self._stop()

    def stop_all(self):
        """The window closes: nothing goes on."""
        for event in self.detached:
            event.set()
        self.detached.clear()
        self._cancel()

    def _offer_again(self):
        """On the photo whose repair was interrupted, with the strokes it had then: say so and offer the repair.
        The request is forgotten once the photo has other strokes or another frame."""
        held, shot = self.interrupted, self.editor.current
        fits = False
        if held is not None and self.photo is not None and shot is held[0]:
            fits = shot.strokes == held[2] and self.photo.image.shape == held[1]
            if not fits:
                self.interrupted = None
        self.resume.setVisible(fits)
        if fits:
            set_text(self.message, '這張照片的修復沒有完成，還沒有套用。')

    def _resume(self):
        held = self.interrupted
        self.interrupted = None
        self.resume.hide()
        if held is not None and self.editor.current is held[0] and self.editor.current.strokes == held[2]:
            self._save(held[3], held[4])

    def _history_items(self):
        selected = self.history.currentData()
        with QSignalBlocker(self.history):
            self.history.clear()
            for index, s in enumerate(self.editor.current.strokes):
                if s.selection:
                    title = tr({'lama': 'LaMa', 'heal': '修復筆刷', 'clone': '仿製圖章',
                                'blur': '模糊背景', 'solid': '替換純色背景'}[s.selection.method])
                    self.history.addItem(f'{index+1:02}   ·   {title}   ·   {s.strength:.0%}', index)
            index = self.history.findData(selected) if selected is not None else -1
            self.history.setCurrentIndex(index if index >= 0 else self.history.count()-1)
        self._history()

    def retranslate(self):
        self._controls()
        if self.active:
            self._history_items()

    def _history(self):
        index = self.history.currentData()
        self.history.setEnabled(not self.repairing)
        self.candidates.setEnabled(not self.repairing)
        self.delete.setEnabled(index is not None and not self.repairing)
        self.mix.setEnabled(not self.repairing)
        self.mix.setVisible(index is not None)
        self.strength.setVisible(index is not None or self.tabs.currentIndex() != 2
                                 or self.bg_method.currentData() not in ('transparent', 'photo'))
        shot = self.editor.current
        selected = shot.strokes[index].selection if shot is not None and index is not None and index < len(shot.strokes) else None
        self.retry.setEnabled(selected is not None and selected.method == 'lama' and not self.repairing)
        metadata = (f'LaMa · {selected.model} · seed {selected.seed}'
                    if selected and selected.method == 'lama' else '')
        set_tooltip(self.history, metadata)
        self.candidates.clear()
        if selected and selected.candidates:
            for n, seed in enumerate(selected.candidates, 1):
                self.candidates.addItem(f"{tr('修復候選')}  {n}  ·  {seed}", seed)
            self.candidates.setCurrentIndex(selected.candidates.index(selected.seed))
        self.candidates.setVisible(self.candidates.count() > 1)

    def _candidate(self, item):
        index = self.history.currentData()
        strokes = list(self.editor.current.strokes)
        selection = strokes[index].selection
        strokes[index] = replace(strokes[index], selection=replace(selection, seed=selection.candidates[item]))
        self._save('修復候選', tuple(strokes))

    def _mix(self):
        index = self.history.currentData()
        strokes = list(self.editor.current.strokes)
        strokes[index] = replace(strokes[index], strength=self.strength.value/100)
        self._save('修復強度', tuple(strokes))

    def _delete(self):
        index = self.history.currentData()
        strokes = self.editor.current.strokes
        self._save('刪除區域', strokes[:index]+strokes[index+1:])

    def _retry(self):
        index = self.history.currentData()
        strokes = list(self.editor.current.strokes)
        selection = strokes[index].selection
        strokes[index] = replace(strokes[index], selection=selection.regenerate())
        self._save('重新修補', tuple(strokes))

    def _save(self, title, strokes, *, applied=None):
        if self.cancel is not None:
            return

        def update():
            self._history_items()
            self._after()
            if applied is not None:
                applied()

        if not any(s.selection and s.selection.method == 'lama' for s in strokes):
            if self.editor._change_photo(title, strokes=strokes):
                update()
                self.editor._queue_preview(1)
            return

        event = self.cancel = Event()
        self.repairing = True
        shot = self.editor.current
        self.asked = shot, shot.photo.image.shape, shot.strokes, title, strokes
        self.interrupted = None
        self.resume.hide()
        self._controls()
        self._history()
        self.apply.setEnabled(False)
        set_text(self.message, '正在準備修復…')

        def completed(error):
            if self.cancel is not event:
                away = self.detached.pop(event, None)
                if away is not None:
                    self._ended_away(away, error)
                return
            self.cancel = None
            self.repairing = False
            self.asked = None
            if error:
                self._history()
                set_text(self.message, f'修復未套用。{error}')
            else:
                set_text(self.message, '修復已套用，可復原。')
                update()
            self._controls()
            self._refresh()

        def progress(value):
            if self.cancel is event and value.total and value.stage.startswith('LaMa'):
                set_text(self.message, f'LaMa · CPU · 修復區塊 {value.completed} / {value.total}')

        self.editor._prepare_repair(title, strokes, event, completed, progress)

    def _reset(self):
        self._cancel()
        self.people, self.keep, self.pinned = [], set(), set()
        self.overlay.image = QImage()
        self.overlay.path = []
        self.overlay.pins = []
        self.anchor = None              # (3.0: the clone source stays until another is chosen, as in Lightroom)
        self._outside = []              # the stroke's way past the edge of the photo, along that edge
        self._from_outside = None       # where a press beside the photo is now: the stroke begins when it comes in
        self.overlay.update()
        self.base = np.zeros(self.source.shape[:2], np.uint8) if self.source is not None else None
        self.changes = np.zeros_like(self.base, dtype=np.int8) if self.source is not None else None
        self.mask = None
        self.message.clear()
        self.pick.setChecked(False)
        self.subtract.setChecked(False)
        self.apply.setEnabled(False)
        self._controls()
        self._cursor()

    def _cursor(self):
        self.overlay.shape = self.form.currentData()
        self.overlay.radius = self.radius.value / 1000.
        self.radius.setVisible(self.overlay.shape == 'brush')
        self.overlay.update()

    def _color(self, overlay=False):
        result = QColorDialog.getColor(self.tint if overlay else self.solid, self)
        if result.isValid():
            if overlay:
                self.tint = result
                self._refresh()
            else:
                self.solid = result
                self._tools()

    def _controls(self):
        self.pick.setEnabled(not self.cancel)
        self.auto_dust.setEnabled(not self.cancel)
        # Re-running detection must not silently discard hand-picked subjects.
        self.detect.setVisible(not self.people)
        self.detect.setEnabled(not self.cancel and not self.people)
        self.select_bg.setEnabled(not self.cancel)
        self.bg_source.setEnabled(not self.cancel)
        self.stop.setVisible(bool(self.cancel))
        set_text(self.stop, '取消修復' if self.repairing else '停止辨識')
        for widget in (self.form, self.subtract, self.method, self.bg_method, self.radius,
                       self.strength, self.grow, self.feather, self.toggle, self.all, self.none, self.restore):
            widget.setEnabled(not self.repairing)
        for widget in (self.individual, self.toggle, self.all, self.none, self.restore):
            widget.setVisible(bool(self.people))
        prev = self.individual.currentIndex()
        self.individual.clear()
        for p in self.people:
            status = '保留' if p.id in self.keep else '待移除'
            warning = (' · ' + tr('請複核')) if p.confidence < .65 else ''
            self.individual.addItem(f'{p.id:02}  ·  {tr(status)}  ·  {p.confidence:.0%}{warning}', p.id)
        self.individual.setCurrentIndex(max(0, prev))

    def _cancel(self):
        if self.cancel is not None:
            repairing = self.repairing
            self.cancel.set()
            self.cancel = None
            self.repairing = False
            self.message.clear()
            self._controls()
            if repairing:
                self._history()
            self._refresh()

    def _stop(self):
        repairing = self.repairing
        self.asked = None                   # the user's own stop: nothing to offer again
        self._cancel()
        if repairing:
            set_text(self.message, '已取消修復。選區與歷史保持原狀。')

    def _picking(self):
        self._after()
        set_text(self.message, '點一下物件中央。再次按下按鈕可回到筆刷。' if self.pick.isChecked() else '')

    def _dust(self):
        self._after()
        self.method.setCurrentIndex(self.method.findData('heal'))
        self.pick.setChecked(False)
        self._suggest()

    def _suggest(self, point=None):
        from .color_gpu import accelerator
        event = self.cancel = Event()
        source = self.source
        subtract = self.subtract.isChecked()
        gpu = accelerator.enabled
        self._controls()
        self.apply.setEnabled(False)
        set_text(self.message, '正在計算選區…')

        def work(_report):
            if point is None:
                return dust_candidates(source)
            return select_at(source, point, gpu=gpu)

        def done(result, error):
            if self.cancel is not event:
                return
            self.cancel = None
            if error:
                set_text(self.message, error)
            elif point is None:
                mask, count = result
                self.changes[mask > 0] = -1 if subtract else 1
                self.message.setText(f"{tr('疑似灰塵，請複核')} · {count}")
            else:
                mask, version, provider = result
                self.changes[mask > 0] = -1 if subtract else 1
                self.pick.setChecked(False)
                if mask.any():
                    self.anchor = self.anchor or point
                    self.message.setText(f'{version} · {provider}')
                else:
                    set_text(self.message, '此處沒有清楚的物件，請改用筆刷。')
            self._controls()
            self._refresh()
        self.editor._job(work, done)

    def _detect(self):
        from .people import detect_people
        from .ai_masks import subject_probability, _refine_edges
        from .color_gpu import accelerator
        self._after()
        source = self.source
        detecting = self.tabs.currentIndex() == 0
        portrait = self.bg_source.currentData() == 'portrait'
        event = self.cancel = Event()
        self.apply.setEnabled(False)
        gpu = accelerator.enabled
        self._controls()
        set_text(self.message, '正在辨識人物…' if detecting else '正在建立背景遮罩…')

        def work(report):
            if detecting:
                return detect_people(source, lambda a,b: report((a,b)), event.is_set)
            if portrait:
                from .portrait_matte import available, portrait_alpha
                if not available():
                    return None
                matte, backend = portrait_alpha(source)
                if matte.shape != source.shape[:2] or not np.isfinite(matte).all():
                    raise RuntimeError('MODNet · Invalid alpha')
                return np.uint8(np.rint(255*(1-np.clip(matte, 0, 1)))), backend
            probability, provider, model = subject_probability(source, gpu=gpu)
            matte = _refine_edges(source, probability, soft_edge=True)
            matte = cv2.resize(matte, source.shape[1::-1])
            return np.uint8(np.rint(255*(1-matte))), f'{model.version} · {provider}'

        def done(result, error):
            if self.cancel is not event:
                return
            self.cancel = None
            if error:
                set_text(self.message, error)
            elif detecting:
                self.people = result
                self.keep = {p.id for p in result if p.protected or p.confidence < .55}
                if result:
                    self.message.setText(f'MediaPipe · CPU  ·  {len(result)}')
                else:
                    set_text(self.message, '未辨識到人物。可改用筆刷或套索。')
            elif result is None:
                set_text(self.message, '請先在模型庫安裝 MODNet，或選用一般主體。')
            else:
                self.base, backend = result
                self.message.setText(backend)
            self._controls()
            self._refresh()

        def progress(value):
            if self.cancel is event:
                self.message.setText(f'MediaPipe · CPU  ·  {value[0]} / {value[1]}')
        self.editor._job(work, done, progress=progress)

    def _mark(self, mode):
        self.keep = {p.id for p in self.people if mode == 'none' or mode == 'main' and p.protected} | self.pinned
        self._controls()
        self._refresh()

    def _toggle_current(self):
        self._toggle(self.individual.currentData())

    def _toggle(self, index):
        if index in self.keep:
            self.keep.remove(index)
            self.pinned.discard(index)
        else:
            self.keep.add(index)
            self.pinned.add(index)
        self._controls()
        self.individual.setCurrentIndex(self.individual.findData(index))
        self._refresh()

    def _refresh(self):
        if self.source is None:
            return
        self.mask, protected = compose_mask(self.base, self.changes, self.people, self.keep,
                                            self.grow.value, self.feather.value)
        self.apply.setEnabled(bool(np.any(self.mask)) and not self.cancel)
        rgba = np.empty((*self.mask.shape, 4), np.uint8)
        rgba[..., :3] = self.tint.getRgb()[:3]
        rgba[..., 3] = self.mask
        rgba[protected > 0] = (45, 218, 177, 210)
        rgba[..., 3] = np.rint(rgba[..., 3] * ((100-self.opacity.value)/100)).astype(np.uint8)
        warp = self.editor.display_warp
        if warp is not None:
            rgba = warp.apply(rgba)
        h, w = self.mask.shape
        self.overlay.image = QImage(rgba.data, w, h, rgba.strides[0], QImage.Format.Format_RGBA8888).copy()
        self.overlay.pins = []
        for person in self.people:
            pin = person.pin
            if warp is not None:
                for _ in range(5):
                    mapped = warp.input_point(pin)
                    pin = tuple(np.clip(np.add(pin, np.subtract(person.pin, mapped)), 0, 1))
            self.overlay.pins.append((person.id, pin, person.id in self.keep))
        self.overlay.update()

    def eventFilter(self, watched, event):
        if watched is not self.editor.canvas or not self.active:
            return super().eventFilter(watched, event)
        kind = event.type()
        if kind == QEvent.Type.Resize:
            self.overlay.setGeometry(watched.rect())
        if kind == QEvent.Type.Leave:
            self.overlay.cursor_point = None
            self.overlay.update()
        if kind not in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease):
            return False
        if self.cancel or watched.mode != 'after':
            self.overlay.path.clear()
            return False
        point = watched.image_point(event.position())
        if kind == QEvent.Type.MouseMove:
            self.overlay.cursor_point = watched.virtual_pos(event.position()) if point else None
            if self._from_outside is not None and not self.overlay.path:
                if not event.buttons() & Qt.MouseButton.LeftButton:
                    self._from_outside = None
                elif point:                     # a stroke that began beside the photo begins at its edge
                    self.overlay.path = self._edge_point(self._from_outside) + [point]
                    self._from_outside, self._outside = None, []
                else:
                    self._from_outside = event.position()
            if self.overlay.path and point:
                self.overlay.path += self._outside + [point]
                self._outside = []
            elif self.overlay.path:             # past the edge: it counts, along the edge, once the pointer is back
                self._outside += self._edge_point(event.position())
            self.overlay.update()
            return bool(self.overlay.path)
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        if kind == QEvent.Type.MouseButtonRelease and self._from_outside is not None:
            self._from_outside = None           # (pressed and let go beside the photo: nothing)
            return True
        if (kind == QEvent.Type.MouseButtonPress and point is None and self.overlay.shape == 'brush'
                and not self.pick.isChecked() and not watched.photo_rect().isEmpty()):
            self._from_outside = event.position()
            return True
        if kind == QEvent.Type.MouseButtonPress and point:
            for index, pin, _ in self.overlay.pins:
                if (watched._view_point(pin, watched.photo_rect())
                        - watched.virtual_pos(event.position())).manhattanLength() < 15:
                    self._toggle(index)
                    return True
            if self.tabs.currentIndex() == 1 and self.method.currentData() == 'clone' and (
                    event.modifiers() & Qt.KeyboardModifier.AltModifier):
                self.overlay.sample = point
                self.clone = self.editor._input_point(point)
                self.overlay.update()
                return True
            if self.tabs.currentIndex() == 1 and self.pick.isChecked():
                self._suggest(self.editor._input_point(point))
                return True
            self.overlay.path = [point]
            self._outside = []
            self.overlay.update()
            return True
        if kind == QEvent.Type.MouseButtonRelease and self.overlay.path:
            path = self.overlay.path
            if point:
                path += self._outside + [point]
            else:                               # let go beside the photo: the stroke ends where it left
                path += self._outside[:1] or self._edge_point(event.position())
            self.overlay.path, self._outside = [], []
            self._paint(path)
            return True
        return False

    def _edge_point(self, position):
        """The place on the edge of the shown photo that is nearest to a pointer outside it: [point] or []."""
        canvas = self.editor.canvas
        shown = canvas.crop_rect()
        point = canvas.image_point(QPointF(min(max(position.x(), shown.left() + .01), shown.right() - .01),
                                           min(max(position.y(), shown.top() + .01), shown.bottom() - .01)))
        return [point] if point else []

    def _along_edge(self, path):
        """The points that close a brush stroke along the edge of the shown photo (removal.close_along_edge), in the
        frame as the path is; measured on the screen, where that edge is straight whatever the geometry."""
        canvas = self.editor.canvas
        box, shown, warp = canvas.photo_rect(), canvas.crop_rect(), canvas._warp()
        if box.isEmpty() or shown.isEmpty():
            return []
        screen = [canvas._view_point(p, box) for p in path]
        if warp is not None:
            screen = [warp.map(p) for p in screen]
        reach = self.overlay.radius * min(box.width(), box.height()) * (1. if warp is None else abs(warp.m11()) or 1.) + 4
        way = close_along_edge([(p.x(), p.y()) for p in screen],
                               (shown.left(), shown.top(), shown.right(), shown.bottom()), reach)
        return [q for x, y in way for q in self._edge_point(QPointF(x, y))]

    def _paint(self, path):
        if (self.overlay.shape == 'brush' and (self.tabs.currentIndex() == 0 or self.tabs.currentIndex() == 1
                                               and self.method.currentData() in ('lama', 'heal'))):
            path = list(path) + self._along_edge(path)
        points = tuple(map(self.editor._input_point, path))
        if self.anchor is None:
            self.anchor = points[0]
        h, w = self.base.shape
        q = np.rint(np.array(points) * [w-1, h-1]).astype(np.int32)
        value = -1 if self.subtract.isChecked() else 1
        if self.overlay.shape == 'box':
            cv2.rectangle(self.changes, tuple(q[0]), tuple(q[-1]), value, -1)
        elif self.overlay.shape == 'lasso':
            if len(q) >= 3:
                cv2.fillPoly(self.changes, [q], value)
        else:
            radius = max(1, round(min(w, h)*self.overlay.radius))
            # A ring is filled wherever the brush marks what is to go: on 路人移除 too, the tab the page opens on
            # (it stayed hollow there, and LaMa then took a ring-shaped strip out of the person). Not for the
            # clone stamp, nor where the brush only corrects the edge of the background.
            tab = self.tabs.currentIndex()
            fill = tab == 0 or (tab == 1 and self.method.currentData() in ('lama', 'heal'))
            paint_selection_brush(self.changes, q, radius, value, fill_loops=fill)
        self._refresh()

    def _commit(self):
        if self.cancel is not None:
            return
        tab = self.tabs.currentIndex()
        method = ('lama', self.method.currentData(), self.bg_method.currentData())[tab]
        if self.mask is None or not np.any(self.mask):
            return
        if method == 'clone' and self.clone is None:
            set_text(self.message, '請先按住 Alt／Option 點選仿製來源。')
            return
        if method in ('transparent', 'photo'):
            self._export(method == 'photo')
            return
        if method in ('lama', 'heal') and np.all(self.mask):
            set_text(self.message, '請在選區周圍留一些背景。')
            return
        try:
            region = Selection.make(self.mask, method, color=self.solid.getRgb()[:3])
        except ValueError as exc:
            set_text(self.message, str(exc))
            return
        stroke = Stroke('region', (self.anchor or (.5, .5),), self.overlay.radius,
                        self.strength.value/100, self.clone, region)
        strokes = self.editor.current.strokes
        if len(strokes) >= 2000 or len(region.alpha) + sum(len(s.selection.alpha) for s in strokes if s.selection) > 5_000_000:
            set_text(self.message, '區域資料過大。請先另存修圖結果。')
            return
        large = np.count_nonzero(self.mask) > .012 * self.mask.size

        def applied():
            self.history.setCurrentIndex(self.history.count()-1)
            self._reset()
            if method == 'lama':
                set_text(self.message, 'LaMa · CPU · 補景為推估內容，可復原。')
            elif method == 'heal':
                # 3.0: a large region over a clear edge is filled from the reduced picture in the fitted view and from
                # the whole one in the export, and the two textures differ (100 % agrees with the export): said.
                set_text(self.message, '傳統修復已套用，可復原。範圍較大：請放大到 100% 確認，匯出的紋路以 100% 檢視為準；'
                                       '大範圍建議改用 AI 修復筆刷。' if large else '傳統修復已套用，可復原。')

        self._save('AI 移除與修復', strokes+(stroke,), applied=applied)

    def _export(self, replace_background):
        background = None
        if replace_background:
            name, _ = file_dialogs.getOpenFileName(self, tr('選擇背景照片'))
            if not name:
                return
            background = Path(name)
        shot = self.editor.current
        name, _ = file_dialogs.getSaveFileName(self, tr('另存 PNG…'),
                                               # (beside the photo: a bare name is in the folder the program was
                                               # started in, which on Windows is the program's own)
                                               str(shot.file.with_name(shot.path.stem+'_cutout.png')), 'PNG (*.png)')
        if not name:
            return
        path = Path(name).with_suffix('.png')
        if path.exists():
            set_text(self.message, '檔案已存在，請使用新檔名。')
            return
        source, raw, negative = shot.path, shot.raw, shot.negative
        held = shot.photo.image if shot.decoded_options == (raw, negative) else None
        snapshot = self.editor._render_snapshot(shot, seen=False)[1:]         # (a file: with what the masks do, shown or not)
        self.editor._commit_crop()
        mask, geometry, crop = self.mask, shot.geometry, shot.crop
        self.apply.setEnabled(False)
        set_text(self.message, '正在輸出 PNG…')

        def work(report):
            from .preview import PreviewRenderer
            image = load_photo(source, raw_options=raw, negative=negative).image
            pixels, warp, *_ = PreviewRenderer(scopes=False, rays_final=True).render(
                image, *snapshot, light_frame=lambda: light_scene.frame(source, image, raw, negative, held))
            back = load_photo(background).image if background else None
            write_cutout(path, pixels, mask, warp, back, geometry, crop)

        def done(_, error):
            if self.editor.current is shot:
                self.apply.setEnabled(self.mask is not None and bool(self.mask.any()))
                set_text(self.message, error or 'PNG 匯出完成')
        self.editor._job(work, done, writes_file=True)
