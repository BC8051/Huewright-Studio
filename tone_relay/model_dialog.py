"""Local model download, integrity, version switching and benchmark UI."""
from dataclasses import dataclass
from threading import Event
from time import perf_counter
import os

import cv2
import numpy as np

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QProgressBar,
                               QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from .i18n import set_text, tr
from .ai_masks import clear_model_sessions, subject_probability
from .color_gpu import accelerator
from .compute import CPU, LABELS
from .depth import clear_sessions, depth_map
from .lama import SIDE, clear_session as clear_inpaint_session, inpaint_patch
from .model_store import BIREFNET, DownloadPaused, ModelVersion, QUALITY_PROFILES, REGISTRY, physical_memory_mib
from .widgets import label


@dataclass(frozen=True)
class BuiltinModel:
    label: str
    purpose: str
    filename: str
    license: str
    source: str


_BUILTINS = (
    BuiltinModel('PPHumanSeg', '人物遮罩', 'person.onnx', 'Apache-2.0',
                 'https://github.com/opencv/opencv_zoo/tree/main/models/human_segmentation_pphumanseg'),
    BuiltinModel('SkySeg', '天空遮罩', 'skyseg.onnx', 'MIT', 'https://huggingface.co/JianyuanWang/skyseg'),
    BuiltinModel('MediaPipe Selfie', '皮膚、頭髮及衣物遮罩', 'portrait.onnx', 'Apache-2.0',
                 'https://huggingface.co/senty-au/selfie_multiclass_256x256-ONNX'),
    BuiltinModel('MediaPipe Person Detection', '主要人物定位', 'person_detection_mediapipe_2023mar.onnx',
                 'Apache-2.0', 'https://github.com/opencv/opencv_zoo/tree/main/models/person_detection_mediapipe'),
    BuiltinModel('MediaPipe Pose', '人體骨架', 'pose_estimation_mediapipe_2023mar.onnx', 'Apache-2.0',
                 'https://github.com/opencv/opencv_zoo/tree/main/models/pose_estimation_mediapipe'),
    BuiltinModel('MediaPipe Face Mesh V2', '眼睛與唇部輪廓', 'face_mesh_v2.onnx', 'Apache-2.0',
                 'https://developers.google.com/edge/mediapipe/solutions/vision/face_landmarker'),
    BuiltinModel('YuNet', '人臉偵測', 'face.onnx', 'MIT',
                 'https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet'),
    BuiltinModel('FFDNet', '色彩與亮度降噪', 'ffdnet_color.onnx', 'MIT', 'https://huggingface.co/deepinv/FFDNet'),
)
_PURPOSE = {'depth': 'AI 打光、深度遮罩', 'subject': '主體與背景遮罩', 'inpaint': '背景修復、去雜毛'}


