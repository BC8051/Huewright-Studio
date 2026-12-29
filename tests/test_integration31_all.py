"""What the four branches of 3.1 do to each other: glow of version 2, the match on parts, mask items, settings beside the photo,
the eyes. (docs/studio/INTEGRATION-3.1.md, second part)"""
from dataclasses import replace
import os
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np

from tone_relay import edit_state, glow2, imaging, mask_grade
from tone_relay.color import Color, build_cube
from tone_relay.edit_state import EditSettings, decode_state, encode_state, feature_levels
from tone_relay.imaging import LightMask, Optics, render_color

PLAIN = build_cube(None, 1., 1., 0., Color())


class Parts:
    """In place of a match on parts: what it lays on the photo is pure `colour`, on the left half."""
    layers = ('one',)

    def __init__(self, colour):
        self.colour, self.asked = np.array(colour, np.float32), 0

    def mix(self, pixels, guide, plain, shape, y, stop, guard=None, kept=None):
        out = plain.copy()
        out[:, :shape[1] // 2] = np.where(out[:, :shape[1] // 2].max(-1, keepdims=True) > .5, self.colour, out[:, :shape[1] // 2])
        return out

    def whole(self, image, cube):
        self.asked += 1
        from tone_relay.color import apply_cube
        return self.mix(image, image, apply_cube(image, cube), image.shape[:2], 0, image.shape[0])


def lamp():
    """A dark picture with a white lamp in its left half."""
    frame = np.full((240, 360, 3), 1500, np.uint16)
    frame[100:130, 80:110] = 65535
    return frame


class GlowOfAMatchOnParts(unittest.TestCase):
    def test_the_glow_has_the_colour_the_match_gave_to_the_lamp(self):
        for effect in ({'glow': 1.}, {'bloom': 1.}, {'diffusion_amount': 1., 'diffusion_mode': 'black_mist'}):
            optics = Optics(glow_model=glow2.VERSION, **effect)
            parts = Parts((1., .05, .05))
            red = render_color(lamp(), PLAIN, optics, use_gpu=False, parts=parts).astype(int)
            white = render_color(lamp(), PLAIN, optics, use_gpu=False).astype(int)
            beside = np.s_[112:118, 114:118]                    # (dark in the photo: all that is there is the glow)
            self.assertGreater(parts.asked, 0)
            added = red[beside].mean((0, 1)) - 1500
            self.assertGreater(added[0], 1500, effect)
            self.assertLess(added[1], added[0] * .5, effect)
            same = white[beside].mean((0, 1)) - 1500
            self.assertLess(abs(same[0] - same[1]), .02 * same[0], effect)

    def test_the_former_glow_sees_the_match_as_well(self):
        parts = Parts((1., .05, .05))
        render_color(lamp(), PLAIN, Optics(bloom=1.), use_gpu=False, parts=parts)
        self.assertGreater(parts.asked, 0)


class MasksAndNoiseReduction(unittest.TestCase):
    def test_a_mask_with_detail_is_found_where_the_window_finds_it(self):
        """Before the noise reduction; the file of a photo whose masks are of 3.0.1 keeps its pixels (after it)."""
        frame, calmed, asked = lamp(), lamp() // 2, []

        def look(image, *args, **keys):
            asked.append(int(image.max()))
            return {'subject': np.full(image.shape[:2], .5, np.float32)}
        wheels = (replace(mask_grade.WHEELS[0], luminance=.4), *mask_grade.WHEELS[1:])
        with patch.object(imaging, 'resolve_render_mattes', look), patch('tone_relay.denoise.denoise_rgb', lambda *a, **k: calmed):
            for changes, expected in (({'exposure': .5}, calmed), ({'exposure': 0., 'texture': .5}, frame),
                                      ({'exposure': 0., 'clarity': .5}, frame), ({'exposure': .5, 'wheels': wheels}, frame)):
                asked.clear()
                mask = LightMask('subject', (0., 0.), (1., 1.), **changes)
                render_color(frame, PLAIN, Optics(denoise=.5, masks=(mask,)), use_gpu=False, depth=None)
                self.assertEqual(asked, [int(expected.max())], changes)


class RecordsOfAllOfThem(unittest.TestCase):
    def test_every_new_setting_together_is_stored_and_named(self):
        wheels = (replace(mask_grade.WHEELS[0], saturation=.4), *mask_grade.WHEELS[1:])
        state = EditSettings(optics=Optics(glow=.5, glow_model=2, masks=(LightMask('radial', (.5, .5), (.7, .7), texture=.4, clarity=-.2, wheels=wheels),)))
        state = replace(state, portrait=replace(state.portrait, eye_veins=.5))
        back = decode_state(encode_state(state))
        self.assertEqual(back.optics, state.optics)
        self.assertEqual(back.portrait, state.portrait)
        levels = feature_levels(state)
        self.assertEqual({name: levels.get(name) for name in ('glow', 'masks', 'eye_veins')},
                         {'glow': 2, 'masks': 3, 'eye_veins': 1})
        self.assertLessEqual(set(levels), set(edit_state.FEATURES))
        self.assertTrue(all(levels[name] <= edit_state.FEATURES[name] for name in levels))


if __name__ == '__main__':
    unittest.main()
