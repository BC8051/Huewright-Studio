"""Local model download, integrity, version switching and benchmark UI."""
from dataclasses import dataclass
from hashlib import file_digest
from threading import Event
from time import perf_counter
import os

import cv2
import numpy as np

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLineEdit,
                               QPlainTextEdit, QProgressBar,
                               QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from . import file_dialogs, i18n
from .builtin_models import FILES
from .i18n import set_text, tr
from .ai_masks import clear_model_sessions, subject_probability
from .color_gpu import accelerator
from .compute import CPU, LABELS
from .depth import clear_sessions, depth_map
from .lama import SIDE, clear_session as clear_inpaint_session, inpaint_patch
from . import raw_denoise
from .raw_denoise_ui import ask_consent
from .model_store import BIREFNET, DownloadPaused, ModelVersion, QUALITY_PROFILES, REGISTRY, physical_memory_mib
from .widgets import label


@dataclass(frozen=True)
class BuiltinModel:
    label: str
    purpose: str
    filename: str
    license: str
    source: str

    @property
    def family(self):
        return 'people' if self.filename.startswith(('person_detection_', 'pose_estimation_')) else 'builtin'

    @property
    def version(self):
        return 'pose-instance-2023mar-v1' if self.family == 'people' else FILES[self.filename]['sha256'][:12]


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
_PURPOSE = {'depth': '深度遮罩', 'subject': '主體與背景遮罩', 'scene': '人物、天空、建築、植物、水面等遮罩', 'inpaint': '背景修復、去雜毛',
            'portrait_alpha': '人像去背與半透明邊緣', 'raw_denoise': 'RAW 降噪（保留細節）', 'object': '物件選取（筆刷或框選）'}


def _t(hant, hans, english):
    return {'en': english, 'zh-Hans': hans}.get(i18n._language, hant)


def _categories():
    return (
        ('', _t('全部用途', '全部用途', 'All tasks')),
        ('people', _t('人物偵測', '人物检测', 'People detection')),
        ('instances', _t('人物實例分割', '人物实例分割', 'Person instances')),
        ('subject', _t('主體分割', '主体分割', 'Subject segmentation')),
        ('scene', _t('場景分割', '场景分割', 'Scene segmentation')),
        ('depth', _t('深度分析', '深度分析', 'Depth')),
        ('inpaint', _t('背景修復與物件移除', '背景修复与物件移除', 'Repair & removal')),
        ('portrait', _t('人像與髮絲', '人像与发丝', 'Portrait & hair')),
        ('portrait_alpha', _t('人像透明度遮罩', '人像透明度蒙版', 'Portrait alpha matting')),
        ('object', _t('物件選取', '物件选取', 'Object selection')),
        ('other', _t('天空與降噪', '天空与降噪', 'Sky & denoising')),
    )


def _groups(item):
    if isinstance(item, ModelVersion):
        return ('other',) if item.family == 'raw_denoise' else (item.family,)
    if item.family == 'people':
        return ('people', 'instances', 'portrait')
    if item.filename == 'face.onnx':
        return ('people', 'portrait')
    if item.filename in ('skyseg.onnx', 'ffdnet_color.onnx'):
        return ('other',)
    return ('portrait',)


def _artifacts(item):
    if isinstance(item, ModelVersion):
        return [(part.name, part.size, part.sha256) for part in item.files]
    record = FILES[item.filename]
    return [(item.filename, record['size'], record['sha256'])]


def _validate(folder, item):
    for name, size, digest in _artifacts(item):
        if folder is None or (folder / name).stat().st_size != size:
            raise ValueError(f'SHA-256 ✗ · {name}')
        with (folder / name).open('rb') as stream:
            if file_digest(stream, 'sha256').hexdigest() != digest:
                raise ValueError(f'SHA-256 ✗ · {name}')
    return f'SHA-256 ✓ · {tr(item.label)}'


