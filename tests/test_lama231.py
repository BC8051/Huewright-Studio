"""Bounded LaMa retry and pinned repair error regression tests."""
from concurrent.futures import CancelledError
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np

from tone_relay import lama
from tone_relay.background import _window
from tone_relay.model_store import LAMA_FP32, ModelStore
from tone_relay.removal import _pinned_model_path


class LaMaTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(lama.clear_session)
        self.path = Path(folder.name) / 'fixture.onnx'
        self.path.write_bytes(b'failure injection, not a model')
        self.source = np.full((512, 512, 3), 30000, np.uint16)
        self.mask = np.zeros((512, 512), np.uint8)
        self.mask[:1, :4] = 192
        self.result = np.full((1, 3, 512, 512), 130., np.float32)

    def test_one_failed_session_is_rebuilt_with_the_same_required_file(self):
        broken = Mock()
        broken.run.side_effect = RuntimeError('transient run failure')
        healthy = Mock()
        healthy.run.return_value = [self.result]
        with patch.object(lama, '_open_session', side_effect=[broken, healthy]) as start:
            with self.assertLogs(lama.__name__, level='WARNING'):
                repaired = lama.inpaint_patch(self.source, self.mask, required_model=self.path)
            self.assertEqual([call.args[0] for call in start.call_args_list], [self.path, self.path])
            lama.inpaint_patch(self.source, self.mask, required_model=self.path)
            self.assertEqual(start.call_count, 2)
        self.assertAlmostEqual(float(repaired[0, 0, 0]), 130 / 255, places=6)
        outputs, data = healthy.run.call_args.args
        self.assertEqual(outputs, ['output'])
        self.assertEqual(data['image'].dtype, np.float32)
        self.assertAlmostEqual(float(data['image'][0, 1, 0, 0]), 30000 / 65535, places=6)
        np.testing.assert_array_equal(data['mask'][0, 0], self.mask > 0)

    def test_repeat_failure_is_bounded_and_a_later_request_can_succeed(self):
        healthy = Mock()
        healthy.run.return_value = [self.result]
        with patch.object(lama, '_open_session', side_effect=[RuntimeError('failure 1'),
                                                              RuntimeError('failure 2'), healthy]) as start:
            with self.assertLogs(lama.__name__, level='WARNING'):
                with self.assertRaisesRegex(lama.RepairError, '已重建一次'):
                    lama.inpaint_patch(self.source, self.mask, required_model=self.path)
            self.assertEqual(start.call_count, 2)
            lama.inpaint_patch(self.source, self.mask, required_model=self.path)
            self.assertEqual(start.call_count, 3)

    def test_cancel_between_attempts_does_not_rebuild_or_blacklist(self):
        abort = Mock(side_effect=[None, CancelledError])
        healthy = Mock()
        healthy.run.return_value = [self.result]
        with patch.object(lama, '_open_session', side_effect=[RuntimeError('injected'), healthy]) as start:
            with self.assertLogs(lama.__name__, level='WARNING'):
                with self.assertRaises(CancelledError):
                    lama.inpaint_patch(self.source, self.mask, required_model=self.path, check=abort)
            self.assertEqual(start.call_count, 1)
            lama.inpaint_patch(self.source, self.mask, required_model=self.path)
            self.assertEqual(start.call_count, 2)

    def test_cancel_after_session_open_preserves_the_valid_session(self):
        stop = Mock(side_effect=[None, CancelledError])
        healthy = Mock()
        healthy.run.return_value = [self.result]
        with patch.object(lama, '_open_session', return_value=healthy) as start:
            with self.assertRaises(CancelledError):
                lama.inpaint_patch(self.source, self.mask, required_model=self.path, check=stop)
            healthy.run.assert_not_called()
            lama.inpaint_patch(self.source, self.mask, required_model=self.path)
            self.assertEqual(start.call_count, 1)

    def test_invalid_result_and_input_do_not_retry_or_fallback(self):
        result = Mock()
        result.run.return_value = [np.full_like(self.result, np.nan)]
        with patch.object(lama, '_open_session', return_value=result) as start:
            with self.assertRaisesRegex(lama.RepairError, '無效的影像資料'):
                lama.inpaint_patch(self.source, self.mask, required_model=self.path)
            self.assertEqual(start.call_count, 1)
            with self.assertRaisesRegex(lama.RepairError, '留一些背景'):
                lama.inpaint_patch(self.source, np.ones_like(self.mask), required_model=self.path)
            with self.assertRaisesRegex(lama.RepairError, '0 至 1'):
                lama.inpaint_patch(self.source.astype(np.float32), self.mask, required_model=self.path)
            empty = lama.inpaint_patch(self.source, np.zeros_like(self.mask), required_model=self.path)
            np.testing.assert_array_equal(empty, self.source.astype(np.float32) / 65535.)
            self.assertEqual(start.call_count, 1)

    def test_model_file_availability_errors_are_distinct(self):
        folder = self.path.parent
        manager = ModelStore(folder / 'library', assets=folder / 'assets')
        name = LAMA_FP32.files[0].name
        with patch('tone_relay.removal.store', return_value=manager):
            with self.assertRaisesRegex(lama.RepairError, '安裝此版本'):
                _pinned_model_path(LAMA_FP32.version)
            bad_version = manager.directory(LAMA_FP32)
            bad_version.mkdir(parents=True)
            (bad_version / name).write_bytes(b'not the pinned weights')
            with self.assertRaisesRegex(lama.RepairError, '未通過完整性檢查'):
                _pinned_model_path(LAMA_FP32.version)

    def test_contract_rejects_wrong_mask_type(self):
        rgb = SimpleNamespace(name='image', type='tensor(float)', shape=['batch', 3, 512, 512])
        gap = SimpleNamespace(name='mask', type='tensor(bool)', shape=['batch', 1, 512, 512])
        out = SimpleNamespace(name='output', type='tensor(float)', shape=['batch', 3, 512, 512])
        with self.assertRaisesRegex(lama.RepairError, '數值格式不相容'):
            lama._check_contract(SimpleNamespace(get_inputs=lambda: [rgb, gap], get_outputs=lambda: [out]))

    def test_vertical_overlap_feathers_rows_of_a_nonsquare_tile(self):
        fade = _window(204, 517, (True, True, True, False))
        self.assertEqual(fade.shape, (204, 517))
        self.assertTrue((fade[0] == 0).all())
        self.assertTrue((fade[:, 0] == 0).all())
        self.assertTrue((fade[:, -1] == 0).all())
        np.testing.assert_array_equal(fade[80:, 258], 1.)
        self.assertTrue((np.diff(fade[:80, 258]) >= 0.).all())
