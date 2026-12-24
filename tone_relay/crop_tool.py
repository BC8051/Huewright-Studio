"""Studio 2.5: the crop tool, its page (crop, turns, straighten, Lightroom's Geometry) and the window's side of it.

The numbers are in crop.py and geometry.py. Owner 2026-12-24: the crop needs a button that can be seen (it had
only the key C), and Lightroom's Geometry is wanted: the tool is the page "裁切" of the tool rail and the tabs.
"""
from dataclasses import replace

from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from . import film_frame, geometry as geo
from .crop import ASPECTS, FULL, to_ratio, valid
from .geometry import Geometry
from .i18n import localize, set_text
from .widgets import Knob, label


class CropBar(QFrame):
    """The crop tool's controls, at the foot of the canvas: ratio, reset, cancel, done."""

    def __init__(self, canvas):
        super().__init__(canvas)
        self.setObjectName('CropBar')
        self.setStyleSheet('QFrame#CropBar { background: rgba(24, 26, 28, 235); border: 1px solid #3a3d40; border-radius: 8px; }'
                           'QFrame#CropBar QLabel { color: #e6e6e6; }')
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(8)
        row.addWidget(label('比例'))
        self.aspect = QComboBox()
        for title, value in ASPECTS:
            self.aspect.addItem(title, value)
        row.addWidget(self.aspect)
        self.reset = QPushButton('重設裁切')
        self.cancel = QPushButton('取消')
        self.done = QPushButton('完成')
        self.done.setDefault(True)
        for button in (self.reset, self.cancel, self.done):
            row.addWidget(button)

    def place(self):
        self.adjustSize()
        canvas = self.parentWidget()
        self.move(max(8, (canvas.width() - self.width()) // 2), max(8, canvas.height() - self.height() - 16))


def _stored_aspect(text):
    """The row of ASPECTS a kept choice names ('original', 'free' or the ratio as text); Lightroom starts with
    the photo's own ratio."""
    for row, (_, value) in enumerate(ASPECTS):
        if text == ('free' if value is None else str(value)):
            return row
    return 0


PAGE = 8            # the tool's page among the window's tool pages
# (field of Geometry, name, lowest, highest, plain, slider steps per unit, suffix)
SLIDERS = (('distortion', '變形', -100, 100, 0, 1, ''), ('vertical', '垂直', -100, 100, 0, 1, ''), ('horizontal', '水平', -100, 100, 0, 1, ''),
           ('rotate', '旋轉', -10, 10, 0, 10, '°'), ('aspect', '外觀比例', -100, 100, 0, 1, ''),
           ('scale', '縮放', 50, 150, 100, 1, '%'), ('x', 'X 位移', -100, 100, 0, 1, ''), ('y', 'Y 位移', -100, 100, 0, 1, ''))
UPRIGHT = (('off', '關閉'), ('auto', '自動'), ('level', '水平校正'), ('vertical', '垂直校正'), ('full', '完整'))
# 2.8: the film frame (film_frame.py). Texts with a name in braces are filled in; ui_strings.json has them so.
FILM_HINT = '翻拍底片時，自動找出片格的四邊並裁掉片夾、片邊與齒孔。偵測後可以拖曳裁切框微調，按 Enter 套用。'
FILM_SEARCHING = '正在尋找片格的邊緣…'
FILM_FOUND = '找到片格：{kind}，長寬比 {ratio}，傾斜 {angle}°。'
FILM_PLACED = '{side}沒有明顯的邊緣，位置依片幅比例推算。'
FILM_CHOOSE = '如果位置不對，請在「片幅」選擇實際的規格後再偵測一次。'
FILM_MISSING = '找不到片格的邊緣，沒有變更。可以換一個片幅設定再試，或手動拖曳裁切框。'
FILM_SIDES = {'l': '左邊', 't': '上邊', 'r': '右邊', 'b': '下邊'}


class CropCommands:
    """The window's side of the crop tool, for MainWindow (mixed into it)."""

    crop_bar = None
    crop_page = False           # the tool's page is the one shown (the tool opens on every photo shown there)
    crop_return = 1             # the page to go back to when the tool is done
    crop_free = FULL            # the crop as the user last drew it (what a constraint starts from)
    crop_origin = FULL          # the photo's crop when the tool opened on it
    crop_hold = False           # the tool is being closed for something else: it does not open again at once
    bend_drag = None            # 2.8: what the canvas showed when a drag of the Distortion slider began (`_bend_preview`)

    # --- the page ---------------------------------------------------------------------------------
    def _geometry_panel(self):
        contents = QWidget()
        column = QVBoxLayout(contents)
        column.setContentsMargins(16, 15, 15, 18)
        column.setSpacing(9)
        column.addWidget(label('裁切與幾何', 'Heading'))
        column.addWidget(label('在照片上拖曳裁切框；按 Enter 或「完成」套用，Esc 取消。', 'Muted', True))
        column.addWidget(label('旋轉與翻轉', 'Section'))
        turns = QGridLayout()
        turns.setSpacing(6)
        self.turn_buttons = {}
        for place, (key, text, action) in enumerate((
                ('left', '向左旋轉 90°', lambda: self._turn_photo(-1)), ('right', '向右旋轉 90°', lambda: self._turn_photo(1)),
                ('mirror', '水平翻轉', lambda: self._mirror_photo(False)), ('mirror_v', '垂直翻轉', lambda: self._mirror_photo(True)))):
            item = QPushButton(text)
            item.clicked.connect(lambda _=False, run=action: run())
            self.turn_buttons[key] = item
            turns.addWidget(item, place // 2, place % 2)
        column.addLayout(turns)
        self.geometry_knobs = {}
        straighten = Knob('拉直', -450, 450, 0, 10, '°')
        self.geometry_knobs['angle'] = straighten
        column.addWidget(straighten)
        # 2.8 (owner): Lightroom's Auto beside the angle: the photo's own lines say what is level.
        self.level_button = QPushButton('自動拉直')
        self.level_button.setToolTip('依照片裡的水平線與垂直線自動設定拉直角度（和 Lightroom 裁切面板的「自動」相同）。')
        self.level_button.clicked.connect(self._auto_straighten)
        column.addWidget(self.level_button)
        column.addWidget(label('底片自動裁切', 'Section'))
        column.addWidget(label(FILM_HINT, 'Muted', True))
        kind_row = QHBoxLayout()
        kind_row.addWidget(label('片幅'))
        self.film_kind = QComboBox()
        for key, title, _ in film_frame.FORMATS:
            self.film_kind.addItem(title, key)
        self.film_kind.setCurrentIndex(max(0, self.film_kind.findData(self.settings.value('film_crop/kind', 'auto'))))
        self.film_kind.setToolTip('底片的規格。選定規格後，沒有明顯邊緣的那一邊（例如緊貼片邊的夜空）會依比例推算；'
                                  '「自動判斷」適合四邊都清楚的翻拍。')
        kind_row.addWidget(self.film_kind, 1)
        column.addLayout(kind_row)
        self.film_inset = Knob('內縮', 0, 30, 4, 10, '%')
        self.film_inset.setToolTip('裁切框比量到的片格邊緣往內多少（片格短邊的百分比），用來切掉邊緣的黑邊或亮邊。')
        try:
            self.film_inset.set_value(min(max(float(self.settings.value('film_crop/inset', 4)), 0.), 30.))
        except (TypeError, ValueError):
            pass
        column.addWidget(self.film_inset)
        self.film_straighten = QCheckBox('同時拉直片格')
        self.film_straighten.setChecked(str(self.settings.value('film_crop/straighten', 'true')).lower() != 'false')
        self.film_straighten.setToolTip('依片格本身的四邊把照片轉正。關閉時不旋轉照片，只取片格內最大的正矩形。')
        column.addWidget(self.film_straighten)
        self.film_button = QPushButton('偵測底片並裁切')
        self.film_button.clicked.connect(self._film_crop)
        column.addWidget(self.film_button)
        self.film_note = label('', 'Muted', True)
        self.film_note.hide()
        column.addWidget(self.film_note)
        column.addWidget(label('幾何', 'Section'))
        column.addWidget(label('Upright', 'Muted'))
        upright = QGridLayout()
        upright.setSpacing(6)
        self.upright_buttons = {}
        for place, (mode, text) in enumerate(UPRIGHT):
            item = QPushButton(text)
            item.setCheckable(True)
            item.clicked.connect(lambda _=False, name=mode: self._upright(name))
            self.upright_buttons[mode] = item
            upright.addWidget(item, place // 3, place % 3)
        self.guided_button = QPushButton('引導式')
        self.guided_button.setCheckable(True)
        self.guided_button.clicked.connect(lambda on: self._guided(on))
        upright.addWidget(self.guided_button, 1, 2)
        column.addLayout(upright)
        self.guided_note = label('在照片上沿著應該垂直或水平的線拖曳，畫 2 到 4 條。拖曳線的端點可以移動；'
                                 '點選一條線後按 Delete，或在線上按右鍵，可以移除。', 'Muted', True)
        self.guided_note.hide()
        column.addWidget(self.guided_note)
        for name, text, low, high, plain, steps, suffix in SLIDERS:
            knob = Knob(text, low * steps, high * steps, plain * steps, steps, suffix)
            self.geometry_knobs[name] = knob
            column.addWidget(knob)
        for knob in self.geometry_knobs.values():
            self._bind_edit_knob(knob, self._geometry_changed)
        # (After the binding above: the drag has been recorded and the photo is being loaded again by then.)
        self.geometry_knobs['distortion'].slider.sliderReleased.connect(self._bend_released)
        self.constrain_box = QCheckBox('限制裁切')
        self.constrain_box.setToolTip('讓裁切框保持在照片範圍內，不留白邊。')
        self.constrain_box.toggled.connect(self._constrain_toggled)
        column.addWidget(self.constrain_box)
        column.addSpacing(8)
        row = QHBoxLayout()
        reset = QPushButton('重設幾何')
        reset.setObjectName('Quiet')
        reset.clicked.connect(self._reset_geometry)
        done = QPushButton('完成')
        done.clicked.connect(lambda: self._finish_crop(True, leave=True))
        self.geometry_reset, self.geometry_done = reset, done
        row.addWidget(reset)
        row.addWidget(done)
        column.addLayout(row)
        column.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(contents)
        return scroll

    # --- geometry ---------------------------------------------------------------------------------
    def _frame(self):
        """(width, height) of the current photo's developed frame, or None."""
        size = self.canvas.native_size
        return None if size.isEmpty() else (size.width(), size.height())

    def _set_geometry(self, title, g, *, knob=None, crop=None):
        """Give the current photo the geometry `g` (one edit). The crop follows: `crop` if given, and it is kept
        inside the picture when the geometry asks for that (straightened, or "constrain" on)."""
        shot, frame = self.current, self._frame()
        if shot is None or shot.photo is None or frame is None:
            return False
        tool = self.canvas.crop_edit is not None
        if crop is not None:
            self.crop_free = crop
        window = (self.crop_free if tool else shot.crop) if crop is None else crop
        if g.constrain or g.angle:
            window = geo.constrained(self.crop_free if tool else window, g, *frame)
        elif tool and crop is None:
            window = self.crop_free
        values = {'geometry': g}
        if tool:
            self.canvas.edit_crop(window)
        elif window != shot.crop:
            values['crop'] = valid(window)
        changed = self._change_photo(title, knob=knob, **values)
        self.canvas.set_geometry(shot.geometry)
        if tool:
            self.canvas.crop_ratio = self._crop_ratio()
        else:
            self.canvas.set_crop(shot.crop)
        self._sync_geometry_controls()
        return changed

    def _geometry_changed(self, knob):
        shot = self.current
        if shot is None or shot.photo is None or self.syncing:
            return
        values = {name: item.value / item.divisor for name, item in self.geometry_knobs.items()}
        bend = values.pop('distortion')
        if bend != shot.raw.distortion:
            # Distortion bends the frame itself (raw_engine.RawOptions.distortion): the photo is loaded again,
            # as for the lens correction, when the slider is let go. 2.8: until then the canvas follows the drag
            # with the picture it has, bent as far as the slider says.
            dragging = knob.slider.isSliderDown()
            if self._change_photo('變形', knob=knob, raw=replace(shot.raw, distortion=bend)):
                if not (dragging and self._bend_preview(shot, bend)):
                    self._queue_preview()
            return
        g = replace(shot.geometry, **values)
        if any(getattr(g, name) != getattr(shot.geometry, name) for name in ('vertical', 'horizontal', 'rotate')):
            g = replace(g, upright='off', guides=())         # a slider moved by hand: no longer what Upright found
        self._set_geometry('幾何', g, knob=knob)

    def _bend_preview(self, shot, bend):
        """Show the settled preview bent to the Distortion `bend` (`geometry.redistort`: an approximation made from
        the picture on screen; nothing is loaded or recorded here). False when there is no settled picture of the
        photo to bend, and the drag then goes on as before 2.8."""
        from .preview import PreviewProgress
        from .widgets import photo_image
        held, canvas = self.bend_drag, self.canvas
        if held is None or held['shot'] is not shot or held['photo'] is not shot.photo:
            pixels, decoded = self.preview_pixels, shot.decoded_options
            if (pixels is None or decoded is None or shot.photo is None or self.gallery_open
                    or self.stage_stack.currentWidget() is not canvas
                    or pixels.shape[:2] != shot.photo.image.shape[:2]):
                self.bend_drag = None
                return False
            held = self.bend_drag = {
                'shot': shot, 'photo': shot.photo, 'pixels': pixels, 'shown': decoded[0].distortion,
                'before': canvas.before, 'compare': shot.compare_photo.image if shot.compare_photo is not None else None}
        # A frame of the unbent picture that is still on its way (a drag frame, a settled render) is not shown.
        self._cancel_running_preview()
        self.preview_revision += 1
        self.live_revision = self.preview_revision
        for timer in (self.preview_timer, self.live_timer, self.detail_timer):
            timer.stop()
        canvas.after = photo_image(geo.redistort(held['pixels'], held['shown'], bend))
        if canvas.mode != 'after' and held['compare'] is not None:
            canvas.before = photo_image(geo.redistort(held['compare'], held['shown'], bend))
        canvas.live_after = canvas.detail_after = canvas.detail_before = None
        canvas.update()
        self._show_preview_progress(PreviewProgress('快速預覽 · 鬆開後處理'), active=False)
        return True

    def _bend_released(self):
        """The Distortion slider was let go. The drag is recorded and, if the value changed, the photo is being
        loaded again: the bent picture stays on the canvas until the loaded one replaces it (not the camera's
        preview, which is not bent). If the value is where it was, the canvas gets its picture back."""
        held, self.bend_drag = self.bend_drag, None
        if held is None or getattr(self, 'closed', False):
            return
        shot, canvas = held['shot'], self.canvas
        if self.current is not shot:
            return
        if shot.photo is None:
            if self.stage_stack.currentWidget() is self.quick_look and not self.gallery_open:
                self.stage_stack.setCurrentWidget(canvas)
        elif shot.photo is held['photo']:
            canvas.before = held['before']
            canvas.update()

    def _constrain_toggled(self, on):
        shot = self.current
        if shot is not None and shot.photo is not None and not self.syncing and bool(on) != shot.geometry.constrain:
            self._set_geometry('限制裁切', replace(shot.geometry, constrain=bool(on)))

    def _reset_geometry(self):
        shot = self.current
        if shot is None or shot.photo is None:
            return
        back = Geometry(turns=shot.geometry.turns, flip=shot.geometry.flip)      # turns and the mirror stay
        self._guided(False)
        self._set_geometry('重設幾何', back)
        if shot.raw.distortion and self._change_photo('重設幾何', raw=replace(shot.raw, distortion=0.)):
            self._queue_preview()

    def _turn_photo(self, quarter):
        """Ctrl+[ / Ctrl+]: turn the photo a quarter turn; its crop turns with it."""
        shot = self.current
        if shot is None or shot.photo is None or self.batch_job is not None or self.export_job is not None:
            return
        window = self.canvas.crop_edit if self.canvas.crop_edit is not None else shot.crop
        self._set_geometry('旋轉 90°', geo.turned(shot.geometry, quarter), crop=geo.turn_crop(window, quarter))

    def _mirror_photo(self, vertical):
        shot = self.current
        if shot is None or shot.photo is None or self.batch_job is not None or self.export_job is not None:
            return
        window = self.canvas.crop_edit if self.canvas.crop_edit is not None else shot.crop
        self._set_geometry('垂直翻轉' if vertical else '水平翻轉', geo.mirrored(shot.geometry, vertical),
                           crop=geo.mirror_crop(window, vertical))

    def _upright(self, mode):
        """An Upright button: find the correction in the photo and put it on the sliders."""
        shot = self.current
        if shot is None or shot.photo is None:
            return self._sync_geometry_controls()
        self._guided(False)
        plain = replace(shot.geometry, angle=0., vertical=0., horizontal=0., rotate=0., upright='off', guides=())
        if mode == 'off':
            self._set_geometry('Upright', plain)
            return
        from .upright import solve
        found = solve(shot.photo.image, mode)
        if found is None:
            self._message('這張照片找不到足夠的直線，沒有變更。')
            self._sync_geometry_controls()
            return
        self._set_geometry('Upright', replace(plain, upright=mode, **found))

    def _auto_straighten(self):
        """Lightroom's Auto of the crop tool: the straighten angle from the photo's own lines (what Upright's Level
        finds, put on the angle, so that the crop follows it and stays inside the picture)."""
        shot = self.current
        if shot is None or shot.photo is None or self.batch_job is not None or self.export_job is not None:
            return
        from .upright import solve
        found = solve(shot.photo.image, 'level')
        if found is None:
            self._message('這張照片找不到足夠的直線，沒有變更。')
            return
        self._guided(False)
        angle = min(max(float(found['rotate']), -45.), 45.)
        if abs(angle) < .005:
            self._message('照片已經是水平的。')
        self._set_geometry('自動拉直', replace(shot.geometry, angle=angle, rotate=0., upright='off', guides=()))

    # --- the film frame -----------------------------------------------------------------------------
    film_job = None
    film_shown = None           # the photo the note under the button is about

    def _film_crop(self):
        """Find the film frame of the photo shown and put the crop on it (the search runs beside the interface)."""
        shot = self.current
        if (shot is None or shot.photo is None or self.film_job is not None or self.batch_job is not None
                or self.export_job is not None):
            return
        kind = self.film_kind.currentData()
        margin, straighten = self.film_inset.value / self.film_inset.divisor / 100, self.film_straighten.isChecked()
        self.settings.setValue('film_crop/kind', kind)
        self.settings.setValue('film_crop/inset', self.film_inset.value)
        self.settings.setValue('film_crop/straighten', 'true' if straighten else 'false')
        image = shot.photo.image
        self.film_shown = shot
        set_text(self.film_note, FILM_SEARCHING)
        self.film_note.show()
        self.film_button.setEnabled(False)
        self.film_job = self._job(lambda _: film_frame.find(image, kind),
                                  lambda found, error: self._film_found(shot, image, kind, margin, straighten, found, error),
                                  busy=False)

    def _film_found(self, shot, image, kind, margin, straighten, found, error):
        self.film_job = None
        self.film_button.setEnabled(True)
        if getattr(self, 'closed', False):
            return
        if shot is not self.current or shot.photo is None or shot.photo.image is not image:
            self.film_note.hide()                   # another photo is shown by now: nothing is changed
            return
        if error or found is None:
            set_text(self.film_note, FILM_MISSING)
            self._message(FILM_MISSING if not error else error)
            return
        frame = self._frame()
        if frame is None:
            return
        g, window = film_frame.cut(found, shot.geometry, *frame, margin=margin, straighten=straighten)
        self._guided(False)
        if self.canvas.crop_edit is not None and self.crop_bar is not None:
            # The frame has its own proportions: the tool holds none (the choice is not kept as the user's own).
            free = self.crop_bar.aspect.findData(None)
            self.crop_bar.aspect.blockSignals(True)
            self.crop_bar.aspect.setCurrentIndex(free)
            self.crop_bar.aspect.blockSignals(False)
        self._set_geometry('底片自動裁切', g, crop=window)
        if self.canvas.crop_edit is None and valid(window) != shot.crop:
            self._change_photo('底片自動裁切', crop=valid(window))
            self.canvas.set_crop(shot.crop)
        title = dict((key, name) for key, name, _ in film_frame.FORMATS)[found.kind]
        text = FILM_FOUND.format(kind=title, ratio=f'{found.ratio:.3f}', angle=f'{found.angle:+.2f}')
        if found.placed:
            text += FILM_PLACED.format(side=FILM_SIDES[found.placed])
            if kind == 'auto':
                text += FILM_CHOOSE
        set_text(self.film_note, text)
        self._message(text)

    def _guided(self, on):
        """Guided Upright: lines drawn on the photo say what is vertical or horizontal."""
        on = bool(on) and self.current is not None and self.current.photo is not None
        if self.canvas.guide_draw and not on:
            self.canvas.guide_selected = self.canvas.guide_grab = self.canvas.guide_line = None
            self.canvas.unsetCursor()
        self.canvas.guide_draw = on
        self.guided_note.setVisible(on)
        self.guided_button.setChecked(on)
        self.canvas.update()

    def _guide_drawn(self, line):
        """A line drawn for Guided Upright (in fractions of the developed frame)."""
        shot = self.current
        if shot is None or shot.photo is None:
            return
        from .upright import from_guides
        guides = (*shot.geometry.guides, line)[-4:]
        plain = replace(shot.geometry, angle=0., vertical=0., horizontal=0., rotate=0.)
        found = from_guides(guides, *self._frame()) if len(guides) >= 2 else None
        self._set_geometry('引導式 Upright', replace(plain if found else shot.geometry, upright='guided', guides=guides, **(found or {})))
        self.canvas.guide_selected = len(guides) - 1        # the line just drawn: Delete takes it away again
        self.canvas.update()

    def _guides_edited(self, guides, selected):
        """2.8: an end of a line was moved, or a line removed (right-click on it, or Delete / Backspace with it
        selected). The sliders follow the lines that are left; fewer than two say nothing, so the sliders go back
        to 0. One step of the history each."""
        shot = self.current
        if shot is None or shot.photo is None:
            return
        from .upright import from_guides
        guides = tuple(guides)
        removed = len(guides) < len(shot.geometry.guides)
        plain = replace(shot.geometry, angle=0., vertical=0., horizontal=0., rotate=0.)
        found = from_guides(guides, *self._frame()) if len(guides) >= 2 else None
        self._set_geometry('移除引導線' if removed else '移動引導線',
                           replace(plain, upright='guided' if guides else 'off', guides=guides, **(found or {})))
        self.canvas.guide_selected = selected if selected is not None and selected < len(guides) else None
        self.canvas.update()

    def _delete_pressed(self):
        """Delete / Backspace (the window's key for deleting photos): while the lines of Guided Upright are being
        drawn it takes the selected line away, and never the photo."""
        if self.canvas.guide_draw:
            if not self.canvas.remove_guide():
                self._message('先點選一條引導線，再按 Delete 移除。')
            return
        self._delete_photos()

    def _sync_geometry_controls(self):
        shot = self.current
        g = shot.geometry if shot is not None else Geometry()
        ready = shot is not None and shot.photo is not None
        for name, knob in self.geometry_knobs.items():
            if not knob.slider.isSliderDown():
                value = getattr(g, name) if name != 'distortion' else (shot.raw.distortion if shot is not None else 0.)
                knob.set_value(value * knob.divisor)
            knob.setEnabled(ready)
        self.constrain_box.blockSignals(True)
        self.constrain_box.setChecked(g.constrain)
        self.constrain_box.blockSignals(False)
        self.constrain_box.setEnabled(ready)
        for mode, item in self.upright_buttons.items():
            item.setChecked(g.upright == mode)
            item.setEnabled(ready)
        for item in (*self.turn_buttons.values(), self.guided_button, self.geometry_reset, self.geometry_done,
                     self.level_button, self.film_kind, self.film_inset, self.film_straighten):
            item.setEnabled(ready)
        self.film_button.setEnabled(ready and self.film_job is None)
        if shot is not self.film_shown:             # what was said about another photo's frame
            self.film_shown = None
            self.film_note.hide()
        self.canvas.guides = g.guides

    # --- the crop tool ------------------------------------------------------------------------------
    def _crop_ratio(self):
        """The ratio the tool holds, as width over height in fractions of the frame; None for a free crop."""
        value = self.crop_bar.aspect.currentData() if self.crop_bar is not None else None
        if value is None or self.canvas.native_size.isEmpty():
            return None
        width, height = self.canvas.frame_size()
        return 1. if value == 'original' else value * height / width

    def _toggle_crop(self):
        """C: open the crop tool (its page), or finish it and go back."""
        if self.canvas.crop_edit is not None:
            return self._finish_crop(True, leave=True)
        if self.batch_job is not None or self.export_job is not None:
            return
        self._change_page(PAGE)

    def _begin_crop(self):
        """Open the crop tool on the current photo, if there is one to show."""
        shot = self.current
        if (self.canvas.crop_edit is not None or shot is None or shot.photo is None or self.gallery_open
                or self.batch_job is not None or self.export_job is not None):
            return
        if self.crop_bar is None:
            bar = self.crop_bar = CropBar(self.canvas)
            bar.aspect.setCurrentIndex(_stored_aspect(self.settings.value('crop/aspect', 'original')))
            bar.aspect.currentIndexChanged.connect(self._crop_aspect_chosen)
            bar.reset.clicked.connect(lambda: self._draw_crop(FULL if self._crop_ratio() is None
                                                              else to_ratio(FULL, self._crop_ratio())))
            bar.cancel.clicked.connect(lambda: self._finish_crop(False, leave=True))
            bar.done.clicked.connect(lambda: self._finish_crop(True, leave=True))
            self.crop_keys = [QShortcut(QKeySequence(key), self, activated=lambda done=done: self._finish_crop(done, leave=True))
                              for key, done in (('Return', True), ('Enter', True), ('Escape', False))]
            self.canvas.crop_drawn.connect(self._crop_drawn)
            self.canvas.guide_drawn.connect(self._guide_drawn)
            self.canvas.guides_edited.connect(self._guides_edited)
        for shortcut in self.crop_keys:
            shortcut.setEnabled(True)
        self.crop_origin = self.crop_free = shot.crop
        self.canvas.begin_crop(shot.crop, self._crop_ratio())
        localize(self.crop_bar)
        self.crop_bar.place()
        self.crop_bar.show()
        self.crop_bar.raise_()

    def _crop_drawn(self, window):
        self.crop_free = window

    def _draw_crop(self, window):
        """Set the window of the open tool as if the user had drawn it (kept inside the picture if asked)."""
        self.crop_free = window
        shot, frame = self.current, self._frame()
        if shot is not None and frame is not None and (shot.geometry.constrain or shot.geometry.angle):
            window = geo.constrained(window, shot.geometry, *frame)
        self.canvas.edit_crop(window)

    def _crop_aspect_chosen(self, _index):
        value = self.crop_bar.aspect.currentData()
        self.settings.setValue('crop/aspect', 'free' if value is None else str(value))
        if self.canvas.crop_edit is not None:
            ratio = self._crop_ratio()
            self.canvas.crop_ratio = ratio
            if ratio is not None:
                self._draw_crop(to_ratio(self.canvas.crop_edit, ratio))

    def _commit_crop(self):
        """Keep the crop being made and close the tool (before another tool, another photo, an export, undo)."""
        if self.canvas.crop_edit is not None:
            guided = self.current if self.canvas.guide_draw else None
            self.crop_hold = True
            try:
                self._finish_crop(any(shot is self.current for shot in self.photos))
            finally:
                self.crop_hold = False
            # Still on the tool's page afterwards: open again.
            QTimer.singleShot(0, self, lambda: self._reopen_crop(guided))

    def _reopen_crop(self, guided=None):
        if self.crop_page and not getattr(self, 'closed', False):
            self._sync_crop()
            if guided is not None and guided is self.current and self.canvas.crop_edit is not None:
                self._guided(True)                          # 2.8: a line taken back with Ctrl+Z: still drawing lines

    def _finish_crop(self, keep, leave=False):
        """Close the tool, keeping the window drawn or not. `leave`: also leave the tool's page."""
        if self.canvas.crop_edit is not None:
            self._guided(False)
            chosen = valid(self.canvas.end_crop())
            self.crop_bar.hide()
            for shortcut in self.crop_keys:
                shortcut.setEnabled(False)
            shot = self.current
            if keep and shot is not None and chosen != shot.crop:
                self._change_photo('裁切', crop=chosen)
        if leave and self.crop_page:
            self.crop_page = False
            self._change_page(self.crop_return)
            return
        self._sync_crop()

    def _sync_crop(self):
        """The canvas shows the current photo's crop and geometry (called whenever the window brings its controls
        up to date). On the tool's page the tool is open on whatever photo is shown."""
        shot = self.current
        self.canvas.set_geometry(shot.geometry if shot is not None else Geometry())
        if self.canvas.crop_edit is None:
            self.canvas.set_crop(shot.crop if shot is not None else FULL)
            if self.crop_page and not self.crop_hold:
                self._begin_crop()
        elif shot is not None and shot.crop != self.crop_origin:       # undone, pasted, reset: follow the photo
            self.crop_origin = self.crop_free = shot.crop
            self.canvas.edit_crop(shot.crop)
            self.canvas.crop_ratio = self._crop_ratio()
        if hasattr(self, 'geometry_knobs'):
            self._sync_geometry_controls()
