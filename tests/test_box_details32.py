"""3.2: the button for the details of a message box is in the program's language, in both of its states.

Qt writes "Show Details..." and "Hide Details..." on it by itself, and anew at every press: it stood in English beside Chinese text
in every box with details (a batch with errors, renamed photos, 依每張的臉微調)."""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QTextEdit  # noqa: E402

from tone_relay import i18n  # noqa: E402

WORDS = {'zh-Hant': ('顯示詳細內容', '隱藏詳細內容'), 'zh-Hans': ('显示详细内容', '隐藏详细内容'), 'en': ('Show Details', 'Hide Details')}


class Details(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def tearDown(self):
        i18n.set_language(i18n.DEFAULT_LANGUAGE)

    def test_both_states_in_three_languages(self):
        for language, (show, hide) in WORDS.items():
            i18n.set_language(language)
            box = QMessageBox(QMessageBox.Icon.Information, '匯出', '1 / 2')
            box.addButton('知道了', QMessageBox.ButtonRole.AcceptRole)
            box.setDetailedText('a.jpg\nb.jpg')
            seen = []

            def press():
                button = next(each for each in box.buttons() if box.buttonRole(each) == QMessageBox.ButtonRole.ActionRole)
                details = box.findChild(QTextEdit)
                for _ in range(4):
                    seen.append((button.text(), details.isVisible()))
                    button.click()
                box.done(0)
            QTimer.singleShot(0, press)
            i18n.exec_localized(box)
            self.assertEqual(seen, [(show, False), (hide, True)] * 2, language)

    def test_a_box_without_details_keeps_its_buttons(self):
        box = QMessageBox(QMessageBox.Icon.Information, 't', 'x')
        box.addButton('知道了', QMessageBox.ButtonRole.AcceptRole)
        words = []
        QTimer.singleShot(0, lambda: (words.extend(each.text() for each in box.buttons()), box.done(0)))
        i18n.exec_localized(box)
        self.assertEqual(words, ['知道了'])


if __name__ == '__main__':
    unittest.main()
