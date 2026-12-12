"""The shipping model catalog should remain discoverable with no image open."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QPlainTextEdit

from tone_relay import i18n
from tone_relay.model_dialog import ModelDialog, _BUILTINS, _validate
from tone_relay.model_store import ModelStore


class ModelTasks(TestCase):
    def test_invalid_builtin_never_passes_verification(self):
        model = _BUILTINS[0]
        with TemporaryDirectory() as td:
            folder = Path(td)
            (folder / model.filename).write_bytes(b'damaged')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                _validate(folder, model)

    def test_trilingual_tasks_search_digest_and_empty_selection(self):
        app = QApplication.instance() or QApplication([])
        self.addCleanup(i18n.set_language, i18n._language)
        for code, _ in i18n.LANGUAGES:
            with TemporaryDirectory() as td, self.subTest(code=code):
                i18n.set_language(code)
                window = ModelDialog(None, ModelStore(td), None)
                i18n.localize(window)
                window.show()
                app.processEvents()
                window.query.setText('no such model')
                self.assertIsNone(window._selected())
                self.assertFalse(window.activate.isEnabled())
                self.assertFalse(window.verify.isEnabled())
                window.query.clear()
                window.category.setCurrentIndex(window.category.findData('instances'))
                self.assertEqual(sum(not row.isHidden() for row in window.items.values()), 2)
                window.query.setText('Pose')
                self.assertEqual(window._selected().label, 'MediaPipe Pose')
                details = []
                def read():
                    dialog = app.activeModalWidget()
                    details.append(dialog.findChild(QPlainTextEdit).toPlainText())
                    dialog.accept()
                QTimer.singleShot(0, read)
                window.details.click()
                self.assertIn('9d89c599319a18fb', details[0])
                window.reject()
