"""Portrait V2 tab of 人像修飾 (Studio 2.4): sliders only. No skeleton, detection points or manual correction
(owner decision 2026-12-17/18). A slider the analysis cannot support is disabled and its tooltip says why."""
from __future__ import annotations

from dataclasses import replace
import threading

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout,
                               QWidget)

from .i18n import set_text, set_tooltip, tr
from .portrait_v2 import studio as pv2
from .widgets import Knob, label


class _Bridge(QObject):
    progress = Signal(str)
    done = Signal(str)


class PortraitV2Panel(QWidget):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.edit = pv2.PortraitV2()
        self.downloading = None
        self.bridge = _Bridge()
        self.bridge.progress.connect(lambda text: set_text(self.models, text))
        self.bridge.done.connect(self._downloaded)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(7)
        v.addWidget(label('人像 V2（研究版）：多人偵測、478 點臉部網格與人體分割。只有滑桿，拉了直接看結果；'
                          '人物作為圖層移動，露出的背景由 AI 補上。', 'Meta', True))
        self.apply = QCheckBox('啟用人像 V2')
        self.apply.clicked.connect(lambda on: self._commit(replace(self.edit, enabled=on), '人像 V2'))
        v.addWidget(self.apply)
        row = QHBoxLayout()
        row.addWidget(label('套用到'))
        self.scope = QComboBox()
        self.scope.addItem('主要人物', 'main')
        self.scope.addItem('所有人物', 'all')
        self.scope.activated.connect(lambda _: self._commit(replace(self.edit, scope=self.scope.currentData()), '人像 V2 範圍'))
        row.addWidget(self.scope, 1)
        v.addLayout(row)
        self.models = label('', 'Meta', True)
        v.addWidget(self.models)
        self.download = QPushButton('下載人像 V2 模型')
        self.download.clicked.connect(self._download)
        v.addWidget(self.download)
        self.status = label('', 'Meta', True)
        v.addWidget(self.status)
        self.knobs = {}
        groups = (('膚質', pv2.SKIN, 0), ('臉型與五官', pv2.face_controls(), -100), ('身形', pv2.BODY, -100))
        for title, controls, lo in groups:
            v.addWidget(label(title, 'Section'))
            for key, name in controls:
                k = Knob(name, lo, 100, 0, suffix='%' if lo == 0 else '')
                k.changed.connect(lambda key=key, k=k: self._knob(key, k))
                k.slider.sliderReleased.connect(editor._finish_drag_edit)
                self.knobs[key] = k
                v.addWidget(k)
        off = QPushButton('關閉人像 V2（研究）')
        set_tooltip(off, '撤回同意並把分頁變回灰色。已下載的模型留在 App 資料夾，可自行刪除。')
        off.clicked.connect(editor._toggle_portrait_v2_research)
        reset = QPushButton('重設人像 V2')
        reset.clicked.connect(lambda: self._commit(replace(self.edit, values=()), '重設人像 V2'))
        v.addWidget(reset)
        v.addWidget(off)
        v.addWidget(label('已知限制：緊貼的兩人可能被當成一人；側臉、遮臉或太小的臉沒有臉部網格；'
                          '腿長與身高是整列拉伸，同高度的旁人與背景會一起變長。', 'Meta', True))
        self.timer = QTimer(self)
        self.timer.setInterval(800)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.refresh()

    # ------------------------------------------------------------------ edits
    def _commit(self, edit, title, *, knob=None):
        w = self.editor
        if w.syncing or w.current is None or w.current.photo is None:
            return False
        portrait = w._kept(replace(w._seen(), v2=edit))
        if w._change_photo(title, knob=knob, portrait=portrait):
            self.display(edit)
            w._queue_preview()
            return True
        return False

    def _knob(self, key, knob):
        value = knob.value / 100
        edit = self.edit.with_value(key, value)
        if value and not edit.enabled:
            edit = replace(edit, enabled=True)
        self._commit(edit, knob.name, knob=knob)

    # ------------------------------------------------------------------ display
    def display(self, edit):
        self.edit = edit
        self.apply.setChecked(edit.enabled)
        self.scope.setCurrentIndex(0 if edit.scope == 'main' else 1)
        self.scope.setEnabled(self.editor._person() is None)        # (3.2: else the sliders are for the person chosen on top)
        values = dict(edit.values)
        for key, knob in self.knobs.items():
            knob.set_value(round(values.get(key, 0.) * 100))
        self.refresh()

    def refresh(self):
        if not self.isVisible():
            return
        if self.downloading is None:
            need = pv2.missing()
            self.download.setVisible(bool(need))
            if need:
                size = pv2.download_size(need) / 1e6
                notes = '；'.join(f'{name}：{lic}' for name, lic in pv2.licences())
                set_text(self.models, tr('需要下載研究模型約 {size} MB（不含在安裝包內；只供個人非商業使用）。授權：{notes}')
                         .format(size=round(size), notes=notes))
            else:
                set_text(self.models, '研究模型已就緒。')
        shot = self.editor.current
        source = shot.photo.image if shot is not None and shot.photo is not None else None
        found = pv2.analysis_for(source, compute=False) if source is not None else None
        if found is None:
            busy = source is not None and getattr(self.editor, 'v2_preparing', None) is source
            set_text(self.status, '' if source is None else '正在分析人物（每張照片一次，約數秒）…' if busy
                     else '開啟這個分頁時會先分析人物；模型就緒後才開始。')
            for knob in self.knobs.values():
                knob.setEnabled(True)
                set_tooltip(knob, '雙擊滑桿恢復預設值')
            return
        reasons = found.availability(self.edit.scope, self.editor._person())
        people = len([p for p in found.photo.people if not p.background])
        note = tr('偵測到 {n} 位人物。停用的滑桿表示這張照片量不到該部位。').format(n=people)
        if getattr(self.editor, 'v2_repairing', False):
            note += ' ' + tr('正在補上人物移開後露出的背景，完成後畫面會自動更新。')
        set_text(self.status, note)
        for key, knob in self.knobs.items():
            reason = reasons.get(key, '')
            knob.setEnabled(not reason)
            set_tooltip(knob, reason or '雙擊滑桿恢復預設值')

    # ------------------------------------------------------------------ models
    def _download(self):
        if self.downloading is not None:
            return
        need = pv2.missing()
        if not need or not pv2.research_enabled():
            return
        self.download.setEnabled(False)
        cancel = threading.Event()
        self.downloading = cancel

        def work():
            try:
                fetch_models(need, lambda name, f: self.bridge.progress.emit(f'{name} {f:.0%}'), cancel.is_set)
                self.bridge.done.emit('')
            except Exception as error:      # noqa: BLE001 - reported to the user
                self.bridge.done.emit(f'{type(error).__name__}: {error}')
        threading.Thread(target=work, daemon=True).start()

    def request_consent(self):
        """Show every research model's terms before Portrait V2 is used. Returns True only on explicit agreement."""
        from .portrait_v2 import models
        lines = '\n'.join(f'• {models.REGISTRY[key].file}\n  {models.REGISTRY[key].license}\n'
                          f'  {models.REGISTRY[key].url.split("/resolve/")[0]}' for key in pv2.required())
        text = tr('人像 V2 是研究功能，使用下列研究模型。這些模型不屬於 Huewright，各有自己的授權條款；'
                  '其中部分只允許個人、非商業的研究或評估用途，修圖使用不一定在允許範圍內。\n\n'
                  '同意後會從下列來源下載模型到你的電腦（不隨安裝包提供）。是否符合條款由你自行判斷並負責；'
                  'Huewright 不保證這些模型適合你的用途。請先閱讀各來源頁面的條款。\n\n{lines}').format(lines=lines)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr('人像 V2（研究）模型授權'))
        box.setText(text)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        box.button(QMessageBox.StandardButton.Yes).setText(tr('我已閱讀，同意並下載'))
        box.button(QMessageBox.StandardButton.No).setText(tr('取消'))
        return box.exec() == QMessageBox.StandardButton.Yes

    def start_download(self):
        """Called right after the user agreed: fetch whatever is still missing."""
        self.refresh()
        self._download()

    def _downloaded(self, error):
        self.downloading = None
        self.download.setEnabled(True)
        if error:
            set_text(self.models, tr('模型下載失敗：{error}').format(error=error))
        else:
            self.refresh()
            self.editor._queue_preview(1)


