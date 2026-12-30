"""Rules for photos that are opened for the first time (開檔自動套用規則, 3.2, 4-9): the part of the window, and the box they are made in.
open_rules.py says what they are.

There is one place where a photo that has no settings of its own gets some: `beside._settings_brought`, which reads what its file brings along.
The preview, the full view, the comparison, a paste and an export of a photo that was never opened all come through it, and it asks the
rules when the file brings nothing (`_opened_with`). So they cannot show different pictures.

`Edit.given_look`: the photo looks as the rules made it. It is not `edited`, and its thumbnail is drawn with its settings all the same."""
from dataclasses import replace
import logging
import threading

from PySide6.QtCore import QObject, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QLineEdit,
                               QListWidget, QListWidgetItem, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from . import open_rules, photo_facts, raw_denoise
from .copy_settings import modified
from .edit_state import EditSettings, file_signature, same_file
from .failures import describe
from .film import BUILTINS, import_preset
from .i18n import exec_localized, set_text, set_tooltip, tr
from .open_rules import Given, Rule
from .photo_copies import number_of
from .widgets import label

TITLE = '開檔自動套用規則'
WHAT = ('照片第一次打開、並排比較、貼上設定或匯出時，套用符合的規則一次。只用在沒有編輯過、也沒有帶著設定（XMP）的照片。'
        '規則以後改了或刪了，已經開過的照片不變。')
HERE = ('規則和套用的結果存在這台電腦的編輯目錄裡。你動手編輯之前，照片不算已編輯，也不寫進 XMP；'
        '3.1 以前的版本會顯示沒有套用規則的樣子。')
# As in the panel 細節.
LENS_CHOICES = (('內嵌資料（暗角與變形）', 'embedded'), ('內嵌資料（含相機關閉的）', 'always'), ('只修暗角', 'vignetting'), ('不校正', 'off'))
_LOG = logging.getLogger(__name__)


class Bell(QObject):
    """Rung on any thread, heard on the window's."""
    rung = Signal()


