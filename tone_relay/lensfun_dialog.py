"""Choosing a lens of the Lensfun database by hand (鏡頭校正 › 資料來源 › 從 Lensfun 選鏡頭)."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

from .i18n import localize, set_text, tr
from .lens_curves import plain
from .widgets import label


class LensfunDialog(QDialog):
    """`lenses`, `found`, `written`: as `lens_sources.for_choice` gives them."""

    def __init__(self, parent, lenses, found, written):
        super().__init__(parent)
        self.setWindowTitle('從 Lensfun 選鏡頭')
        self.resize(520, 560)
        layout = QVBoxLayout(self)
        self.written = label('', 'Meta', True)
        set_text(self.written, tr('照片裡寫的鏡頭：{name}').format(name=written) if written else '照片裡沒有寫鏡頭名稱。')
        layout.addWidget(self.written)
        self.search = QLineEdit()
        self.search.setPlaceholderText('搜尋鏡頭，例如 35 1.4')
        self.search.setClearButtonEnabled(True)
        layout.addWidget(self.search)
        self.all_mounts = QCheckBox('也顯示其他接環的鏡頭')
        fitting = any(fits for _, _, fits in lenses)
        self.all_mounts.setChecked(not fitting)
        self.all_mounts.setEnabled(fitting)
        layout.addWidget(self.all_mounts)
        self.list = QListWidget()
        for key, title, fits in lenses:
            item = QListWidgetItem(title)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setData(Qt.ItemDataRole.UserRole + 1, fits)
            item.setData(Qt.ItemDataRole.UserRole + 2, plain(title))
            self.list.addItem(item)
            if key == found:
                self.list.setCurrentItem(item)
        layout.addWidget(self.list, 1)
        layout.addWidget(label('這些數值是別人用自己的鏡頭量的，沒有和你相機的 JPEG 比對過。'
                               '資料來自 Lensfun（lensfun.github.io），授權 CC BY-SA 3.0。', 'Meta', True))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText('使用這支鏡頭')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.search.textChanged.connect(self._filter)
        self.all_mounts.toggled.connect(self._filter)
        self.list.currentItemChanged.connect(lambda *_: self._ready())
        self.list.itemDoubleClicked.connect(lambda _: self.accept())
        localize(self)
        self._filter()
        self.search.setFocus()

    def _filter(self, *_):
        words = [plain(word) for word in self.search.text().split()]
        for row in range(self.list.count()):
            item = self.list.item(row)
            name = item.data(Qt.ItemDataRole.UserRole + 2)
            item.setHidden(not ((item.data(Qt.ItemDataRole.UserRole + 1) or self.all_mounts.isChecked()) and all(word in name for word in words)))
        current = self.list.currentItem()
        if current is None or current.isHidden():
            shown = [self.list.item(row) for row in range(self.list.count()) if not self.list.item(row).isHidden()]
            self.list.setCurrentItem(shown[0] if words and shown else None)
        else:
            self.list.scrollToItem(current)
        self._ready()

    def _ready(self):
        self.ok.setEnabled(bool(self.chosen()))

    def chosen(self):
        """The key of the chosen lens, or ''."""
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None and not item.isHidden() else ''
