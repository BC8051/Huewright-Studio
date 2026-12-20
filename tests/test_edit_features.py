import json
import unittest
import zlib
from dataclasses import replace

from tone_relay.edit_state import EditSettings, FEATURES, decode_state, encode_state, newer_features


def with_lens(**kw):
    s = EditSettings()
    return replace(s, optics=replace(s.optics, lens=replace(s.optics.lens, **kw)))


class Features(unittest.TestCase):
    def payload(self, encoded):
        return json.loads(zlib.decompress(encoded))

    def test_default_edit_has_no_marker(self):
        self.assertNotIn('features', self.payload(encode_state(EditSettings()))['settings'])

    def test_new_lens_fields_mark_level_2(self):
        for kw in ({'subject_select': 2}, {'auto_focus': 2}, {'falloff': 2}):
            self.assertEqual(self.payload(encode_state(with_lens(**kw)))['settings']['features'], {'lens': 2})

    def test_round_trip_and_no_notice_for_known_level(self):
        notes = {}
        state = decode_state(encode_state(with_lens(subject_select=4)), notes)
        self.assertEqual(state.optics.lens.subject_select, 4)
        self.assertEqual(notes, {})

    def test_newer_level_is_reported(self):
        raw = self.payload(encode_state(with_lens(subject_select=2)))
        raw['settings']['features'] = {'lens': FEATURES['lens'] + 1, 'relight': 1}
        notes = {}
        decode_state(zlib.compress(json.dumps(raw).encode()), notes)
        self.assertEqual(notes, {'lens': FEATURES['lens'] + 1, 'relight': 1})
        self.assertEqual(newer_features({'features': 'junk'}), {})


if __name__ == '__main__':
    unittest.main()


class CatalogNotice(unittest.TestCase):
    def test_read_many_reports_newer_edits(self):
        import sqlite3
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from tone_relay.edit_state import EditStore, file_signature
        with TemporaryDirectory() as directory:
            old, new = Path(directory) / 'a.jpg', Path(directory) / 'b.jpg'
            old.write_bytes(b'a')
            new.write_bytes(b'b')
            store = EditStore(Path(directory) / 'edits.sqlite3')
            store.save_many([(old, file_signature(old), 1, with_lens(subject_select=2)),
                             (new, file_signature(new), 1, with_lens(subject_select=2))])
            raw = json.loads(zlib.decompress(encode_state(with_lens(subject_select=2))))
            raw['settings']['features'] = {'lens': FEATURES['lens'] + 1}
            # `with sqlite3.connect()` commits but leaves the connection open: on Windows the open file then
            # cannot be removed with the temporary directory (first hosted 2.5 run, 2026-12-20).
            db = sqlite3.connect(store.location)
            try:
                with db:
                    db.execute('UPDATE edits SET state=? WHERE path=?',
                               (zlib.compress(json.dumps(raw).encode()), str(new)))
            finally:
                db.close()
            loaded = store.read_many([old, new])
            self.assertEqual(set(loaded), {old, new})
            self.assertEqual(store.newer, {new: {'lens': FEATURES['lens'] + 1}})