class ModelDialog(QDialog):
    def __init__(self, parent, store, image):
        super().__init__(parent)
        self.store = store
        self.image = image
        self.cancel = Event()
        self.operation = False
        self.setWindowTitle('模型庫')
        self.resize(790, 625)
        box = QVBoxLayout(self)
        profiles = QHBoxLayout()
        profiles.addWidget(label('模型品質', 'Meta'))
        self.profile = QComboBox()
        self.profile.setAccessibleName(tr('模型品質'))
        for mode, (name, *_) in QUALITY_PROFILES.items():
            self.profile.addItem(name, mode)
        self.profile.activated.connect(self._profile_changed)
        profiles.addWidget(self.profile)
        profiles.addStretch()
        box.addLayout(profiles)
        self.choice = QTreeWidget()
        self.choice.setObjectName('ModelLibraryList')
        self.choice.setRootIsDecorated(False)
        self.choice.setUniformRowHeights(True)
        self.choice.setHeaderLabels([tr(header) for header in ('模型', '用途', '狀態')])
        self.choice.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.choice.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.choice.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.items = {}
        for model in (*REGISTRY, *_BUILTINS):
            purpose = _PURPOSE[model.family] if isinstance(model, ModelVersion) else model.purpose
            row = QTreeWidgetItem((tr(model.label), tr(purpose), ''))
            row.setData(0, Qt.ItemDataRole.UserRole, model)
            self.choice.addTopLevelItem(row)
            self.items[model] = row
        self.choice.setCurrentItem(self.choice.topLevelItem(0))
        box.addWidget(self.choice, 1)
        self.info = label('', 'Meta', True)
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(self.info)
        try:
            import onnxruntime as ort
            providers = ', '.join(LABELS.get(code, code) for code in ort.get_available_providers())
        except ImportError:
            providers = 'ONNX Runtime 未安裝'
        ram = physical_memory_mib()
        ram_label = f'{ram / 1024:.1f} GiB' if ram else tr('未知')
        box.addWidget(label(f'CPU {os.cpu_count() or "?"} · RAM {ram_label}', 'Meta'))
        box.addWidget(label(f'{tr("ONNX Runtime 可用後端")} · {providers}', 'Meta', True))
        box.addWidget(label('內附與已安裝的模型可離線使用。', 'Meta'))
        first, second = QHBoxLayout(), QHBoxLayout()
        self.download = self._button(first, '下載／續傳', lambda: self._install())
        self.import_model = self._button(first, '從資料夾匯入…', self._import)
        self.activate = self._button(first, '啟用此版', lambda: self._mutate('已啟用', self.store.activate))
        self.rollback = self._button(second, '回滾', self._rollback)
        self.remove_model = self._button(second, '移除本機版', lambda: self._mutate('已移除', self.store.remove))
        self.bundled = self._button(second, '回復預設模型',
                                    lambda: self._mutate('已回復預設模型', lambda model: self.store.deactivate(model.family)))
        self.bench = self._button(second, '測試目前照片', self._bench)
        box.addLayout(first)
        box.addLayout(second)
        self.bar = QProgressBar()
        self.bar.hide()
        box.addWidget(self.bar)
        self.status = label('', 'Meta', True)
        box.addWidget(self.status)
        bottom = QHBoxLayout()
        self.pause = self._button(bottom, '暫停下載', self.cancel.set)
        self.pause.setEnabled(False)
        bottom.addStretch()
        self._button(bottom, '關閉', self.reject)
        box.addLayout(bottom)
        self.choice.currentItemChanged.connect(self._sync)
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
            set_text(self.status, '等待本次工作安全停止…')
        else:
            super().reject()

    def _selected(self):
        return self.choice.currentItem().data(0, Qt.ItemDataRole.UserRole)

    def _sync(self, *_):
        active = {family: self.store.active(family) for family in _PURPOSE}
        present = {}
        self.profile.setCurrentIndex(self.profile.findData(self.store.quality_profile()))
        for item, row in self.items.items():
            if isinstance(item, ModelVersion):
                local = self.store.installed(item)
                bundled = self.store.bundled_directory(item) is not None
                present[item] = local, bundled
                origin = '已安裝' if local else '內附版' if bundled else '未安裝'
                state = tr(origin)
                if active[item.family] is item:
                    state += ' · ' + tr('使用中' if self.store.model_fits(item) else '已選用 · 記憶體不足')
            else:
                path = self.store.assets / item.filename
                state = tr('內附版' if path.is_file() else '缺少檔案')
            row.setText(2, state)

        item = self._selected()
        managed = isinstance(item, ModelVersion)
        local, bundled = present.get(item, (False, False))
        if managed:
            backend = tr('依模型與已安裝後端自動選擇') if item is BIREFNET or item.family == 'depth' else LABELS[CPU]
            details = [f'{item.version} · {item.size / 2**20:.1f} MiB · {item.license}',
                       f'{tr("模型 RAM 預算")} · {item.memory_mib} MiB · {backend}',
                       item.source]
            if item.paper:
                details.append(item.paper)
            measured = self.store.last_benchmark(item)
            if measured:
                details.append(f'{tr("最近一次測試")} · {measured["provider"]} · '
                               f'{measured["width"]} × {measured["height"]} · '
                               f'{measured["first_seconds"]:.2f} s / {measured["repeat_seconds"]:.2f} s')
            set_text(self.info, '\n'.join(details))
        else:
            path = self.store.assets / item.filename
            size = f'{path.stat().st_size / 2**20:.1f} MiB · ' if path.is_file() else ''
            set_text(self.info, f'{item.filename} · {size}{item.license}\n{item.source}')

        idle = not self.operation
        self.choice.setEnabled(idle)
        self.profile.setEnabled(idle)
        self.download.setEnabled(idle and managed and not (bundled or local) and all(f.url for f in item.files))
        self.import_model.setEnabled(idle and managed)
        self.activate.setEnabled(idle and managed and (local or bundled) and active[item.family] is not item)
        self.remove_model.setEnabled(idle and local)
        self.rollback.setEnabled(idle and managed and self.store.can_rollback(item.family))
        self.bundled.setEnabled(idle and managed and active[item.family] is not self.store.default(item.family))
        self.bench.setEnabled(idle and managed and active[item.family] is item
                              and self.store.model_fits(item) and self.image is not None)

    @staticmethod
    def _release_cache():
        clear_sessions()
        clear_model_sessions()
        clear_inpaint_session()

    def _run(self, work, *, pause=False):
        self.operation = True
        self.cancel.clear()
        self.pause.setEnabled(pause)
        self.bar.setRange(0, 0)
        self.bar.show()
        set_text(self.status, '處理中…')
        self._sync()

        def update(event):
            done, total = event
            self.bar.setRange(0, total)
            self.bar.setValue(done)
            set_text(self.status, f'已驗收或下載 {done / 2**20:.1f} / {total / 2**20:.1f} MiB')

        def completed(result, error):
            self.operation = False
            self.pause.setEnabled(False)
            self.bar.hide()
            set_text(self.status, error or result)
            self._sync()

        self.parent()._job(work, completed, busy=False, progress=update)

    def _install(self, folder=None):
        model = self._selected()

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
        folder = QFileDialog.getExistingDirectory(self, tr('選擇包含完整 ONNX 模型檔案的資料夾'))
        if folder:
            self._install(folder)

    def _mutate(self, title, action):
        model = self._selected()

        def work(_):
            self._release_cache()
            action(model)
            return f'{title} · {model.label}'

        self._run(work)

    def _rollback(self):
        self._mutate('已回滾', lambda model: self.store.rollback(model.family))

    def _profile_changed(self, *_):
        mode = self.profile.currentData()

        def work(_):
            self.store.set_quality_profile(mode)
            self._release_cache()
            return f'{tr("模型品質")} · {QUALITY_PROFILES[mode][0]}'

        self._run(work)

    def _bench(self):
        model = self._selected()
        gpu = accelerator.enabled
        if model.family == 'inpaint':
            path = self.store.location(model) / model.files[0].name

            def infer():
                image = cv2.resize(self.image, (SIDE, SIDE), interpolation=cv2.INTER_AREA)
                mask = np.zeros((SIDE, SIDE), np.uint8)
                mask[SIDE//2 - 24:SIDE//2 + 24, SIDE//2 - 24:SIDE//2 + 24] = 1
                output = inpaint_patch(image, mask, required_model=path)
                if output is None:
                    raise RuntimeError('LaMa 無法完成推論')
                return output, LABELS[CPU]
        elif model.family == 'subject':
            selection = model, self.store.location(model) / model.files[0].name

            def infer():
                result, provider, _ = subject_probability(self.image, gpu=gpu, strict=True, selection=selection)
                return result, provider
        else:
            def infer():
                return depth_map(self.image, gpu=gpu)

        def work(_):
            self._release_cache()
            begin = perf_counter()
            _, first_provider = infer()
            first = perf_counter() - begin
            if self.cancel.is_set():
                return tr('測試已停止')
            begin = perf_counter()
            result, provider = infer()
            repeat = perf_counter() - begin
            if self.cancel.is_set():
                return tr('測試已停止')
            if provider != first_provider:
                provider = f'{first_provider} → {provider}'
            self.store.record_benchmark(model, provider, result.shape, first, repeat)
            return (f'{provider} · {result.shape[1]} × {result.shape[0]}\n'
                    f'{tr("首次")} {first:.2f} s · {tr("再次")} {repeat:.2f} s')

        self._run(work)