class OpenRules:
    """Part of the main window."""

    def _start_rules(self):
        self.rule_rows = None               # [(id, Rule)]; None: not read yet
        self.rule_gifts = {}                # (raw, the rules that fit) -> Gift: a thousand photos of one rule get the same
        self.rule_looks = {}                # name of a state -> (its settings as (name, value), whether they are not the plain ones)
        self.rule_presets = {}              # key -> FilmPreset or None, of the user's own presets
        self.opened_now = set()             # photos that were opened first in this session: said when they are shown
        self.opened_due = {}                # path -> what is to be kept of photos that were just opened (RuleStore.give)
        self.opened_bell = Bell(self)
        self.opened_bell.rung.connect(self._keep_opened, Qt.ConnectionType.QueuedConnection)
        self.gives_waiting = set()          # photos that were opened side by side: their thumbnails follow when that is over
        try:
            self._read_rules(.5)
        except Exception as error:          # noqa: BLE001 - the catalog is busy: they are read when they are needed
            _LOG.info('The rules were not read yet: %r', error)

    def _read_rules(self, wait=5.):
        self.rule_rows = self.catalog.rules(wait) if self.catalog is not None else []

    def _active_rules(self):
        if self.rule_rows is None:
            self._read_rules()
        return [rule for _, rule in self.rule_rows if rule.on and rule.sound]

    # ---- a photo is opened ----
    def _opened_with(self, path):
        """On any thread: the settings a photo that brings none gets from the rules (EditSettings), or None. What it got when it was
        opened first, if it was; else the rules are asked now, once."""
        catalog = self.catalog
        if catalog is None or not catalog.has_prints or number_of(path) or self.closed:
            return None
        given, rules = catalog.given.get(path), self._active_rules()
        if given is None and not rules:
            return None
        shot = self.photo_index.get(path)
        try:
            signature = shot.signature if shot is not None and shot.signature is not None else file_signature(path)
        except OSError:
            return None
        if given is not None and same_file(given.signature, signature):
            return catalog.states.get(given.name)
        try:
            if not same_file(file_signature(path), signature):
                return None                 # (written at this moment: the folder is read again before it is opened)
        except OSError:                     # (not there now. What a file does not say is kept for good, so it is to be read)
            return None
        held = self.facts.get(path)
        facts = held[1] if held is not None and held[0] == signature else photo_facts.read(path)
        if given is not None and (not given.taken or facts.taken == given.taken):
            # Another program has written into the file since (a keyword, a rating): it is the same photo.
            self._keep(catalog.give(path, signature, open_rules.Gift(catalog.states.get(given.name), given.rules), given.taken))
            return catalog.states.get(given.name)
        # (`saved_at`: there is a record of edits, also one that is of an earlier state of the file, or that nobody can read.)
        if not rules or not self._may_have_file(path) or path in catalog.saved_at or open_rules.settings_beside(path):
            return None
        raw = open_rules.is_raw(path)
        fitting = open_rules.fitting(rules, facts, raw)
        gift = self.rule_gifts.get((raw, fitting))
        if gift is None:
            gift = open_rules.outcome(fitting, raw, self._preset_of)
            gift = self.rule_gifts[raw, fitting] = gift._replace(packed=open_rules.pack(gift.state))
            if gift.lost:
                _LOG.warning('A rule names a preset that is not there: %s', ', '.join(gift.lost))
        self.opened_now.add(path)
        self._keep(catalog.give(path, signature, gift, facts.taken))
        return catalog.states.get(catalog.given[path].name)

    def _preset_of(self, key):
        """A preset by its name; the user's own ones are read from the folder of the program, whether the list has them yet or not."""
        if key in BUILTINS:
            return BUILTINS[key]
        found = self.user_films.get(key) or self.rule_presets.get(key)
        if found is None:
            for ending in ('.cube', '.xmp'):
                try:
                    found = import_preset(self.film_dir / f'{key}{ending}')
                    break
                except (OSError, ValueError):
                    continue
            self.rule_presets[key] = found
        return found

    def _keep(self, row):
        """In the catalog in a moment, many at once. (A closing window: the worker does it itself.)"""
        self.opened_due[row[0]] = row
        if threading.current_thread() is not threading.main_thread() and self.closing:
            self.catalog.keep_given([self.opened_due.pop(row[0])])
        else:
            self.opened_bell.rung.emit()

    def _keep_opened(self):
        rows, self.opened_due = list(self.opened_due.values()), {}
        if not rows or self.closed:
            return
        self._store_snapshot(lambda catalog: catalog.keep_given(rows),
                             lambda _: self._prints_soon([row[0] for row in rows], stored=False), quiet=True)
        for path, *_ in rows:
            shot = self.photo_index.get(path)
            if shot is not None and not shot.settings_ready and shot not in self.loading:
                self.gives_waiting.add(shot)
        self._give_waiting()

    def _give_waiting(self):
        """Photos that were opened, but not in the single view, look as they are in the list too."""
        if self.gives_waiting and not self.compare.on:
            shots, self.gives_waiting = self.gives_waiting, set()
            for shot in shots:
                self._give_known(shot)

    def _give_known(self, shot):
        """A photo that was opened before looks as it did then, in the list and in its thumbnail. (`settings_ready` stays: a settings
        file that has come beside it since is read when it is opened.)"""
        given = self.catalog.given.get(shot.path) if self.catalog is not None else None
        if given is None or not given.name or shot.settings_ready or not same_file(given.signature, shot.signature):
            return
        for name, value in self._look_of(given.name)[0]:
            setattr(shot, name, value)
        self._looks_given(shot, given.name)

    def _look_of(self, name):
        """(the settings of a state as (name, value), whether they are not the plain ones): once for all photos that have it."""
        if name not in self.rule_looks:
            state = self.catalog.states[name]
            self.rule_looks[name] = tuple(state.changes().items()), bool(modified(state))
        return self.rule_looks[name]

    def _looks_given(self, shot, name):
        """The photo has the settings of this state now. (`_mark_edited` finds the same out for one that may have any.)"""
        if self._look_of(name)[1] and not shot.given_look:
            shot.given_look = True
            shot.edit_stamp += 1
            self._queue_thumbnails()

    def _as_given(self, shot):
        """The photo has just the settings the rules gave it."""
        given = self.catalog.given.get(shot.path) if self.catalog is not None else None
        return given is not None and bool(given.name) and all(
            (mine := getattr(shot, name)) is value or name != 'match' and mine == value for name, value in self._look_of(given.name)[0])

    def _opened_by_rules(self, shot):
        """The settings of a photo were just read for a batch, a paste, a copy: its thumbnail follows, if they are the rules'."""
        if self._as_given(shot):
            self._looks_given(shot, self.catalog.given[shot.path].name)

    def _tell_rules(self, shot):
        """The photo is shown for the first time, with what the rules gave it."""
        given = self.catalog.given.get(shot.path) if self.catalog is not None else None
        if given is not None and given.name and shot.path in self.opened_now and self._as_given(shot):
            self.opened_now.discard(shot.path)
            self._message(f'已依開檔規則「{"、".join(given.rules)}」套用設定')

    # ---- after a rename (moved_photos.py) ----
    def _given_moved(self, found):
        """What these photos got when they were opened first goes with them; what another photo of this name got does not stay."""
        catalog = self.catalog
        for path, record in found.items():
            shot = self.photo_index[path]
            rows = [row for row in record.opened if row[0] == 0]
            if rows:
                _, _, name, rules, taken, *_ = rows[0]
                state = catalog.state_named(name)
                if name and state is None:
                    continue
                catalog.given[path] = Given(tuple(shot.signature), name, tuple(filter(None, (rules or '').split('\n'))),
                                            taken or '')
            elif record.takes:
                catalog.given.pop(path, None)
            else:
                continue
            self.opened_due.pop(path, None)
            if not shot.edited and record.state is None:
                self._ask_anew(shot)

    def _ask_anew(self, shot):
        """An unedited photo is as if it had not been opened yet."""
        from .desktop import PhotoChange
        self._invalidate_match(shot)
        changed = PhotoChange.apply(shot, **EditSettings().changes(), reference_epoch=-1)
        shot.settings_ready = False
        shot.photo = shot.compare_photo = shot.decoded_options = shot.analysis = None
        self._give_known(shot)
        if changed is not None:
            self._mark_edited(shot)
        if shot is self.current and shot in self.photos and not self.gallery_open:
            self._select(self.photos.index(shot))

    # ---- the rules are changed ----
    def _untouched(self, shots):
        """Those of these photos that nobody has edited. (`saved_at`: one that was edited and taken back is not among them.)"""
        return [shot for shot in shots if not shot.edited and not number_of(shot.path) and shot.path not in self.catalog.saved_at
                and shot.path not in self.missing]

    def _rules_dialog(self):
        if self.catalog is None or not self.catalog.has_prints or self.batch_job is not None or self.export_job is not None:
            return
        self._let_go()
        self._commit_crop()
        self._finish_drag_edit()
        try:
            self._read_rules(1.)
        except Exception as error:          # noqa: BLE001 - a catalog that is held by another program
            self._alert('無法讀取開檔規則', describe(error))
            return
        dialog = RulesDialog(self, self.rule_rows)
        if exec_localized(dialog) == QDialog.DialogCode.Accepted:
            self._set_rules(dialog.rules(), again=dialog.again.isChecked())

    def _set_rules(self, rows, again=False):
        """`rows`: [(id or None, Rule)]. `again`: photos of the list that were opened before and never edited are asked about anew."""
        if rows == self.rule_rows and not again:
            return
        try:
            self.rule_rows = self.catalog.save_rules(rows)
        except Exception as error:          # noqa: BLE001
            self._alert('無法儲存開檔規則', describe(error))
            return
        self.rule_presets.clear()
        self.rule_gifts.clear()
        untouched = self._untouched(self.photo_index.values())
        if again:
            listed = {path for path in self.display_paths}
            opened = [shot for shot in untouched if shot.path in listed and shot.path in self.catalog.given]
            try:
                self.catalog.forget_given([shot.path for shot in opened])
            except Exception as error:      # noqa: BLE001
                self._alert('無法儲存開檔規則', describe(error))
                return
            for shot in opened:
                self.opened_due.pop(shot.path, None)
                self._ask_anew(shot)
        # Photos that were looked at in this session before there was a rule are opened under the rules when they are shown next, as
        # they would be tomorrow. A photo that has been opened under the rules is not.
        if self._active_rules():
            for shot in untouched:
                if shot.settings_ready and shot.path not in self.catalog.given and shot not in self.loading:
                    self._ask_anew(shot)
        count = sum(rule.on for _, rule in self.rule_rows)
        self._message(f'已儲存開檔規則，{count} 條使用中' if count else '沒有使用中的開檔規則')


