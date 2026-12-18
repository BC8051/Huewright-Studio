"""Lens Blur 「後端狀態」 rows (2.4.1): report what ran, and why a GPU request fell back."""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from tone_relay import compute, lens_backends, lens_gpu


class BackendRows(unittest.TestCase):
    def tearDown(self):
        compute._FALLBACKS.clear()
        lens_gpu.reset()

    def test_models_and_bokeh_rows(self):
        maps = SimpleNamespace(backends=('Core ML · CPU/GPU', 'CPU', None))
        rows = {name: (backend, note) for name, backend, note in lens_backends.rows(maps)}
        self.assertEqual(rows['深度'][0], 'Core ML · CPU/GPU')
        self.assertEqual(rows['主體'], ('CPU', ''))
        self.assertNotIn('透明度', rows)
        self.assertIn('光圈卷積', rows)
        self.assertIn('分層合成', rows)

    def test_depth_fallback_reason_is_shown(self):
        compute.note_fallback('depth', compute.DIRECTML, 'D3D12 device removed')
        maps = SimpleNamespace(backends=('CPU', 'CPU', None))
        rows = {name: note for name, _, note in lens_backends.rows(maps)}
        self.assertIn('DirectML', rows['深度'])
        self.assertIn('device removed', rows['深度'])
        self.assertIn('device removed', lens_backends.tooltip(maps))

    def test_gpu_requested_but_unavailable(self):
        with mock.patch.dict(os.environ, {'TONERELAY_LENS_GPU': '1'}), \
                mock.patch.object(lens_gpu, '_adapters', return_value=[]):
            lens_gpu.reset()
            lens_gpu.status(probe=True)
            backend, note = {n: (b, t) for n, b, t in lens_backends.rows()}['光圈卷積']
            self.assertNotIn('GPU ·', backend)
            self.assertIn('GPU 未使用', note)

    def test_gpu_off(self):
        with mock.patch.dict(os.environ, {'TONERELAY_LENS_GPU': '0'}):
            backend, note = {n: (b, t) for n, b, t in lens_backends.rows()}['光圈卷積']
            self.assertIn('未開啟', note)


if __name__ == '__main__':
    unittest.main()
