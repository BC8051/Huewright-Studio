"""The public release keeps Portrait V2 off: no processing and no model download unless the owner's own build opts in."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tone_relay.portrait_v2 import studio as pv2


class PortraitV2PublicGateTest(unittest.TestCase):
    def test_off_by_default_and_blocks_saved_edits(self):
        edit = pv2.PortraitV2(enabled=True, values=(('smooth', .5),))
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('TONERELAY_PORTRAIT_V2_RESEARCH', None)
            self.assertFalse(pv2.research_enabled())
            self.assertFalse(edit.active)
        with patch.dict(os.environ, {'TONERELAY_PORTRAIT_V2_RESEARCH': '1'}):
            self.assertTrue(pv2.research_enabled())
            self.assertTrue(edit.active)

    def test_model_download_refused_when_off(self):
        from tone_relay.portrait_v2_panel import fetch_models
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('TONERELAY_PORTRAIT_V2_RESEARCH', None)
            with self.assertRaises(RuntimeError):
                fetch_models(['matte_birefnet'])

    def test_hidden_switch_persists_in_the_data_folder(self):
        with TemporaryDirectory() as folder, patch.dict(os.environ, {}, clear=False):
            os.environ.pop('TONERELAY_PORTRAIT_V2_RESEARCH', None)
            pv2.configure_models(folder)
            self.assertFalse(pv2.research_enabled())
            self.assertTrue(pv2.set_research_flag(True))
            self.assertTrue((Path(folder) / 'portrait_v2_research.on').is_file())
            pv2.configure_models(folder)             # a new start reads the flag file
            self.assertTrue(pv2.research_enabled())
            self.assertFalse(pv2.set_research_flag(False))
            self.assertFalse((Path(folder) / 'portrait_v2_research.on').exists())
            pv2.configure_models(folder)
            self.assertFalse(pv2.research_enabled())



class PortraitV2ConsentTabTest(unittest.TestCase):
    """The tab is shown greyed; clicking it asks for the model terms; only agreement enables it and downloads."""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def test_grey_tab_asks_first_and_enables_only_on_agreement(self):
        from PySide6.QtCore import QSettings
        from tone_relay.desktop import MainWindow
        env = patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop('TONERELAY_PORTRAIT_V2_RESEARCH', None)
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        w = MainWindow(settings=QSettings(str(Path(folder.name) / 'p.ini'), QSettings.Format.IniFormat),
                       data_dir=folder.name)
        self.addCleanup(lambda: (w.close(), w.deleteLater(), self.app.processEvents()))
        w.show()
        w._change_page(2)
        tab, panel = w.portrait_tabs.button(4), w.portrait_v2_panel
        self.assertFalse(pv2.research_enabled())
        self.assertFalse(tab.isHidden())
        self.assertIn('需同意授權', tab.text())
        with patch.object(panel, 'request_consent', return_value=False) as ask, \
                patch.object(panel, 'start_download') as fetch:
            tab.click()
            self.app.processEvents()
            ask.assert_called_once()
            fetch.assert_not_called()
            self.assertEqual(w.portrait_tabs.checkedId(), 0)
            self.assertFalse(w.portrait_blocks[4].isVisible())
            self.assertFalse(pv2.research_enabled())
            self.assertFalse((Path(folder.name) / 'portrait_v2_research.on').exists())
        with patch.object(panel, 'request_consent', return_value=True), \
                patch.object(panel, 'start_download') as fetch:
            tab.click()
            for _ in range(5):
                self.app.processEvents()
            fetch.assert_called_once()
            self.assertTrue(pv2.research_enabled())
            self.assertEqual(w.portrait_tabs.checkedId(), 4)
            self.assertTrue(w.portrait_blocks[4].isVisible())
            self.assertTrue((Path(folder.name) / 'portrait_v2_research.on').is_file())
        with patch.object(panel, 'request_consent') as ask:      # once agreed, no second dialog
            w.portrait_tabs.button(0).click()
            tab.click()
            ask.assert_not_called()
        w._toggle_portrait_v2_research()                         # the panel's "turn off" button
        self.assertFalse(pv2.research_enabled())
        self.assertEqual(w.portrait_tabs.checkedId(), 0)
        self.assertFalse(tab.isHidden())


if __name__ == '__main__':
    unittest.main()
