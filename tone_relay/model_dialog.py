"""Local model download, integrity, version switching and benchmark UI."""
from threading import Event
from time import perf_counter
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QProgressBar,
                               QPushButton, QVBoxLayout)

from .ai_masks import clear_model_sessions
from .color_gpu import accelerator
from .compute import LABELS
from .depth import clear_sessions, depth_map
from .model_store import DownloadPaused, REGISTRY
from .widgets import label


class ModelDialog(QDialog):
    def __init__(self, parent, store, image):
        super().__init__(parent)
        self.store = store
        self.image = image
        self.cancel = Event()
        self.operation = False
        self.setWindowTitle('本機 AI 模型中心')
        self.resize(670, 380)
        box = QVBoxLayout(self)
        self.choice = QComboBox()
        for model in REGISTRY:
            self.choice.addItem(model.label, model)
        box.addWidget(self.choice)
        self.info = label('', 'Meta', True)
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(self.info)
        try:
            import onnxruntime as ort
            providers = ', '.join(LABELS.get(code, code) for code in ort.get_available_providers())
        except ImportError:
            providers = 'ONNX Runtime 未安裝'
        box.addWidget(label(f'CPU 邏輯核心 {os.cpu_count() or "未知"} · 可嘗試的推論後端 {providers}', 'Meta', True))
        box.addWidget(label('下載完成後可離線使用。', 'Meta'))
        first, second = QHBoxLayout(), QHBoxLayout()
        self.download = self._button(first, '下載／續傳', lambda: self._install())
        self.import_model = self._button(first, '從資料夾匯入…', self._import)
        self.activate = self._button(first, '啟用此版', lambda: self._mutate('已啟用', self.store.activate))
        self.rollback = self._button(second, '回滾', self._rollback)
        self.remove_model = self._button(second, '移除本機版', lambda: self._mutate('已移除', self.store.remove))
        self.bench = self._button(second, '測試目前照片', self._bench)
        box.addLayout(first)
        box.addLayout(second)
        self.bar = QProgressBar()
        self.bar.hide()
        box.addWidget(self.bar)
        self.status = label('', 'Meta', True)
        box.addWidget(self.status)
        box.addStretch()
        bottom = QHBoxLayout()
        self.pause = self._button(bottom, '暫停下載', self.cancel.set)
        self.pause.setEnabled(False)
        bottom.addStretch()
        self._button(bottom, '關閉', self.reject)
        box.addLayout(bottom)
        self.choice.currentIndexChanged.connect(self._sync)
        self._sync()

    @staticmethod
    def _button(layout, title, callback):
        widget = QPushButton(title)
        widget.clicked.connect(callback)
        layout.addWidget(widget)
        return widget

    def reject(self):
        if self.operation:
            self.cancel.set()
            self.status.setText('等待本次工作安全停止…')
        else:
            super().reject()

    def _sync(self):
        item = self.choice.currentData()
        active = self.store.active(item.family)
        installed = self.store.installed(item)
        state = '運作中' if active is item else '已安裝' if installed else '內附版' if item.bundled else '未下載'
        self.info.setText(f'{item.version} · {state} · {item.size / 2**20:.1f} MiB\n'
                          f'{item.license} · RAM 預算約 {item.memory_mib} MiB\n{item.source}')
        self.choice.setEnabled(not self.operation)
        self.download.setEnabled(not self.operation and not installed)
        self.import_model.setEnabled(not self.operation and not installed)
        self.activate.setEnabled(not self.operation and installed and active is not item)
        self.remove_model.setEnabled(not self.operation and installed)
        self.rollback.setEnabled(not self.operation and self.store.can_rollback(item.family))
        self.bench.setEnabled(not self.operation and item.family == 'depth' and active is not None and self.image is not None)

    @staticmethod
    def _release_cache():
        clear_sessions()
        clear_model_sessions()

    def _run(self, work, *, pause=False):
        self.operation = True
        self.cancel.clear()
        self.pause.setEnabled(pause)
        self.bar.setRange(0, 0)
        self.bar.show()
        self.status.setText('處理中…')
        self._sync()

        def update(event):
            done, total = event
            self.bar.setRange(0, total)
            self.bar.setValue(done)
            self.status.setText(f'已驗收或下載 {done / 2**20:.1f} / {total / 2**20:.1f} MiB')

        def completed(result, error):
            self.operation = False
            self.pause.setEnabled(False)
            self.bar.hide()
            self.status.setText(error or result)
            self._sync()

        self.parent()._job(work, completed, busy=False, progress=update)

    def _install(self, folder=None):
        model = self.choice.currentData()

        def work(report):
            try:
                self.store.install(model, source=folder, progress=lambda done, total: report((done, total)),
                                   cancelled=self.cancel.is_set)
            except DownloadPaused:
                return '已暫停。選「下載／續傳」可以繼續。'
            self._release_cache()
            return '所有檔案通過 SHA-256 校驗，已啟用。'

        self._run(work, pause=folder is None)

    def _import(self):
        folder = QFileDialog.getExistingDirectory(self, '選擇包含完整 ONNX 模型檔案的資料夾')
        if folder:
            self._install(folder)

    def _mutate(self, title, action):
        model = self.choice.currentData()

        def work(_):
            self._release_cache()
            action(model)
            return f'{title} · {model.label}'

        self._run(work)

    def _rollback(self):
        self._mutate('已回滾', lambda model: self.store.rollback(model.family))

    def _bench(self):
        def work(_):
            begin = perf_counter()
            _, provider = depth_map(self.image, gpu=accelerator.enabled)
            first = perf_counter() - begin
            begin = perf_counter()
            matte, provider = depth_map(self.image, gpu=accelerator.enabled)
            return (f'{provider} · {matte.shape[1]} × {matte.shape[0]}\n'
                    f'首次 {first:.2f} 秒 · 再次 {perf_counter() - begin:.2f} 秒')

        self._run(work)
