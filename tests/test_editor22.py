from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import numpy as np
from numpy.testing import assert_array_equal, assert_allclose

from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, decode_state, encode_state, file_signature
from tone_relay.imaging import LightMask, Optics, render_mask_requests
from tone_relay.retouch import _local_skin_exposure


class CatalogAndMasksTests(TestCase):
    def test_catalog_marks_ignore_stale_revisions_and_do_not_modify_input(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'frame.RAF'
            path.write_bytes(b'fixture data')
            source = file_signature(path)
            store = EditStore(Path(directory) / 'edits.sqlite3')
            mark = CatalogMark(4, 'Portrait QA')
            store.save_many([], marks=[(path, source, 9, mark)])
            store.save_many([], marks=[(path, source, 3, CatalogMark(5, 'older'))])
            self.assertEqual(store.read_marks([path]), {path: mark})
            self.assertTrue(mark.matches(4, 'portrait'))
            self.assertFalse(mark.matches(5, 'portrait'))
            self.assertEqual(store.read_many([path]), {})
            self.assertEqual(path.read_bytes(), b'fixture data')
            path.write_bytes(b'different source bytes')
            self.assertEqual(store.read_marks([path]), {})

    def test_matte_combination_roundtrips_and_matches_preview_and_tile(self):
        a = np.array([[0., .2, .7, 1.], [1., .6, .3, 0.]], np.float32)
        b = np.array([[.1, .3, .9, 0.], [1., .8, .2, .6]], np.float32)
        variants = {'union': np.maximum(a, b), 'intersection': np.minimum(a, b),
                    'subtract': np.maximum(a - b, 0.)}
        for operation, expected in variants.items():
            with self.subTest(operation=operation):
                mask = LightMask('subject', (0., 0.), (1., 1.), feather=0.,
                                 operation=operation, operand='sky')
                optics = Optics(masks=(mask,))
                self.assertEqual(decode_state(encode_state(EditSettings(optics=optics))).optics, optics)
                self.assertEqual({request.kind for request in render_mask_requests(optics)}, {'subject', 'sky'})
                primary, operand = mask.matte_inputs({'subject': a, 'sky': b})
                assert_allclose(mask.coverage(a.shape, matte=primary, operand=operand), expected, atol=1e-7)
                assert_allclose(mask.coverage(a.shape, 1, 2, matte=primary, operand=operand), expected[1:], atol=1e-7)

    def test_dodge_and_burn_are_independent_and_exclude_non_skin(self):
        x, y = np.meshgrid(np.arange(192), np.arange(140))
        skin = ((x > 25) & (x < 160) & (y > 16) & (y < 124)).astype(np.float32)
        shadow = np.exp(-((x - 67)**2 + (y - 69)**2) / 150)
        highlight = np.exp(-((x - 121)**2 + (y - 69)**2) / 150)
        field = (.53 - .06 * shadow + .08 * highlight).astype(np.float32)
        rgb = np.stack((field * 1.05, field, field * .91), axis=-1)
        faces = np.zeros((1, 15), np.float32)
        faces[0, 2] = .63
        dodge = _local_skin_exposure(rgb, skin, skin, faces, 1., 0., 1.)
        burn = _local_skin_exposure(rgb, skin, skin, faces, 0., 1., 1.)
        self.assertGreater(dodge[69, 67], .025)
        self.assertLess(burn[69, 121], -.025)
        assert_array_equal(dodge[skin == 0], 0.)
        assert_array_equal(burn[skin == 0], 0.)
        self.assertGreaterEqual(dodge.min(), 0.)
        self.assertLessEqual(burn.max(), 0.)


if __name__ == '__main__':
    import unittest
    unittest.main()
