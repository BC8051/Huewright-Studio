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
                '第一次套用要計算一次，之後調整強度只混合結果。' if ready else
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
            raw_denoise.clear_sessions()
            if amount > 0 and self.editor.current is shot:
                self.editor._set_raw_denoise(amount)

        self.editor._job(work, finished, busy=False, progress=progress)

    def _wanted(self):
        shot = self.editor.current
        return shot.raw.ai_denoise if shot is not None else 0.
