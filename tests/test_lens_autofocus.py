"""Task A (2.4.1): auto_focus 2 keeps the face in focus when a nearer part of the subject is the depth peak."""
import unittest
from dataclasses import asdict, replace

import numpy as np

from tone_relay.lens_blur import LensBlur, decode_lens, focus_range, signed_coc, subject_focus_v2


def portrait(h=300, w=200):
    """A standing subject whose outstretched hand (lower half) is much nearer than the face."""
    depth = np.full((h, w), .2, np.float32)                   # far background
    subject = np.zeros((h, w), np.float32)
    subject[40:280, 60:140] = 1.
    depth[40:280, 60:140] = np.linspace(.45, .62, 240)[:, None]    # body: head .45 … legs .62
    depth[150:250, 60:140] = .95                              # hand / prop: the dominant near peak
    face = (.35, 50 / h, .3, 50 / h)                         # x, y, w, h normalised (rows 50-100)
    return depth, subject, (face,)


class AutoFocus(unittest.TestCase):
    def test_old_edits_keep_rule_one(self):
        self.assertEqual(LensBlur().auto_focus, 1)
        self.assertEqual(decode_lens({'enabled': True}).auto_focus, 1)
        self.assertEqual(decode_lens({'enabled': True, 'auto_focus': 7}).auto_focus, 1)
        two = replace(LensBlur(enabled=True), auto_focus=2)
        self.assertEqual(decode_lens(asdict(two)).auto_focus, 2)

    def test_rule_one_unchanged_and_ignores_faces(self):
        depth, subject, faces = portrait()
        s = LensBlur(enabled=True, mode='subject')
        self.assertEqual(focus_range(depth, s, subject), focus_range(depth, s, subject, faces))

    def test_rule_two_keeps_the_face_sharp(self):
        depth, subject, faces = portrait()
        s = LensBlur(enabled=True, mode='subject', auto_focus=2)
        v1 = focus_range(depth, replace(s, auto_focus=1), subject)
        v2 = focus_range(depth, s, subject, faces)
        face = np.s_[60:90, 80:120]
        self.assertTrue(np.abs(signed_coc(depth[face], v1)).max() > .05)    # 2.4.0 blurs the face here
        self.assertEqual(float(np.abs(signed_coc(depth[face], v2)).max()), 0.)
        self.assertLess(v2[0], .45)
        background = np.s_[0:30, 0:40]
        self.assertTrue((np.abs(signed_coc(depth[background], v2)) > 0).all())    # still blurs the background

    def test_no_subject_falls_back_with_a_note(self):
        depth, _, _ = portrait()
        s = LensBlur(enabled=True, mode='subject', auto_focus=2)
        interval, note = subject_focus_v2(depth, s, np.zeros_like(depth))
        self.assertEqual(interval, focus_range(depth, replace(s, auto_focus=1), np.zeros_like(depth)))
        self.assertTrue(note)

    def test_manual_and_area_modes_unaffected(self):
        depth, subject, faces = portrait()
        for mode in ('manual', 'area'):
            s = LensBlur(enabled=True, mode=mode, low=.3, high=.6, region=(.5, .2, .5, .2))
            self.assertEqual(focus_range(depth, s, subject, faces),
                             focus_range(depth, replace(s, auto_focus=2), subject, faces))


if __name__ == '__main__':
    unittest.main()
