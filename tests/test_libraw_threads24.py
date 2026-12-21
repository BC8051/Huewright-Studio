"""RAW Lab K1 in Studio 2.4: X-Trans LibRaw postprocess runs on one OpenMP thread, Bayer untouched."""
import unittest
from unittest.mock import patch

import numpy as np

from tone_relay import libraw_threads as L


class Fake:
    def __init__(self, n):
        self.raw_pattern = np.zeros((n, n), np.uint8)


class Runtime:
    def __init__(self):
        self.threads, self.calls = 4, []

    def omp_get_max_threads(self):
        return self.threads

    def omp_set_num_threads(self, n):
        self.calls.append(n)
        self.threads = n


class K1Test(unittest.TestCase):
    """The guard with a LibRaw without the 2.5 deterministic schedule (PyPI wheels); see test_xtrans_parallel25."""

    def setUp(self):
        marked = patch.object(L, 'wavefront', return_value=False)
        marked.start()
        self.addCleanup(marked.stop)

    def test_xtrans_single_thread_and_restore(self):
        rt = Runtime()
        with patch.object(L, 'omp_runtime', return_value=rt):
            with L.deterministic(Fake(6)) as active:
                self.assertTrue(active)
                self.assertEqual(rt.threads, 1)
            self.assertEqual(rt.threads, 4)
            with L.deterministic(Fake(2)) as active:
                self.assertFalse(active)
        self.assertEqual(rt.calls, [1, 4])

    def test_restores_after_error_and_tolerates_no_runtime(self):
        rt = Runtime()
        with patch.object(L, 'omp_runtime', return_value=rt):
            with self.assertRaises(RuntimeError):
                with L.deterministic(Fake(6)):
                    raise RuntimeError
        self.assertEqual(rt.threads, 4)
        with patch.object(L, 'omp_runtime', return_value=None):
            with L.deterministic(Fake(6)) as active:
                self.assertFalse(active)

    def test_non_cfa_source(self):
        class NoPattern:
            @property
            def raw_pattern(self):
                raise RuntimeError('no CFA')
        self.assertFalse(L.is_xtrans(NoPattern()))


if __name__ == '__main__':
    unittest.main()