def summary(rule):
    """What a rule says in a few words, for the list and for one without a name."""
    kinds = {'raw': tr('RAW'), 'other': tr('RAW 以外')}
    parts = [kinds.get(rule.kind, ''), rule.camera, rule.lens if rule.lens != photo_facts.FIXED else tr('相機內建鏡頭')]
    for name, low, high in (('ISO', rule.iso_from, rule.iso_to), ('mm', rule.focal_from, rule.focal_to)):
        if low is not None or high is not None:
            text = f'{low:g}–{high:g}' if low is not None and high is not None else f'≥ {low:g}' if low is not None else f'≤ {high:g}'
            parts.append(f'ISO {text}' if name == 'ISO' else f'{text} mm')
    return ' · '.join(filter(None, parts)) or tr('所有照片')


class RulesDialog(QDialog):
    """The rules in their order at the left, the chosen one at the right."""

    def __init__(self, window, rows):
        super().__init__(window)
        self.window_, self.rows, self.filling = window, [[key, rule] for key, rule in rows], False
        self.setWindowTitle(TITLE)
        self.resize(820, 620)
        layout = QVBoxLayout(self)
        layout.addWidget(label(WHAT, 'Meta', True))
        halves = QHBoxLayout()
        layout.addLayout(halves, 1)
        left = QVBoxLayout()
        halves.addLayout(left, 2)
        self.list = QListWidget()
        self.list.setAccessibleName(TITLE)
        self.list.currentRowChanged.connect(self._show)
        self.list.itemChanged.connect(self._ticked)
        left.addWidget(self.list, 1)
        left.addWidget(label('由上往下套用；兩條規則設定同一項時，以下面的為準。', 'Meta', True))
        row = QHBoxLayout()
        self.add, self.drop, self.up, self.down = (QPushButton(text) for text in ('新增', '刪除', '往上', '往下'))
        for button_, work in ((self.add, self._add), (self.drop, self._drop), (self.up, lambda: self._move(-1)),
                              (self.down, lambda: self._move(1))):
            button_.clicked.connect(lambda _=False, work=work: work())
            button_.setAutoDefault(False)
            row.addWidget(button_)
        left.addLayout(row)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        halves.addWidget(scroll, 3)
        self.form = QWidget()
        scroll.setWidget(self.form)
        self._build_form()
        self.count = label('', 'Meta', True)
        layout.addWidget(self.count)
        self.again = QCheckBox('清單裡已經開過的也重新套用')
        self.again.setToolTip('目前清單裡已經開過、還沒編輯的照片，也照新的規則重新套用')
        layout.addWidget(self.again)
        layout.addWidget(label(HERE, 'Meta', True))
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText('確定')
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        window._facts_go()                  # (what the photos of the list say: usually read already)
        self.look = QTimer(self)
        self.look.setInterval(400)
        self.look.timeout.connect(self._count)
        self.look.start()
        self._fill(0)

    def rules(self):
        return [(key, rule) for key, rule in self.rows]

    # ---- the form ----
    def _build_form(self):
        grid = QGridLayout(self.form)
        grid.setContentsMargins(8, 0, 8, 0)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        at = iter(range(40))

        def line(text, *widgets):
            row = next(at)
            grid.addWidget(label(text), row, 0)
            holder = QHBoxLayout()
            for widget in widgets:
                holder.addWidget(widget, 1 if isinstance(widget, (QComboBox, QLineEdit)) else 0)
            if not any(isinstance(widget, (QComboBox, QLineEdit)) for widget in widgets):
                holder.addStretch(1)
            grid.addLayout(holder, row, 1)

        def number(kind, top, low=0, step=1):
            box = kind()
            box.setRange(low - step, top)
            box.setSingleStep(step)
            box.setSpecialValueText('不限')
            box.setMinimumWidth(96)
            box.valueChanged.connect(self._changed)
            return box
        self.name = QLineEdit()
        self.name.setMaxLength(60)
        self.name.setPlaceholderText('規則的名稱')
        self.name.textEdited.connect(self._changed)
        line('名稱', self.name)
        grid.addWidget(label('哪些照片', 'Section'), next(at), 0, 1, 2)
        self.kind = QComboBox()
        for text, value in (('所有檔案', 'any'), ('相機 RAW', 'raw'), ('RAW 以外', 'other')):
            self.kind.addItem(text, value)
        self.camera, self.lens = QComboBox(), QComboBox()
        for combo_ in (self.kind, self.camera, self.lens):
            combo_.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo_.setMinimumContentsLength(12)
            combo_.currentIndexChanged.connect(self._changed)
        line('檔案', self.kind)
        line('相機', self.camera)
        line('鏡頭', self.lens)
        self.iso_from, self.iso_to = number(QSpinBox, 4_000_000, step=100), number(QSpinBox, 4_000_000, step=100)
        line('ISO', self.iso_from, label('到'), self.iso_to)
        self.focal_from, self.focal_to = number(QSpinBox, 5000), number(QSpinBox, 5000)
        for box in (self.focal_from, self.focal_to):
            box.setSuffix(' mm')
        line('焦段', self.focal_from, label('到'), self.focal_to)
        grid.addWidget(label('套用什麼', 'Section'), next(at), 0, 1, 2)

        def effect(text, *widgets):
            row, tick = next(at), QCheckBox(text)
            tick.toggled.connect(self._changed)
            grid.addWidget(tick, row, 0)
            holder = QHBoxLayout()
            for widget in widgets:
                holder.addWidget(widget, 1 if isinstance(widget, QComboBox) else 0)
            if not any(isinstance(widget, QComboBox) for widget in widgets):
                holder.addStretch(1)
            grid.addLayout(holder, row, 1)
            return tick, widgets

        def percent(value):
            box = QSpinBox()
            box.setRange(0, 100)
            box.setSuffix(' %')
            box.setValue(value)
            box.valueChanged.connect(self._changed)
            return box
        self.preset = QComboBox()
        self.preset.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.preset.setMinimumContentsLength(12)
        self.preset.currentIndexChanged.connect(self._changed)
        self.preset_amount = percent(100)
        self.effects = {'preset': effect('預設集', self.preset, self.preset_amount)}
        for name, text, start in (('denoise', 'AI 降噪', 40), ('ai_raw', 'AI RAW 降噪', 70), ('luma_noise', '亮度雜訊減少', 20),
                                  ('colour_noise', '顏色雜訊減少', 40)):
            self.effects[name] = effect(text, percent(start))
        self.lens_mode = QComboBox()
        for text, value in LENS_CHOICES:
            self.lens_mode.addItem(text, value)
        self.lens_mode.currentIndexChanged.connect(self._changed)
        self.effects['lens_correction'] = effect('鏡頭校正', self.lens_mode)
        self.note = label('', 'Notice', True)
        grid.addWidget(self.note, next(at), 0, 1, 2)
        grid.setRowStretch(next(at), 1)

    def _choices(self, box, first, values, chosen):
        """`values`: (text, data)."""
        with QSignalBlocker(box):
            box.clear()
            box.addItem(tr(first), '')
            for text, value in values:
                box.addItem(text, value)
            if chosen and box.findData(chosen) < 0:
                box.addItem(chosen, chosen)
            box.setCurrentIndex(max(0, box.findData(chosen)))

    def _known(self, name):
        """The cameras or lenses of the list, and of the other rules."""
        facts = (held[1] for path in self.window_.display_paths if (held := self.window_.facts.get(path)) is not None)
        found = {getattr(one, name) for one in facts} | {getattr(rule, name) for _, rule in self.rows}
        return [(tr('相機內建鏡頭') if value == photo_facts.FIXED else value, value) for value in sorted(filter(None, found), key=str.casefold)]

    def _presets(self, rule):
        own = self.window_.user_films
        found = [(tr(preset.title), key) for key, preset in (*own.items(), *BUILTINS.items())]
        with QSignalBlocker(self.preset):
            self.preset.clear()
            for text, key in found:
                self.preset.addItem(text, key)
            if rule.preset is not None and self.preset.findData(rule.preset) < 0:
                self.preset.addItem(tr(f'{rule.preset_title}（找不到）'), rule.preset)
            self.preset.setCurrentIndex(max(0, self.preset.findData(rule.preset)))

    # ---- the list ----
    def _title(self, rule):
        return rule.name or summary(rule)

    def _fill(self, row):
        with QSignalBlocker(self.list):
            self.list.clear()
            for _, rule in self.rows:
                item = QListWidgetItem()
                self._dress(item, rule)
                self.list.addItem(item)
        self.list.setCurrentRow(min(row, len(self.rows) - 1))
        self._show(self.list.currentRow())

    def _dress(self, item, rule):
        item.setText(self._title(rule))
        item.setToolTip(summary(rule))
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked if rule.on else Qt.CheckState.Unchecked)

    def _ticked(self, item):
        row = self.list.row(item)
        self.rows[row][1] = replace(self.rows[row][1], on=item.checkState() == Qt.CheckState.Checked)
        self._sync()

    def _add(self):
        self.rows.append([None, Rule(iso_from=3200, denoise=40)])
        self._fill(len(self.rows) - 1)
        self.name.setFocus()

    def _drop(self):
        row = self.list.currentRow()
        if row >= 0:
            del self.rows[row]
            self._fill(max(0, row - 1) if row >= len(self.rows) else row)

    def _move(self, by):
        row = self.list.currentRow()
        if 0 <= row + by < len(self.rows):
            self.rows[row], self.rows[row + by] = self.rows[row + by], self.rows[row]
            self._fill(row + by)

    # ---- the chosen one ----
    def _show(self, row):
        there = 0 <= row < len(self.rows)
        rule = self.rows[row][1] if there else Rule()
        self.filling = True
        self.form.setEnabled(there)
        self.name.setText(rule.name)
        self.kind.setCurrentIndex(self.kind.findData(rule.kind))
        self._choices(self.camera, '任何相機', self._known('camera'), rule.camera)
        self._choices(self.lens, '任何鏡頭', self._known('lens'), rule.lens)
        for name in ('iso_from', 'iso_to', 'focal_from', 'focal_to'):
            box, value = getattr(self, name), getattr(rule, name)
            box.setValue(box.minimum() if value is None else value)
        self._presets(rule)
        self.preset_amount.setValue(rule.preset_amount)
        for name, (tick, widgets) in self.effects.items():
            value = getattr(rule, name)
            tick.setChecked(value is not None)
            if value is not None and name not in ('preset', 'lens_correction'):
                widgets[0].setValue(value)
        if rule.lens_correction is not None:
            self.lens_mode.setCurrentIndex(self.lens_mode.findData(rule.lens_correction))
        self.filling = False
        self._sync()

    def _changed(self, *_):
        row = self.list.currentRow()
        if self.filling or not 0 <= row < len(self.rows):
            return

        def value(name):
            box = getattr(self, name)
            return None if box.value() <= box.minimum() else box.value()
        ticked = {name: tick.isChecked() for name, (tick, _) in self.effects.items()}
        numbers = {name: self.effects[name][1][0].value() if ticked[name] else None
                   for name in ('denoise', 'ai_raw', 'luma_noise', 'colour_noise')}
        rule = Rule(name=self.name.text().strip(), on=self.rows[row][1].on, kind=self.kind.currentData(), camera=self.camera.currentData() or '',
                    lens=self.lens.currentData() or '', iso_from=value('iso_from'), iso_to=value('iso_to'), focal_from=value('focal_from'),
                    focal_to=value('focal_to'), preset=self.preset.currentData() if ticked['preset'] else None,
                    preset_title=self.preset.currentText() if ticked['preset'] else '', preset_amount=self.preset_amount.value(),
                    lens_correction=self.lens_mode.currentData() if ticked['lens_correction'] else None, **numbers)
        self.rows[row][1] = rule
        with QSignalBlocker(self.list):
            self._dress(self.list.item(row), rule)
        self._sync()

    def _sync(self):
        row = self.list.currentRow()
        rule = self.rows[row][1] if 0 <= row < len(self.rows) else None
        self.add.setEnabled(len(self.rows) < open_rules.MOST)
        self.drop.setEnabled(rule is not None)
        self.up.setEnabled(row > 0)
        self.down.setEnabled(0 <= row < len(self.rows) - 1)
        for tick, widgets in self.effects.values():
            for widget in widgets:
                widget.setEnabled(tick.isChecked())
        # (Without its model a photo cannot be exported with it: no rule is to do that to a whole folder.)
        tick, _ = self.effects['ai_raw']
        tick.setEnabled(tick.isChecked() or raw_denoise.available())
        set_tooltip(tick, '' if tick.isEnabled() else 'AI RAW 降噪需要先下載模型（細節 › AI RAW 降噪）。')
        note = ''
        if rule is not None:
            if not rule.gives:
                note = '還沒有選要套用什麼，這條規則不會作用。'
            elif not rule.sound:
                note = '範圍的開頭比結尾大，這條規則不會作用。'
            elif rule.preset is not None and self.window_._preset_of(rule.preset) is None:
                note = '找不到這個預設集，不會套用。'
            elif rule.ai_raw and not raw_denoise.available():
                note = 'AI RAW 降噪需要先下載模型（細節 › AI RAW 降噪）。'
            elif rule.ai_raw and rule.denoise:
                note = 'AI RAW 降噪與 AI 降噪同時開啟：兩者效果會疊加，畫面容易變軟、像沒對到焦。建議一次只用其中一種。'
        set_text(self.note, note)
        self.note.setVisible(bool(note))        # (its frame alone would look like a field)
        self._count()

    def _count(self):
        """Of the list: how many the chosen rule is for, and how many would get something from the rules as they are here."""
        window, row = self.window_, self.list.currentRow()
        rule = self.rows[row][1] if 0 <= row < len(self.rows) else None
        shots = [window.photo_index[path] for path in window.display_paths if path in window.photo_index and not number_of(path)]
        if rule is None or not shots:
            set_text(self.count, '')
            return
        known = [(shot, facts) for shot in shots if (facts := window._facts_of(shot.path)) is not None]
        met = [shot for shot, facts in known if rule.meets(facts, open_rules.is_raw(shot.path))]
        untouched = window._untouched(met)
        opened = sum(shot.path in window.catalog.given for shot in untouched)
        text = tr(f'目前清單的 {len(shots)} 張照片裡，這條規則符合 {len(met)} 張：')
        text += tr(f'{len(untouched) - opened} 張會在第一次打開時套用，{opened} 張已經開過，{len(met) - len(untouched)} 張有自己的編輯。')
        if len(known) < len(shots):
            text += tr(f'還有 {len(shots) - len(known)} 張正在讀取拍攝資料。')
        set_text(self.count, text)
