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
            self.assertNotIn('GPU', backend + note)


class SessionRule(unittest.TestCase):
    """2.4.1: the strict 'no CPU nodes' rule refused Core ML / DirectML for Depth Anything V2 on ORT 1.23/1.24."""

    def fake_ort(self, entries):
        class Options:
            execution_mode = intra_op_num_threads = enable_mem_pattern = None

            def add_session_config_entry(self, key, value):
                entries[key] = value

        class Session:
            def __init__(self, path, sess_options, providers):
                self.provider = providers[0][0]

            def disable_fallback(self):
                pass

            def get_providers(self):
                return [self.provider, 'CPUExecutionProvider']
        return SimpleNamespace(SessionOptions=Options, InferenceSession=Session,
                               ExecutionMode=SimpleNamespace(ORT_SEQUENTIAL=0))

    def test_strict_by_default_relaxed_on_request(self):
        strict, relaxed = {}, {}
        compute.inference_session(self.fake_ort(strict), 'm.onnx', compute.DIRECTML)
        compute.inference_session(self.fake_ort(relaxed), 'm.onnx', compute.DIRECTML, allow_cpu_nodes=True)
        self.assertEqual(strict.get('session.disable_cpu_ep_fallback'), '1')
        self.assertNotIn('session.disable_cpu_ep_fallback', relaxed)

    def test_depth_relaxes_only_behind_the_lens_gpu_switch(self):
        from tone_relay import depth
        seen = []
        real = depth.inference_session

        def spy(ort, path, provider, **kw):
            seen.append((provider, kw.get('allow_cpu_nodes')))
            raise RuntimeError('no device here')
        manager = SimpleNamespace(model_path=lambda family: 'model.onnx')
        import numpy as np
        image = np.zeros((64, 64, 3), np.uint16)
        with mock.patch.object(depth, 'store', return_value=manager), \
                mock.patch.object(depth, 'inference_session', side_effect=spy), \
                mock.patch.object(depth, 'inference_providers', return_value=(compute.COREML, compute.CPU)):
            for flag in ('0', '1'):
                depth.clear_sessions()
                with mock.patch.dict(os.environ, {'TONERELAY_LENS_GPU': flag}):
                    with self.assertRaises(RuntimeError):
                        depth.depth_map(image, gpu=True)
        self.assertEqual(seen, [(compute.COREML, False), (compute.CPU, False),
                                (compute.COREML, True), (compute.CPU, False)])
        depth.clear_sessions()
        self.assertIs(real, depth.inference_session)


if __name__ == '__main__':
    unittest.main()
