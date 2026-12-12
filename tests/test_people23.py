"""Exercise mask ownership, suggestion safety, cancellation and fixed model assets."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np

from tone_relay import people
from tone_relay.builtin_models import FILES


class PeopleTest(TestCase):
    def test_weights_match_build_manifest_and_corruption_is_rejected(self):
        root = Path(__file__).resolve().parents[1]
        tracked = json.loads((root / 'SOURCE_ASSETS.json').read_text(encoding='utf-8'))['files']
        for filename, record in FILES.items():
            expected = tracked['tone_relay/assets/' + filename]
            self.assertEqual(record['sha256'], expected['sha256'])
            self.assertEqual(record['size'], expected['size'])
        with TemporaryDirectory() as directory:
            model = Path(directory) / 'asset'
            model.write_bytes(b'broken')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                people._check_weight(model, 6, 0, sha256(b'actual').hexdigest())

    def test_distinct_soft_masks_and_primary_not_center_only(self):
        photo = np.zeros((100, 180, 3), np.float32)
        a = people._Instance(.92, np.ones((75, 35), np.float32), 2, 6, 2625)
        b = people._Instance(.76, np.ones((25, 15), np.float32), 84, 48, 375)
        c = people._Instance(.80, np.ones((25, 16), np.float32), 95, 48, 400)
        repeated = people._Instance(.83, a.mask*.9, 2, 6, 2625)
        results = people._instances(photo, [a, b, c, repeated])
        self.assertEqual(len(results), 3)
        self.assertTrue(results[0].protected)
        self.assertFalse(results[1].protected)
        self.assertLess(results[0].mask.max(), 1.)
        self.assertTrue((sum(p.mask > 0 for p in results) <= 1).all())
        for p in results:
            self.assertEqual(p.mask.dtype, np.float32)
            x, y = p.pin
            self.assertGreaterEqual(p.mask[round(y*99), round(x*179)], .5)
        self.assertTrue((photo == 0).all())

    def test_reject_oversized_input_and_stop_between_tiles(self):
        with self.assertRaises(ValueError):
            people.detect_people(np.zeros((30, 4096, 3), np.uint8))
        progress = []
        image = np.zeros((180, 260, 3), np.uint16)
        with patch.object(people, '_verify_weights'), patch.object(people, '_people', return_value=()) as model:
            output = people.detect_people(image, lambda i, n: progress.append(i), lambda: len(progress) == 2)
        self.assertEqual(output, [])
        self.assertEqual(model.call_count, 2)
        self.assertEqual(progress, [1, 2])

    def test_no_missing_edges_in_tiling(self):
        for h, w in ((800, 1200), (478, 320), (90, 1800)):
            covered = np.zeros((h, w), bool)
            for x, y, right, bottom in list(people._tiles(h, w))[1:]:
                covered[y:bottom, x:right] = True
            self.assertTrue(covered.all())
