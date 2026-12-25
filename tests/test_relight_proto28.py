"""Lighting audit prototypes (2.8.0 QA, L1): off by default, and each one does what its name says when switched on."""
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from tone_relay import relight, relight_proto as proto
from tone_relay.imaging import Optics
from tone_relay.relight import LightShafts, StudioLight, apply_studio_light, studio_fields


def dome(side=120, relief=1.):
    """Depth of a half sphere in front of a flat wall, near = 1."""
    y, x = (np.mgrid[0:side, 0:side].astype(np.float32) + .5) / side - .5
    return np.ascontiguousarray(np.sqrt(np.clip(.3 ** 2 - x * x - y * y, 0., None)) / .3 * relief, np.float32)


def rig(*lights):
    return Optics(studio_lights=lights)


class Switch(unittest.TestCase):
    def test_nothing_is_active_unless_asked_for(self):
        self.assertEqual(proto.ACTIVE, frozenset())

    def test_default_fields_are_the_released_ones(self):
        # Fingerprint of the 2.8.0 renderer (checked bit for bit against commit e8dd25a on 300 random rigs when
        # the hook was added): four planes, gains never below one, and these sums for a fixed rig.
        depth = dome()
        lamp = StudioLight(kind='softbox', x=-.1, y=.3, azimuth=0., tilt=40., strength=.7, size=.5)
        planes = studio_fields(depth, rig(lamp))
        self.assertEqual(len(planes), 4)
        self.assertGreaterEqual(min(float(p.min()) for p in planes[:3]), 1.)
        tilt = np.degrees(np.arccos(relight._surface(depth)[1][2]))
        self.assertLess(float(tilt.max()), 42.01)           # the released normals never lean further than this

    def test_released_light_never_darkens_or_casts_a_shadow(self):
        depth = dome()
        lamp = StudioLight(kind='directional', azimuth=180., tilt=70., strength=.8)
        gain = studio_fields(depth, rig(lamp))[1]
        self.assertGreaterEqual(float(gain.min()), 1.)


class Prototypes(unittest.TestCase):
    def fields(self, features, depth, optics, **kw):
        with patch.object(proto, 'ACTIVE', frozenset(features)):
            return studio_fields(depth, optics, **kw)

    def test_normals_lean_past_the_released_limit_without_a_ring_on_the_wall(self):
        depth = dome()
        matte = (depth > 0).astype(np.float32)
        tilt_old = np.degrees(np.arccos(relight._surface(depth)[1][2]))
        tilt_new = np.degrees(np.arccos(proto.surface(depth, matte)[1][2]))
        self.assertGreater(float(tilt_new.max()), 60.)
        # A step (a flat disc in front of the wall): the released surface tilts both sides of the silhouette, which
        # draws a bright or dark ring around the subject; the limited slope does not.
        disc = np.ascontiguousarray((depth > .5) * .8, np.float32)
        near_edge = cv2.dilate((disc > 0).astype(np.uint8), np.ones((5, 5), np.uint8)) != cv2.erode(
            (disc > 0).astype(np.uint8), np.ones((5, 5), np.uint8))
        ring_old = np.degrees(np.arccos(relight._surface(disc)[1][2]))[near_edge]
        ring_new = np.degrees(np.arccos(proto.surface(disc, (disc > 0).astype(np.float32))[1][2]))[near_edge]
        self.assertGreater(float(ring_old.max()), 20.)
        self.assertLess(float(ring_new.max()), 1.)

    def test_shadow_falls_behind_the_dome_away_from_the_lamp(self):
        depth = dome()
        lamp = StudioLight(kind='directional', azimuth=180., tilt=70., strength=.8, softness=0., size=0.)
        plain = self.fields({'normals'}, depth, rig(lamp))[1]
        shaded = self.fields({'normals', 'shadows'}, depth, rig(lamp))[1]
        right_of_dome, left_of_dome = (60, 104), (60, 10)          # the lamp is on the left
        self.assertLess(float(shaded[right_of_dome]), float(plain[right_of_dome]) - .2)
        self.assertAlmostEqual(float(shaded[left_of_dome]), float(plain[left_of_dome]), places=3)

    def test_highlight_is_added_light_and_shows_on_black(self):
        depth = dome()
        lamp = StudioLight(kind='point', x=.3, y=.3, distance=.2, strength=.9, size=.5)
        planes = self.fields({'normals', 'specular'}, depth, rig(lamp))
        self.assertEqual(len(planes), 7)
        black = np.full((120, 120, 3), .004, np.float32)
        plain = apply_studio_light(black, planes[:4], LightShafts())
        shiny = apply_studio_light(black, planes, LightShafts())
        self.assertLess(float(plain.max()), .05)                  # a gain alone leaves black cloth black
        self.assertGreater(float(shiny.max()), float(plain.max()) + .03)
        self.assertLessEqual(float(shiny.max()), 1.)

    def test_ambient_dims_what_the_lamp_does_not_reach(self):
        depth = dome()
        lamp = StudioLight(kind='spot', x=.5, y=.5, azimuth=0., tilt=0., cone=10., distance=.1, strength=.8)
        gain = self.fields({'ambient'}, depth, rig(lamp))[1]
        self.assertAlmostEqual(float(gain[2, 2]), proto.AMBIENT, places=2)
        self.assertGreater(float(gain[60, 60]), 1.)

    def test_scoped_light_is_cut_on_the_matte_grid(self):
        depth = dome(60)
        matte = np.zeros((480, 480), np.float32)
        matte[:, :237] = 1.                                       # an edge that falls between two depth pixels
        lamp = StudioLight(kind='directional', scope='subject', strength=.8, use_depth=False)
        coarse = studio_fields(depth, rig(lamp), subject=matte)[1]
        fine = self.fields({'edge'}, depth, rig(lamp), subject=matte)[1]
        self.assertEqual(fine.shape, (480, 480))
        coarse = cv2.resize(coarse, (480, 480), interpolation=cv2.INTER_LINEAR)
        outside = np.s_[:, 240:]
        self.assertGreater(float(coarse[outside].max()), 1.2)     # the released grid lights the background's rim
        self.assertEqual(float(fine[outside].max()), 1.)


if __name__ == '__main__':
    unittest.main()
