"""Unattended runs (HUEWRIGHT_MODAL_LIMIT, set by harness/tools/verify.py for the unit run): a window of the
application that waits for an answer nobody gives is cancelled after that many seconds and named on stderr. Twice
on 2026-12-26 a question no test had foreseen held a part of the unit run for its 25 minutes, and nothing said
which window it was."""
import contextlib
import io
import os
from time import monotonic
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from tone_relay import i18n  # noqa: E402


class Unanswered(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def box(self):
        box = QMessageBox(QMessageBox.Icon.Question, '照片先前的編輯', '有 2 張照片的檔案被改過')
        self.apply = box.addButton('套用先前的編輯', QMessageBox.ButtonRole.AcceptRole)
        self.leave = box.addButton('不套用', QMessageBox.ButtonRole.RejectRole)
        box.setEscapeButton(self.leave)
        return box

    def test_a_question_nobody_answers_is_cancelled_and_named(self):
        box, said = self.box(), io.StringIO()
        began = monotonic()
        with patch.dict(os.environ, {'HUEWRIGHT_MODAL_LIMIT': '0.3'}), contextlib.redirect_stderr(said):
            i18n.exec_localized(box)
            clicked = box.clickedButton()
        self.assertLess(monotonic() - began, 20)
        self.assertIsNot(clicked, self.apply)                           # as cancelled, never as agreed to
        line = said.getvalue()
        self.assertIn('UNANSWERED MODAL WINDOW after 0.3 s: QMessageBox', line)
        # (not the title: macOS keeps none for a message box)
        for part in ('有 2 張照片的檔案被改過', '套用先前的編輯', '不套用'):
            self.assertIn(part, line)
        self.assertEqual(line.count('\n'), 1)

    def test_an_answer_in_time_is_the_answer(self):
        box, said = self.box(), io.StringIO()
        QTimer.singleShot(20, lambda: self.apply.click())
        with patch.dict(os.environ, {'HUEWRIGHT_MODAL_LIMIT': '30'}), contextlib.redirect_stderr(said):
            i18n.exec_localized(box)
            clicked = box.clickedButton()
        self.assertIs(clicked, self.apply)
        self.assertEqual(said.getvalue(), '')

    def test_without_the_setting_nothing_is_timed(self):
        box = self.box()
        with patch.dict(os.environ):
            os.environ.pop('HUEWRIGHT_MODAL_LIMIT', None)
            i18n._limit_unanswered(box)
            self.assertEqual(box.findChildren(QTimer), [])
            os.environ['HUEWRIGHT_MODAL_LIMIT'] = 'soon'                 # not a number: nothing, and no error
            i18n._limit_unanswered(box)
            self.assertFalse(any(timer.isActive() for timer in box.findChildren(QTimer)))
        box.deleteLater()


if __name__ == '__main__':
    unittest.main()
