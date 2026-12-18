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


if __name__ == '__main__':
    unittest.main()