class ModelDialog(QDialog):
    def __init__(self, parent, store, image):
        super().__init__(parent)
        self.store = store
        self.image = image
        self.cancel = Event()
        self.operation = False
        self.setWindowTitle('模型庫')
        self.resize(840, 670)
        box = QVBoxLayout(self)
        profiles = QHBoxLayout()
        profiles.addWidget(label('模型品質', 'Meta'))
        self.profile = QComboBox()
        self.profile.setAccessibleName(tr('模型品質'))
        for mode, (name, *_) in QUALITY_PROFILES.items():
            self.profile.addItem(name, mode)
        self.profile.setToolTip(_t('建議先試 Balanced。記憶體不足時選 Lite。手動選定的版本會優先使用。',
                                   '建议先试 Balanced。内存不足时选 Lite。手动选定的版本会优先使用。',
                                   'Start with Balanced or choose Lite if memory is low. Your manual choices take priority.'))
        self.profile.activated.connect(self._profile_changed)
        profiles.addWidget(self.profile)
        profiles.addStretch()
        self.category = QComboBox()
        for key, title in _categories():
            self.category.addItem(title, key)
        self.category.setAccessibleName(_t('依用途篩選', '按用途筛选', 'Filter by task'))
        self.query = QLineEdit()
        self.query.setPlaceholderText(_t('搜尋模型、用途或授權', '搜索模型、用途或授权', 'Search models, tasks or licenses'))
        self.query.setAccessibleName(self.query.placeholderText())
        self.query.setClearButtonEnabled(True)
        profiles.addWidget(self.category)
        profiles.addWidget(self.query, 2)
        box.addLayout(profiles)
        self.choice = QTreeWidget()
        self.choice.setObjectName('ModelLibraryList')
        self.choice.setRootIsDecorated(False)
        self.choice.setAlternatingRowColors(True)
        self.choice.setStyleSheet("""
            QTreeWidget {background:#191b1d; alternate-background-color:#1e2022;
                         border:1px solid #393d42; border-radius:6px;}
            QTreeWidget::item {padding:4px;}
            QTreeWidget::item:selected {background:#42372b; color:#f5cc9c;}
            QHeaderView::section {background:#292c2f; padding:5px; border:0; color:#d4d5d5;}
        """)
        self.choice.setUniformRowHeights(True)
        self.choice.setHeaderLabels([tr(header) for header in ('模型', '用途', '狀態')])
        self.choice.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.choice.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.choice.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.items = {}
        for model in (*REGISTRY, *_BUILTINS):
            purpose = _PURPOSE[model.family] if isinstance(model, ModelVersion) else model.purpose
            if 'instances' in _groups(model):
                purpose = (_t('多人物定位', '多人物定位', 'People detection') if 'Detection' in model.label else
                           _t('骨架與個別人物遮罩', '骨架与独立人物蒙版', 'Pose & instance masks'))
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
        self.status.setMinimumHeight(2 * self.status.fontMetrics().lineSpacing() + 2)
        box.addWidget(self.status)
        bottom = QHBoxLayout()
        self.details = self._button(bottom, _t('模型詳情', '模型详情', 'Details'), self._details)
        self.verify = self._button(bottom, _t('驗證檔案', '验证文件', 'Verify files'), self._verify)
        self.pause = self._button(bottom, '暫停下載', self.cancel.set)
        self.pause.setEnabled(False)
        bottom.addStretch()
        self._button(bottom, '關閉', self.reject)
        box.addLayout(bottom)
        self.category.currentIndexChanged.connect(self._filter)
        self.query.textChanged.connect(self._filter)
        self.choice.itemDoubleClicked.connect(lambda *_: self._details())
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

    def _filter(self, *_):
        key = self.category.currentData()
        search = self.query.text().strip().casefold()
        visible = []
        for item, row in self.items.items():
            caption = ' '.join([row.text(0), row.text(1), item.license, *[a[0] for a in _artifacts(item)]])
            match = (not key or key in _groups(item)) and search in caption.casefold()
            row.setHidden(not match)
            if match:
                visible.append(row)
        if self.choice.currentItem() not in visible:
            self.choice.setCurrentItem(visible[0] if visible else None)
        self._sync()

    def _selected(self):
        row = self.choice.currentItem()
        return row.data(0, Qt.ItemDataRole.UserRole) if row is not None and not row.isHidden() else None

    def _verify(self):
        item = self._selected()
        def work(_):
            folder = self.store.location(item) if isinstance(item, ModelVersion) else self.store.assets
            return _validate(folder, item)
        self._run(work)

    def _details(self):
        item = self._selected()
        if not item:
            return
        contents = [self.choice.currentItem().text(1), self.info.text()]
        if 'instances' in _groups(item):
            contents.extend(['OpenCV DNN · CPU · 2023-03', 'https://arxiv.org/abs/2006.10204',
                             _t('偵測後逐人建立遮罩。請逐一檢查遠景與重疊人物。',
                                '检测后逐人建立蒙版。请逐一检查远景与重叠人物。',
                                'Each detection gets a separate pose mask. Review small and overlapping people.')])
        for name, size, digest in _artifacts(item):
            contents.extend(['', f'{name} · {size:,} B', 'SHA-256  ' + digest])
        contents.extend(['', _t('未量測的記憶體需求與硬體效能不作保證。商用與重發請查閱原始授權及 LICENSES.md。',
                                '未测量的内存需求与硬件性能不作保证。商用与重发请查阅原始授权及 LICENSES.md。',
                                'Unmeasured memory requirements and performance are unknown. Check the upstream terms and LICENSES.md before redistribution or commercial use.')])
        dialog = QDialog(self)
        dialog.setWindowTitle(tr(item.label))
        box = QVBoxLayout(dialog)
        view = QPlainTextEdit(dialog)
        view.setReadOnly(True)
        view.setPlainText('\n'.join(contents))
        box.addWidget(view)
        close = QPushButton(tr('關閉'))
        close.clicked.connect(dialog.accept)
        box.addWidget(close)
        dialog.resize(645, 380)
        dialog.exec()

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
        self.category.setEnabled(not self.operation)
        self.query.setEnabled(not self.operation)
        self.details.setEnabled(item is not None and not self.operation)
        if item is None:
            set_text(self.info, _t('找不到相符的模型。試著清除搜尋或切換用途。',
                                   '找不到对应的模型。试着清除搜索或切换用途。',
                                   'No matches. Clear the search or choose another task.'))
            for button in (self.verify, self.download, self.import_model, self.activate, self.rollback,
                           self.bench, self.bundled, self.remove_model):
                button.setEnabled(False)
            return
        managed = isinstance(item, ModelVersion)
        local, bundled = present.get(item, (False, False))
        if managed:
            backend = tr('依模型與已安裝後端自動選擇') if item is BIREFNET or item.family in ('depth', 'raw_denoise') else LABELS[CPU]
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
            details = [f'{item.filename} · {size}{item.license}', item.source]
            if item.family == 'people':
                details.append(_t('測試包含多人物偵測與個別分割。', '测试包含多人物检测与独立分割。',
                                  'Benchmark includes detection and per-person segmentation.'))
                measured = self.store.last_benchmark(item)
                if measured:
                    details.append(f'{tr("最近一次測試")} · {measured["provider"]} · '
                                   f'{measured["width"]} × {measured["height"]} · '
                                   f'{measured["first_seconds"]:.2f} s / {measured["repeat_seconds"]:.2f} s')
            set_text(self.info, '\n'.join(details))

        idle = not self.operation
        self.verify.setEnabled(idle and ((local or bundled) if managed else path.is_file()))
        self.choice.setEnabled(idle)
        self.profile.setEnabled(idle)
        self.download.setEnabled(idle and managed and not (bundled or local) and all(f.url for f in item.files))
        self.import_model.setEnabled(idle and managed)
        self.activate.setEnabled(idle and managed and (local or bundled) and active[item.family] is not item)
        self.remove_model.setEnabled(idle and local)
        self.rollback.setEnabled(idle and managed and self.store.can_rollback(item.family))
        self.bundled.setEnabled(idle and managed and active[item.family] is not self.store.default(item.family))
        runnable = (active[item.family] is item and self.store.model_fits(item) if managed else
                    item.family == 'people' and all((self.store.assets / entry.filename).is_file()
                                                   for entry in _BUILTINS if entry.family == 'people'))
        self.bench.setEnabled(idle and runnable and item.family != 'raw_denoise' and self.image is not None)

    @staticmethod
    def _release_cache():
        clear_sessions()
        clear_model_sessions()
        clear_inpaint_session()
        raw_denoise.clear_sessions()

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
        if model.consent and folder is None and not ask_consent(self, model):
            return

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
        folder = file_dialogs.getExistingDirectory(self, tr('選擇包含完整 ONNX 模型檔案的資料夾'))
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
        if model.family == 'people':
            from .people import detect_people
            def infer():
                image = self.image
                height, width = image.shape[:2]
                factor = min(1., 1320 / max(height, width))
                if factor < 1.:
                    image = cv2.resize(image, (max(1, round(width*factor)), max(1, round(height*factor))),
                                       interpolation=cv2.INTER_AREA)
                if min(image.shape[:2]) < 48:
                    raise ValueError(_t('照片太小，無法測試。', '照片太小，无法测试。', 'Photo too small for a benchmark.'))
                detect_people(image, cancelled=self.cancel.is_set)
                return image, 'OpenCV DNN · CPU'
        elif model.family == 'inpaint':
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
        elif model.family == 'scene':
            from .scene import analyze
            weights = self.store.location(model) / model.files[0].name

            def infer():
                return analyze(self.image, weights)[0], LABELS[CPU]
        elif model.family == 'object':
            from . import object_select
            folder = self.store.location(model)
            files = tuple(folder / file.name for file in model.files)

            def infer():
                object_select.clear_session()
                embedding, size = object_select.embed(self.image, files)
                return object_select.select(embedding, size, object_select.box_kind((.25, .25), (.75, .75)),
                                            self.image.shape[:2], files), LABELS[CPU]
        elif model.family == 'portrait_alpha':
            from .portrait_matte import portrait_alpha

            def infer():
                return portrait_alpha(self.image)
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
