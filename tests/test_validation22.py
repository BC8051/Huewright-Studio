"""Regressions for hardware evidence and its local report."""
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts.validate_hardware import Report, device_evidence, skip
from tone_relay.compute import CPU, CUDA, _provider_events


class ValidationTests(unittest.TestCase):
    def test_node_execution_is_distinct_from_registered_provider(self):
        events = [
            {'cat': 'Session', 'ph': 'X', 'args': {'provider': CUDA}},
            {'cat': 'Node', 'ph': 'B', 'args': {'provider': CUDA}},
            {'cat': 'Node', 'ph': 'X', 'args': {}},
            {'cat': 'Node', 'ph': 'X', 'args': {'provider': CPU}},
        ]
        self.assertEqual(_provider_events(events), {CPU: 1})

    def test_failed_and_skipped_cases_are_separate_and_paths_are_redacted(self):
        with TemporaryDirectory() as folder, patch('scripts.validate_hardware.hardware', return_value={}):
            with patch('scripts.validate_hardware.nvidia_snapshot', return_value=[]):
                report = Report(Path(folder), [Path(folder)])
                report.case('missing', lambda: skip('Fixture unavailable'))

                def failure():
                    raise RuntimeError(f'Cannot open {folder}/sample.cr2')

                report.case('decode', failure)
                report.finish()
                body = report.path.read_text(encoding='utf-8')
                self.assertNotIn(folder, body)
                data = json.loads(body)
                self.assertEqual(data['status'], 'fail')
                self.assertEqual([case['status'] for case in data['cases']], ['skipped', 'fail'])

    def test_inventory_and_other_gpu_provider_do_not_verify_rtx_cuda(self):
        with TemporaryDirectory() as folder, patch('scripts.validate_hardware.hardware', return_value={
            'system': 'Windows', 'cpu': 'Test CPU', 'nvidia': [{'name': 'NVIDIA GeForce RTX 3080'}],
        }):
            report = Report(Path(folder), [])
            result = device_evidence(report, None, {'executed_providers': [CPU], 'available': [CUDA, CPU]})
            self.assertTrue(result['windows_rtx_3080_inventory'])
            self.assertFalse(result['cuda_rtx_3080_single_device_measured'])
            result = device_evidence(report, None, {'executed_providers': ['DmlExecutionProvider']})
            self.assertTrue(result['directml_operator_profile'])
            self.assertFalse(result['cuda_operator_profile'])
            with patch.dict(os.environ, {'CUDA_VISIBLE_DEVICES': '1'}):
                result = device_evidence(report, None, {'executed_providers': [CUDA]})
                self.assertTrue(result['cuda_operator_profile'])
                self.assertFalse(result['cuda_rtx_3080_single_device_measured'])


if __name__ == '__main__':
    unittest.main()
