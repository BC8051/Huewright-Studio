"""換天空 in the 光學 panel: which sky, and how it lies on the photo. Every change is an edit of `Optics.sky` (sky.py), so undo,
copy and paste, batch export and the catalog work as for the rest."""
from dataclasses import replace

from PySide6.QtCore import QSignalBlocker, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QCheckBox, QComboBox, QPushButton

from . import scene, sky, sky_gaps, sky_store
from .file_dialogs import getOpenFileName
from .i18n import localize, set_text, set_tooltip, tr
from .panel_widgets import Fold
from .widgets import Knob, label

TITLE = '換天空'
OWN = '這張照片的天空'
MODEL = '換天空需要先下載場景模型（EoMT Small），才找得到天空在哪裡。'
# (field, title, slider min, slider max, value at rest, divisor of the number shown, suffix, hint); a slider step is a hundredth
KNOBS = (
    ('height', '高低', -100, 100, 0, 1, '', '把新天空往上或往下移。'),
    ('across', '左右', -100, 100, 0, 1, '', '把新天空往左或往右移。放大後能移得更多。'),
    ('zoom', '縮放', 100, 300, 100, 1, '%', '放大新天空，雲會變大。'),
    ('light', '天空亮度', -200, 200, 0, 100, ' EV', '只改新天空的亮度。'),
    ('edge', '天空邊緣', -100, 100, 0, 1, '', '邊緣還看得到舊天空時往右拉；髮絲或樹枝被吃掉時往左拉。'),
    ('follow', '前景跟隨', 0, 100, 50, 1, '%', '前景的亮度和色溫往新天空靠多少。0 是前景完全不變。'),
)
PICK, CLEAR = '點一下漏掉的地方', '清除補上的地方（{count}）'
PICK_TIP = '頭髮或手臂圍住的空隙還是舊天空時，按下後在照片上點那裡。再點一次同一塊就取消。'
NOTES = {
    'pick': '在照片上點還是舊天空的地方。按 Esc 結束。',
    'wait': '等新天空出現後再點。',
    'done': '這裡已經是新天空。',
    'none': '這裡和周圍的顏色分不開，沒有補上。',
    'full': '最多補 {count} 個地方。',
}
PHOTOS = '*.jpg *.jpeg *.png *.tif *.tiff *.webp *.heic *.heif *.dng *.raf *.arw *.nef *.nrw *.cr2 *.cr3 *.crw *.orf *.rw2 *.pef *.srw *.3fr *.iiq'


class SkyMarks:
    """The places that were pointed at, on the photo; the canvas calls `paint`, `over` and `pick` (as one_person_panel.PersonMarks)."""

    def __init__(self, panel):
        self.panel = panel

    def paint(self, painter, canvas):
        if not self.panel.picking():
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for place in self.panel._edit().gaps:
            at = canvas._guide_pos(place)
            for colour, line in ((QColor(16, 17, 19, 200), 4.), (QColor('#ffd08a'), 2.)):
                painter.setPen(QPen(colour, line))
                painter.drawEllipse(at, 7., 7.)
        painter.restore()

    def over(self, _point):
        return self.panel.picking()

    def pick(self, point):
        self.panel.point(point)


