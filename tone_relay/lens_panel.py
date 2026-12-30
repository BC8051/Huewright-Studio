"""編輯 › 細節 › 鏡頭校正: the window's side of the lens corrections (3.2; what they do: lens_profile, lens_makers, lens_sources,
lens_manual)."""
from dataclasses import replace
import logging
from pathlib import Path

from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout

from . import file_dialogs, frame_change, lens_move, lens_sources
from .crop import FULL
from .edit_state import EditSettings
from .geometry import redistort
from .i18n import set_text, set_tooltip, tr
from .lens_manual import Held
from .lensfun_dialog import LensfunDialog
from .lens_notes import sentence, source
from .raw_engine import LEGACY, SHADE_FIELDS
from .widgets import Knob, label

_LOG = logging.getLogger(__name__)
MODES = (('校正暗角與變形', 'embedded'), ('全部套用（含相機關閉的）', 'always'), ('只修暗角', 'vignetting'), ('不校正', 'off'))
# (field of RawOptions, name, lowest, highest, plain, what the tip says)
MANUAL = (('distortion', '手動變形', -100, 100, 0, '拉直或彎曲整張照片，任何照片都可以用。和「裁切與幾何」裡的「變形」是同一個設定。'
                                                  '已放在照片上的遮罩、筆刷、修補、打光與裁切會跟著移動。'),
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
                                     '在相機裡關閉的校正不會套用，要套用請選「全部套用（含相機關閉的）」。'
                                     '校正變形會移動畫面內容，已放在照片上的遮罩、筆刷、修補、打光與裁切會跟著移動。'
                                     '檔案沒有可以讀取的資料時沒有作用。')
        row = QHBoxLayout()
        row.addWidget(label('鏡頭校正'))
        row.addWidget(self.lens_combo, 1)
        layout.addLayout(row)
        self.lens_source = QComboBox()                  # 3.2: whose numbers (lens_sources)
        self.lens_source.setMinimumContentsLength(12)
        self.lens_source.activated.connect(self._lens_source_chosen)
        set_tooltip(self.lens_source, '校正用的數值從哪裡來。「自動」依序用：你要這支鏡頭以後都用的來源、檔案裡和相機 JPEG 比對過的資料、'
                                      '你匯入而且是這支鏡頭的設定檔（.lcp）。Lensfun 的資料沒有和相機 JPEG 比對過，要自己選。自己選的來源一定會套用。')
        self.lens_source_row = QHBoxLayout()
        self.lens_source_row.addWidget(label('資料來源'))
        self.lens_source_row.addWidget(self.lens_source, 1)
        layout.addLayout(self.lens_source_row)
        self.lens_remember = QCheckBox('這支鏡頭以後都用這個來源')
        set_tooltip(self.lens_remember, '以後開啟同一支鏡頭、還沒有編輯過的照片，會自動用這個來源。鏡頭沒有把名稱寫進照片時，'
                                        '記住的是這台相機所有沒有鏡頭名稱的照片。已經編輯過的照片不會改變。')
        self.lens_remember.clicked.connect(self._lens_remembered)
        self.lens_remember.hide()
        layout.addWidget(self.lens_remember)
        self.lens_note = label('', 'Meta', True)        # 3.1: the lens, and what is corrected (lens_notes.sentence)
        self.lens_from = label('', 'Meta', True)        # 3.2: whose numbers these are (lens_notes.source)
        for note in (self.lens_note, self.lens_from):
            note.hide()
            layout.addWidget(note)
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
        info = shot.photo.lens if applies else None
        note = sentence(info, raw.lens_correction, shot.lens_kept) if applies and (info or shot.path.suffix.lower() != '.dng') else ''
        for line, text in ((self.lens_note, note), (self.lens_from, source(info))):
            set_text(line, text)
            line.setVisible(bool(text))
        self._sync_lens_source(shot, raw, applies, info)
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
        raw = replace(shot.raw, lens_correction=mode, lens_known=LEGACY.lens_known, lens_settled=False)    # (looked for again)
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

    # ---- where the numbers come from (lens_sources) ----
    def _sync_lens_source(self, shot, raw, applies, info):
        chosen = '' if raw.lens_profile.startswith('~') else raw.lens_profile
        entries = [('自動', '')]
        if applies and (chosen == 'file' or info is not None and not info.profile):
            entries.append(('檔案內嵌', 'file'))
        entries += [(profile.title, name) for name, profile in lens_sources.known().items()]
        found = info.profile.lstrip('~') if info is not None else ''
        if found.startswith('lensfun:') and found != chosen:
            entries.append((f'Lensfun · {info.title}', found))
        if chosen and chosen not in [name for _, name in entries]:
            entries.append((f"Lensfun · {chosen.split('|')[-1]}" if chosen.startswith('lensfun:') else '存在這張照片裡的數值', chosen))
        entries += [('從 Lensfun 選鏡頭…', '+lensfun'), ('匯入設定檔（.lcp）…', '+lcp')]
        combo = self.lens_source
        combo.blockSignals(True)
        combo.clear()
        for text, name in entries:
            combo.addItem(tr(text) if name in ('', 'file', '+lcp', '+lensfun') or text == '存在這張照片裡的數值' else text, name)
        combo.setCurrentIndex(max(0, combo.findData(chosen)))
        combo.blockSignals(False)
        combo.setEnabled(applies)
        self.lens_remember.setVisible(bool(applies and chosen and chosen != 'file'))
        self.lens_remember.setChecked(bool(chosen) and lens_sources.remembered(shot.path if shot is not None else None) == chosen)

    def _lens_source_chosen(self, _index=None):
        shot, name = self.current, self.lens_source.currentData()
        if self.syncing or shot is None or shot.photo is None:
            return
        if name == '+lcp':
            self._sync()                                # (the entry is a command: the list shows the source again)
            self._bring_lens_profile(shot)
        elif name == '+lensfun':
            self._sync()
            self._pick_lens(shot)
        else:
            self._use_lens_source(shot, name)

    def _use_lens_source(self, shot, name):
        """`name`: as `RawOptions.lens_profile`. Whoever names a source wants it used, so 不校正 does not stay."""
        raw = shot.raw
        if (raw.lens_profile, raw.lens_correction) == (name, 'off') or name != raw.lens_profile.lstrip('~') or name and raw.lens_profile != name:
            mode = 'embedded' if name and raw.lens_correction == 'off' else raw.lens_correction
            raw = replace(raw, lens_profile=name, lens_numbers='', lens_correction=mode, lens_known=LEGACY.lens_known, lens_settled=False)
            if self.current is shot and self._change_photo('鏡頭資料來源', raw=raw, lens_kept=False):
                self._sync()
                self._queue_preview()

    def _pick_lens(self, shot):
        def show(result, error):
            if error or self.current is not shot or shot.photo is None:
                return
            dialog = LensfunDialog(self, *result)
            if dialog.exec() and dialog.chosen():
                self._use_lens_source(shot, dialog.chosen())
        path = shot.path
        self._job(lambda _: lens_sources.for_choice(path), show)

    def _bring_lens_profile(self, shot):
        name, _ = file_dialogs.getOpenFileName(self, tr('匯入鏡頭設定檔'), str(shot.path.parent), 'Lens profile (*.lcp *.LCP)')
        if name:
            self._take_lens_profile(shot, Path(name))

    def _take_lens_profile(self, shot, path):
        def done(result, error):
            if error:
                self._alert('無法匯入鏡頭設定檔', error)
                return
            if self.current is shot and shot.photo is not None:
                self._use_lens_source(shot, result)
            self._sync()
        self._job(lambda _: lens_sources.bring(path)[0], done, writes_file=True)

    def _lens_remembered(self, on):
        shot = self.current
        if shot is None or shot.photo is None:
            return
        name, path = shot.raw.lens_profile if on else '', shot.path
        self._job(lambda _: lens_sources.remember(path, name), lambda _, error: error and self._alert('無法記住', error), busy=False,
                  writes_file=True)

    def _follow_lens(self, changes):
        """A step of the history was recorded. Where it moved the picture in its frame (the lens correction, the manual distortion), the
        masks, strokes, lights and the crop go along (`lens_move`): worked out on a worker, and part of the same step."""
        for change in changes:
            shot, was, now = change.shot, change.before.get('raw'), change.after.get('raw')
            if now is None or not lens_move.matters(was, now):
                continue
            state = EditSettings.from_edit(shot)
            pending = self.canvas.crop_edit if shot is self.current else None           # (drawn with the crop tool, not taken yet)
            if not frame_change.placed(state) and pending in (None, FULL):
                continue
            # (what came in the same step, from another photo or with an undone crop, says where it is by itself)
            left = [name for name in change.after if name != 'optics']
            if 'optics' in change.after and lens_move.places(change.before['optics']) != lens_move.places(change.after['optics']):
                left.append('optics')
            size, path = shot.photo.size if shot.photo is not None else None, shot.path
            self._job(lambda _, state=state, was=was, now=now, size=size, path=path, left=tuple(left):
                      lens_move.follow(state, path, was, now, size, left),
                      lambda result, error, change=change, state=state, left=tuple(left): self._lens_followed(change, state, left, result, error),
                      busy=False)

    def _lens_followed(self, change, state, left, result, error):
        shot = change.shot
        if error or result[0] is None or not self._is_listed(shot):
            if error:
                _LOG.warning('what lies on %s stays where it was in the frame: %s', shot.path.name, error)
            return
        bend, places = result
        done = any(change is one for entry in self.undo_history for one in entry.changes)      # (or it was undone in these milliseconds)
        for name, value in places.items():
            if done and getattr(shot, name) is not getattr(state, name):        # (changed since)
                value = lens_move.moved(EditSettings.from_edit(shot), bend, left).get(name, getattr(shot, name))
            change.before.setdefault(name, getattr(state, name))
            change.after[name] = value
            if done:
                setattr(shot, name, value)
        if not done:
            return
        pending = self.canvas.crop_edit if shot is self.current else None
        if pending is not None:
            pending = bend.crop(pending, shot.geometry)
        if places:
            self._mark_saved((shot,))
        if shot is self.current:
            self._sync()
            if pending is not None:
                self.canvas.edit_crop(pending)
            if shot.photo is not None:
                self._queue_preview(1)

    def _note_lens(self, shot):
        """The photo was developed: what was found for its lens belongs to it from now on, so that it keeps its picture."""
        info, found = shot.photo.lens, {}
        if info is not None and info.applied and info.profile not in ('', 'file') and info.numbers and shot.raw.lens_numbers != info.numbers:
            found = dict(lens_profile=info.profile, lens_numbers=info.numbers)
        if shot.photo.camera_colours and shot.raw.camera_colours != shot.photo.camera_colours:      # (and its colours: camera_updates)
            found['camera_colours'] = shot.photo.camera_colours
        if found:
            from .desktop import _comparison_options as comparison_options
            raw, negative = shot.decoded_options
            compared = shot.compare_options == comparison_options((raw, negative))
            shot.raw = replace(raw, **found)
            shot.decoded_options = shot.raw, negative
            if compared:
                shot.compare_options = comparison_options(shot.decoded_options)
            if shot.edited:
                self._mark_saved((shot,))
        elif shot.edited and self._settle_lens(shot):
            self._mark_saved((shot,))           # (it was stored before it was developed, as one that still takes what is brought)

    def _settle_lens(self, shot):
        """An edited photo takes nothing that is brought along later, once it has been developed with what there was. True when that
        is new."""
        if not shot.raw.lens_settled and shot.photo is not None and shot.decoded_options is not None and shot.decoded_options[0] == shot.raw:
            shot.raw = replace(shot.raw, lens_settled=True)
            return True
        return False
