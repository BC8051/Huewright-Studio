"""Studio 2.5: the crop tool's controls and the window's side of it (the geometry is in crop.py)."""
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QPushButton

from .crop import ASPECTS, FULL, to_ratio, valid
from .i18n import localize
from .widgets import label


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


class CropCommands:
    """The window's side of the crop tool, for MainWindow (mixed into it)."""

    crop_bar = None

    def _crop_ratio(self):
        """The ratio the tool holds, as width over height in fractions of the frame; None for a free crop."""
        value = self.crop_bar.aspect.currentData()
        size = self.canvas.native_size
        if value is None or size.isEmpty():
            return None
        return 1. if value == 'original' else value * size.height() / size.width()

    def _toggle_crop(self):
        """C: open the crop tool on the current photo, or finish it."""
        if self.canvas.crop_edit is not None:
            return self._finish_crop(True)
        shot = self.current
        if shot is None or shot.photo is None or self.gallery_open or self.batch_job is not None or self.export_job is not None:
            return
        self._cancel_grade_tool()                # a sampler or a mask about to be drawn gives way to the crop
        if self.crop_bar is None:
            bar = self.crop_bar = CropBar(self.canvas)
            bar.aspect.setCurrentIndex(_stored_aspect(self.settings.value('crop/aspect', 'original')))
            bar.aspect.currentIndexChanged.connect(self._crop_aspect_chosen)
            bar.reset.clicked.connect(lambda: self.canvas.edit_crop(FULL if self._crop_ratio() is None
                                                                    else to_ratio(FULL, self._crop_ratio())))
            bar.cancel.clicked.connect(lambda: self._finish_crop(False))
            bar.done.clicked.connect(lambda: self._finish_crop(True))
            self.crop_keys = [QShortcut(QKeySequence(key), self, activated=lambda done=done: self._finish_crop(done))
                              for key, done in (('Return', True), ('Enter', True), ('Escape', False))]
        for shortcut in self.crop_keys:
            shortcut.setEnabled(True)
        self.canvas.begin_crop(shot.crop, self._crop_ratio())
        localize(self.crop_bar)
        self.crop_bar.place()
        self.crop_bar.show()
        self.crop_bar.raise_()

    def _crop_aspect_chosen(self, _index):
        value = self.crop_bar.aspect.currentData()
        self.settings.setValue('crop/aspect', 'free' if value is None else str(value))
        if self.canvas.crop_edit is not None:
            ratio = self._crop_ratio()
            self.canvas.crop_ratio = ratio
            if ratio is not None:
                self.canvas.edit_crop(to_ratio(self.canvas.crop_edit, ratio))

    def _commit_crop(self):
        """Keep the crop being made and close the tool (before another tool, another photo, an export, undo)."""
        if self.canvas.crop_edit is not None:
            self._finish_crop(any(shot is self.current for shot in self.photos))

    def _finish_crop(self, keep):
        if self.canvas.crop_edit is None:
            return
        chosen = valid(self.canvas.end_crop())
        self.crop_bar.hide()
        for shortcut in self.crop_keys:
            shortcut.setEnabled(False)
        shot = self.current
        if keep and shot is not None and chosen != shot.crop:
            self._change_photo('裁切', crop=chosen)
        self._sync_crop()

    def _sync_crop(self):
        """The canvas shows the current photo's crop (called whenever the window brings its controls up to date)."""
        shot = self.current
        if self.canvas.crop_edit is None:
            self.canvas.set_crop(shot.crop if shot is not None else FULL)
