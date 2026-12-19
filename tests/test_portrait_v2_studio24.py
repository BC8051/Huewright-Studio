"""Studio 2.4 Portrait V2 integration: catalog fields, sliders-only panel, safe behaviour without models."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

os.environ.setdefault('TONERELAY_PORTRAIT_V2_RESEARCH', '1')   # public builds keep Portrait V2 off
from unittest.mock import patch

import numpy as np
from PIL import Image
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from tone_relay.edit_state import EditSettings, decode_state, encode_state
from tone_relay.portrait_v2 import studio as pv2
from tone_relay.retouch import Retouch, has_retouch


class PortraitV2Records(unittest.TestCase):
    def test_round_trip_and_bounds(self):
        edit = pv2.PortraitV2(True, (('eye_size', .4), ('smooth', .7), ('waist', -.5)), 'all')
        back = decode_state(encode_state(EditSettings(portrait=Retouch(smooth=.2, v2=edit)))).portrait
        self.assertEqual(back.v2, edit)
        self.assertEqual(back.smooth, .2)
        bad = pv2.decode({'values': [['eye_size', 5.], ['smooth', -1.], ['unknown', 1.]], 'scope': 'x'})
        self.assertEqual(bad.values, (('eye_size', 1.), ('smooth', 0.)))
        self.assertEqual(bad.scope, 'main')
        self.assertEqual(pv2.decode({'schema': 'other/2'}), pv2.PortraitV2())
        self.assertEqual(decode_state(encode_state(EditSettings())).portrait.v2, pv2.PortraitV2())

    def test_v2_is_not_a_legacy_retouch(self):
        self.assertFalse(has_retouch(Retouch(v2=pv2.PortraitV2(True, (('smooth', .5),))), ()))
        self.assertFalse(pv2.PortraitV2(True, ()).active)
        self.assertTrue(pv2.PortraitV2(True, (('smooth', .5),)).active)

    def test_apply_without_analysis_is_identity(self):
        image = np.zeros((20, 30, 3), np.uint16)
        self.assertIs(pv2.apply(image, pv2.PortraitV2(True, (('smooth', .5),)), None), image)


class PortraitV2Panel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def wait(self, predicate, seconds=60):
        deadline = monotonic() + seconds
        while not predicate() and monotonic() < deadline:
            self.app.processEvents()
            sleep(.01)
        self.assertTrue(predicate())

    def test_sliders_store_edits_and_missing_models_leave_the_photo(self):
        from tone_relay.desktop import MainWindow
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        Image.fromarray(np.random.default_rng(1).integers(0, 255, (120, 160, 3), np.uint8)).save(root / 'a.png')
        stub = patch.object(pv2, 'missing', return_value=['person_ins_s'])
        stub.start()
        self.addCleanup(stub.stop)
        w = MainWindow(settings=QSettings(str(root / 'p.ini'), QSettings.Format.IniFormat), data_dir=folder.name)
        w.show()

        def close():
            w.close()
            self.wait(lambda: not w.isVisible() and not w.jobs)
            w.deleteLater()
            self.app.processEvents()
        self.addCleanup(close)
        w.add_files([str(root / 'a.png')])
        settled = lambda: (w.current and w.preview_pixels is not None and not w.preview_running  # noqa: E731
                           and w.last_preview == w.preview_revision)
        self.wait(settled)
        before = w.preview_pixels.copy()
        w._change_page(2)
        w.portrait_tabs.button(4).click()
        p = w.portrait_v2_panel
        self.assertTrue(p.isVisible())
        self.assertTrue(p.download.isVisible())
        p.knobs['eye_size'].box.setValue(35)
        self.assertTrue(w.current.portrait.v2.enabled)
        self.assertEqual(w.current.portrait.v2.get('eye_size'), .35)
        p.knobs['smooth'].box.setValue(60)
        self.wait(settled)
        self.assertFalse(w.preview_failed)
        self.assertTrue((w.preview_pixels == before).all())       # no models: nothing applied, nothing broken
        w._undo()
        self.assertEqual(w.current.portrait.v2.get('smooth'), 0.)
        # a legacy retouch slider keeps the V2 edit
        w.portrait_tabs.button(0).click()
        w.retouch_knobs['redness'].box.setValue(20)
        self.assertEqual(w.current.portrait.v2.get('eye_size'), .35)


@unittest.skipUnless(os.environ.get('TONERELAY_PORTRAIT_V2_MODELS') and not pv2.missing()
                     and Path(os.environ.get('TR_RAW_QA', '/nonexistent'), '000000000872.jpg').is_file(),
                     'Portrait V2 research models or the COCO fixture are not installed')
class PortraitV2Render(unittest.TestCase):
    def test_reshape_skin_and_live_reuse(self):
        from tone_relay.imaging import load_photo, resize_photo
        image = load_photo(Path(os.environ['TR_RAW_QA']) / '000000000872.jpg').image
        found = pv2.analysis_for(image)
        self.assertGreaterEqual(len(found.photo.people), 2)
        reasons = found.availability()
        self.assertEqual(reasons['waist'], '')
        edit = pv2.PortraitV2(True, (('smooth', .7), ('waist', -.6)))
        out = pv2.apply(image, edit, found)
        self.assertEqual(out.dtype, image.dtype)
        self.assertGreater((out != image).any(-1).mean(), .001)
        small = resize_photo(image, 320)
        self.assertIs(pv2.cached_for(small, image), found)
        live = pv2.apply(small, edit, found, live=True)
        self.assertEqual(live.shape, small.shape)


if __name__ == '__main__':
    unittest.main()