def fetch_models(keys, progress=None, cancelled=lambda: False):
    """Download and verify the pinned research weights into the user's data folder. BiRefNet Lite is copied from
    the Studio model library when it is installed there (same pinned file), so it is not downloaded twice."""
    from hashlib import sha256
    import shutil
    import ssl
    from urllib.request import Request, urlopen
    from .model_store import store
    from .portrait_v2 import models
    from .portrait_v2.studio import research_enabled
    if not research_enabled():
        raise RuntimeError('Portrait V2 research models are not available in this release.')
    folder = models.model_dir()
    folder.mkdir(parents=True, exist_ok=True)
    try:
        import certifi
        context = ssl.create_default_context(cafile=certifi.where())
    except Exception:                       # noqa: BLE001 - the platform's own store; verification stays on
        context = ssl.create_default_context()
    for key in keys:
        model = models.REGISTRY[key]
        target = folder / model.file
        temp = target.with_suffix(target.suffix + '.part')
        if key == 'matte_birefnet':
            manager = store()
            local = manager.model_path('subject') if manager is not None else None
            if local is not None and local.name == model.file and local.stat().st_size == model.size:
                shutil.copyfile(local, temp)
                digest = sha256(temp.read_bytes()).hexdigest()
                if digest == model.sha256:
                    temp.replace(target)
                    continue
                temp.unlink(missing_ok=True)
        digest = sha256()
        with urlopen(Request(model.url, headers={'User-Agent': 'Huewright-Studio'}), timeout=60, context=context) as response, \
                temp.open('wb') as out:
            done = 0
            while True:
                if cancelled():
                    out.close()
                    temp.unlink(missing_ok=True)
                    raise InterruptedError('download cancelled')
                block = response.read(1 << 20)
                if not block:
                    break
                out.write(block)
                digest.update(block)
                done += len(block)
                if progress:
                    progress(model.file, done / model.size)
        if temp.stat().st_size != model.size or digest.hexdigest() != model.sha256:
            temp.unlink(missing_ok=True)
            raise ValueError(f'{model.file}: downloaded file does not match the pinned SHA-256')
        temp.replace(target)
    return folder
