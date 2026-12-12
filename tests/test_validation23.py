"""Privacy, failure recovery and distinct-workload checks for the desktop validator."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.validate_hardware import sha256, unique_raw_inputs, verify_interruption, workload_evidence


class Validation23(unittest.TestCase):
    def test_short_or_interrupted_run_cannot_satisfy_full_stress_thresholds(self):
        cases = [{'name': 'catalog_load', 'status': 'pass',
                  'result': {'files': 504, 'meets_500_image_gate': True}},
                 {'name': 'continuous_photo_switching', 'status': 'running'},
                 {'name': 'raw_batch_export', 'status': 'pass',
                  'result': {'exported': 3, 'meets_100_raw_gate': False}}]
        observed = workload_evidence(cases)
        self.assertEqual(observed['catalog_photos'], 504)
        self.assertEqual(observed['distinct_raw_exports'], 3)
        self.assertIsNone(observed['continuous_seconds'])
        self.assertFalse(observed['all_three_stress_thresholds_met'])

    def test_batch_counts_bytes_not_names(self):
        with TemporaryDirectory() as folder:
            paths = [Path(folder) / name for name in ('first.raf', 'copy.raf', 'other.raf')]
            for path, contents in zip(paths, (b'same', b'same', b'new')):
                path.write_bytes(contents)
            files, duplicates = unique_raw_inputs(paths, 2)
            self.assertEqual(list(files), [paths[0], paths[2]])
            self.assertEqual(duplicates, 1)
            self.assertEqual(list(files.values()), [sha256(paths[0]), sha256(paths[2])])
            self.assertEqual(unique_raw_inputs(paths, 0), ({}, 0))

    def test_interrupted_writer_is_isolated_and_preserves_the_last_saved_edit(self):
        with TemporaryDirectory() as folder:
            work = Path(folder)
            original = work / 'local-image'
            original.write_bytes(b'original')
            result = verify_interruption(work, original)
            self.assertTrue(result['committed_edit_and_mark_readable'])
            self.assertTrue(result['qsettings_readable'])
            self.assertEqual(list(work.iterdir()), [original])
            self.assertEqual(original.read_bytes(), b'original')


if __name__ == '__main__':
    unittest.main()
