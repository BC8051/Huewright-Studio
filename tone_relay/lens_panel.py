"""編輯 › 細節 › 鏡頭校正: the window's side of the lens corrections (3.2; what they do: lens_profile, lens_makers, lens_manual)."""
from dataclasses import replace

from PySide6.QtWidgets import QComboBox, QHBoxLayout

from .geometry import redistort
from .i18n import set_text, set_tooltip
from .lens_manual import Held
from .lens_notes import sentence
from .raw_engine import LEGACY, SHADE_FIELDS
from .widgets import Knob, label

MODES = (('內嵌資料（暗角與變形）', 'embedded'), ('內嵌資料（含相機關閉的）', 'always'), ('只修暗角', 'vignetting'), ('不校正', 'off'))
# (field of RawOptions, name, lowest, highest, plain, what the tip says)
MANUAL = (('distortion', '手動變形', -100, 100, 0, '拉直或彎曲整張照片，任何照片都可以用。和「裁切與幾何」裡的「變形」是同一個設定。'
                                                  '已放在照片上的遮罩、筆刷與打光不會跟著移動。'),
          ('vignetting', '手動暗角', -100, 100, 0, '補亮或壓暗照片的四周，任何照片都可以用。用在沒有鏡頭資料的鏡頭。亮部接近白色時會減弱，不會變成一片白。'),
          ('vignetting_midpoint', '暗角中點', 0, 100, 50, '手動暗角從多靠近中央的地方開始。數值越小，影響的範圍越大。'))


class LensCorrection:
    """For `MainWindow`."""

    def _lens_controls(self, layout):
        # The lens corrections the RAW file carries (lens_profile, lens_makers): on for a new photo; a record that
        # placed something on the uncorrected picture keeps its geometry (edit_state.decode_state), and a photo that
        # was edited before the lens of its file was corrected keeps its picture (frame_change.keep_lens).
        self.lens_combo = QComboBox()
        self.lens_combo.setMinimumContentsLength(12)
        for name, mode in MODES:
            self.lens_combo.addItem(name, mode)
        self.lens_combo.activated.connect(self._raw_lens_changed)
        set_tooltip(self.lens_combo, '使用 RAW 檔內嵌的鏡頭資料：補回周邊減光，並把鏡頭的變形拉直。'
                                     '支援 Fujifilm、Sony、Nikon Z 與 Panasonic；Canon（CR3）和 Olympus／OM System 的資料，'
                                     '只有和相機 JPEG 比對過的鏡頭會自動套用。'
                                     '在相機裡關閉的校正不會套用，要套用請選「內嵌資料（含相機關閉的）」。'
                                     '校正變形會移動畫面內容，已放在照片上的遮罩、筆刷與打光不會跟著移動，這類照片請用「只修暗角」。'
                                     '檔案沒有可以讀取的資料時沒有作用。')
        row = QHBoxLayout()
        row.addWidget(label('鏡頭校正'))
        row.addWidget(self.lens_combo, 1)
        layout.addLayout(row)
        self.lens_note = label('', 'Meta', True)        # 3.1: the lens, and what is corrected (lens_notes.sentence)
        self.lens_note.hide()
        layout.addWidget(self.lens_note)
        self.lens_knobs = {}
        for field, name, low, high, plain, tip in MANUAL:
            knob = self.lens_knobs[field] = Knob(name, low, high, plain)
            set_tooltip(knob, tip)
            layout.addWidget(knob)
            self._bind_edit_knob(knob, self._manual_lens_changed)
            # (After the binding, as in crop_tool: the drag has been recorded and the photo is being loaded again by then.)
            knob.slider.sliderReleased.connect(self._bend_released)

    def _sync_lens_correction(self, shot, ready, applies):
        """`applies`: to the controls of a camera's RAW and the Legacy develop; the sliders are for every photo."""
        raw = LEGACY if shot is None else shot.raw
        self.lens_combo.setCurrentIndex(max(0, self.lens_combo.findData(raw.lens_correction)))
        self.lens_combo.setEnabled(applies)
        note = (sentence(shot.photo.lens, raw.lens_correction, shot.lens_kept)
                if applies and shot.path.suffix.lower() != '.dng' else '')         # (a DNG is not asked, `imaging._own_raw`)
        set_text(self.lens_note, note)
        self.lens_note.setVisible(bool(note))
        for field, knob in self.lens_knobs.items():
            if not knob.slider.isSliderDown():
                knob.set_value(getattr(raw, field))
            knob.setEnabled(bool(ready) and (field != 'vignetting_midpoint' or bool(raw.vignetting)))

    def _raw_lens_changed(self, _index=None):
        """The lens correction of the RAW develop is a develop setting; unlike the others of the Detail panel it
        moves the picture's content, so the photo is loaded again as for a change of the engine."""
        shot = self.current
        mode = self.lens_combo.currentData()
        if self.syncing or shot is None or shot.photo is None:
            return
        raw = replace(shot.raw, lens_correction=mode, lens_known=LEGACY.lens_known)
        if raw != shot.raw and self._change_photo('鏡頭校正', raw=raw, lens_kept=False):
            self._sync()
            self._queue_preview()

    def _manual_lens_changed(self, knob):
        shot = self.current
        if self.syncing or shot is None or shot.photo is None:
            return
        field = next(name for name, item in self.lens_knobs.items() if item is knob)
        value = float(knob.value)
        if field == 'distortion':
            self._frame_changed(knob, '變形', dict(distortion=value), lambda pixels, shown: redistort(pixels, shown.distortion, value))
            return
        values = {name: getattr(shot.raw, name) for name in SHADE_FIELDS} | {field: value}
        if not values['vignetting']:                    # (nothing to reach in to: the photo is as if it had never been touched)
            values['vignetting_midpoint'] = LEGACY.vignetting_midpoint
        self.lens_knobs['vignetting_midpoint'].setEnabled(bool(values['vignetting']))
        self._frame_changed(knob, '手動暗角', values, lambda pixels, shown: self._shaded(pixels, shown, tuple(values.values())))

    def _shaded(self, pixels, shown, wanted):
        """The canvas while the slider is held: what does not change during the drag is worked out once."""
        kept = self.bend_drag.setdefault('shade', {})
        held = kept.get(id(pixels))
        if held is None:
            held = kept[id(pixels)] = Held(pixels, tuple(getattr(shown, name) for name in SHADE_FIELDS))
        return held.as_with(wanted)
