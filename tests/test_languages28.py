"""Studio 2.8: the window has no Traditional Chinese left when another language is chosen (owner 2026-12-24: all three
languages, everywhere). The names of the pages, the sections and the tools are what a user meets first."""
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QAbstractButton, QApplication, QCheckBox, QComboBox, QLabel, QWidget

from tone_relay import i18n
from tone_relay.desktop import MainWindow

HAN = re.compile('[\u3400-\u9fff]')
LANGUAGE_NAMES = {'繁體中文', '简体中文'}


class Languages(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.window = MainWindow(settings=QSettings(str(Path(folder.name) / 'a.ini'), QSettings.Format.IniFormat),
                                 data_dir=Path(folder.name))
        self.addCleanup(self.window.close)

    def shown(self):
        texts = set()
        for item in self.window.findChildren(QWidget):
            if isinstance(item, (QAbstractButton, QLabel)):
                texts.add(item.text())
            if isinstance(item, QCheckBox):
                texts.add(item.toolTip())
            if isinstance(item, QComboBox):
                texts.update(item.itemText(n) for n in range(item.count()))
        return texts - LANGUAGE_NAMES

    def test_no_chinese_is_left_in_english(self):
        self.window._select_language('en')
        self.assertEqual(sorted(t for t in self.shown() if HAN.search(t)), [])

    def test_sections_are_named_in_every_language_and_after_a_click(self):
        folds = self.window.fine_folds
        for language, names in (('en', ('Light', 'Effects')), ('zh-Hans', ('亮度', '效果')), ('zh-Hant', ('亮度', '效果'))):
            self.window._select_language(language)
            for key, name in zip(('light', 'effects'), names):
                for _ in range(2):
                    folds[key].set_expanded(not folds[key].expanded)
                    self.assertEqual(folds[key].header.text()[3:], name)
