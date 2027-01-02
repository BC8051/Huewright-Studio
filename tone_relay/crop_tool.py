"""Studio 2.5: the crop tool, its page (crop, turns, straighten, Lightroom's Geometry) and the window's side of it.

The numbers are in crop.py and geometry.py. Owner 2026-12-24: the crop needs a button that can be seen (it had
only the key C), and Lightroom's Geometry is wanted: the tool is the page "裁切" of the tool rail and the tabs.
"""
from dataclasses import replace

from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from . import geometry as geo
from .crop import ASPECTS, FULL, to_ratio, valid
from .geometry import Geometry
from .i18n import localize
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
UPRIGHT = (('off', '不校正'), ('auto', '自動'), ('level', '水平校正'), ('vertical', '垂直校正'), ('full', '完整'))


class CropCommands:
    """The window's side of the crop tool, for MainWindow (mixed into it)."""

    crop_bar = None
    crop_page = False           # the tool's page is the one shown (the tool opens on every photo shown there)
    crop_return = 1             # the page to go back to when the tool is done
    crop_free = FULL            # the crop as the user last drew it (what a constraint starts from)
    crop_origin = FULL          # the photo's crop when the tool opened on it
    crop_base = FULL            # that crop, turned with the picture since: what the photo keeps when the tool is cancelled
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
        # (Not the canvas's: in the grid that still has the photo shown last.)
        photo = self.current.photo if self.current is not None else None
        return None if photo is None else tuple(photo.size)

    def _set_geometry(self, title, g, *, knob=None, crop=None, base=None):
        """Give the current photo the geometry `g` (one edit). The crop follows: `crop` if given, and it is kept
        inside the picture when the geometry asks for that (straightened, or "constrain" on).

        With the crop tool open `crop` is the window being drawn, and the photo's own crop (`base`) follows in the
        same edit: it stayed as it was, so that cancelling the tool after a turn, or Ctrl+Z, left a crop of the
        picture as it had been before the turn, and a straightened photo its white corners."""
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
            if base is not None:
                self.crop_base = base
            window = self.crop_base
            if g.constrain or g.angle:
                window = geo.constrained(window, g, *frame)
        if window != shot.crop:
            values['crop'] = valid(window)
        changed = self._change_photo(title, knob=knob, **values)
        self.crop_origin = shot.crop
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
        # Only the slider that moved is read. The others show what is stored to their own step, and Upright's numbers
        # are finer (54.4 on a slider of whole steps): reading them all back changed the correction by a fraction,
        # which looked like a slider moved by hand and took Upright and its guide lines away.
        name = next(key for key, item in self.geometry_knobs.items() if item is knob)
        value = knob.value / knob.divisor
        if name == 'distortion':
            self._frame_changed(knob, '變形', dict(distortion=value),
                                lambda pixels, shown: geo.redistort(pixels, shown.distortion, value))
            return
        g = replace(shot.geometry, **{name: value})
        if name in ('vertical', 'horizontal', 'rotate') and value != getattr(shot.geometry, name):
            g = replace(g, upright='off', guides=())         # a slider moved by hand: no longer what Upright found
        self._set_geometry('幾何', g, knob=knob)

    def _frame_changed(self, knob, title, values, draw):
        """A slider of the frame itself (raw_engine.RawOptions.distortion and, 3.2, the manual vignetting): the photo is
        loaded again, as for the lens correction, when the slider is let go. 2.8: until then the canvas follows the drag
        with the picture it has, changed as far as the slider says: `draw(pixels, the RawOptions they were made with)`."""
        shot = self.current
        raw = replace(shot.raw, **values)
        if raw != shot.raw and self._change_photo(title, knob=knob, raw=raw):
            if not (knob.slider.isSliderDown() and self._bend_preview(shot, draw)):
                self._queue_preview()

    def _bend_preview(self, shot, draw):
        """Show the settled preview as `draw` makes it (`geometry.redistort`, `lens_manual.Held`: approximations made from
        the picture on screen; nothing is loaded or recorded here). False when there is no settled picture of the
        photo to draw on, and the drag then goes on as before 2.8."""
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
                'shot': shot, 'photo': shot.photo, 'pixels': pixels, 'shown': decoded[0],
                'before': canvas.before, 'compare': shot.compare_photo.image if shot.compare_photo is not None else None}
        # A frame of the unbent picture that is still on its way (a drag frame, a settled render) is not shown.
        self._cancel_running_preview()
        self.preview_revision += 1
        self.live_revision = self.preview_revision
        for timer in (self.preview_timer, self.live_timer, self.detail_timer):
            timer.stop()
        canvas.after = photo_image(draw(held['pixels'], held['shown']))
        if canvas.mode != 'after' and held['compare'] is not None:
            canvas.before = photo_image(draw(held['compare'], held['shown']))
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
        """Ctrl+[ / Ctrl+]: turn the photo a quarter turn; its crop turns with it. In the grid every selected
        photo, loaded or not, as in Lightroom."""
        shot = self.current
        if shot is None or self.batch_job is not None or self.export_job is not None:
            return
        if self.gallery_open:
            return self._turn_selected(quarter)
        if shot.photo is None:
            return
        window = self.canvas.crop_edit if self.canvas.crop_edit is not None else shot.crop
        self._set_geometry('旋轉 90°', geo.turned(shot.geometry, quarter), crop=geo.turn_crop(window, quarter),
                           base=geo.turn_crop(self.crop_base, quarter))

    def _turn_selected(self, quarter):
        from .desktop import PhotoChange
        self._finish_drag_edit()
        changes = []
        for shot in self._selected_photos():
            self._read_external_settings(shot)
            changes.append(PhotoChange.apply(shot, geometry=geo.turned(shot.geometry, quarter),
                                             crop=valid(geo.turn_crop(shot.crop, quarter))))
        if changes:
            self._record_edit('旋轉 90°', changes)
            self._sync()

    def _mirror_photo(self, vertical):
        shot = self.current
        if shot is None or shot.photo is None or self.batch_job is not None or self.export_job is not None:
            return
        window = self.canvas.crop_edit if self.canvas.crop_edit is not None else shot.crop
        self._set_geometry('垂直翻轉' if vertical else '水平翻轉', geo.mirrored(shot.geometry, vertical),
                           crop=geo.mirror_crop(window, vertical), base=geo.mirror_crop(self.crop_base, vertical))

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
        drawn it takes the selected line away, and never the photo. As in Lightroom the selected mask goes, not the
        photo, while it is being worked on (`_mask_has_keys`)."""
        if self.canvas.guide_draw:
            if not self.canvas.remove_guide():
                self._message('先點選一條引導線，再按 Delete 移除。')
            return
        if self.mask_page.tool_in_hand():   # 3.3: a tool of the mask page is in hand: never the photo, and no mask either
            self._message('先完成或按 Esc 放下手上的遮罩工具，再按 Delete。')
            return
        if self._mask_has_keys():
            (self._remove_light_mask if self._light_part_index() is None else self._remove_light_part)()
            return
        if self._region_has_keys():         # 3.0 (owner): the chosen repair goes, as the selected spot in Lightroom
            if not self.removal.repairing:      # (Delete pressed twice: the first is still being worked out, and the
                self.removal._delete()          # second went to the photo, with "delete" as the answer to Enter)
            return
        self._delete_photos()

    def _region_has_keys(self):
        """On the removal page a region of 已套用區域 was chosen by the user (or the list has the keyboard), and what was
        touched last is not the strip of photos."""
        panel = self.removal
        if (self.gallery_open or self.eyes.single or self.pages.currentWidget() is not panel
                or panel.history.currentData() is None):        # (while the eye is shown no region is: Delete is for the photo)
            return False
        held = QApplication.focusWidget()
        if held is not None and (held is self.list or self.list.isAncestorOf(held)):
            return False
        return panel.picked or held is panel.history

    def _mask_has_keys(self):
        """The mask page shows a chosen mask and what was touched last is not the strip of photos: the mask is the thing
        in hand. (3.3: until then only the mask brush, the list of masks and a gradient with its handles counted, so
        Delete after 主體, after a pin or after a slider of the mask asked whether to delete the photo.)"""
        if (self.gallery_open or self.eyes.single or self._active_light_mask() is None or not self.mask_page.shown()
                or self.mask_page.view != 'list' and not self.mask_page.list_panel.isVisible()):
            return False
        held = QApplication.focusWidget()
        return not (held is not None and (held is self.list or self.list.isAncestorOf(held)))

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
        for item in (*self.turn_buttons.values(), self.guided_button, self.geometry_reset, self.geometry_done):
            item.setEnabled(ready)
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
        self.crop_origin = self.crop_base = self.crop_free = shot.crop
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
            self.crop_origin = self.crop_base = self.crop_free = shot.crop
            self.canvas.edit_crop(shot.crop)
            self.canvas.crop_ratio = self._crop_ratio()
        if hasattr(self, 'geometry_knobs'):
            self._sync_geometry_controls()
