"""The colour space of an export and the smoothing of its gradients (3.2), as every export window offers them."""
from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QVBoxLayout, QWidget

from . import colour_spaces
from .i18n import set_tooltip
from .widgets import label

TITLES = {'srgb': 'sRGB', 'p3': 'Display P3', 'adobe': 'Adobe RGB'}
# Said beside the choice, not in a tip: who picks a wider space expects more colour, and there is none (`colour_spaces`).
SAME_COLOURS = '顏色和 sRGB 的檔案相同，不會更多或更鮮豔。只有印刷廠或流程指定這個色彩空間時才需要。'
SMOOTH = '漸層平滑（JPG 品質 95 以上）'
SMOOTH_TIP = ('加入很細的雜點，避免天空這類漸層出現一條一條的色帶，檔案約大 1～3%。品質低於 95 時雜點會被壓縮掉，沒有效果；'
              'WebP 要 100% 才有效。TIFF、PNG、PSD 是 16 位元，不需要。')


class OutputSpace(QWidget):
    """The choice, with the sentence below it as soon as it is not sRGB."""
    changed = Signal()

    def __init__(self, space=colour_spaces.USUAL):
        super().__init__()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        self.choice = QComboBox()
        self.choice.setAccessibleName('色彩空間')
        for key, title in TITLES.items():
            self.choice.addItem(title, key)
        self.note = label(SAME_COLOURS, 'Meta', True)
        box.addWidget(self.choice)
        box.addWidget(self.note)
        self.choice.currentIndexChanged.connect(self._sync)
        self.choice.setCurrentIndex(max(0, self.choice.findData(space)))
        with QSignalBlocker(self):
            self._sync()

    def space(self):
        return self.choice.currentData()

    def _sync(self, *_):
        self.note.setVisible(self.space() != colour_spaces.USUAL)
        self.changed.emit()


def smooth_box(on=False):
    box = QCheckBox(SMOOTH)
    box.setChecked(bool(on))
    set_tooltip(box, SMOOTH_TIP)
    return box
