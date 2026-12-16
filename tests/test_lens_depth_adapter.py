import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from research.lens_blur.da3 import inverse, verified


class CandidateDepthTests(unittest.TestCase):
    def test_inversion_and_mask(self):
        d = np.linspace(.4, 5., 1200, dtype='f').reshape(30, 40)
        z = inverse(d)
        self.assertEqual(z[0, 0], 1.)
        self.assertEqual(z[-1, -1], 0.)
        self.assertTrue((np.diff(z.ravel()) <= 0).all())
        for value in (0, -1, np.nan, np.inf, 1):
            with self.assertRaises(ValueError):
                inverse(np.full_like(d, value))

    def test_no_unverified_graph(self):
        with TemporaryDirectory() as folder:
            graph = Path(folder) / 'depth-anything-v3-small/onnx/model.onnx'
            graph.parent.mkdir(parents=True)
            graph.write_bytes(b'fake')
            self.assertRaises(ValueError, verified, folder, 'small')
            graph.write_bytes(bytes(640691))
            self.assertRaises(ValueError, verified, folder, 'small')
            self.assertRaises(FileNotFoundError, verified, folder, 'base')
