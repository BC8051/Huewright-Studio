"""3.0: edits that a newer Huewright wrote into a photo's XMP are not opened without a word.

The catalog told the user of such edits ("來自較新版本的 Huewright ... 請更新後再編輯，以免覆蓋"); the settings a photo
brings along (the .xmp beside a RAW, the XMP inside an editable DNG, TIFF or JPEG) were read without looking. That
is the way such edits really arrive: every version keeps its own catalog, a photo and its sidecar travel. The photo
opened with the parts this version knows, the rest was dropped, and the next edit or "save XMP" wrote that over.
"""
from base64 import b64encode
from contextlib import closing
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time_ns
import unittest
from xml.etree import ElementTree as ET
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
import tifffile  # noqa: E402

from tone_relay import adobe  # noqa: E402
from tone_relay.edit_state import FEATURES, EditSettings, encode_state, file_signature  # noqa: E402
from tone_relay.imaging import Optics  # noqa: E402
from tone_relay.lr_profile import RDF, ns  # noqa: E402

import test_shortcuts25 as keys  # noqa: E402

NEWER = '有 1 張照片的編輯來自較新版本的 Huewright'


def packet(features):
    """The XMP of an editable file whose settings (clarity .25) ask for these feature levels."""
    state = EditSettings(optics=Optics(clarity=.25))
    data = json.loads(zlib.decompress(encode_state(state)))
    if features:
        data['settings']['features'] = features
    blob = zlib.compress(json.dumps(data, separators=(',', ':')).encode('utf-8'), 3)
    root = ET.Element('{adobe:ns:meta/}xmpmeta')
    rdf = ET.SubElement(root, ns(RDF, 'RDF'))
    desc = ET.SubElement(rdf, ns(RDF, 'Description'), {ns(RDF, 'about'): ''})
    desc.set(ns(adobe.STATE_NS, 'State'), b64encode(blob).decode('ascii'))
    desc.set(ns(adobe.STATE_NS, 'Kind'), 'editable')
    return ET.tostring(root, encoding='utf-8')


def tiff(path, features):
    pixels = np.random.default_rng(4).integers(40, 200, (300, 400, 3), dtype=np.uint8)
    xmp = packet(features)
    tifffile.imwrite(path, pixels, photometric='rgb', extratags=[(700, 'B', len(xmp), xmp, True)])
    return path


class Reading(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()

    def test_the_settings_inside_a_file_say_what_this_version_does_not_know(self):
        ahead = {'masks': FEATURES['masks'] + 1, 'film': 2}
        notes = {}
        state = adobe.read_photo_settings(tiff(self.folder / 'newer.tif', ahead), notes)
        self.assertEqual(state.optics.clarity, .25)                 # what is known is read as before
        self.assertEqual(notes, ahead)
        notes = {}
        state = adobe.read_photo_settings(tiff(self.folder / 'same.tif', dict(FEATURES)), notes)
        self.assertEqual((state.optics.clarity, notes), (.25, {}))
        self.assertEqual(adobe.read_photo_settings(self.folder / 'same.tif').optics.clarity, .25)   # (as it was called)

    def test_the_sidecar_of_a_raw_file(self):
        raw = self.folder / 'DSCF0001.RAF'
        raw.write_bytes(b'only the name is looked at')
        raw.with_suffix('.xmp').write_bytes(packet({'lens': FEATURES['lens'] + 1}))
        notes = {}
        self.assertEqual(adobe.read_photo_settings(raw, notes).optics.clarity, .25)
        self.assertEqual(notes, {'lens': FEATURES['lens'] + 1})


class Told(unittest.TestCase):
    """In the window: the user is told once, as for edits of the catalog, and not for edits of this version."""
    setUpClass = classmethod(keys.Window.setUpClass.__func__)
    settled, show, close_window = keys.Window.settled, keys.Window.show, keys.Window.close_window

    def wait(self, predicate, message, seconds=120):
        keys.Window.wait(self, predicate, message, seconds)

    def setUp(self):
        keys.Window.setUp(self)
        self.said = []
        self.w._alert = lambda title, error: self.said.append(str(error))

    def open(self, path):
        w = self.w
        w.add_files([str(path)])
        self.wait(lambda: w.current is not None and w.current.path == path, 'photo chosen')
        self.settled()
        self.app.processEvents()
        return w.current

    def test_edits_of_a_newer_version_in_the_photo_itself(self):
        shot = self.open(tiff(self.folder / 'newer.tif', {'masks': FEATURES['masks'] + 1}))
        self.assertEqual(shot.optics.clarity, .25)
        self.wait(lambda: self.said, 'the user is told', 10)
        self.assertEqual(len(self.said), 1)
        self.assertIn(NEWER, self.said[0])
        self.show(0)
        self.show(len(self.w.photos) - 1)                   # shown again: not said again
        self.app.processEvents()
        self.assertEqual(len(self.said), 1)

    def test_edits_of_a_newer_version_in_the_catalog(self):
        """(What the catalog has said since 2.8.1, here in the window: one message, the known parts applied.)"""
        path = tiff(self.folder / 'catalogued.tif', None)
        data = json.loads(zlib.decompress(encode_state(EditSettings(optics=Optics(clarity=.4)))))
        data['settings']['features'] = {'lens': FEATURES['lens'] + 1}
        blob = zlib.compress(json.dumps(data, separators=(',', ':')).encode('utf-8'), 3)
        with closing(self.w.catalog.connect()) as db, db:
            db.execute('INSERT INTO edits VALUES (?, ?, ?, ?, ?)', (str(path), *file_signature(path), time_ns(), blob))
        shot = self.open(path)
        self.assertEqual(shot.optics.clarity, .4)
        self.wait(lambda: self.said, 'the user is told', 10)
        self.assertEqual(len(self.said), 1)
        self.assertIn(NEWER, self.said[0])

    def test_a_photo_that_is_exported_or_pasted_to_before_it_was_ever_shown(self):
        w = self.w
        path = tiff(self.folder / 'unseen.tif', {'masks': FEATURES['masks'] + 1})
        w.add_files([str(self.folder / 'photo0.jpg'), str(path)])
        shot = w.photo_index[path]
        self.assertFalse(shot.settings_ready)       # (listed, not loaded yet)
        w._read_external_settings(shot)             # what a batch export, a paste and the crop of several do first
        self.wait(lambda: self.said, 'the user is told', 10)
        self.settled()
        self.app.processEvents()
        self.assertEqual(shot.optics.clarity, .25)
        self.assertEqual(len(self.said), 1)
        self.assertIn(NEWER, self.said[0])

    def test_edits_of_this_version_are_opened_without_a_word(self):
        shot = self.open(tiff(self.folder / 'same.tif', dict(FEATURES)))
        self.assertEqual(shot.optics.clarity, .25)
        for _ in range(20):
            self.app.processEvents()
        self.assertEqual(self.said, [])


if __name__ == '__main__':
    unittest.main()
