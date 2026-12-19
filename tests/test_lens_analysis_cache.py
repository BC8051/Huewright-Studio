import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import numpy as np

from tone_relay import lens_analysis
from tone_relay.lens_blur import LensBlur
from tone_relay.model_store import SUBJECT


class Fake:
    def __init__(self):
        self.depth = self.subject = self.faces = 0

    def depth_map(self, sample, gpu=False, cache=None, model=None):
        self.depth += 1
        h, w = sample.shape[:2]
        return np.linspace(0, 1, h * w, dtype=np.float32).reshape(h, w), 'CPU'

    def subject_probability(self, sample, gpu=False, strict=True, selection=None):
        self.subject += 1
        p = np.zeros((64, 64), np.float32)
        p[16:48, 16:48] = 1.
        return p, 'CPU', SUBJECT

    def detect_faces(self, sample):
        self.faces += 1
        return ((.4, .3, .2, .2),)


class AnalysisCache(unittest.TestCase):
    def run_twice(self, folder):
        fake = Fake()
        image = (np.random.default_rng(1).random((120, 160, 3)) * 65535).astype(np.uint16)
        settings = LensBlur(enabled=True, mode='subject', auto_focus=2)
        dep = (mock.Mock(version='depth-x'), Path('/m'))
        sub = (SUBJECT, Path('/s'))
        with mock.patch.object(lens_analysis, 'depth_map', fake.depth_map), \
             mock.patch.object(lens_analysis, 'subject_probability', fake.subject_probability), \
             mock.patch.object(lens_analysis, 'detect_faces', fake.detect_faces), \
             mock.patch.object(lens_analysis, '_registered', side_effect=lambda family, v: dep if family == 'depth' else sub):
            lens_analysis.configure_analysis_cache(folder)
            try:
                first = lens_analysis.analyze(image, settings, cache={})
                second = lens_analysis.analyze(image, settings, cache={})      # a new session: fresh memory cache
            finally:
                lens_analysis.configure_analysis_cache(None)
        return fake, first, second

    def test_second_session_uses_disk(self):
        with TemporaryDirectory() as folder:
            fake, first, second = self.run_twice(folder)
            self.assertEqual((fake.depth, fake.subject, fake.faces), (1, 1, 1))
            np.testing.assert_array_equal(first.depth, second.depth)
            np.testing.assert_allclose(first.subject, second.subject, atol=1e-3)
            self.assertEqual(first.faces, second.faces)

    def test_disabled_cache_runs_models_each_time(self):
        fake, _, _ = self.run_twice(None)
        self.assertEqual((fake.depth, fake.subject), (2, 2))

    def test_corrupt_entry_is_recomputed(self):
        with TemporaryDirectory() as folder:
            self.run_twice(folder)
            for f in Path(folder).glob('*/*.npz'):
                f.write_bytes(b'broken')
            fake, _, _ = self.run_twice(folder)
            self.assertEqual(fake.depth, 1)

    def test_prune_keeps_limit(self):
        with TemporaryDirectory() as folder:
            lens_analysis.configure_analysis_cache(folder, limit=3000)
            try:
                for i in range(6):
                    lens_analysis._disk_write(Path(folder) / 'aa' / f'{i}.npz', x=np.random.default_rng(i).random(200))
                total = sum(f.stat().st_size for f in Path(folder).glob('*/*.npz'))
                self.assertLessEqual(total, 3000)
                self.assertTrue((Path(folder) / 'aa' / '5.npz').is_file())
            finally:
                lens_analysis.configure_analysis_cache(None, limit=800 * 2 ** 20)


if __name__ == '__main__':
    unittest.main()
