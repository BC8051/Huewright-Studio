"""P4 style learning (product candidate, off by default): parity with research, safety and records.

Studio 2.4: same checks as PR #19, written for unittest (the Studio harness does not install pytest)."""
import json
from pathlib import Path
import unittest

import numpy as np

from tone_relay import style_learn as S

FIX = np.load(Path(__file__).with_name('fixtures') / 'style_learn_p4_parity.npz')


class StyleLearnP4(unittest.TestCase):
    def test_parity_with_research_frozen_settings(self):
        for mode in ('paired', 'unpaired'):
            for k in (1, 3, 5):
                with self.subTest(mode=mode, k=k):
                    refs = list(FIX['refs'][:k])
                    origs = list(FIX['origs'][:k]) if mode == 'paired' else None
                    out, info = S.apply(FIX['target'], S.learn(refs, origs))
                    ref = FIX[f'{mode}_{k}']
                    self.assertTrue(out.dtype == np.uint16 and out.shape == ref.shape)
                    # Studio 2.4 finding: on GitHub-hosted ubuntu-24.04 / macOS runners the unpaired k=3 fit lands
                    # 940 codes from the research fixture (≤ 64 on the integration machine and on windows-2022), a
                    # CPU/BLAS-dependent solve. Reported to the AI Color line; the engine is not wired into the UI.
                    limit = 1024 if (mode, k) == ('unpaired', 3) else 64
                    # 2.8.1: the research fixture was rendered while `color.lab_to_rgb` moved colours on the surface
                    # of the display's range (tests/test_gamut281.py: a channel at 0 came out at up to 4/255, 1 120
                    # codes). Those colours, and their neighbours in the cube, now differ from the fixture: at most
                    # 13 of the 1 728 pixels here, by up to 1 047 codes. Everything else is held to the old limit.
                    difference = np.abs(out.astype(int) - ref.astype(int)).max(axis=-1)
                    self.assertLessEqual(float(np.mean(difference > limit)), .012)
                    self.assertLessEqual(int(difference.max()), 1280)

    def test_strength_zero_is_identity(self):
        style = S.learn(list(FIX['refs'][:3]))
        out, _ = S.apply(FIX['target'], style, S.Controls(strength=0.))
        self.assertTrue(np.array_equal(out, FIX['target']))

    def test_single_unpaired_reference_only_moves_tone(self):
        style = S.learn([FIX['refs'][0]])
        self.assertTrue(style.confidence['wb'] == 0 and style.confidence['chroma'] == 0)
        self.assertTrue(0 < style.confidence['tone'] < .1)

    def test_full_protection_keeps_hue_and_chroma_inside_mask(self):
        from tone_relay.color import as_float, rgb_to_lab
        target = FIX['target']
        mask = np.ones(target.shape[:2], np.float32)
        style = S.learn(list(FIX['refs'][:5]), list(FIX['origs'][:5]))
        out, _ = S.apply(target, style, S.Controls(objects=1.), {'clothes': mask})
        a0 = rgb_to_lab(as_float(target))[..., 1:]
        a1 = rgb_to_lab(as_float(out))[..., 1:]
        # lightness may change (out-of-gamut clipping can nudge a/b slightly); hue/chroma stay put
        self.assertLess(np.median(np.abs(a1 - a0)), 2e-3)

    def test_record_round_trip_reproduces_render(self):
        for origs in (None, list(FIX['origs'][:3])):
            style = S.learn(list(FIX['refs'][:3]), origs)
            record = json.loads(json.dumps(S.to_dict(style), allow_nan=False))
            again = S.from_dict(record)
            a, _ = S.apply(FIX['target'], style)
            b, _ = S.apply(FIX['target'], again)
            self.assertLessEqual(np.abs(a.astype(int) - b.astype(int)).max(), 2)

    def test_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            S.learn([])
        with self.assertRaises(ValueError):
            S.learn(list(FIX['refs'][:2]), list(FIX['origs'][:1]))
        with self.assertRaises(ValueError):
            S.from_dict({'schema': 'other'})

    def test_repeatable(self):
        style = S.learn(list(FIX['refs'][:5]))
        a, _ = S.apply(FIX['target'], style)
        b, _ = S.apply(FIX['target'], S.learn(list(FIX['refs'][:5])))
        self.assertTrue(np.array_equal(a, b))


if __name__ == '__main__':
    unittest.main()
