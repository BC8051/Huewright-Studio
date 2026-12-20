"""2.5: BiRefNet Lite must not wait for a Core ML / DirectML session the strict rule always refuses.

Actions run 50586018330 (2.5.0-dev.1): Core ML spent 67 s (Apple Silicon) and 205 s (Mac Intel) compiling
BiRefNet Lite before refusing it, then the CPU session ran. Subject selection v2 makes BiRefNet the
new-edit default, so every Mac user paid that once per launch.
"""
from pathlib import Path
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from tone_relay import ai_masks, lens_gpu
from tone_relay.compute import COREML, CPU, CUDA, DIRECTML


def fake_ort(*available):
    return SimpleNamespace(get_available_providers=lambda: list(available))


class BiRefNetProviderTests(unittest.TestCase):
    def setUp(self):
        self._env = os.environ.pop('TONERELAY_LENS_GPU', None)
        self._setting = lens_gpu.enabled()
        ai_masks.clear_model_sessions()

    def tearDown(self):
        lens_gpu.set_enabled(self._setting)
        if self._env is not None:
            os.environ['TONERELAY_LENS_GPU'] = self._env
        ai_masks.clear_model_sessions()

    def run_birefnet(self, available, platform, gpu=True):
        opened = []

        def session(ort, path, provider, relaxed=False):
            opened.append((provider, relaxed))
            return object()

        image = np.zeros((32, 48, 3), np.float32)
        with (patch.dict('sys.modules', onnxruntime=fake_ort(*available)),
              patch('tone_relay.compute.sys.platform', platform),
              patch.object(ai_masks, '_subject_onnx_session', side_effect=session),
              patch.object(ai_masks.birefnet, 'input_tensor', return_value=np.zeros(1, np.float32)),
              patch.object(ai_masks.birefnet, 'predict', return_value=np.ones((4, 4), np.float32))):
            _, label = ai_masks._birefnet(image, Path('birefnet-lite-1024.onnx'), gpu)
        return opened, label

    def test_core_ml_is_skipped_when_lens_gpu_is_off(self):
        lens_gpu.set_enabled(False)
        opened, label = self.run_birefnet((COREML, CPU), 'darwin')
        self.assertEqual(opened, [(CPU, False)])
        self.assertEqual(label, 'CPU')

    def test_directml_is_skipped_when_lens_gpu_is_off(self):
        lens_gpu.set_enabled(False)
        opened, _ = self.run_birefnet((DIRECTML, CPU), 'win32')
        self.assertEqual(opened, [(CPU, False)])

    def test_cuda_is_still_tried_strictly(self):
        lens_gpu.set_enabled(False)
        opened, label = self.run_birefnet((CUDA, DIRECTML, CPU), 'win32')
        self.assertEqual(opened, [(CUDA, False)])
        self.assertEqual(label, 'NVIDIA CUDA')

    def test_experimental_switch_tries_core_ml_with_cpu_nodes_allowed(self):
        lens_gpu.set_enabled(True)
        opened, _ = self.run_birefnet((COREML, CPU), 'darwin')
        self.assertEqual(opened, [(COREML, True)])

    def test_gpu_off_never_opens_a_gpu_session(self):
        lens_gpu.set_enabled(True)
        opened, _ = self.run_birefnet((COREML, CPU), 'darwin', gpu=False)
        self.assertEqual(opened, [(CPU, False)])


if __name__ == '__main__':
    unittest.main()
