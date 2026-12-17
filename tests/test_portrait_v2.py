# Studio 2.4 integration copy of research/portrait-engine-v2 tests (Lab GUI tests skip here).
"""Portrait Engine V2: geometry, corrections and persistence (no models), plus model-backed checks that are
skipped - and reported as skipped - when the research weights are not installed."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cv2
import numpy as np

from tone_relay.portrait_v2 import body_dense, body_reshape, layer, matting, coords, engine, flyaway, skin, face_reshape, face_topology as T, facemesh, models, schema, store, surface, warp
from tone_relay.portrait_v2.parsing import INDEX

ASSETS = Path(__file__).resolve().parents[1] / 'tone_relay' / 'assets'
FIXTURE = ASSETS / 'demo_source.jpg'           # NASA portrait (public domain), part of the bundled assets
HAVE_MODELS = all(models.available(k) for k in ('person_ins_s', 'wholebody_m', 'parsing_b2', 'face_mesh', 'yunet'))


class Coordinates(unittest.TestCase):
    def test_exif_matrices_match_real_pixel_moves(self):
        sensor = np.arange(5 * 7, dtype=np.float32).reshape(5, 7)          # height 5, width 7
        moves = {1: lambda a: a, 2: np.fliplr, 3: lambda a: np.rot90(a, 2), 4: np.flipud, 5: lambda a: a.T,
                 6: lambda a: np.rot90(a, -1), 7: lambda a: np.rot90(a, 2).T, 8: lambda a: np.rot90(a, 1)}
        for orientation, move in moves.items():
            upright = move(sensor)
            self.assertEqual(coords.oriented_size(orientation, 7, 5), upright.shape[::-1])
            matrix = coords.exif_matrix(orientation, 7, 5)
            for y in range(5):
                for x in range(7):
                    ox, oy = np.rint(coords.apply(matrix, (x, y))).astype(int)
                    self.assertEqual(upright[oy, ox], sensor[y, x], (orientation, x, y))

    def test_chain_round_trip_and_preview_agrees_with_resize(self):
        frame = coords.photo_frame((6000, 4000), 6, crop=(300, 500, 3000, 4500), rotate=3.5, mirror=True, preview_long_side=1080)
        pts = np.array(((10.25, 20.5), (3999.0, 5999.0), (1234.5, 4321.25)))
        there = frame.map(pts, 'sensor', 'preview')
        np.testing.assert_allclose(frame.map(there, 'preview', 'sensor'), pts, atol=1e-6)
        # A point marked on the preview lands on the same content at full resolution.
        image = np.zeros((400, 600), np.float32)
        cv2.circle(image, (431, 157), 9, 1., -1)
        small = cv2.resize(image, (150, 100), interpolation=cv2.INTER_AREA)
        cy, cx = np.array(np.nonzero(small > .2)).mean(1)
        full = coords.apply(np.linalg.inv(coords.scale_matrix((600, 400), (150, 100))), (cx, cy))
        self.assertLess(np.linalg.norm(full - (431, 157)), 1.0)

    def test_normalized_convention_matches_legacy(self):
        size = (801, 601)
        np.testing.assert_allclose(coords.from_normalized(coords.to_normalized((800, 600), size), size), (800, 600))


def synthetic_person(view='front', arm_over_chest=False):
    """A drawn silhouette with known geometry. Used only to test the measuring code, never as quality evidence."""
    h, w = 520, 360
    mask = np.zeros((h, w), np.uint8)
    pts = np.zeros((133, 2), np.float32)
    score = np.zeros(133, np.float32)
    def joint(i, x, y):
        pts[i] = (x, y)
        score[i] = .9
    if view == 'front':
        joint(5, 230, 150); joint(6, 130, 150); joint(11, 210, 320); joint(12, 150, 320)
        cv2.rectangle(mask, (120, 140), (240, 330), 1, -1)                  # torso 120 px wide
        joint(7, 262, 230); joint(8, 98, 230); joint(9, 266, 310); joint(10, 94, 310)
        cv2.line(mask, (244, 150), (262, 230), 1, 26); cv2.line(mask, (262, 230), (266, 310), 1, 22)
        cv2.line(mask, (116, 150), (98, 230), 1, 26); cv2.line(mask, (98, 230), (94, 310), 1, 22)
        joint(0, 180, 90); joint(1, 190, 82); joint(2, 170, 82); joint(3, 202, 90); joint(4, 158, 90)
    else:                                                                    # profile, facing image right
        joint(5, 178, 150); joint(6, 182, 150); joint(11, 180, 320); joint(12, 180, 320)
        cv2.rectangle(mask, (140, 140), (215, 330), 1, -1)                  # back at x=140, front at x=215
        cv2.ellipse(mask, (215, 205), (22, 34), 0, 0, 360, 1, -1)           # bust apex at x=237, y=205
        joint(7, 176, 235); joint(8, 180, 235); joint(9, 172, 315); joint(10, 178, 315)   # arms hang over the side
        joint(0, 222, 95); joint(3, 185, 92)
        if arm_over_chest:
            joint(7, 250, 205); joint(9, 275, 160)
            cv2.line(mask, (178, 150), (250, 205), 1, 24); cv2.line(mask, (250, 205), (275, 160), 1, 20)
    cv2.circle(mask, (int(pts[0, 0]) - (0 if view == 'front' else 22), 92), 38, 1, -1)
    joint(13, 212, 420); joint(14, 148, 420); joint(15, 212, 505); joint(16, 148, 505)
    if view == 'front':
        cv2.line(mask, (210, 320), (212, 505), 1, 44); cv2.line(mask, (150, 320), (148, 505), 1, 44)
    else:
        pts[[13, 14]] = (180, 420); pts[[15, 16]] = (180, 505)
        cv2.line(mask, (180, 320), (180, 505), 1, 50)
        joint(17, 215, 512); joint(19, 172, 512)
    return pts, score, mask.astype(bool)


class Surface(unittest.TestCase):
    def test_front_chest_is_centred_on_measured_torso_not_on_an_arm(self):
        pts, score, mask = synthetic_person('front')
        label, info, regions = surface.analyze(pts, score, mask, None, (0, 0))
        self.assertEqual(info['view'], 'front')
        chest = regions['chest']
        self.assertTrue(chest.editable)
        self.assertLess(abs(chest.center[0] - 180), 6)
        self.assertTrue(200 < chest.center[1] < 225)
        self.assertEqual(label[int(chest.center[1]), int(chest.center[0])], surface.PART['torso'])
        for name in ('left_upper_arm', 'right_upper_arm', 'left_thigh', 'right_thigh', 'left_calf', 'right_calf'):
            self.assertTrue(regions[name].editable, name)
        self.assertLess(abs(2 * regions['left_thigh'].half_width - 44), 8)   # measured, not assumed
        self.assertLess(regions['waist'].half_width, 95)

    def test_profile_chest_sits_on_the_anterior_surface(self):
        pts, score, mask = synthetic_person('profile')
        _, info, regions = surface.analyze(pts, score, mask, None, (0, 0))
        self.assertEqual(info['view'], 'profile')
        self.assertEqual(info['facing'], 1.)
        chest = regions['chest']
        self.assertTrue(chest.editable, chest.reasons)
        self.assertGreater(chest.center[0], 195)             # in front of the spine (x=180), toward the bust
        self.assertLess(chest.center[0], 237)                # still inside the body
        self.assertLess(abs(chest.center[1] - 205), 22)      # level found from the outline, apex drawn at y=205
        self.assertTrue(mask[int(chest.center[1]), int(chest.center[0])])
        self.assertIn('measured', chest.evidence['level'])

    def test_profile_chest_level_is_only_called_measured_when_the_outline_has_a_peak(self):
        pts, score, mask = synthetic_person('profile')
        label, info, regions = surface.analyze(pts, score, mask, None, (0, 0))
        self.assertTrue(regions['chest'].evidence['level'].startswith('measured'))      # drawn bust apex inside the band
        # Same body with a front that slopes outwards towards the belly and no bust: the largest reach is at the end
        # of the chest band, which is not an apex.
        flat = np.zeros(mask.shape, np.uint8)
        cv2.fillPoly(flat, [np.array(((140, 140), (200, 140), (232, 330), (140, 330)))], 1)
        cv2.line(flat, (180, 320), (180, 505), 1, 50)
        cv2.circle(flat, (200, 92), 38, 1, -1)
        label, info, regions = surface.analyze(pts, score, flat.astype(bool), None, (0, 0))
        chest = regions['chest']
        self.assertTrue(chest.evidence['level'].startswith('prior'), chest.evidence)
        self.assertAlmostEqual(chest.evidence['level_t'], surface.CHEST_PRIOR_T, delta=.05)
        self.assertGreater(chest.center[0], 180)                                         # still on the measured front surface

    def test_arm_in_front_of_profile_chest_is_reported_not_edited_through(self):
        pts, score, mask = synthetic_person('profile', arm_over_chest=True)
        label, _, regions = surface.analyze(pts, score, mask, None, (0, 0))
        chest = regions['chest']
        if chest.center is not None:
            self.assertNotIn(label[int(chest.center[1]), int(chest.center[0])], surface.ARMS)
        self.assertTrue(chest.evidence.get('arm_at_front', 0) > 0 or chest.evidence.get('arm_cover', 0) > 0 or not chest.editable)

    def test_back_view_and_missing_joints_decline_with_a_reason(self):
        pts, score, mask = synthetic_person('front')
        pts[[5, 6]] = pts[[6, 5]]; pts[[11, 12]] = pts[[12, 11]]             # shoulders swapped ...
        score[[0, 1, 2]] = .05                                               # ... and no face: a back view
        _, info, regions = surface.analyze(pts, score, mask, None, (0, 0))
        self.assertTrue(info['back'])
        self.assertFalse(regions['chest'].editable)
        self.assertIn('back view', regions['chest'].reasons[0])
        score[[5, 6]] = 0
        _, _, regions = surface.analyze(pts, score, mask, None, (0, 0))
        self.assertFalse(regions['chest'].editable)
        self.assertTrue(regions['chest'].reasons)

    def test_seated_and_crossed_legs_are_flagged(self):
        pts, score, _ = synthetic_person('front')
        pts[13] = (300, 330); pts[14] = (60, 330)                            # thighs horizontal
        self.assertTrue(surface.leg_state(pts, score)['seated_or_foreshortened'])
        pts, score, _ = synthetic_person('front')
        pts[15], pts[16] = pts[16].copy(), pts[15].copy()                    # calves cross
        self.assertTrue(surface.leg_state(pts, score)['crossed'])


def synthetic_body(view='front', **kw):
    """A schema.Person around the drawn silhouette, with the same surface analysis the engine runs."""
    pts, score, mask = synthetic_person(view, **kw)
    label, info, regions = surface.analyze(pts, score, mask, None, (0, 0))
    h, w = mask.shape
    return schema.Person(id=1, box=np.array((0, 0, w, h), np.float32), score=.9, window=(0, 0, w, h), mask=mask.astype(np.float32),
                         keypoints=pts, keypoint_scores=score, parts=label, others=np.zeros(mask.shape, bool),
                         orientation=info, regions=regions, frame=(w, h))


class BodyReshape(unittest.TestCase):
    def _width(self, field, section):
        left, right = field.forward(np.array((section.left, section.right), np.float32))
        return float(np.linalg.norm(right - left))

    def test_zero_is_identity_and_every_control_reports_its_state(self):
        person = synthetic_body()
        field, report = body_reshape.build_field(person, body_reshape.default_params())
        self.assertIsNone(field)
        state = body_reshape.availability(person)
        self.assertTrue(set(body_reshape.CONTROLS) <= set(state))
        for name in ('leg_length', 'height', 'head_size', 'shoulders', 'neck'):    # every slider of the Lab has a state
            self.assertIn(name, state)
            self.assertTrue(state[name]['editable'] or state[name]['reasons'], name)

    def test_an_object_beside_the_outline_holds_that_side_and_does_not_move(self):
        person = synthetic_body()
        calf = [s for s in person.regions['left_calf'].sections if s.visible]
        middle = calf[len(calf) // 2]
        out = (middle.left - middle.right) / np.linalg.norm(middle.left - middle.right)
        x0, y0, x1, y1 = person.window
        thing = np.zeros(person.mask.shape, bool)                               # something standing against the calf's left outline
        centre = middle.left + out * 9
        cv2.circle(thing.view(np.uint8), (int(centre[0] - x0), int(centre[1] - y0)), 7, 1, -1)
        free, _ = body_reshape.build_field(person, {'calves': [-.8, 0.]})
        self.assertGreater(float(np.linalg.norm(free.sample(middle.left[None]))), 1.5)
        person.objects, person.object_names = thing, ['handbag']
        field, report = body_reshape.build_field(person, {'calves': [-.8, 0.]})
        self.assertIn('an object', report['calves']['held'])
        ys, xs = np.nonzero(thing)
        inside = np.stack((xs + x0, ys + y0), 1).astype(np.float32)
        if field is not None:
            self.assertLess(float(np.linalg.norm(field.sample(inside), axis=1).max()), .75)
            self.assertLess(float(np.linalg.norm(field.sample(middle.left[None]))), .75)     # the outline next to it stays

    def test_calf_width_changes_by_the_requested_fraction_and_only_there(self):
        person = synthetic_body()
        field, report = body_reshape.build_field(person, {'calves': [-.8, 0.]})
        self.assertTrue(report['calves']['applied'], report)
        self.assertGreaterEqual(field.min_jacobian, .3)
        calf = [s for s in person.regions['left_calf'].sections if s.visible]
        middle = calf[len(calf) // 2]
        change = self._width(field, middle) / middle.width - 1
        self.assertAlmostEqual(change, -body_reshape.AMPLITUDE * .8, delta=.05)
        # The other calf, the thighs, the trunk and every joint stay where they were.
        still = [np.array((s.left, s.right)) for name in ('right_calf', 'left_thigh', 'right_thigh', 'left_forearm')
                 for s in person.regions[name].sections if s.visible]
        still += [np.array((s.left, s.right)) for s in person.orientation['torso_sections'] if s.visible]
        moved = np.linalg.norm(field.sample(np.concatenate(still)), axis=1)
        self.assertLess(moved.max(), .75)
        self.assertLess(np.linalg.norm(field.sample(person.keypoints[5:17]), axis=1).max(), .75)

    def test_waist_narrows_and_arms_at_the_sides_follow_instead_of_being_squeezed(self):
        person = synthetic_body()
        field, report = body_reshape.build_field(person, {'waist': -.8})
        self.assertTrue(report['waist']['applied'], report)
        level = person.regions['waist'].evidence['level_t']
        section = min((s for s in person.orientation['torso_sections'] if s.visible), key=lambda s: abs(s.t - level))
        self.assertLess(self._width(field, section), section.width - 6)
        self.assertGreaterEqual(field.min_jacobian, .3)
        top = [s for s in person.orientation['torso_sections'] if s.visible and s.t < .12]
        self.assertLess(np.linalg.norm(field.sample(np.array([(s.left, s.right) for s in top]).reshape(-1, 2)), axis=1).max(), 1.5)
        # Legs and head are not part of a waist edit.
        legs = np.array([(s.left, s.right) for name in ('left_calf', 'right_calf') for s in person.regions[name].sections if s.visible])
        self.assertLess(np.linalg.norm(field.sample(legs.reshape(-1, 2)), axis=1).max(), .5)
        self.assertLess(np.linalg.norm(field.sample(person.keypoints[:5]), axis=1).max(), .5)

    def test_an_unmeasured_region_gives_a_reason_and_no_movement(self):
        pts, score, mask = synthetic_person('front')
        score[[13, 15]] = 0                                                   # left knee and ankle not detected
        label, info, regions = surface.analyze(pts, score, mask, None, (0, 0))
        person = synthetic_body()
        person.regions, person.orientation, person.parts, person.keypoint_scores = regions, info, label, score
        state = body_reshape.availability(person)['calves']
        self.assertFalse(state['left']['editable'])
        self.assertTrue(state['left']['reasons'])
        field, report = body_reshape.build_field(person, {'calves': [-.8, 0.]})
        self.assertIsNone(field)
        self.assertFalse(report['calves']['applied'])
        self.assertTrue(report['calves']['reasons'])

    def test_another_person_and_a_straight_prop_next_to_the_outline_are_not_dragged(self):
        person = synthetic_body()
        calf = [s for s in person.regions['right_calf'].sections if s.visible]
        # Someone stands right against the outer side of the right calf.
        outer = 'left' if calf[0].left[0] < calf[0].right[0] else 'right'
        x = int(min(s.left[0] for s in calf)) if outer == 'left' else int(max(s.right[0] for s in calf))
        person.others[400:520, (x - 40 if outer == 'left' else x + 2):(x - 1 if outer == 'left' else x + 40)] = True
        for s in calf:
            setattr(s, outer + '_blocked', 'person')
        field, report = body_reshape.build_field(person, {'calves': [0., -.8]})
        self.assertIn('another person', report['calves']['held'])
        ys, xs = np.nonzero(person.others)
        self.assertLess(np.linalg.norm(field.sample(np.stack((xs, ys), -1).astype(np.float32)[::7]), axis=1).max(), .6)
        # A pole leaning across the picture beside the left calf: it must stay straight, so that side is held.
        calf = [s for s in person.regions['left_calf'].sections if s.visible]
        right = max(float(s.right[0]) for s in calf)
        pole = np.array([[(right + 6, 400), (right + 16, 515)]], np.float32)
        field, report = body_reshape.build_field(person, {'calves': [-.8, 0.]}, lines=pole)
        self.assertIn('a straight object or line', report['calves']['held'])
        along = pole[0, 0] + np.linspace(0, 1, 30)[:, None] * (pole[0, 1] - pole[0, 0])
        self.assertLess(np.linalg.norm(field.sample(along), axis=1).max(), .6)

    def test_profile_chest_edits_the_front_outline_only(self):
        person = synthetic_body('profile')
        if not person.regions['chest'].editable:
            self.skipTest('synthetic profile chest not editable')
        field, report = body_reshape.build_field(person, {'chest': .8})
        self.assertTrue(report['chest']['applied'], report)
        level = person.regions['chest'].evidence['level_t']
        section = min((s for s in person.orientation['torso_sections'] if s.visible), key=lambda s: abs(s.t - level))
        front, back = (section.right, section.left) if person.orientation['facing'] > 0 else (section.left, section.right)
        moved = field.forward(np.array((front, back), np.float32)) - np.array((front, back))
        self.assertGreater(abs(moved[0, 0]), 3.)
        self.assertLess(np.linalg.norm(moved[1]), .75)


class Stature(unittest.TestCase):
    """Leg length and height stretch whole rows; the geometry is exact, so it is tested exactly."""

    def _person(self, top=120, lean=0., ankles=True):
        w, h = 600, 900
        pts = np.zeros((133, 2), np.float32)
        score = np.zeros(133, np.float32)
        for i, (x, y) in {5: (260, 250), 6: (340, 250), 11: (270, 480), 12: (330, 480), 13: (270 + lean / 2, 640), 14: (330 + lean / 2, 640),
                          15: (270 + lean, 800), 16: (330 + lean, 800)}.items():
            pts[i], score[i] = (x, y), .9
        if not ankles:
            score[15] = score[16] = 0.
        mask = np.zeros((h, w), np.float32)
        mask[top:830, 240:360] = 1
        return schema.Person(id=1, box=np.array((240, top, 360, 830), np.float32), score=.9, window=(0, 0, w, h), mask=mask,
                             keypoints=pts, keypoint_scores=score, parsing=None, others=None, frame=(w, h))

    def test_legs_lengthen_feet_stay_head_moves_up_and_the_frame_is_kept(self):
        person = self._person()
        self.assertTrue(body_reshape.availability(person)['leg_length']['editable'])
        field, report = body_reshape.stature_field(person, {'leg_length': 1.})
        grow = (800 - 480) * body_reshape.STATURE['leg_length']
        where = lambda y: float(field.forward(np.array((300., y), np.float32))[1])
        self.assertAlmostEqual(where(800), 800, delta=.6)                     # feet
        self.assertAlmostEqual(where(850), 850, delta=.6)                     # below the feet
        self.assertAlmostEqual(where(480), 480 - grow, delta=1.2)             # hips move up by the added leg length
        self.assertAlmostEqual(where(250) - where(180), 70, delta=1.2)        # head and shoulders move as one piece
        self.assertAlmostEqual(where(640) - where(800), -160 * (1 + body_reshape.STATURE['leg_length']), delta=1.5)
        self.assertAlmostEqual(where(0), 0, delta=.6)                         # the top of the frame stays
        self.assertEqual(float(np.abs(field.offsets[..., 0]).max()), 0.)      # rows only: nothing moves sideways
        self.assertGreater(field.min_jacobian, .4)
        self.assertTrue(report['leg_length']['applied'] and report['leg_length']['limited'] == 1.)
        image = np.zeros((900, 600, 3), np.uint8)
        image[830:840] = 255                                                   # something on the floor below the feet
        image[:, 100:104] = 200                                                # a vertical line stays a vertical line
        out = warp.apply(image, field)
        self.assertEqual(out.shape, image.shape)
        np.testing.assert_array_equal(out[815:860], image[815:860])
        self.assertTrue((out[10:780, 100:104] == 200).all())
        # Height stretches the trunk too; shortening works the other way.
        taller, _ = body_reshape.stature_field(person, {'height': 1.})
        up = lambda f, y: float(f.forward(np.array((300., y), np.float32))[1])
        self.assertAlmostEqual(up(taller, 250), 250 - (800 - 250) * body_reshape.STATURE['height'], delta=1.5)
        shorter, _ = body_reshape.stature_field(person, {'leg_length': -1.})
        self.assertGreater(up(shorter, 480), 480 + .9 * grow)
        self.assertIsNone(body_reshape.stature_field(person, {'leg_length': 0.})[0])

    def test_refused_or_limited_with_a_reason_when_it_cannot_be_done_honestly(self):
        for person, word in ((self._person(top=2), 'top of the frame'), (self._person(lean=220.), 'do not run down')):
            state = body_reshape.availability(person)['leg_length']
            self.assertFalse(state['editable'])
            self.assertIn(word, state['reasons'][0])
            self.assertIsNone(body_reshape.stature_field(person, {'leg_length': 1.})[0])
        tight = self._person(top=30)                                           # little room above the head: scaled back, and says so
        field, report = body_reshape.stature_field(tight, {'leg_length': 1., 'height': 1.})
        self.assertLess(report['leg_length']['limited'], 1.)
        self.assertGreaterEqual(float(field.forward(np.array((300., 30.), np.float32))[1]), body_reshape.HEADROOM[0] * 30 - 1)
        cut = self._person(ankles=False)                                       # legs leave the frame: stretch to the bottom edge
        field, report = body_reshape.stature_field(cut, {'leg_length': 1.})
        self.assertTrue(report['leg_length']['feet_out_of_frame'])
        self.assertAlmostEqual(float(field.forward(np.array((300., 899.), np.float32))[1]), 899, delta=1.)


class DenseBody(unittest.TestCase):
    """Head size, shoulder width, neck: a drawn figure checks that the right pixels move and the others do not."""

    def _person(self, neighbour=False, neck=True):
        from tone_relay.portrait_v2.surface import PART
        w, h = 500, 640
        parts = np.zeros((h, w), np.uint8)
        cv2.rectangle(parts, (190, 200), (310, 460), int(PART['torso']), -1)
        cv2.rectangle(parts, (150, 205), (189, 330), int(PART['right_upper_arm']), -1)      # image left = the person's right
        cv2.rectangle(parts, (150, 331), (189, 440), int(PART['right_forearm']), -1)
        cv2.rectangle(parts, (311, 205), (350, 330), int(PART['left_upper_arm']), -1)
        cv2.rectangle(parts, (311, 331), (350, 440), int(PART['left_forearm']), -1)
        if neck:
            cv2.rectangle(parts, (232, 160), (268, 199), int(PART['neck']), -1)
        cv2.circle(parts, (250, 110), 55, int(PART['head']), -1)
        pts = np.zeros((133, 2), np.float32)
        score = np.zeros(133, np.float32)
        for i, xy in {0: (250, 115), 1: (265, 100), 2: (235, 100), 3: (290, 110), 4: (210, 110), 5: (320, 205), 6: (180, 205), 7: (330, 330),
                      8: (170, 330), 9: (330, 440), 10: (170, 440), 11: (290, 455), 12: (210, 455)}.items():
            pts[i], score[i] = xy, .9
        others = np.zeros((h, w), bool)
        if neighbour:
            others[60:400, 380:470] = True
        person = schema.Person(id=1, box=np.array((150, 55, 350, 460), np.float32), score=.9, window=(0, 0, w, h),
                               mask=(parts > 0).astype(np.float32), keypoints=pts, keypoint_scores=score,
                               parsing=np.zeros((h, w), np.uint8), others=others, frame=(w, h))
        person.parts = parts
        person.orientation = {'axis': np.array((0., 1.), np.float32), 'normal': np.array((1., 0.), np.float32), 'length': 250.,
                              'shoulder': np.array((250., 205.), np.float32)}
        return person

    def test_head_scales_about_the_neck_and_the_body_stays(self):
        person = self._person()
        field, report = body_dense.field(person, {'head_size': 1.})
        self.assertTrue(report['head_size']['applied'] and report['head_size']['limited'] == 1., report)
        go = lambda p: field.forward(np.array(p, np.float32))
        top, left, right = go((250., 58.)), go((198., 110.)), go((302., 110.))
        self.assertAlmostEqual(float(right[0] - left[0]), 104 * 1.15, delta=4.)       # the head is 15% wider
        self.assertLess(float(top[1]), 58 - 8)                                          # and taller, upwards
        for still in ((250., 300.), (170., 330.), (250., 455.), (330., 440.)):          # trunk, elbow, hips, wrist
            self.assertLess(float(np.linalg.norm(go(still) - still)), .5, still)
        self.assertGreater(field.min_jacobian, .3)
        smaller, _ = body_dense.field(person, {'head_size': -1.})
        l2, r2 = (smaller.forward(np.array(p, np.float32)) for p in ((198., 110.), (302., 110.)))
        self.assertAlmostEqual(float(r2[0] - l2[0]), 104 * .85, delta=4.)

    def test_shoulders_move_out_with_the_upper_arms_and_hands_head_and_hips_stay(self):
        person = self._person()
        field, report = body_dense.field(person, {'shoulders': 1.})
        shift = body_dense.CONTROLS['shoulders'] * 70
        go = lambda p: field.forward(np.array(p, np.float32)) - np.array(p, np.float32)
        self.assertAlmostEqual(float(go((320., 205.))[0]), shift, delta=1.5)            # person's left shoulder goes image right
        self.assertAlmostEqual(float(go((180., 205.))[0]), -shift, delta=1.5)
        self.assertAlmostEqual(float(go((330., 330.))[0]), shift / 2, delta=1.5)        # elbow: half way
        for still in ((330., 440.), (170., 440.), (250., 110.), (250., 455.), (250., 205.)):     # wrists, head, hips, centre line
            self.assertLess(float(np.linalg.norm(go(still))), .6, still)
        self.assertGreater(field.min_jacobian, .3)
        self.assertTrue(report['shoulders']['applied'])

    def test_neck_narrows_between_jaw_and_shoulders_only(self):
        person = self._person()
        field, report = body_dense.field(person, {'neck': -1.})
        go = lambda p: field.forward(np.array(p, np.float32)) - np.array(p, np.float32)
        self.assertGreater(float(go((233., 182.))[0]), 2.)                              # left outline moves in
        self.assertLess(float(go((267., 182.))[0]), -2.)
        for still in ((250., 110.), (320., 205.), (180., 205.), (250., 300.), (250., 182.)):     # head, shoulders, trunk, neck axis
            self.assertLess(float(np.linalg.norm(go(still))), .7, still)
        self.assertTrue(report['neck']['applied'])

    def test_other_people_do_not_move_and_missing_parts_are_refused_with_a_reason(self):
        person = self._person(neighbour=True)
        field, _ = body_dense.field(person, {'head_size': 1., 'shoulders': 1.})
        ys, xs = np.nonzero(cv2.erode(person.others.astype(np.uint8), np.ones((15, 15), np.uint8)))
        inner = np.stack((xs, ys), 1).astype(np.float32)[::40]
        self.assertLess(float(np.linalg.norm(field.forward(inner) - inner, axis=1).max()), .5)
        bare = self._person(neck=False)
        state = body_reshape.availability(bare)
        self.assertFalse(state['neck']['editable'])
        self.assertIn('neck is not visible', state['neck']['reasons'][0])
        self.assertIsNone(body_dense.field(bare, {'neck': 1.})[0])
        self.assertTrue(state['head_size']['editable'] and state['shoulders']['editable'])
        self.assertIsNone(body_dense.field(person, {'head_size': 0.})[0])
        lost = self._person()
        lost.keypoint_scores[5] = 0.
        self.assertFalse(body_reshape.availability(lost)['shoulders']['editable'])


class ModelDownload(unittest.TestCase):
    def test_downloads_verify_certificates_against_the_bundled_store(self):
        import ssl
        try:
            from portrait_lab import model_fetch
        except ImportError:
            self.skipTest('Portrait Lab research GUI is not shipped in Studio 2.4')
        import certifi
        context = model_fetch.tls_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)             # never switched off
        self.assertTrue(context.check_hostname)
        self.assertTrue(Path(certifi.where()).is_file())
        self.assertGreater(len(context.get_ca_certs()), 50)                   # a real store was loaded, not an empty one
        text = model_fetch.manual_steps(model_fetch.REQUIRED)
        for key in model_fetch.REQUIRED:
            self.assertIn(models.REGISTRY[key].file, text)
            self.assertIn(models.REGISTRY[key].url, text)


class PersonLayer(unittest.TestCase):
    """The person is reshaped as a layer; the background behind and beside them does not move."""

    def _scene(self):
        h, w = 400, 400
        image = np.full((h, w, 3), 90, np.uint8)
        image[:, ::20] = 230                                                   # railings: thin vertical lines
        image[::25] = 200                                                      # steps: horizontal lines
        rng = np.random.default_rng(2)
        image = np.clip(image.astype(int) + rng.integers(-4, 5, image.shape), 0, 255).astype(np.uint8)
        body = np.zeros((h, w), np.float32)
        body[80:330, 150:250] = 1
        image[body > 0] = (200, 60, 60)
        person = schema.Person(id=1, box=np.array((150, 80, 250, 330), np.float32), score=.9, window=(0, 0, w, h),
                               mask=cv2.GaussianBlur(body, (0, 0), 1.2), keypoints=None, keypoint_scores=None, frame=(w, h))
        # Narrow the body by 12 px on each side between rows 150 and 260, the way a waist control would.
        gy, gx = np.mgrid[:101, :101].astype(np.float32) * 4
        gain = np.exp(-.5 * ((gy - 205) / 30) ** 2)
        offsets = np.zeros((101, 101, 2), np.float32)
        offsets[..., 0] = np.clip((gx - 200) / 50, -1.6, 1.6) * 12 * gain * np.exp(-.5 * (np.maximum(np.abs(gx - 200) - 50, 0) / 25) ** 2)
        return image, person, warp.Field((0., 0., 400., 400.), offsets, 1., 1., 'test'), body > 0

    def test_the_body_narrows_and_the_railings_and_steps_stay_exactly_where_they_were(self):
        image, person, field, body = self._scene()
        whole = warp.apply(image, field)                                       # the old way: everything is warped
        x0, y0, patch = layer.composite(image, [field], [person], image)
        out = image.copy()
        out[y0:y0 + patch.shape[0], x0:x0 + patch.shape[1]] = patch
        red = lambda im: (im[..., 0].astype(int) - im[..., 2] > 80)
        self.assertLess(int(red(out)[205].sum()), int(red(image)[205].sum()) - 14)          # narrower at the waist
        self.assertAlmostEqual(int(red(out)[205].sum()), int(red(whole)[205].sum()), delta=3)   # as much as the plain warp
        # Background that was background: unchanged to the bit, also right beside the body where the old way bent it.
        around = ~cv2.dilate(body.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
        np.testing.assert_array_equal(out[around], image[around])
        self.assertGreater(int((np.abs(whole.astype(int) - image)[around].max(-1) > 40).sum()), 100)   # the plain warp did bend lines there
        # The strip that came into view is background-coloured, not left-over body.
        strip = body & ~red(out)
        self.assertGreater(int(strip.sum()), 600)
        self.assertLess(float(np.abs(out[strip].astype(int) - 90).mean()), 45)
        self.assertFalse(red(out)[strip].any())
        # Far from the edit the body itself is untouched, and bit depth is kept.
        np.testing.assert_array_equal(out[80:92], image[80:92])
        self.assertEqual(layer.composite(image.astype(np.uint16) << 8, [field], [person], image)[2].dtype, np.uint16)
        self.assertIsNone(layer.composite(image, [], [person], image))


class Matte(unittest.TestCase):
    """How the matting model's outline is held to the person the instance mask names (the model itself is exercised
    in RealInference)."""

    def test_the_instance_mask_says_who_and_the_fine_matte_says_where_the_edge_is(self):
        h = w = 300
        instance = np.zeros((h, w), bool)
        instance[60:240, 100:200] = True                                       # the detector's (blocky) idea of the person
        alpha = np.zeros((h, w), np.float32)
        cv2.ellipse(alpha, (150, 150), (58, 96), 0, 0, 360, 1., -1)            # the matting model: a rounder outline ...
        alpha[100:200, 230:290] = 1.                                           # ... plus a neighbour it also finds salient
        alpha[140:160, 130:170] = 0.                                           # ... minus a patch of costume it leaves out
        alpha = cv2.GaussianBlur(alpha, (0, 0), 2)
        others = np.zeros((h, w), bool)
        others[90:210, 225:295] = True
        out = matting.combine(alpha, instance, others, reach=12, core=10)
        self.assertLess(float(out[100:200, 235:285].max()), .05)               # the neighbour is not part of this person
        self.assertGreater(float(out[145:155, 140:160].min()), .95)            # deep inside, the person stays whole
        self.assertGreater(float(out[150, 205]), .9)                           # the edge runs where the fine matte puts it (outside the box)
        self.assertLess(float(out[62, 102]), .2)                               # ... and inside it at the blocky corner
        self.assertLess(float(out[150, 225]), .05)                             # but never far beyond the instance mask
        self.assertTrue(0 <= out.min() and out.max() <= 1 and out.dtype == np.float32)

    def test_the_layer_uses_a_finer_matte_when_given_one(self):
        rng = np.random.default_rng(4)
        image = rng.integers(60, 120, (200, 200, 3), np.uint8)
        body = np.zeros((200, 200), np.float32)
        body[40:160, 70:130] = 1
        image[body > 0] = (220, 40, 40)
        person = schema.Person(id=1, box=np.array((70, 40, 130, 160), np.float32), score=.9, window=(0, 0, 200, 200),
                               mask=body, keypoints=None, keypoint_scores=None, frame=(200, 200))
        offsets = np.zeros((51, 51, 2), np.float32)
        offsets[..., 0] = 6 * np.exp(-.5 * ((np.mgrid[:51, :51][0] * 4 - 100) / 25.) ** 2)
        field = warp.Field((0., 0., 200., 200.), offsets, 1., 1., 'test')
        big = cv2.resize(image, (400, 400), interpolation=cv2.INTER_NEAREST)   # a photo at twice the analysis size
        fine = cv2.resize(body, (400, 400), interpolation=cv2.INTER_NEAREST)
        fine[:, 250:262] = np.where(fine[:, 250:262] > 0, .5, 0)               # a half-transparent edge only the fine matte knows
        coarse = layer.composite(big, [field], [person], image, 2.)
        sharp = layer.composite(big, [field], [person], image, 2., fine=(fine, 2.))
        self.assertIsNotNone(coarse)
        self.assertIsNotNone(sharp)
        self.assertFalse(np.array_equal(coarse[2], sharp[2]))


class Chain(unittest.TestCase):
    """Several fields, one resampling."""

    def _fields(self):
        bump = lambda cx, cy, dx, dy: np.stack([d * np.exp(-((np.mgrid[:80, :80][1] * 5 - cx) ** 2 + (np.mgrid[:80, :80][0] * 5 - cy) ** 2) / (2 * 60 ** 2))
                                                for d in (dx, dy)], -1).astype(np.float32)
        roi = (0., 0., 395., 395.)
        return [warp.Field(roi, bump(150, 150, 9, 0), 1., 1., 'test'), warp.Field(roi, bump(200, 180, 0, 7), 1., 1., 'test'),
                warp.Field(roi, bump(170, 220, -6, 4), 1., 1., 'test')]

    def test_the_composed_map_lands_where_the_sequence_does_and_keeps_more_detail(self):
        rng = np.random.default_rng(5)
        fields = self._fields()
        smooth = cv2.GaussianBlur(rng.uniform(0, 255, (400, 400, 3)).astype(np.float32), (0, 0), 6)
        smooth = np.clip((smooth - smooth.min()) / np.ptp(smooth) * 255, 0, 255).astype(np.uint8)
        one_by_one = smooth
        for f in fields:
            one_by_one = warp.apply(one_by_one, f)
        x0, y0, patch = warp.apply_chain(smooth, fields)
        at_once = smooth.copy()
        at_once[y0:y0 + patch.shape[0], x0:x0 + patch.shape[1]] = patch
        self.assertLess(float(np.abs(at_once.astype(int) - one_by_one).mean()), .6)         # same geometry
        self.assertGreater(float(np.abs(at_once.astype(int) - smooth).mean()), 2.)           # and it did move
        # Fine texture: three resamplings blur it, one keeps more.
        noise = rng.integers(0, 256, (400, 400, 3), np.uint8)
        seq = noise
        for f in fields:
            seq = warp.apply(seq, f)
        x0, y0, patch = warp.apply_chain(noise, fields)
        fine = lambda im: float((im[100:300, 100:300, 1].astype(np.float32) - cv2.GaussianBlur(im[100:300, 100:300, 1].astype(np.float32), (0, 0), 1.5)).std())
        whole = noise.copy()
        whole[y0:y0 + patch.shape[0], x0:x0 + patch.shape[1]] = patch
        self.assertGreater(fine(whole), 1.08 * fine(seq))
        self.assertEqual(patch.dtype, np.uint8)
        sixteen = (noise.astype(np.uint16) << 8)
        self.assertEqual(warp.apply_chain(sixteen, fields)[2].dtype, np.uint16)

    def test_nothing_to_do_and_single_field_cases(self):
        image = np.zeros((400, 400, 3), np.uint8)
        fields = self._fields()
        self.assertIsNone(warp.apply_chain(image, []))
        self.assertIsNone(warp.apply_chain(image, [None, warp.Field((0., 0., 395., 395.), np.zeros((8, 8, 2), np.float32), 1., 1., 'test')]))
        a, b = warp.apply_chain(image + 7, fields[:1]), warp.apply_roi(image + 7, fields[0])
        np.testing.assert_array_equal(a[2], b[2])


class Skin(unittest.TestCase):
    """Synthetic patches test the filter's properties only; quality evidence is benchmarks/portrait_v2/eval_skin.py."""

    def _patch(self, with_blotch=True):
        rng = np.random.default_rng(7)
        h = w = 360
        unit = 120.                                              # inter-ocular in px
        yy, xx = np.mgrid[:h, :w].astype(np.float32)
        base = .55 + .10 * (xx / w)                              # ordinary shading across a cheek
        blotch = with_blotch * .03 * np.exp(-((xx - 120) ** 2 + (yy - 200) ** 2) / (2 * (.09 * unit) ** 2))
        fold = np.where(xx > 250, -.22, 0.).astype(np.float32)   # a hard dark edge (nostril rim, fold)
        pores = rng.normal(0, .012, (h, w)).astype(np.float32)
        mottle = np.zeros((h, w), np.float32)                    # the uneven tone real skin has (0.03-0.10 locally, measured)
        for sigma, amount in ((.03 * unit, .03), (.08 * unit, .02)):
            layer = cv2.GaussianBlur(rng.normal(0, 1, (h, w)).astype(np.float32), (0, 0), sigma)
            mottle += layer * (amount / layer.std())
        y = base + blotch + fold + pores + mottle
        rgb = np.stack((y + .08, y, y - .05), -1).astype(np.float32)
        rgb[..., 0] += 2. * blotch                               # the blotch is also redder
        weight = np.ones((h, w), np.float32)
        weight[:40] = 0                                          # hair above
        return rgb, weight, unit, (blotch, pores)

    def test_blotch_is_reduced_pores_and_edges_stay_and_nothing_leaves_the_skin(self):
        rgb, weight, unit, (blotch, pores) = self._patch()
        delta = skin.correction(rgb, weight, unit, 1.)
        out = rgb + delta
        # The uneven-tone band (between pore scale and blotch scale) loses most of its energy on open skin.
        band = lambda im: (cv2.GaussianBlur(im[..., 1], (0, 0), skin.FINE * unit)
                           - cv2.GaussianBlur(im[..., 1], (0, 0), skin.MID * unit))[60:340, 20:220]
        self.assertLess(float(np.mean(band(out) ** 2) / np.mean(band(rgb) ** 2)), .6)
        # A reddish blotch about as strong as that unevenness is reduced; the same patch without it is the reference.
        # (It is not erased: a distinct spot is a feature to this filter. Spots are the healing tool's job.)
        clean, _, _, _ = self._patch(with_blotch=False)
        left = (out - (clean + skin.correction(clean, weight, unit, 1.)))[195:206, 115:126, 0]
        self.assertLess(float(left.mean()), .75 * float((rgb - clean)[195:206, 115:126, 0].mean()))
        # Pore-scale detail: correlation with the injected noise and most of its energy survive.
        fine = lambda im: im[60:340, 20:220, 1] - cv2.GaussianBlur(im[..., 1], (0, 0), 2.)[60:340, 20:220]
        self.assertGreater(float(np.mean(fine(out) ** 2) / np.mean(fine(rgb) ** 2)), .75)
        # The hard edge is not softened and gets no bright or dark line beside it.
        step = lambda im: float(im[100:300, 262:268, 1].mean() - im[100:300, 236:242, 1].mean())
        self.assertAlmostEqual(step(out), step(rgb), delta=.012)
        self.assertLess(float(np.abs(delta[100:300, 240:262, 1].mean(0)).max()), .008)     # no line running along the edge
        # Weight zero means exactly unchanged.
        self.assertEqual(float(np.abs(delta[:40]).max()), 0.)
        np.testing.assert_array_equal(skin.correction(rgb, weight, unit, 0.), 0)

    def test_unify_pulls_off_colour_skin_to_the_face_colour_and_keeps_light_texture_and_non_skin(self):
        rng = np.random.default_rng(11)
        h, w, unit = 420, 300, 100.
        yy, xx = np.mgrid[:h, :w].astype(np.float32)
        y = .50 + .16 * (xx / w) + rng.normal(0, .012, (h, w)).astype(np.float32)        # shading and pores
        rgb = np.stack((y + .09, y, y - .06), -1)
        neck = yy > 240                                           # a redder neck under the face
        rgb[neck] += (.05, -.012, -.02)
        weight = np.ones((h, w), np.float32)
        weight[:, :30] = 0                                        # not skin: a strip of something else
        rgb[:, :30] = (.2, .3, .6)
        face = (~neck).astype(np.float32) * weight
        gain = skin.unify(rgb, weight, unit, 1., face)
        out = np.where((weight > .02)[..., None], rgb * gain, rgb)
        lab = lambda im: cv2.cvtColor(np.clip(im, 0, 1).astype(np.float32), cv2.COLOR_RGB2Lab)
        # The reference is the face colour at the same lightness, so compare along rows of equal shading.
        gap = lambda im: float(np.linalg.norm((lab(im)[300:400, 60:280, 1:].mean(0) - lab(im)[80:180, 60:280, 1:].mean(0)), axis=1).mean())
        self.assertGreater(gap(rgb), 6.)
        self.assertLess(gap(out), .3 * gap(rgb))
        # Lightness and pore texture stay.
        self.assertLess(float(np.abs(lab(out)[..., 0] - lab(rgb)[..., 0])[:, 40:].mean()), .6)
        fine = lambda im: im[..., 1] - cv2.GaussianBlur(im[..., 1], (0, 0), 2.)
        self.assertAlmostEqual(float(fine(out)[260:400, 60:280].std() / fine(rgb)[260:400, 60:280].std()), 1., delta=.08)
        # The face itself barely moves, non-skin not at all, and zero means nothing.
        self.assertLess(float(np.abs(out - rgb)[60:180, 80:280].max()), .012)
        np.testing.assert_array_equal(out[:, :20], rgb[:, :20])
        self.assertIsNone(skin.unify(rgb, weight, unit, 0., face))
        # Colour far from skin (paint, a tattoo) is not dragged to skin colour.
        painted = rgb.copy()
        painted[300:400, 100:260] = (.15, .45, .35)
        gain = skin.unify(painted, weight, unit, 1., face)
        self.assertLess(float(np.abs(painted * gain - painted)[330:370, 140:220].max()), .01)

    def test_eight_bit_output_of_a_smooth_gradient_has_no_steps_and_keeps_its_level(self):
        ramp = np.broadcast_to((.4 + np.linspace(0, 5 / 255, 600, dtype=np.float32))[None, :, None], (64, 600, 3)).copy()
        touched = np.ones((64, 600), bool)
        plain = skin.to_dtype(ramp, np.uint8)
        dithered = skin.to_dtype(ramp, np.uint8, touched, (10, 20))
        flat = lambda im: float((cv2.dilate(im[..., 1], np.ones((5, 5), np.uint8)) == cv2.erode(im[..., 1], np.ones((5, 5), np.uint8))).mean())
        self.assertGreater(flat(plain), .8)                       # the banding this guards against
        self.assertLess(flat(dithered), .02)
        self.assertLess(abs(float(dithered.mean()) - float(ramp.mean() * 255)), .05)
        self.assertLessEqual(int(np.abs(dithered.astype(int) - plain.astype(int)).max()), 1)
        # Keyed to absolute position: a tile cut anywhere gives the same pixels as the whole.
        tile = skin.to_dtype(ramp[10:40, 100:300], np.uint8, touched[10:40, 100:300], (110, 30))
        np.testing.assert_array_equal(tile, dithered[10:40, 100:300])
        np.testing.assert_array_equal(skin.to_dtype(ramp, np.uint8, np.zeros_like(touched)), plain)   # untouched pixels: no dither
        self.assertEqual(skin.to_dtype(ramp, np.uint16).dtype, np.uint16)


