"""The Detail panel's part of the AI RAW noise reduction: the model's terms, its download, and what it is doing."""
from threading import Event

from PySide6.QtWidgets import QHBoxLayout, QMessageBox, QPushButton, QVBoxLayout, QWidget

from . import raw_denoise
from .i18n import set_text, tr
from .model_store import DownloadPaused, RAWNIND, store
from .widgets import label


def ask_consent(parent, model):
    """Show the terms and the source of a model Huewright does not ship. True only on explicit agreement."""
    size = sum(part.transfer.size for part in model.files) / 1e6
    text = tr('「{name}」不屬於 Huewright，也不隨安裝包提供。\n\n授權：{license}\n模型作者：{source}\n下載來源：{host}\n'
              '下載大小：約 {size:.0f} MB\n\n同意後會從上述來源下載到你的電腦，並核對 SHA-256。模型檔案適用它自己的授權條款；'
              '再散布模型時請遵守該條款。').format(name=tr(model.label), license=model.license, source=model.source,
                                       host=model.files[0].url.split('/releases/')[0], size=size)
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Information)
    box.setWindowTitle(tr('模型授權'))
    box.setText(text)
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    box.button(QMessageBox.StandardButton.Yes).setText(tr('我已閱讀，同意並下載'))
    box.button(QMessageBox.StandardButton.No).setText(tr('取消'))
    return box.exec() == QMessageBox.StandardButton.Yes


FIRST = '第一次套用要計算一次，之後調整強度只混合結果。'
# 2.8: what the picture on screen has of it, said under the slider (owner: 80 and "exactly like the original").
SHOWN = {'pending': '正在套用到畫面：第一次要計算一次，進度顯示在照片下方。',
         'applied': '已套用到畫面。「原圖」與「比較」的原圖側是降噪前的畫面。',
         'failed': '沒有套用到畫面：計算失敗或已取消，請看照片下方的訊息。'}


class RawDenoiseRow(QWidget):
    """Under the slider: a button to get the model while it is missing, and one line on the state."""

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.cancel = None                  # an Event while a download runs
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.button = QPushButton('下載 AI RAW 降噪模型…')
        self.button.clicked.connect(lambda: self.cancel.set() if self.cancel is not None else self.get_model())
        row.addWidget(self.button)
        row.addStretch()
        column.addLayout(row)
        self.note = label('', 'Meta', True)
        column.addWidget(self.note)
        self.refresh()

    def refresh(self, amount=0.):
        """`amount`: what the photo on screen asks for."""
        if self.cancel is not None:
            return
        ready = raw_denoise.available()
        self.button.setVisible(not ready)
        set_text(self.button, '下載 AI RAW 降噪模型…')
        text = ('' if ready and amount <= 0 else
                SHOWN.get(self._shown(), FIRST) if ready else
                '這張照片設定了 AI RAW 降噪，但模型未安裝：預覽沒有套用，也無法匯出原尺寸。' if amount > 0 else
                '需要先下載模型（約 58 MB）。')
        set_text(self.note, text)
        self.note.setVisible(bool(text))

    def get_model(self, amount=0.):
        """Ask, download, and then set the photo that is still on screen to `amount`."""
        if self.cancel is not None or store() is None or not ask_consent(self.editor, RAWNIND):
            self.refresh(self._wanted())
            return
        shot, cancel = self.editor.current, Event()
        self.cancel = cancel
        manager = store()
        set_text(self.button, '取消下載')
        set_text(self.note, '正在下載模型…')
        self.note.show()

        def work(report):
            manager.install(RAWNIND, progress=lambda done, total: report((done, total)),
                            cancelled=lambda: cancel.is_set() or self.editor.closing)
            # Here, on the worker: it waits for the model's lock, which a develop keeps for a whole tile or a
            # whole session start. The interface thread must not wait for that.
            raw_denoise.clear_sessions()

        def progress(event):
            done, total = event
            set_text(self.note, f'{tr("正在下載模型…")} {done / max(total, 1):.0%}')

        def finished(_, error):
            self.cancel = None
            self.refresh(self._wanted())
            if error:
                if not cancel.is_set():
                    set_text(self.note, tr('模型下載失敗：{error}').format(error=error))
                    self.note.show()
                return
            if amount > 0 and self.editor.current is shot:
                self.editor._set_raw_denoise(amount)
            # 2.8: a photo that already asked for it was developed without; now it can have it.
            self.editor._raw_denoise_model_arrived()

        self.editor._job(work, finished, busy=False, progress=progress)

    def _wanted(self):
        shot = self.editor.current
        return shot.raw.ai_denoise if shot is not None else 0.

    def _shown(self):
        """What the photo on screen has of the noise reduction its settings ask for: 'applied', 'pending' (being
        developed, or developed without the model and waiting to be developed again), 'failed', or None."""
        editor = self.editor
        shot = editor.current
        photo, decoded = getattr(shot, 'photo', None), getattr(shot, 'decoded_options', None)
        if photo is None or decoded is None:
            return None
        if decoded != (shot.raw, shot.negative) or getattr(photo, 'ai_missing', False):
            return 'failed' if editor.preview_failed else 'pending'
        return 'applied'
