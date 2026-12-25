"""Regression checks for model selection, metadata and subject cache coherence."""
from dataclasses import asdict
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from tone_relay.ai_masks import resolve_ai_mattes
from tone_relay.birefnet import SIDE, input_tensor, output_probability
from tone_relay.model_store import BIREFNET, DEPTH_FP32, DEPTH_Q4, FULL_PACKAGE_MODELS, ModelStore, REGISTRY, SUBJECT


class ProfileTests(unittest.TestCase):
    def test_profile_preserves_manual_choice_and_rollback(self):
        with TemporaryDirectory() as folder:
            manager = ModelStore(folder)
            with (patch.object(manager, 'bundled_directory', return_value=Path(folder)),
                  patch.object(manager, 'installed', return_value=False),
                  patch('tone_relay.model_store.physical_memory_mib', return_value=8192)):
                self.assertIs(manager.active('subject'), BIREFNET)      # 2.8: the fine network is the default where it fits
                self.assertIs(manager.active('depth'), DEPTH_FP32)
                manager.set_quality_profile('professional')
                self.assertEqual(ModelStore(folder).quality_profile(), 'professional')
                self.assertIs(manager.active('subject'), BIREFNET)
                manager.activate(SUBJECT)
                manager.set_quality_profile('maximum')
                self.assertIs(manager.active('subject'), SUBJECT)
                manager.rollback('subject')
                self.assertIs(manager.active('subject'), BIREFNET)
                manager.set_quality_profile('lite')
                self.assertIs(manager.active('depth'), DEPTH_Q4)
            with (patch.object(manager, 'bundled_directory', return_value=Path(folder)),
                  patch('tone_relay.model_store.physical_memory_mib', return_value=4096)):
                manager.deactivate('subject')
                manager.set_quality_profile('maximum')
                self.assertIs(manager.active('subject'), SUBJECT)
                self.assertFalse(manager.model_fits(BIREFNET))

    def test_corrupt_preference_does_not_remove_legacy_fallback(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'subject').mkdir()
            (root / 'subject' / 'active.json').write_text('{"current": [], "previous": {}}')
            (root / 'quality.json').write_text('{"profile": []}')
            manager = ModelStore(root)
            with (patch.object(manager, 'bundled_directory', return_value=root),
                  patch('tone_relay.model_store.physical_memory_mib', return_value=4096)):     # (too little for BiRefNet)
                self.assertEqual(manager.quality_profile(), 'balanced')
                self.assertIs(manager.active('subject'), SUBJECT)
                self.assertFalse(manager.can_rollback('subject'))

    def test_benchmark_requires_finite_seconds_and_persists_without_photo_identity(self):
        with TemporaryDirectory() as folder:
            manager = ModelStore(folder)
            manager.record_benchmark(BIREFNET, 'CPU', (1024, 1024), 7.2, 6.4)
            result = ModelStore(folder).last_benchmark(BIREFNET)
            self.assertEqual(result['provider'], 'CPU')
            self.assertEqual(result['height'], 1024)
            self.assertEqual(result['repeat_seconds'], 6.4)
            self.assertEqual(set(result), {'utc', 'provider', 'height', 'width', 'first_seconds', 'repeat_seconds'})
            with self.assertRaises(ValueError):
                manager.record_benchmark(BIREFNET, 'CPU', (1024, 1024), float('nan'), 0.)

    def test_registry_and_embedded_inventory_match_runtime(self):
        root = Path(__file__).resolve().parents[1]
        declared = json.loads((root / 'MODEL_REGISTRY.json').read_text(encoding='utf-8'))
        table = {(item['family'], item['version']): item for item in declared}
        self.assertEqual(set(table), {(model.family, model.version) for model in REGISTRY})
        for model in REGISTRY:
            item = table[model.family, model.version]
            optional = 'url', 'member', 'archive_size', 'archive_sha256'      # left out where a file has none
            expected = [{k: v for k, v in asdict(part).items() if k not in optional or v}
                        for part in model.files]
            self.assertEqual(item['files'], expected)
            self.assertEqual(item['license'], model.license)
        self.assertIn(BIREFNET, FULL_PACKAGE_MODELS)


class SubjectTests(unittest.TestCase):
    def test_birefnet_input_is_rgb_imagenet_and_output_validated(self):
        image = np.zeros((18, 32, 3), dtype=np.uint16)
        image[..., 0] = 65535
        tensor = input_tensor(image)
        self.assertEqual(tensor.shape, (1, 3, SIDE, SIDE))
        self.assertEqual(tensor.dtype, np.float32)
        self.assertTrue(tensor.flags.c_contiguous)
        np.testing.assert_allclose(tensor[0, :, 0, 0],
                                   [(1. - .485) / .229, -.456 / .224, -.406 / .225], rtol=1e-6)
        logits = np.zeros((1, 1, SIDE, SIDE), np.float32)
        self.assertTrue((output_probability(logits) == .5).all())
        logits[0, 0, 2, 2] = np.nan
        with self.assertRaises(ValueError):
            output_probability(logits)
        with self.assertRaises(ValueError):
            output_probability(logits[:, :, :-1])

    def test_subject_and_inverse_share_inference_and_model_change_refreshes_cache(self):
        image = np.full((14, 18, 3), 20000, dtype=np.uint16)
        masks = tuple(SimpleNamespace(kind=key) for key in ('subject', 'background'))
        cache = {}
        selects = ((SUBJECT, Path('old')), (SUBJECT, Path('old')),
                   (BIREFNET, Path('new')), (BIREFNET, Path('new')))
        old = np.full((3, 4), .17, np.float32)
        new = np.full((3, 4), .79, np.float32)
        with (patch('tone_relay.ai_masks._selected_subject', side_effect=selects),
              patch('tone_relay.ai_masks.subject_probability', side_effect=[
                  (old, 'CPU', SUBJECT), (new, 'CPU', BIREFNET)]) as infer):
            first = resolve_ai_mattes(image, masks, cache, gpu=False)
            updated = resolve_ai_mattes(image, masks, cache, gpu=False)
        self.assertEqual(infer.call_count, 2)
        np.testing.assert_allclose(updated['subject'] + updated['background'], 1.)
        self.assertGreater(float(updated['subject'].mean()), float(first['subject'].mean()))
        np.testing.assert_allclose(updated['subject'], .79, atol=1e-6)


if __name__ == '__main__':
    unittest.main()