class StrayHair(unittest.TestCase):
    """A drawn scene tests the rules (thin, sparse, connected, not an object's rim, any hair colour). How well real
    strands are found is judged on real photos; see research/portrait_v2/P9_RETOUCH.md."""

    def _scene(self, hair_colour, background):
        h, w = 700, 700
        rng = np.random.default_rng(3)
        rgb = np.empty((h, w, 3), np.float32)
        rgb[:] = background
        rgb += np.linspace(-12, 12, w, dtype=np.float32)[None, :, None]              # a soft gradient, as out-of-focus backgrounds have
        hair = np.zeros((h, w), np.uint8)
        cv2.ellipse(hair, (300, 300), (130, 170), 0, 0, 360, 1, -1)                    # the hair mass
        strands = np.zeros((h, w), np.uint8)
        cv2.ellipse(strands, (425, 300), (90, 110), 0, -125, 125, 1, 2, cv2.LINE_AA)   # a loop leaving the mass and returning
        cv2.line(strands, (300, 135), (330, 40), 1, 2, cv2.LINE_AA)                    # one sticking up
        horn = np.zeros((h, w), np.uint8)
        cv2.fillPoly(horn, [np.array(((150, 150), (120, 20), (190, 140)))], 1)        # a dark solid thing with a bright rim
        rim = np.zeros((h, w), np.uint8)
        cv2.polylines(rim, [np.array(((150, 150), (120, 20), (190, 140)))], False, 1, 2, cv2.LINE_AA)
        for m, colour in ((horn, (20, 25, 45)), (hair, hair_colour), (rim, hair_colour)):
            rgb[m > 0] = colour
        alpha = cv2.GaussianBlur(strands.astype(np.float32), (0, 0), .8)[..., None] * (hair == 0)[..., None]
        rgb = rgb * (1 - alpha) + np.asarray(hair_colour, np.float32) * alpha
        rgb += rng.normal(0, 1.5, rgb.shape)
        rgb = np.clip(rgb, 0, 255).astype(np.uint8)
        parsing = np.where(hair > 0, INDEX['hair'], INDEX['background']).astype(np.uint8)
        person = schema.Person(id=1, box=np.array((150, 100, 450, 500), np.float32), score=.9, window=(0, 0, w, h),
                               mask=hair.astype(np.float32), keypoints=None, keypoint_scores=None, parsing=parsing,
                               others=np.zeros((h, w), bool), frame=(w, h))
        person.orientation = {'length': 300 / .13}                                     # reference length 300 px: detail scale 1
        photo = schema.Photo(size=(w, h), people=[person], quality='balanced', models={})
        photo.scale, photo.work_size = 1., (w, h)
        return rgb, photo, person, strands > 0, rim > 0, hair > 0

    def test_strands_of_pale_and_dark_hair_are_found_and_an_objects_rim_is_not(self):
        for hair_colour, background in (((235, 225, 232), (120, 95, 70)), ((35, 28, 30), (170, 160, 150))):
            rgb, photo, person, strands, rim, hair = self._scene(hair_colour, background)
            found = flyaway.detect(person, photo, rgb, 1.)
            mask = found.mask > 0
            outside = strands & ~cv2.dilate(hair.astype(np.uint8), np.ones((25, 25), np.uint8)).astype(bool)
            self.assertGreater(float(mask[outside].mean()), .6, hair_colour)                 # most of each strand
            self.assertLess(float(mask[rim].mean()), .1, hair_colour)                        # the horn keeps its rim
            self.assertFalse(mask[hair].any())                                               # the mass is never touched
            stray_area = cv2.dilate(strands.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
            self.assertLess(float(mask[~stray_area & ~hair].mean()), .002, hair_colour)      # nothing in empty background
            # Removal: the strands are gone, everything away from them is bit-identical.
            x0, y0, patch = flyaway.remove(rgb, photo, found, soft=False)
            out = rgb.copy()
            out[y0:y0 + patch.shape[0], x0:x0 + patch.shape[1]] = patch
            away = ~cv2.dilate(mask.astype(np.uint8), np.ones((31, 31), np.uint8)).astype(bool)
            np.testing.assert_array_equal(out[away], rgb[away])
            lab = lambda im: cv2.cvtColor(im, cv2.COLOR_RGB2LAB).astype(np.float32)
            clean = cv2.GaussianBlur(rgb, (0, 0), 12)                                        # what the background looks like there
            core = outside & mask
            before = float(np.linalg.norm(lab(rgb)[core] - lab(clean)[core], axis=1).mean())
            after = float(np.linalg.norm(lab(out)[core] - lab(clean)[core], axis=1).mean())
            self.assertLess(after, .35 * before, hair_colour)

    def test_soft_removal_takes_the_strands_keeps_the_horn_and_leaves_plain_background_alone(self):
        rgb, photo, person, strands, rim, hair = self._scene((235, 225, 232), (120, 95, 70))
        rgb[400:640, 520:640] = np.clip(rgb[400:640, 520:640].astype(int) + 90, 0, 255)      # a pale, featureless patch of background
        found = flyaway.detect(person, photo, rgb, 1.)
        x0, y0, patch = flyaway.remove(rgb, photo, found, soft=True)
        out = rgb.copy()
        out[y0:y0 + patch.shape[0], x0:x0 + patch.shape[1]] = patch
        lab = lambda im: cv2.cvtColor(im, cv2.COLOR_RGB2LAB).astype(np.float32)
        clean = cv2.GaussianBlur(rgb, (0, 0), 12)
        outside = strands & ~cv2.dilate(hair.astype(np.uint8), np.ones((25, 25), np.uint8)).astype(bool)
        before = float(np.linalg.norm(lab(rgb)[outside] - lab(clean)[outside], axis=1).mean())
        after = float(np.linalg.norm(lab(out)[outside] - lab(clean)[outside], axis=1).mean())
        self.assertLess(after, .4 * before)                                              # the strands are gone
        horn = np.zeros(hair.shape, np.uint8)
        cv2.fillPoly(horn, [np.array(((150, 150), (120, 20), (190, 140)))], 1)
        body = cv2.erode(horn, np.ones((5, 5), np.uint8)) > 0
        self.assertLess(float(np.abs(out[body].astype(int) - rgb[body]).mean()), 2.)     # the dark horn is not smeared
        self.assertLess(float(np.abs(out.astype(int) - rgb)[rim].mean()), 25.)           # and keeps most of its pale rim
        np.testing.assert_array_equal(out[430:610, 545:615], rgb[430:610, 545:615])      # pale but featureless: untouched
        deep = cv2.erode(hair.astype(np.uint8), np.ones((41, 41), np.uint8)) > 0                # a strand's soft edge reaches a few px into the mass
        self.assertFalse(np.abs(out.astype(int) - rgb)[deep].any())

    def test_no_hair_or_zero_amount_gives_nothing(self):
        rgb, photo, person, *_ = self._scene((235, 225, 232), (120, 95, 70))
        self.assertIsNone(flyaway.remove(rgb, photo, None))
        person.parsing[:] = INDEX['background']
        self.assertIsNone(flyaway.detect(person, photo, rgb, 1.))


def fake_face():
    """A flat mesh with exact left/right symmetry, for testing the correction mechanics."""
    rng = np.random.default_rng(3)
    mesh = np.zeros((478, 3), np.float32)
    mesh[:, :2] = rng.uniform(80, 220, (478, 2))
    for name, index in T.POINTS.items():
        twin = T.mirror(name)
        if twin and name.startswith('left_'):
            mesh[T.POINTS[twin], 0] = 300 - mesh[index, 0]
            mesh[T.POINTS[twin], 1] = mesh[index, 1]
    mesh[10, :2], mesh[152, :2] = (150, 60), (150, 240)
    mesh[33, :2], mesh[263, :2] = (110, 120), (190, 120)
    mesh[234, :2], mesh[454, :2], mesh[4, :2] = (90, 150), (210, 150), (150, 160)
    return facemesh.Face(mesh, .99, np.array((80, 60, 220, 240), np.float32), 0., 0., 0., {'left': 1., 'right': 1.}, None, .95)


def fake_photo():
    pts, score, mask = synthetic_person('front')
    person = schema.Person(1, np.array((80, 40, 290, 515), np.float32), .9, (0, 0, 360, 520), mask.astype(np.float32),
                           pts.copy(), score.copy(), face=fake_face())
    engine.recompute(person)
    return schema.Photo((360, 520), [person], 'balanced', {}, image_sha256='abc')


class Corrections(unittest.TestCase):
    def test_body_correction_changes_the_measured_geometry(self):
        photo = fake_photo()
        person = photo.people[0]
        before = person.regions['left_thigh'].axis.copy()
        engine.set_point(person, schema.body_key(13), (236, 420))            # move the left knee 24 px
        after = person.regions['left_thigh'].axis
        turned = np.degrees(np.arccos(np.clip(before @ after, -1, 1)))
        self.assertGreater(turned, 10)                                       # the axis the warp will use turned too
        self.assertEqual(person.keypoint_scores[13], 1.)
        engine.reset_point(person, schema.body_key(13))
        np.testing.assert_allclose(person.regions['left_thigh'].axis, before, atol=1e-5)
        self.assertNotIn(schema.body_key(13), person.corrections)

    def test_face_drag_moves_neighbours_but_not_locked_or_placed_points(self):
        person = fake_photo().people[0]
        mesh = person.face.mesh
        a, b = T.POINTS['left_mouth_corner'], T.POINTS['left_lip_peak']
        mesh[b, :2] = mesh[a, :2] + (4, 0)
        far = int(np.argmax(np.linalg.norm(mesh[:, :2] - mesh[a, :2], axis=1)))
        far_before = mesh[far, :2].copy()
        engine.set_point(person, schema.face_key(b), mesh[b, :2].copy(), locked=True)       # placed by the user
        b_before = mesh[b, :2].copy()
        target = mesh[a, :2] + (6, -3)
        engine.set_point(person, schema.face_key(a), target)
        np.testing.assert_allclose(mesh[a, :2], target, atol=1e-4)
        np.testing.assert_allclose(mesh[b, :2], b_before, atol=1e-4)
        np.testing.assert_allclose(mesh[far, :2], far_before, atol=1e-4)

    def test_linked_edit_mirrors_across_the_face_midline(self):
        person = fake_photo().people[0]
        left, right = T.POINTS['left_eye_outer'], T.POINTS['right_eye_outer']
        before = person.face.mesh[right, :2].copy()
        engine.set_point(person, schema.face_key(left), person.face.mesh[left, :2] + (5, 2), linked=True)
        np.testing.assert_allclose(person.face.mesh[right, :2] - before, (-5, 2), atol=1e-3)

    def test_region_override_and_undo_redo(self):
        photo = fake_photo()
        person = photo.people[0]
        start = engine.snapshot(person)
        auto = person.regions['chest'].center.copy()
        person.corrections['region/chest'] = {'xy': [200., 190.], 'locked': False}
        engine.recompute(person)
        np.testing.assert_allclose(person.regions['chest'].center, (200, 190))
        self.assertEqual(person.regions['chest'].evidence['center'], 'manual')
        edited = engine.snapshot(person)
        engine.restore(person, start)
        np.testing.assert_allclose(person.regions['chest'].center, auto, atol=1e-4)
        engine.restore(person, edited)
        np.testing.assert_allclose(person.regions['chest'].center, (200, 190))

    def test_sidecar_restores_corrections_onto_the_matching_person_only(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'photo.jpg'
            photo = fake_photo()
            person = photo.people[0]
            engine.set_point(person, schema.body_key(13), (236, 420), locked=True)
            engine.set_point(person, schema.face_key(T.POINTS['chin']), (152, 246))
            person.corrections['region/chest'] = {'xy': [200., 190.], 'locked': False}
            engine.recompute(person)
            saved = store.save(photo, path)
            data = json.loads(saved.read_text(encoding='utf-8'))
            self.assertEqual(len(data['people'][0]['corrections']), 3)
            fresh = fake_photo()
            decoy = fake_photo().people[0]                                   # another person far away
            decoy.id, decoy.box = 2, np.array((900, 40, 1100, 515), np.float32)
            decoy_points = decoy.keypoints.copy()
            fresh.people.insert(0, decoy)                                    # order changed since saving
            self.assertEqual(store.apply_saved(fresh, path), 3)
            target = fresh.people[1]
            np.testing.assert_allclose(target.keypoints[13], (236, 420))
            self.assertTrue(target.corrections[schema.body_key(13)]['locked'])
            np.testing.assert_allclose(target.face.mesh[T.POINTS['chin'], :2], (152, 246), atol=1e-3)
            np.testing.assert_allclose(target.regions['chest'].center, (200, 190))
            np.testing.assert_allclose(decoy.keypoints, decoy_points)        # nobody else was touched
            other = fake_photo()
            other.image_sha256 = 'different'
            with self.assertRaises(ValueError):
                store.apply_saved(other, path)

    def test_hidden_side_of_a_turned_face_is_not_editable(self):
        face = fake_face()
        face.visibility = facemesh._visibility(62.)
        regions = facemesh.regions(face)
        self.assertFalse(regions['left_eye']['editable'])
        self.assertTrue(regions['right_eye']['editable'])
        self.assertEqual(facemesh._visibility(0.), {'left': 1., 'right': 1.})

    def test_topology_is_consistent(self):
        for name, index in T.POINTS.items():
            self.assertTrue(0 <= index < 478, name)
            twin = T.mirror(name)
            if twin:
                self.assertIn(twin, T.POINTS, name)
        for group in T.GROUPS.values():
            for name in group:
                self.assertIn(name, T.POINTS)
        self.assertEqual(len(set(T.OVAL)), 36)


class WarpField(unittest.TestCase):
    def setUp(self):
        ring = np.array([(100 + 80 * np.cos(a), 100 + 80 * np.sin(a)) for a in np.linspace(0, 2 * np.pi, 24, endpoint=False)], np.float32)
        inner = np.array([(100 + r * np.cos(a), 100 + r * np.sin(a)) for r in (15, 35, 55) for a in np.linspace(0, 2 * np.pi, 12, endpoint=False)], np.float32)
        self.points = np.concatenate((np.array(((100., 100.),), np.float32), inner, ring))
        self.roi = (0., 0., 200., 200.)

    def test_every_interpolator_moves_the_control_point_and_keeps_anchors(self):
        move = np.zeros_like(self.points)
        move[0] = (6, -4)
        for method in ('piecewise', 'tps', 'mls'):
            field = warp.build(self.points, move, self.roi, method=method)
            if method != 'mls':                                   # MLS is kept for comparison; it needs limiting even here
                self.assertEqual(field.limited, 1., method)
            self.assertGreater(field.min_jacobian, .29, method)
            got = field.forward(self.points) - self.points
            self.assertLess(np.linalg.norm(got[0] - np.array((6, -4)) * field.limited), 1.0, method)
            self.assertLess(np.abs(got[-24:]).max(), .35, method)                # the outer ring stays put
            self.assertEqual(float(np.abs(field.offsets[0]).max()), 0., method)   # exactly zero at the ROI edge

    def test_an_edit_that_would_fold_is_scaled_back(self):
        move = np.zeros_like(self.points)
        move[1:13] = (100 - self.points[1:13]) * 2.2          # push the inner circle through its own centre
        field = warp.build(self.points, move, self.roi)
        self.assertLess(field.limited, 1.)
        self.assertGreater(field.min_jacobian, 0.)

    def test_zero_field_returns_the_same_array_and_bit_depth_is_kept(self):
        image = (np.random.default_rng(1).random((200, 200, 3)) * 65535).astype(np.uint16)
        zero = warp.build(self.points, np.zeros_like(self.points), self.roi)
        self.assertIs(warp.apply(image, zero), image)
        self.assertIs(warp.apply(image, None), image)
        move = np.zeros_like(self.points)
        move[0] = (5, 0)
        field = warp.build(self.points, move, (40., 40., 160., 160.))
        out = warp.apply(image, field)
        self.assertEqual(out.dtype, np.uint16)
        self.assertFalse(np.array_equal(out, image))
        outside = np.ones((200, 200), bool)
        outside[40:162, 40:162] = False
        np.testing.assert_array_equal(out[outside], image[outside])                # nothing outside the region is resampled


@unittest.skipUnless(HAVE_MODELS and FIXTURE.is_file(), 'Portrait V2 research models or bundled fixture not installed')
class RealInference(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rgb = cv2.imread(str(FIXTURE))[..., ::-1].copy()
        cls.photo = engine.analyze(cls.rgb, quality='balanced')

    def test_fine_matte_agrees_with_the_instance_mask_and_has_a_soft_edge(self):
        if not matting.available():
            self.skipTest('matting model not installed')
        p = self.photo.people[0]
        h, w = self.rgb.shape[:2]
        size = self.photo.work_size or (w, h)
        fine = matting.build([p], self.rgb, size, self.photo.scale)
        self.assertIsNotNone(fine)
        matte, ms = fine
        self.assertEqual(matte.dtype, np.float32)
        self.assertTrue(0 <= matte.min() and matte.max() <= 1)
        small = cv2.resize(matte, size, interpolation=cv2.INTER_AREA)
        coarse = layer.matte([p], size)
        a, b = coarse > .5, small > .5
        self.assertGreater(float((a & b).sum() / (a | b).sum()), .85)          # the same person
        self.assertGreater(float(((matte > .1) & (matte < .9)).mean()), 0.)    # with partly transparent edge pixels
        far = cv2.resize((~cv2.dilate(a.astype(np.uint8), np.ones((81, 81), np.uint8)).astype(bool)).astype(np.uint8), matte.shape[::-1]) > 0
        self.assertEqual(float(matte[far].max()) if far.any() else 0., 0.)     # exactly nothing away from the person

    def test_one_person_with_face_body_and_clothing(self):
        self.assertEqual(len(self.photo.people), 1)
        p = self.photo.people[0]
        self.assertIsNotNone(p.face)
        self.assertEqual(p.face.mesh.shape, (478, 3))
        self.assertLess(abs(p.face.yaw), 20)
        self.assertGreater(p.face.confidence, .6)
        self.assertGreater(p.clothing.sum(), 20000)                          # the orange suit
        self.assertGreater(p.hair.sum(), 2000)
        # Eyes found by the mesh sit inside the face found by parsing: face and body agree on the same person.
        x0, y0 = p.window[:2]
        for index in (468, 473):
            x, y = p.face.mesh[index, :2]
            self.assertEqual(p.parsing[int(y) - y0, int(x) - x0], INDEX['face'])
        self.assertIs(self.photo.at(*p.face.mesh[4, :2]), p)

    def test_zero_corrections_are_deterministic_and_resolution_consistent(self):
        again = engine.analyze(self.rgb, quality='balanced')
        np.testing.assert_array_equal(again.people[0].keypoints, self.photo.people[0].keypoints)
        np.testing.assert_array_equal(again.people[0].face.mesh, self.photo.people[0].face.mesh)
        big = cv2.resize(self.rgb, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)       # "export" size
        export = engine.analyze(big, quality='balanced').people[0]
        inter = self.photo.people[0].face.interocular
        drift = np.linalg.norm(export.face.mesh[:, :2] / 3 - self.photo.people[0].face.mesh[:, :2], axis=1)
        self.assertLess(float(np.median(drift)) / inter, .03)

    def test_large_photo_is_analysed_in_a_bounded_frame_and_saved_in_full_resolution_pixels(self):
        big = cv2.resize(self.rgb, None, fx=6, fy=6, interpolation=cv2.INTER_CUBIC)       # 3072 px > the 2560 px analysis frame
        photo = engine.analyze(big, quality='balanced')
        self.assertAlmostEqual(photo.scale, 3072 / 2560, places=6)
        self.assertEqual(photo.size, (3072, 3072))
        person = photo.people[0]
        self.assertLessEqual(max(person.mask.shape), 2560)
        saved = store.export(photo)
        base = self.photo.people[0]
        mesh = np.array(saved['people'][0]['face']['mesh'])[:, :2]
        drift = np.linalg.norm((mesh + .5) / 6 - .5 - base.face.mesh[:, :2], axis=1)
        self.assertLess(float(np.median(drift)) / base.face.interocular, .03)
        np.testing.assert_allclose(photo.to_analysis(photo.to_oriented(person.keypoints)), person.keypoints, atol=1e-4)
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'big.png'
            engine.set_point(person, schema.body_key(5), person.keypoints[5] + (9, -4))
            target = person.keypoints[5].copy()
            store.save(photo, path)
            fresh = engine.analyze(big, quality='balanced')
            self.assertEqual(store.apply_saved(fresh, path), 1)
            np.testing.assert_allclose(fresh.people[0].keypoints[5], target, atol=.01)

    def _face(self):
        from dataclasses import replace
        f = self.photo.people[0].face
        return replace(f, mesh=f.mesh.copy(), visibility=dict(f.visibility))

    def test_reshape_identity_and_controls_are_complete(self):
        face = self._face()
        self.assertIsNone(face_reshape.build_field(face, face_reshape.default_params()))
        self.assertIsNone(face_reshape.build_field(face, {}))
        self.assertEqual(set(face_reshape.CONTROLS), set(face_reshape.GROUP_OF))
        for name, (_, sided) in face_reshape.CONTROLS.items():           # no control is silently dead
            for value in (1., -1.):
                params = face_reshape.default_params()
                params[name] = [value, value] if sided else value
                self.assertGreater(np.abs(face_reshape.vertex_displacement(face, params)).max(), .2, name)

    def test_reshape_reaches_its_target_and_spares_neighbouring_features(self):
        face = self._face()
        mesh, inter = face.mesh[:, :2], face.interocular
        brows = sorted(face_reshape.BROW['left'] | face_reshape.BROW['right'])
        eyes = sorted(face_reshape.EYE['left'] | face_reshape.EYE['right'])
        lips, nose = sorted(face_reshape.LIPS), sorted(face_reshape.NOSE)
        ring = mesh[list(T.OVAL)].mean(0) + (mesh[list(T.OVAL)] - mesh[list(T.OVAL)].mean(0)) * 1.7
        for name, value, own, spared in (('eye_size', [1., 1.], eyes, brows + nose + lips), ('nose_width', 1., nose, lips + eyes + brows),
                                         ('mouth_size', 1., lips, nose + eyes + brows), ('brow_height', [1., 1.], brows, eyes + nose + lips)):
            params = face_reshape.default_params()
            params[name] = value
            want = face_reshape.vertex_displacement(face, params)
            self.assertLess(float(np.abs(want[spared]).max()), 1e-5, name)         # requested: neighbours do not move at all
            field = face_reshape.build_field(face, params)
            self.assertEqual(field.limited, 1., name)
            self.assertGreater(field.min_jacobian, .3, name)
            move = field.forward(mesh) - mesh
            self.assertLess(np.linalg.norm(move - want, axis=1).max() / inter, .03, name)
            moved_own = np.linalg.norm(move[own], axis=1).mean()
            self.assertLess(np.linalg.norm(move[spared], axis=1).mean(), .15 * moved_own, name)
            self.assertLess(np.abs(field.sample(ring)).max() / inter, .01, name)   # background beyond the head is untouched

    def test_all_controls_at_their_limits_never_fold(self):
        face = self._face()
        for sign in (1., -1.):
            params = {name: ([sign, sign] if sided else sign) for name, (_, sided) in face_reshape.CONTROLS.items()}
            field = face_reshape.build_field(face, params)
            self.assertGreater(field.min_jacobian, 0.)

    def test_hidden_side_and_manual_correction_drive_the_reshape(self):
        face = self._face()
        params = face_reshape.default_params()
        params['eye_size'] = [1., 1.]
        left = sorted(face_reshape.EYE['left'])
        before = face_reshape.vertex_displacement(face, params)
        face.visibility['left'] = .2                                              # turned away: do not edit that eye
        hidden = face_reshape.vertex_displacement(face, params)
        self.assertEqual(float(np.abs(hidden[left]).max()), 0.)
        self.assertGreater(np.abs(hidden[sorted(face_reshape.EYE['right'])]).max(), .2)
        # A corrected landmark changes what the tool does: the engine reads the corrected mesh, not the detection.
        person = engine.analyze(self.rgb).people[0]
        key = schema.face_key(T.POINTS['left_eye_outer'])
        engine.set_point(person, key, person.face.mesh[T.POINTS['left_eye_outer'], :2] + (5, 0))
        after = face_reshape.vertex_displacement(person.face, params)
        self.assertGreater(np.abs(after[T.POINTS['left_eye_outer']] - before[T.POINTS['left_eye_outer']]).max(), .15)

    def test_glasses_and_a_hand_on_the_face_stay_rigid(self):
        from tone_relay.portrait_v2.parsing import INDEX
        person = engine.analyze(self.rgb).people[0]
        face, mesh = person.face, person.face.mesh[:, :2]
        x0, y0 = person.window[:2]
        self.assertFalse(face_reshape.protection(person).glasses)                 # the fixture wears none
        zone = np.array(face_reshape.glasses_zone(face))
        low, high = mesh[zone].min(0).astype(int), mesh[zone].max(0).astype(int)
        person.parsing[low[1] - y0:high[1] - y0, low[0] - x0:high[0] - x0][::2] = INDEX['sunglasses']   # a frame-like stripe pattern
        guard = face_reshape.protection(person)
        self.assertTrue(guard.glasses)
        params = face_reshape.default_params()
        params['eye_size'] = [1., 1.]
        params['mouth_size'] = 1.
        params['cheekbones'] = [1., 1.]
        moved = face_reshape.vertex_displacement(face, params, guard.blocked)
        self.assertEqual(float(np.abs(moved[zone]).max()), 0.)                     # nothing under the glasses moves
        self.assertGreater(np.abs(moved[sorted(face_reshape.LIPS)]).max(), .3)     # the mouth is still editable
        field = face_reshape.build_field(face, params, protect=guard)
        self.assertLess(np.linalg.norm(field.forward(mesh[zone]) - mesh[zone], axis=1).max() / face.interocular, .02)
        forced_off = face_reshape.protection(person, glasses=False)
        self.assertGreater(np.abs(face_reshape.vertex_displacement(face, params, forced_off.blocked)[zone]).max(), .3)
        # A hand over the left cheek.
        person.parsing[person.parsing == INDEX['sunglasses']] = INDEX['face']
        cheek = mesh[T.POINTS['left_cheek']].astype(int)
        person.parsing[cheek[1] - 18 - y0:cheek[1] + 18 - y0, cheek[0] - 18 - x0:cheek[0] + 18 - x0] = INDEX['left_arm']
        guard = face_reshape.protection(person)
        self.assertTrue(guard.hand and not guard.glasses)
        self.assertGreater(len(guard.anchor_points), 20)
        params = face_reshape.default_params()
        params['v_shape'] = [1., 1.]
        params['face_width'] = 1.
        field = face_reshape.build_field(face, params, protect=guard)
        self.assertLess(np.linalg.norm(field.forward(guard.anchor_points) - guard.anchor_points, axis=1).max() / face.interocular, .03)
        free = face_reshape.build_field(face, params)
        self.assertGreater(np.linalg.norm(free.forward(guard.anchor_points) - guard.anchor_points, axis=1).max() / face.interocular, .03)

    def test_another_face_inside_the_region_is_pinned(self):
        from dataclasses import replace
        face = self._face()
        shift = np.array((1.15 * (face.box[2] - face.box[0]), 0, 0), np.float32)
        neighbour = replace(face, mesh=face.mesh + shift)
        params = face_reshape.default_params()
        params['face_width'] = 1.
        params['v_shape'] = [1., 1.]
        field = face_reshape.build_field(face, params, others=[neighbour])
        inside = neighbour.mesh[::6, :2]
        x0, y0, x1, y1 = field.roi
        inside = inside[(inside[:, 0] > x0) & (inside[:, 0] < x1)]
        self.assertGreater(len(inside), 3)
        self.assertLess(np.linalg.norm(field.forward(inside) - inside, axis=1).max() / face.interocular, .02)

    def test_reshape_preview_and_full_resolution_agree_and_persist(self):
        try:
            from portrait_lab.session import Session
        except ImportError:
            self.skipTest('Portrait Lab research GUI is not shipped in Studio 2.4')
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'wide.tif'
            import tifffile
            big = cv2.resize(self.rgb, None, fx=6, fy=6, interpolation=cv2.INTER_CUBIC).astype(np.uint16) * 257
            tifffile.imwrite(str(path), big, photometric='rgb')
            lab = Session()
            lab.open(path)
            lab.analyze()
            self.assertIs(lab.render(), lab.image)                                # zero parameters: the original, untouched
            self.assertTrue(lab.set_reshape('eye_size', .8))
            lab.set_reshape('nose_width', -.7)
            lab.set_reshape('smile', .6, 'left')
            self.assertEqual(lab.person.reshape['smile'], [.6, 0.])
            full = lab.render()
            self.assertEqual((full.dtype, full.shape), (np.uint16, big.shape))
            changed = np.any(full != big, axis=2)
            self.assertGreater(changed.sum(), 1000)
            ys, xs = np.nonzero(changed)
            box = lab.photo.to_oriented(lab.person.face.box.reshape(2, 2)).ravel()
            pad = .5 * max(box[2] - box[0], box[3] - box[1])
            self.assertTrue(xs.min() >= box[0] - pad and xs.max() <= box[2] + pad and ys.min() >= box[1] - pad and ys.max() <= box[3] + pad)
            # The same field at analysis size gives the same picture as the full-size result reduced.
            field = lab.fields()[0][1]
            small = warp.apply(lab.work, field)
            reduced = cv2.resize((full >> 8).astype(np.uint8), lab.work.shape[1::-1], interpolation=cv2.INTER_AREA)
            x0, y0, x1, y1 = [int(v) for v in lab.person.face.box]
            diff = np.abs(small[y0:y1, x0:x1].astype(int) - reduced[y0:y1, x0:x1].astype(int))
            self.assertLess(float(diff.mean()), 2.5)
            out = lab.export_image(Path(folder) / 'out.tif')
            np.testing.assert_array_equal(tifffile.imread(str(out)), full)
            lab.save()
            self.assertTrue(lab.undo())
            self.assertNotIn('smile', lab.person.reshape)
            self.assertTrue(lab.redo())
            again = Session()
            again.open(path)
            again.analyze()
            self.assertEqual(again.person.reshape, lab.person.reshape)
            np.testing.assert_array_equal(again.render(), full)                   # reopen: identical pixels

    def test_skin_smoothing_changes_skin_only_and_agrees_across_resolutions(self):
        person = self.photo.people[0]
        work, _ = engine.working_image(self.rgb, engine.QUALITY['balanced']['work'])
        self.assertIsNone(skin.smooth(self.rgb, self.photo, person, work, 0.))
        x0, y0, patch = skin.smooth(self.rgb, self.photo, person, work, 1.)
        h, w = patch.shape[:2]
        change = np.abs(patch.astype(np.float32) - self.rgb[y0:y0 + h, x0:x0 + w]).mean(-1)
        weight, _ = skin.weight(person, work)
        wx0, wy0 = person.window[:2]
        wf = np.zeros(self.rgb.shape[:2], np.float32)
        wf[wy0:wy0 + weight.shape[0], wx0:wx0 + weight.shape[1]] = weight
        wf = wf[y0:y0 + h, x0:x0 + w]
        self.assertGreater(float(change[wf > .9].mean()), 1.)                       # skin did change
        self.assertLessEqual(float(change[wf < .02].max()), 0.)                     # hair, eyes, lips, clothes, background: untouched
        masks, (fx, fy), _ = facemesh.semantic_masks(person.face, work, (person.parsing, (wx0, wy0)))
        eyes = (masks['left_eye'] > 127) | (masks['right_eye'] > 127) | (masks['lips'] > 127)
        ys, xs = np.nonzero(eyes)
        self.assertLess(float(change[ys + fy - y0, xs + fx - x0].mean()), .25)
        # Same face at twice the size: the result, reduced again, matches.
        big = cv2.resize(self.rgb, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        photo2 = engine.analyze(big, quality='balanced')
        work2, _ = engine.working_image(big, engine.QUALITY['balanced']['work'])
        bx, by, patch2 = skin.smooth(big, photo2, photo2.people[0], work2, 1.)
        full2 = big.copy()
        full2[by:by + patch2.shape[0], bx:bx + patch2.shape[1]] = patch2
        full1 = self.rgb.copy()
        full1[y0:y0 + h, x0:x0 + w] = patch
        delta1 = full1.astype(np.float32) - self.rgb
        delta2 = cv2.resize(full2.astype(np.float32) - big, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
        solid = cv2.erode((wf > .95).astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
        sub1, sub2 = delta1[y0:y0 + h, x0:x0 + w][solid], delta2[y0:y0 + h, x0:x0 + w][solid]
        blur = lambda d: cv2.GaussianBlur(d, (0, 0), 3)
        a = blur(delta1[..., 1])[y0:y0 + h, x0:x0 + w][solid]
        b = blur(delta2[..., 1])[y0:y0 + h, x0:x0 + w][solid]
        self.assertGreater(float(np.corrcoef(a, b)[0, 1]), .8)
        self.assertLess(abs(float(np.abs(sub1).mean()) / float(np.abs(sub2).mean()) - 1), .45)
        # Sixteen-bit in, sixteen-bit out.
        deep = self.rgb.astype(np.uint16) * 257
        self.assertEqual(skin.smooth(deep, self.photo, person, work, 1.)[2].dtype, np.uint16)

    def test_cancel_stops_analysis(self):
        with self.assertRaises(engine.Cancelled):
            engine.analyze(self.rgb, cancelled=lambda: True)

    def test_sixteen_bit_input_gives_the_same_geometry(self):
        wide = self.rgb.astype(np.uint16) * 257
        other = engine.analyze(wide, quality='balanced')
        np.testing.assert_allclose(other.people[0].keypoints, self.photo.people[0].keypoints, atol=1e-3)

    def test_lab_session_round_trip(self):
        try:
            from portrait_lab.session import Session
        except ImportError:
            self.skipTest('Portrait Lab research GUI is not shipped in Studio 2.4')
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'portrait.png'
            cv2.imwrite(str(path), self.rgb[..., ::-1])
            lab = Session()
            lab.open(path)
            lab.analyze()
            key = schema.face_key(T.POINTS['chin'])
            start = dict((k, p) for k, p, _ in lab.handles())[key]
            self.assertTrue(lab.begin_drag(key))
            lab.drag(key, start[0] + 7, start[1] + 9)
            lab.lock(key)
            self.assertFalse(lab.begin_drag(key))                            # locked points do not move
            lab.save()
            self.assertTrue(lab.undo()); self.assertTrue(lab.undo())
            np.testing.assert_allclose(lab.person.face.mesh[T.POINTS['chin'], :2], start, atol=1e-3)
            self.assertTrue(lab.redo())
            reopened = Session()
            reopened.open(path)
            reopened.analyze()
            self.assertEqual(reopened.restored, 1)
            np.testing.assert_allclose(reopened.person.face.mesh[T.POINTS['chin'], :2], start + (7, 9), atol=1e-2)
            self.assertTrue(reopened.person.corrections[key]['locked'])
            written = reopened.export(Path(folder) / 'out')
            self.assertIn('analysis.json', written)
            self.assertIn('overview.jpg', written)
            # Skin smoothing through the Lab: shown, exported at the photo's bit depth, saved and undone.
            self.assertTrue(reopened.set_retouch('smooth', .8))
            self.assertTrue(reopened.patches())
            self.assertFalse(np.array_equal(reopened.render(), reopened.image))
            self.assertTrue(reopened.undo())
            self.assertEqual(reopened.person.retouch, {})
            self.assertFalse(reopened.patches())
            # Body controls: refused where nothing was measured, applied and persisted where it was.
            self.assertFalse(reopened.set_body('calves', -.5))                # the demo portrait has no legs in frame
            self.assertTrue(reopened.set_body('torso', -.6))
            shown = reopened.patches()
            self.assertTrue(shown and reopened.body_report[reopened.selected]['torso']['applied'])
            face = reopened.person.face.mesh[::7, :2]
            body_field = [f for _, f in reopened.fields()][-1]
            self.assertLess(np.abs(body_field.sample(face)).max(), .5)       # the head is not part of a body edit
            reopened.save()
            again = Session()
            again.open(path)
            again.analyze()
            self.assertEqual(again.person.body, {'torso': -.6})
            self.assertTrue(reopened.undo())
            self.assertEqual(reopened.person.body, {})
            legacy = reopened.analyze_legacy()
            self.assertEqual(len(legacy['faces']), 1)


if __name__ == '__main__':
    unittest.main()