class SkyPanel(Fold):
    def __init__(self, editor):
        super().__init__(TITLE, 'sky', editor.settings, expanded=False, reset=self._reset)
        self.editor = editor
        self.skies, self.asked, self.adding = (), False, False
        self.model_note = label(MODEL, 'Meta', True)
        self.model_button = QPushButton('開啟模型庫…')
        self.model_button.clicked.connect(lambda: editor._model_center())
        self.choice = QComboBox()
        self.choice.setAccessibleName(TITLE)
        self.choice.setIconSize(QSize(54, 36))
        self.choice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.choice.setMinimumContentsLength(10)
        self.choice.activated.connect(self._chosen)
        self.add_button = QPushButton('加入天空照片…')
        self.add_button.clicked.connect(self._add)
        set_tooltip(self.add_button, '選一張自己的天空照片。程式會留一份複本，原檔之後移走也沒關係。')
        self.note = label('', 'Meta', True)
        for widget in (self.model_note, self.model_button, self.choice, self.add_button, self.note):
            self.addWidget(widget)
        self.knobs = {}
        for name, title, low, high, rest, divisor, suffix, tip in KNOBS:
            knob = Knob(title, low, high, rest, divisor, suffix)
            knob.changed.connect(lambda name=name, knob=knob: self._moved(name, knob))
            knob.slider.sliderReleased.connect(editor._finish_drag_edit)
            for part in (knob.slider, knob):
                set_tooltip(part, tip)
            self.knobs[name] = knob
        self.marks, self.growing = SkyMarks(self), False
        self.pick = QPushButton(PICK)
        self.pick.setCheckable(True)
        self.pick.toggled.connect(self._pick)
        set_tooltip(self.pick, PICK_TIP)
        self.clear = QPushButton('')
        self.clear.clicked.connect(self._clear)
        self.mirrored = QCheckBox('左右翻轉天空')
        self.mirrored.toggled.connect(self._mirror)
        for name in ('height', 'across', 'zoom'):
            self.addWidget(self.knobs[name])
        self.addWidget(self.mirrored)
        for widget in (self.knobs['light'], self.knobs['edge'], self.pick, self.clear, self.knobs['follow']):
            self.addWidget(widget)
        self.toggled.connect(lambda on: on and self._ask())
        self._fill('')
        self.display(None)

    # --- the user's skies ---------------------------------------------------------------------------------------------

    def _ask(self):
        """Read the folder of kept skies once, on a worker."""
        if self.asked:
            return
        self.asked = True

        def done(found, error):
            if not error:
                self.skies = found
                self._fill(self._edit().photo)

        self.editor._job(lambda _: sky_store.listed(), done, busy=False, pool=self.editor.warm_pool)

    def _fill(self, photo):
        """The list with `photo` chosen; a sky of an edit that is not among the kept ones is listed by its name."""
        edit = self._edit()
        with QSignalBlocker(self.choice):
            self.choice.clear()
            self.choice.addItem(OWN, '')
            localize(self.choice)               # (it keeps the Chinese of the entry, for a change of the language)
            for kept in self.skies:
                self.choice.addItem(self._icon(kept.small), kept.name, kept.photo)
            if photo and self.choice.findData(photo) < 0:
                self.choice.addItem(edit.name or photo[:8], photo)
            self.choice.setCurrentIndex(max(0, self.choice.findData(photo)))

    @staticmethod
    def _icon(small):
        if small is None:
            return QIcon()
        h, w = small.shape[:2]
        return QIcon(QPixmap.fromImage(QImage(small.data, w, h, small.strides[0], QImage.Format.Format_RGB888).copy()))

    def _add(self):
        editor = self.editor
        editor._let_go()
        path, _ = getOpenFileName(editor, tr('選擇天空照片'), filters=f'{tr("照片")} ({PHOTOS})')
        if path:
            self.add_file(path)

    def add_file(self, path):
        editor, shot = self.editor, self.editor.current
        if self.adding:
            return
        self.adding = True
        self._enable()
        set_text(self.note, '正在加入天空照片…')
        self.note.show()

        def done(kept, error):
            self.adding = False
            self._enable()
            if error:
                editor._alert('無法加入這張天空照片', error)
                self.display(editor.current)
                return
            self.asked = True
            self.skies = (kept, *(one for one in self.skies if one.photo != kept.photo))
            self._fill(self._edit().photo)
            if editor.current is shot and shot is not None and shot.photo is not None:
                self._use(kept)
            else:                               # (another photo is open by now: the sky is in the list, no more)
                self.display(editor.current)

        editor._job(lambda _: sky_store.add(path), done, busy=False, pool=editor.warm_pool)

    # --- the edit ---------------------------------------------------------------------------------------------------------

    def _edit(self):
        shot = self.editor.current
        return shot.optics.sky if shot is not None and shot.photo is not None else sky.SkyEdit()

    def _commit(self, title, edit, knob=None):
        editor = self.editor
        if editor._change_photo(title, knob=knob, optics=replace(editor.current.optics, sky=edit)):
            self.display(editor.current)
            if knob is None:
                editor._queue_preview(1)
            else:
                editor._queue_preview()

    def _use(self, kept):
        before = self._edit()
        if before.photo != kept.photo or before.horizon != kept.horizon:
            # Another picture of a sky lies there as the one before did, but for its place.
            edit = replace(before, photo=kept.photo, name=kept.name, horizon=kept.horizon, height=0., across=0.) if before.active \
                else kept.edit()
            self._commit(TITLE, edit)
        elif 'sky' in self.editor.display_ai_mattes.get('_skipped', {}):        # (it was missing and is there again)
            self.editor._queue_preview(1)
        self.display(self.editor.current)

    def _chosen(self, index):
        if self.editor.current is None or self.editor.current.photo is None:
            return
        self.editor._let_go()
        photo = self.choice.itemData(index)
        kept = next((one for one in self.skies if one.photo == photo), None)
        if not photo and self._edit().active:
            self._commit('移除新天空', sky.SkyEdit())
        elif kept is not None:
            self._use(kept)

    def _moved(self, name, knob):
        edit = self._edit()
        if edit.active and not self.editor.syncing:
            self._commit(f'換天空 · {knob.name}', replace(edit, **{name: knob.value / 100}), knob)

    def _mirror(self, on):
        edit = self._edit()
        if edit.active and not self.editor.syncing:
            self.editor._let_go()
            self._commit('左右翻轉天空', replace(edit, mirrored=on))

    # --- the gaps (sky_gaps.py) -----------------------------------------------------------------------------------------------

    def picking(self):
        return self.pick.isChecked() and self._edit().active and self.isVisibleTo(self.editor)

    def marks_shown(self):
        return self.marks if self.pick.isChecked() else None

    def _pick(self, on):
        editor = self.editor
        if on:
            editor._let_go()
            if editor.person_row.pick.isChecked():
                editor._pick_people(False)
            editor._message(NOTES['pick'])
        editor._show_people()

    def escape(self):
        if not self.picking():
            return False
        self.pick.setChecked(False)
        return True

    def point(self, place):
        """A click on the photo: a gap more, or the one that was opened there no more."""
        editor, shot, edit = self.editor, self.editor.current, self._edit()
        plan = editor.display_ai_mattes.get('_sky')
        if self.growing:
            return
        if plan is None or not edit.active or plan.edit.photo != edit.photo:
            editor._message(NOTES['wait'])
            return
        own = plan.area.gap_at(place)
        if own in edit.gaps:
            self._commit('取消補上的天空', replace(edit, gaps=tuple(gap for gap in edit.gaps if gap != own)))
            return
        if len(edit.gaps) >= sky_gaps.MOST:
            editor._message(NOTES['full'].format(count=sky_gaps.MOST))
            return
        place = tuple(round(float(min(max(v, 0.), 1.)), 5) for v in place)
        self.growing = True

        def work(_):
            return 'done' if plan.area.sky_at(place) > .9 else None if plan.whole.region(place) is not None else 'none'

        def done(why, error):
            self.growing = False
            if editor.current is not shot or self._edit() != edit:
                return
            if why or error:
                editor._message(NOTES[why] if why else str(error))
            else:
                self._commit('補上漏掉的天空', replace(edit, gaps=(*edit.gaps, place)))
        editor._job(work, done, busy=False, pool=editor.warm_pool)

    def _clear(self):
        self.editor._let_go()
        if self._edit().gaps:
            self._commit('清除補上的天空', replace(self._edit(), gaps=()))

    def _reset(self):
        editor = self.editor
        editor._let_go()
        if self._edit().active:
            self._commit('重設換天空', sky.SkyEdit())
        elif editor.current is not None:
            editor._message('這個類別沒有需要重設的調整')

    def seen(self, shot):
        """The developed photo with the new sky on it when the preview has laid one, for the search for bright places."""
        plan = self.editor.preview_renderer.sky_plan if shot.optics.sky.active else None
        base = self.editor.preview_renderer.base
        if plan is None or base is None or base.source is not shot.photo.image or plan.edit.photo != shot.optics.sky.photo:
            return shot.photo.image
        return plan.lay(base.image)

    # --- what is shown ----------------------------------------------------------------------------------------------------

    def _model(self):
        """Whether the scene model is there; None while the models have not been checked (it reads their files)."""
        return scene.model_file() is not None if self.editor.models_checked else None

    def _enable(self):
        edit, model = self._edit(), self._model()
        ready = self.editor.current is not None and self.editor.current.photo is not None
        for widget in (self.model_note, self.model_button):
            widget.setVisible(model is False)
        self.choice.setEnabled(ready)
        self.add_button.setEnabled(ready and not self.adding and model is not False)
        for widget in (*self.knobs.values(), self.mirrored, self.pick):
            widget.setVisible(edit.active)
        set_text(self.clear, CLEAR.format(count=len(edit.gaps)))
        self.clear.setVisible(bool(edit.gaps))
        if not edit.active and self.pick.isChecked():
            self.pick.setChecked(False)

    def display(self, shot):
        edit = self._edit()
        if self.choice.currentData() != edit.photo or self.choice.count() != 1 + len(self.skies) + (
                bool(edit.photo) and all(one.photo != edit.photo for one in self.skies)):
            self._fill(edit.photo)
        for name, knob in self.knobs.items():
            knob.set_value(getattr(edit, name) * 100)
        with QSignalBlocker(self.mirrored):
            self.mirrored.setChecked(edit.mirrored)
        self._enable()
        if self.expanded or edit.active:
            self._ask()
        if not self.adding:
            self.show_result(self.editor.display_ai_mattes if edit.active else {})
        if self.pick.isChecked():
            self.editor.canvas.update()

    def show_result(self, mattes):
        """What the settled preview says about the new sky."""
        if self.adding:
            return
        why = (mattes.get('_skipped') or {}).get('sky') or mattes.get('_sky_note', '')
        if not self._edit().active:
            why = ''
        set_text(self.note, why)
        self.note.setVisible(bool(why))
