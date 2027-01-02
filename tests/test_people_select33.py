"""3.3: one person of a photo as a selection, all of him or parts of him (people_select.py).

Who is who is the scene model's answer and the edge the fine network's: both are given here, so that every test runs
everywhere. The classes of tests at the end use the models that come with the program on a picture made of the public
demo photograph. What the whole does on real photos with two people is in docs/studio/PEOPLE-3.3.md.
"""
from dataclasses import replace
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from tone_relay import ai_masks, copy_settings, frame_change, lens_move, people_select as S, scene  # noqa: E402
from tone_relay.ai_masks import AI_MASK_LABELS  # noqa: E402
from tone_relay.edit_state import FEATURES, EditSettings, decode_state, encode_state, feature_levels, newer_features  # noqa: E402
from tone_relay.imaging import LightMask, MaskPart, Optics, render_mask_requests, resolve_render_mattes  # noqa: E402

ASSETS = Path(S.__file__).with_name('assets')
DEMO = ASSETS / 'demo_source.jpg'
MODELS = unittest.skipUnless(all((ASSETS / name).is_file() for name in (
    'portrait.onnx', 'face.onnx', 'face_mesh_v2.onnx', 'person_detection_mediapipe_2023mar.onnx', 'demo_source.jpg')),
    'pinned models and demo_source.jpg are staged from the source package')
ROWS, COLUMNS = 100, 160                    # cells of a 1600 x 1000 photo
WALL, TABLE = 131, 60
LEFT, RIGHT = (20, 90, 30, 70), (20, 90, 90, 130)       # two people: rows y0, y1, columns x0, x1
A, B = (.3125, .55), (.6875, .55)           # a place on each


def record(state):
    return json.loads(zlib.decompress(encode_state(state)))['settings']


def photo():
    """1600 x 1000: a dark wall, a light person left and a mid-grey one right, each a little wider than his cells say."""
    image = np.full((1000, 1600, 3), 6000, np.uint16)
    image[200:900, 290:710] = 52000
    image[200:900, 890:1310] = 30000
    return image


def scores_of(*things):
    scores = np.full((133, ROWS, COLUMNS), .02 / 132, np.float32)
    scores[WALL] = .98
    for kind, (y0, y1, x0, x1) in ((0, LEFT), (0, RIGHT), *things):
        scores[:, y0:y1, x0:x1] = .02 / 132
        scores[kind, y0:y1, x0:x1] = .98
    return scores


def queries(*boxes):
    """What `scene.people` answers: [(how sure, own cells, soft answer)] on the 640 px frame of a 1600 x 1000 photo."""
    found = []
    for y0, y1, x0, x1 in boxes:
        own = np.zeros((400, 640), bool)
        own[y0 * 4:y1 * 4, x0 * 4:x1 * 4] = True
        found.append((.99, own, cv2.GaussianBlur(own.astype(np.float32), (0, 0), 2.)))
    return found


def exact(crop):
    """A fine network that cuts out what is lighter than the wall: the people as the picture shows them."""
    return (crop[..., 0] > 15000).astype(np.float32)


class Given(unittest.TestCase):
    """The scene model installed and answering as given; the fine network as given."""
    boxes, things, cutout = (LEFT, RIGHT), (), staticmethod(exact)

    def setUp(self):
        self.asked = []

        def analyze(image, weights=None):
            self.asked.append('scene')
            return scores_of(*self.things)
        for target, name, value in ((scene, 'model_file', lambda: Path('weights')), (scene, 'analyze', analyze),
                                    (scene, 'people', lambda image, weights=None: queries(*self.boxes)),
                                    (ai_masks, '_cutout', lambda gpu=True, again=False: self.cutout),
                                    (S, '_faces', lambda frame: np.zeros((0, 15), np.float32)),
                                    (S, '_classes', self.classes)):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        S._RECENT.clear()

    @staticmethod
    def classes(image, faces, size):
        """Hair above row 300 of the photo, skin to 450, clothes below."""
        rows = np.linspace(0, 1000, size[1], endpoint=False)[:, None] * np.ones((1, size[0]))
        return [(rows < 300).astype(np.float32), np.zeros(size[::-1], np.float32),
                ((rows >= 300) & (rows < 450)).astype(np.float32), (rows >= 450).astype(np.float32)]


class Kinds(unittest.TestCase):
    def test_a_kind_says_whom_and_what(self):
        kind = S.kind_of((.4123449, .3), ('hair', 'clothes'))
        self.assertEqual(kind, 'person@0.41234,0.30000/hair+clothes')
        self.assertEqual(S.parse(kind), ((.41234, .3), ('hair', 'clothes')))
        self.assertEqual(S.kind_of((.5, .5)), 'person@0.50000,0.50000/whole')
        self.assertEqual(S.kind_of((.5, .5), ('clothes', 'hair')), S.kind_of((.5, .5), ('hair', 'clothes')))      # (one spelling)
        self.assertEqual(S.kind_of((.5, .5), ('hair', 'whole')), S.kind_of((.5, .5)))        # (all of him is all of him)
        self.assertEqual(S.kind_of((1.4, -2), ()), 'person@1.00000,0.00000/whole')
        self.assertEqual(S.title(kind), '頭髮、衣服')

    def test_what_makes_no_sense_is_no_kind(self):
        for kind in ('person', 'person@', 'person@.5/whole', 'person@a,b/whole', 'person@.5,.5/', 'person@.5,.5/wig',
                     'person@2,.5/whole', 'person@nan,.5/whole', 'person@.5,.5/hair+hair', 'subject', '', None, 7,
                     'person@.5,.5/' + '+'.join(['hair'] * 60)):
            self.assertIsNone(S.parse(kind), kind)
            self.assertFalse(S.is_kind(kind))
        self.assertEqual(S.clean('person@.5,.25/clothes+hair'), 'person@0.50000,0.25000/hair+clothes')
        self.assertIsNone(S.clean('person@.5,.25/shoes'))

    def test_it_is_an_ai_selection_without_being_listed(self):
        kind = S.kind_of(A)
        self.assertIn(kind, AI_MASK_LABELS)
        self.assertEqual(AI_MASK_LABELS[kind], S.LABEL)
        self.assertEqual(AI_MASK_LABELS.get(kind), S.LABEL)
        self.assertNotIn(kind, list(AI_MASK_LABELS))                    # (a menu of the kinds shows the fixed ones)
        self.assertEqual(len(AI_MASK_LABELS), 13)
        self.assertNotIn('person@x', AI_MASK_LABELS)
        self.assertIsNone(AI_MASK_LABELS.get('nothing'))
        with self.assertRaises(KeyError):
            AI_MASK_LABELS['nothing']
        self.assertTrue(LightMask(kind, (0., 0.), (1., 1.)).is_ai)
        self.assertTrue(MaskPart(kind).is_ai)
        mask = LightMask('linear', (0., 0.), (1., 1.), operation='subtract', operand=S.kind_of(B, ('hair',)), parts=(S.part_for(A),))
        self.assertEqual(mask.ai_kinds, (S.kind_of(B, ('hair',)), kind))

    def test_the_masks_the_page_makes(self):
        person = S.Person(A, (.1, .1, .4, .9), None)
        mask = S.mask_for(person)
        self.assertEqual((mask.kind, mask.feather, mask.exposure), (S.kind_of(A), 0., 0.))
        self.assertEqual(S.mask_for(person, ('hair', 'lips')).kind, S.kind_of(A, ('hair', 'lips')))
        part = S.part_for(A, ('clothes',), 'subtract')
        self.assertEqual((part.kind, part.mode, part.feather), (S.kind_of(A, ('clothes',)), 'subtract', 0.))
        self.assertEqual(S.everybody((person, S.Person(B, (.6, .1, .9, .9), None)), ('hair',)),
                         (S.kind_of(A, ('hair',)), S.kind_of(B, ('hair',))))


class Queries(unittest.TestCase):
    """`scene.persons_of`: the people of the panoptic model one by one."""

    def answer(self, *queries):
        """(classes, masks) of queries (class, how sure, y0, y1, x0, x1 in cells of 160)."""
        classes = np.full((1, 200, 134), -8., np.float32)
        classes[0, :, 133] = 8.                                         # (no object)
        masks = np.full((1, 200, 160, 160), -12., np.float32)
        for index, (kind, sure, y0, y1, x0, x1) in enumerate(queries):
            classes[0, index] = -8.
            classes[0, index, kind] = np.log(sure / (1 - sure)) - 8. + np.log(1 + 132 * np.exp(0.))
            classes[0, index, 133] = -8. + np.log(1 + 132 * np.exp(0.)) if sure < 1 else -8.
            masks[0, index, y0:y1, x0:x1] = 12.
        return classes, masks

    def test_each_person_has_a_query_of_his_own(self):
        found = scene.persons_of(*self.answer((0, .99, 20, 90, 30, 70), (0, .97, 20, 90, 90, 130), (60, .95, 60, 100, 60, 100)), 400, 640)
        self.assertEqual(len(found), 2)
        self.assertGreater(found[0][0], found[1][0])
        left, right = found[0][1], found[1][1]
        self.assertEqual(left.shape, (400, 640))
        self.assertTrue(left[200, 200] and not left[200, 440] and right[200, 440] and not right[200, 200])
        self.assertFalse((left & right).any())

    def test_an_arm_the_model_is_not_sure_of_is_nobody(self):
        found = scene.persons_of(*self.answer((0, .99, 20, 90, 30, 70), (0, .7, 40, 60, 70, 90)), 400, 640)
        self.assertEqual(len(found), 1)                                 # (3.2 made a third person of such an arm)

    def test_a_second_answer_for_the_same_person_is_dropped(self):
        found = scene.persons_of(*self.answer((0, .99, 20, 90, 30, 70), (0, .9, 22, 88, 32, 68)), 400, 640)
        self.assertEqual(len(found), 1)

    def test_a_table_under_a_hand_does_not_take_the_hand(self):
        found = scene.persons_of(*self.answer((0, .9, 20, 90, 30, 70), (60, .99, 60, 100, 50, 100)), 400, 640)
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0][1][300, 240])                          # (his, where the surer table lies as well)

    def test_nobody(self):
        self.assertEqual(scene.persons_of(*self.answer((60, .95, 60, 100, 60, 100)), 400, 640), [])
        self.assertEqual(scene.persons_of(*self.answer(), 400, 640), [])


class Whole(Given):
    def test_the_people_from_left_to_right_each_with_a_place_on_him(self):
        people = S.find(photo(), {})
        self.assertEqual(len(people.persons), 2)
        self.assertEqual(people.finder, 'scene')
        self.assertEqual(people.size, (1536, 960))
        left, right = people.persons
        self.assertLess(left.place[0], right.place[0])
        self.assertEqual((people.at(left.place), people.at(right.place), people.at((.5, .5))), (0, 1, None))
        np.testing.assert_allclose(left.box, (30 / 160, .2, 70 / 160, .9), atol=.01)
        self.assertIsNone(left.face)

    def test_each_has_his_own_matte_with_the_fine_edge(self):
        image, known = photo(), {}
        people = S.find(image, known)
        left, right = S.whole_of(image, people, known)
        self.assertTrue(people.fine)
        self.assertEqual(left.shape, (960, 1536))
        truth = cv2.resize((image[..., 0] > 15000).astype(np.float32), (1536, 960), interpolation=cv2.INTER_AREA)
        half = np.zeros_like(truth)
        half[:, :768] = 1
        # The people of the picture are a cell wider than the scene model's cells: the edge is the picture's.
        self.assertLess(float(np.abs(left - truth * half).mean()), .002)
        self.assertLess(float(np.abs(right - truth * (1 - half)).mean()), .002)
        self.assertGreater(float(left[500, 283]), .9)                   # (photo column 295: beyond his cells, on him)
        self.assertLess(float(left[500, 270]), .05)
        self.assertLessEqual(float((left + right).max()), 1.0001)
        self.assertIs(S.whole_of(image, people, known), people.wholes)  # (made once)

    def test_what_touches_two_people_is_shared_not_doubled(self):
        self.boxes = ((20, 90, 30, 80), (20, 90, 80, 130))               # side by side, touching
        image = photo()
        image[200:900, 290:1310] = 40000
        known = {}
        people = S.find(image, known)
        left, right = S.whole_of(image, people, known)
        both = left + right
        self.assertLessEqual(float(both.max()), 1.0001)
        self.assertGreater(float(both[300:800, 320:1200].min()), .97)   # (no seam between them)
        self.assertGreater(float(left[480, 700]), .9)
        self.assertGreater(float(right[480, 840]), .9)

    def test_a_table_beside_a_person_is_not_the_person(self):
        self.things = ((TABLE, (50, 80, 70, 90)),)                       # between the two, touching both
        image = photo()
        image[500:800, 700:900] = 45000                                 # as light as a person: the cutout takes it
        known = {}
        people = S.find(image, known)
        left, right = S.whole_of(image, people, known)
        self.assertLess(float(np.maximum(left, right)[540:740, 700:840].max()), .2)
        self.assertGreater(float(left[480, 640]), .9)                   # (and the person stays whole up to it)

    def test_without_the_fine_network_the_cells_are_drawn_to_the_photos_edges(self):
        self.cutout = None
        image, known = photo(), {}
        people = S.find(image, known)
        left, right = S.whole_of(image, people, known)
        self.assertFalse(people.fine)
        self.assertGreater(float(left[480, 480]), .95)
        self.assertLess(float(left[480, 1056]), .02)
        self.assertGreater(float(right[480, 1056]), .95)
        self.assertLess(float(left[480, 240]), .05)

    def test_a_cutout_of_something_else_leaves_the_plain_outline(self):
        self.cutout = lambda crop: np.zeros(crop.shape[:2], np.float32)
        image, known = photo(), {}
        people = S.find(image, known)
        left, _ = S.whole_of(image, people, known)
        self.assertFalse(people.fine)
        self.assertGreater(float(left[480, 480]), .95)

    def test_nobody_on_the_photo(self):
        self.boxes = ()
        known = {}
        people = S.find(photo(), known)
        self.assertEqual(people.persons, ())
        self.assertEqual(S.whole_of(photo(), people, known), [])
        self.assertEqual(S.persons(photo(), known=known), ())
        matte = S.matte_of(photo(), S.kind_of(A), known)
        self.assertEqual(matte.shape, (960, 1536))
        self.assertFalse(matte.any())

    def test_without_the_scene_model_the_finder_of_3_2_is_asked(self):
        def pose(image, known, progress=None):
            own = np.zeros((500, 800), bool)
            own[100:450, 150:350] = True
            return [(1., own, own.astype(np.float32))]
        with patch.object(scene, 'model_file', lambda: None):
            people = S.find(photo(), {}, finders=(('scene', S.by_scene), ('pose', pose)))
        self.assertEqual((people.finder, len(people.persons)), ('pose', 1))
        self.assertEqual(S.FINDERS[0][0], 'scene')
        self.assertEqual(S.FINDERS[1], ('pose', S.by_pose))


class LooseCells(unittest.TestCase):
    """A forearm over a table, a hat: of a person by the model's classes, of nobody by its sure queries."""

    def people(self, *loose):
        scores = scores_of(*((0, box) for box in loose))
        return S._with_loose_cells(queries(LEFT, RIGHT), scores)

    def test_a_piece_that_touches_one_person_is_his(self):
        left, right = self.people((50, 56, 70, 82))                     # an arm from the left person towards the right one
        self.assertTrue(left[1][212, 300] and not right[1][212, 300])
        self.assertEqual(float(left[2][212, 300]), 1.)
        self.assertTrue(left[1][200, 200] and right[1][200, 440])       # (and they keep what they had)

    def test_a_piece_between_two_goes_whole_to_the_one_it_touches_most(self):
        left, right = self.people((50, 56, 70, 90), (50, 90, 86, 90))   # reaches both; along the right one it lies
        self.assertTrue(right[1][212, 300] and not left[1][212, 300])   # (whole: not cut in the middle)

    def test_a_piece_that_touches_nobody_is_left(self):
        left, right = self.people((5, 12, 140, 155))
        self.assertFalse(left[1][32, 590] or right[1][32, 590])
        self.assertEqual(S._with_loose_cells([], scores_of()), [])


class Parts(Given):
    def test_the_parts_of_one_person_are_his_and_make_him_up(self):
        image, known = photo(), {}
        people = S.find(image, known)
        S.planes_of(image, people)
        self.assertEqual(people.found(0), ('body_skin', 'hair', 'clothes'))      # (no face was found: its skin is skin)
        parts = S.parts_of(image, people, known)
        self.assertEqual(set(parts[0]), {'whole', 'body_skin', 'hair', 'clothes'})
        np.testing.assert_allclose(parts[0]['hair'] + parts[0]['body_skin'] + parts[0]['clothes'], parts[0]['whole'], atol=1e-4)
        self.assertGreater(float(parts[0]['hair'][240, 480]), .9)
        self.assertLess(float(parts[0]['hair'][600, 480]), .01)
        self.assertLess(float(parts[0]['hair'][240, 1056]), .01)        # (the other person's hair is not his)
        self.assertGreater(float(parts[1]['clothes'][600, 1056]), .9)

    def test_a_kind_of_several_parts_is_their_union(self):
        image, known = photo(), {}
        hair = S.matte_of(image, S.kind_of(A, ('hair',)), known)
        clothes = S.matte_of(image, S.kind_of(A, ('clothes',)), known)
        both = S.matte_of(image, S.kind_of(A, ('hair', 'clothes')), known)
        np.testing.assert_array_equal(both, np.maximum(hair, clothes))
        self.assertFalse(S.matte_of(image, S.kind_of(A, ('teeth',)), known).any())       # (a part he has not: nothing)
        self.assertIsNone(S.matte_of(image, 'person', known))

    def test_the_features_of_a_face_are_drawn_from_its_contour(self):
        points = np.zeros((478, 2), np.float64)
        from tone_relay.portrait_landmarks import EYE_OPENINGS, OUTER_LIP
        from tone_relay.skin_steps import BROWS, IRIS
        def ring(names, centre, rx, ry):
            turn = np.linspace(0, 2 * np.pi, len(names), endpoint=False)
            points[list(names)] = np.stack([centre[0] + rx * np.cos(turn), centre[1] + ry * np.sin(turn)], 1)
        for side, x in enumerate((700, 860)):
            ring(EYE_OPENINGS[side], (x, 400), 40, 16)
            ring(BROWS[side], (x, 350), 45, 8)
            points[list(IRIS[side])] = [(x, 400), (x + 14, 400), (x, 414), (x - 14, 400), (x, 386)]
        ring(OUTER_LIP, (780, 560), 70, 30)
        ring(S.INNER_LIP, (780, 560), 45, 12)
        work = np.full((1000, 1560, 3), 30000, np.uint16)
        cv2.ellipse(work, (780, 560), (40, 9), 0, 0, 360, (62000, 62000, 60000), -1)        # teeth
        with patch('tone_relay.skin_steps._mesh', lambda frame, face: points):
            found = S._features(work, np.zeros(15, np.float32), (1560, 1000))
        self.assertEqual(set(found), {'brows', 'sclera', 'iris', 'lips', 'teeth', 'openings'})
        at = lambda part, x, y: float(found[part][y, x])
        self.assertGreater(at('iris', 700, 400), .95)
        self.assertLess(at('sclera', 700, 400), .05)
        self.assertGreater(at('sclera', 728, 400), .95)
        self.assertGreater(at('brows', 860, 350), .95)
        self.assertGreater(at('lips', 780, 540), .95)
        self.assertLess(at('lips', 780, 560), .05)                      # (the open mouth is not lips)
        self.assertGreater(at('teeth', 780, 560), .9)
        self.assertLess(at('teeth', 780, 540), .05)
        self.assertLess(at('iris', 780, 470), .01)
        for x, y in ((700, 400), (728, 400), (860, 350), (780, 540), (780, 560)):
            self.assertGreater(at('openings', x, y), .95)               # (none of it is face skin)
        self.assertLess(at('openings', 780, 470), .01)
        shut = np.full((1000, 1560, 3), 30000, np.uint16)               # a mouth that shows no teeth
        with patch('tone_relay.skin_steps._mesh', lambda frame, face: points):
            self.assertNotIn('teeth', S._features(shut * 0 + 9000, np.zeros(15, np.float32), (1560, 1000)))
        with patch('tone_relay.skin_steps._mesh', lambda frame, face: None):
            self.assertEqual(S._features(work, np.zeros(15, np.float32), (1560, 1000)), {})


class AsAnAiSelection(Given):
    def test_a_mask_of_one_person_is_resolved_like_any_ai_selection(self):
        image, cache = photo(), {}
        masks = (S.mask_for(A), LightMask('person', (0., 0.), (1., 1.)), S.mask_for(B, ('hair',)))
        mattes = ai_masks.resolve_ai_mattes(image, masks, cache)
        self.assertEqual(set(mattes), {S.kind_of(A), 'person', S.kind_of(B, ('hair',))})
        self.assertEqual(self.asked.count('scene'), 1)                  # (the scene is looked at once for all of them)
        one = mattes[S.kind_of(A)]
        self.assertGreater(float(one[480, 480]), .95)
        self.assertLess(float(one[480, 1056]), .02)
        self.assertGreater(float(mattes[S.kind_of(B, ('hair',))][240, 1056]), .9)
        again = ai_masks.resolve_ai_mattes(image, masks, cache)
        self.assertIs(again[S.kind_of(A)], one)                         # (and kept)
        self.assertEqual(self.asked.count('scene'), 1)
        self.assertNotIn('_coarse', again)

    def test_the_selections_a_render_needs_include_the_persons_of_parts_and_operands(self):
        mask = LightMask('linear', (0., 0.), (1., 1.), exposure=.5, operation='subtract', operand=S.kind_of(B),
                         parts=(S.part_for(A, ('clothes',), 'subtract'),))
        kinds = {request.kind for request in render_mask_requests(Optics(masks=(mask,)))}
        self.assertEqual(kinds, {'linear', S.kind_of(B), S.kind_of(A, ('clothes',))})
        mattes = resolve_render_mattes(photo(), Optics(masks=(mask,)), {})
        primary, (operand, parts) = mask.matte_inputs(mattes)
        self.assertIsNotNone(operand)
        self.assertIsNotNone(parts[0])
        cover = mask.coverage((100, 160), matte=primary, operand=(operand, parts))
        self.assertLess(float(cover[50, 110]), .05)                     # (the person at B is taken out of the gradient)
        self.assertLess(float(cover[70, 50]), .05)                      # (and the clothes of the one at A)
        self.assertGreater(float(cover[25, 50]), float(cover[70, 50]) + .1)      # (his hair is not)

    def test_nobody_at_the_place_selects_nothing_and_a_near_place_means_the_nearest(self):
        image, cache = photo(), {}
        far = ai_masks.resolve_ai_mattes(image, (S.mask_for((.02, .02)),), cache)[S.kind_of((.02, .02))]
        self.assertFalse(far.any())
        near = (A[0] - .13, S.find(image, cache).persons[0].place[1])   # beside him (a photo of the same series)
        self.assertIsNone(S.find(image, cache).at(near))
        found = ai_masks.resolve_ai_mattes(image, (S.mask_for(near),), cache)[S.kind_of(near)]
        np.testing.assert_array_equal(found, ai_masks.resolve_ai_mattes(image, (S.mask_for(A),), cache)[S.kind_of(A)])

    def test_without_the_fine_network_it_is_made_all_the_same(self):
        self.cutout = None
        mattes = ai_masks.resolve_ai_mattes(photo(), (S.mask_for(A),), {})
        self.assertGreater(float(mattes[S.kind_of(A)][480, 480]), .95)
        self.assertNotIn('_coarse', mattes)                             # (not installed: nothing was replaced)

    def test_a_fine_network_that_fails_leaves_the_outline_and_says_so_and_an_export_stops(self):
        def broken(crop):
            raise RuntimeError('no memory')
        self.cutout = broken
        kind = S.kind_of(A)
        mattes = ai_masks.resolve_ai_mattes(photo(), (S.mask_for(A),), {})
        self.assertGreater(float(mattes[kind][480, 480]), .95)
        self.assertEqual(mattes['_coarse'], frozenset({kind}))
        with self.assertRaises(ValueError) as error:
            ai_masks.resolve_ai_mattes(photo(), (S.mask_for(A),), {}, require_active=True)
        self.assertEqual(str(error.exception), ai_masks.FINE_FAILED)

    def test_other_scene_weights_and_nothing_made_with_the_old_ones_is_kept(self):
        image, cache = photo(), {}
        kind = S.kind_of(A)
        first = ai_masks.resolve_ai_mattes(image, (S.mask_for(A),), cache)[kind]
        with patch.object(scene, 'model_file', lambda: Path('other')):
            second = ai_masks.resolve_ai_mattes(image, (S.mask_for(A),), cache)[kind]
        self.assertIsNot(first, second)
        self.assertEqual(self.asked.count('scene'), 2)


class ForThePage(Given):
    def test_the_people_with_pictures_and_parts_without_the_fine_network(self):
        asked = []
        self.cutout = lambda crop: asked.append(1) or exact(crop)
        image = photo()
        people = S.persons(image)
        self.assertEqual(len(people), 2)
        self.assertEqual(asked, [])                                     # (the list is there before the fine network runs)
        first = people[0]
        self.assertEqual(first.picture.shape, (96, 96, 3))
        self.assertEqual(first.picture.dtype, np.uint8)
        self.assertGreater(int(first.picture[48, 48, 0]), 150)          # (a picture of him: the light person)
        self.assertEqual(first.parts, ('body_skin', 'hair', 'clothes'))
        self.assertEqual(first.place, S.find(image, S._cache_of(image)).persons[0].place)
        whole = S.matte(image, None, first)
        self.assertEqual(len(asked), 1)
        self.assertGreater(float(whole[480, 480]), .95)
        hair = S.matte(image, None, first, ('hair',))
        self.assertEqual(len(asked), 1)                                 # (looked up)
        self.assertGreater(float(hair[240, 480]), .9)
        self.assertLess(float(hair[600, 480]), .01)

    def test_what_the_page_found_is_not_found_again_for_the_preview(self):
        image = photo()
        people = S.persons(image)
        S.matte(image, None, people[0])
        self.assertEqual(self.asked.count('scene'), 1)
        cache = {}                                                      # the preview's own, as `PreviewRenderer.ai_cache`
        mattes = ai_masks.resolve_ai_mattes(image, (S.mask_for(people[0]),), cache)
        self.assertEqual(self.asked.count('scene'), 1)
        np.testing.assert_array_equal(mattes[S.mask_for(people[0]).kind], S.matte(image, None, people[0]))
        other = photo()
        other[0, 0] = 1                                                 # another frame: its own people
        S.persons(other)
        self.assertEqual(self.asked.count('scene'), 2)

    def test_a_picture_of_a_face_where_one_was_found(self):
        face = np.zeros((1, 15), np.float32)
        face[0, :4] = (.27, .25, .08, .13)                               # on the left person
        with patch.object(S, '_faces', lambda frame: face):
            people = S.find(photo(), {})
        self.assertEqual(people.face_of, (0, None))
        left = people.persons[0]
        np.testing.assert_allclose(left.place, (.31, .315), atol=1e-4)  # (the middle of his face)
        np.testing.assert_allclose(left.face, (.27, .25, .35, .38), atol=1e-6)
        self.assertEqual(people.picture(0, 64).shape, (64, 64, 3))


class Records(unittest.TestCase):
    def state(self):
        masks = (replace(S.mask_for(A), exposure=.6),
                 LightMask('linear', (.2, .2), (.8, .8), exposure=-.5, parts=(S.part_for(B, ('hair',), 'subtract'), MaskPart('sky', feather=0.))),
                 LightMask('subject', (.5, .5), (.75, .5), exposure=.3, feather=0., operation='subtract', operand=S.kind_of(A, ('clothes',))))
        return replace(EditSettings(), optics=Optics(masks=masks))

    def test_a_record_keeps_them(self):
        state = self.state()
        self.assertEqual(decode_state(encode_state(state)).optics.masks, state.optics.masks)
        stored = record(state)['optics']['masks']
        self.assertEqual(stored[0]['kind'], 'person@0.31250,0.55000/whole')
        self.assertEqual(set(stored[0]), set(record(replace(EditSettings(), optics=Optics(masks=(
            LightMask('person', (.5, .5), (.75, .5), exposure=.6, feather=0.),))))['optics']['masks'][0]))     # (no field is new)

    def test_it_is_a_feature_an_earlier_version_is_told_of(self):
        self.assertEqual(feature_levels(self.state())['masks'], 4)
        self.assertEqual(FEATURES['masks'], 4)
        plain = replace(EditSettings(), optics=Optics(masks=(LightMask('person', (.5, .5), (.75, .5), exposure=.6, feather=0.),)))
        self.assertNotIn('masks', feature_levels(plain))
        self.assertEqual(newer_features({'features': {'masks': 4}}), {})
        for masks in ((S.mask_for(A),), (LightMask('linear', (0., 0.), (1., 1.), parts=(S.part_for(A),)),),
                      (LightMask('sky', (0., 0.), (1., 1.), operation='union', operand=S.kind_of(A)),)):
            self.assertEqual(feature_levels(replace(EditSettings(), optics=Optics(masks=masks)))['masks'], 4)

    def test_a_kind_that_makes_no_sense_is_left_out_as_any_unknown_kind(self):
        data = json.loads(zlib.decompress(encode_state(self.state())))
        masks = data['settings']['optics']['masks']
        masks[0]['kind'] = 'person@0.3,0.5/wig'
        masks[1]['parts'][0]['kind'] = 'person@7,7/hair'
        masks[2]['operand'] = 'person@/whole'
        read = decode_state(zlib.compress(json.dumps(data).encode())).optics.masks
        self.assertEqual([mask.kind for mask in read], ['linear', 'subject'])
        self.assertEqual([part.kind for part in read[0].parts], ['sky'])
        self.assertEqual(read[1].operand, '')

    def test_a_place_written_by_hand_is_read_as_this_version_writes_it(self):
        data = json.loads(zlib.decompress(encode_state(self.state())))
        data['settings']['optics']['masks'][0]['kind'] = 'person@.3125,.55/whole'
        read = decode_state(zlib.compress(json.dumps(data).encode())).optics.masks
        self.assertEqual(read[0].kind, S.kind_of(A))

    def test_the_place_goes_along_to_another_frame(self):
        change = frame_change.Change((1000, 1000), (800, 1000))
        moved = frame_change.moved(self.state(), change).optics.masks
        self.assertEqual(moved[0].kind, S.kind_of((A[0] * 1000 / 800, A[1])))
        self.assertEqual(moved[1].parts[0].kind, S.kind_of((B[0] * 1000 / 800, B[1]), ('hair',)))
        self.assertEqual(moved[1].parts[1].kind, 'sky')
        self.assertEqual(moved[2].operand, S.kind_of((A[0] * 1000 / 800, A[1]), ('clothes',)))
        self.assertEqual(moved[2].kind, 'subject')

    def test_the_place_follows_a_change_of_the_lens_correction(self):
        radii = lens_move._RADII
        bend = lens_move.Bend((1000, 1000), (1000, 1000), before=tuple(radii), after=tuple(radii * (1 + .08 * radii * radii)))
        state = replace(EditSettings(), optics=Optics(masks=(S.mask_for((.9, .5)), S.mask_for((.5, .5), ('hair',)))))
        changed = lens_move.moved(state, bend)
        self.assertIn('optics', changed)
        (x, y), parts = S.parse(changed['optics'].masks[0].kind)
        expected = bend.point((.9, .5))
        self.assertNotAlmostEqual(expected[0], .9, places=3)
        self.assertAlmostEqual(x, expected[0], places=4)
        self.assertAlmostEqual(y, .5, places=4)
        self.assertEqual(changed['optics'].masks[1].kind, S.kind_of((.5, .5), ('hair',)))      # (the centre stays)

    def test_pasted_with_the_masks_as_the_other_ai_selections(self):
        source, target = self.state(), EditSettings()
        self.assertEqual(copy_settings.chosen(source, target, {'masks'})['optics'].masks, source.optics.masks)
        self.assertNotIn('optics', copy_settings.chosen(source, target, {'tone'}))


@MODELS
class WithTheProgramsModels(unittest.TestCase):
    """The models that come with the program (no scene model, no fine network: the finder of 3.2 and plain outlines) on a
    picture of two people made of the public demo photograph and its mirror image."""

    @classmethod
    def setUpClass(cls):
        one = cv2.imread(str(DEMO))
        other = np.clip(one[:, ::-1].astype(np.float32) * (1.1, .95, .85), 0, 255).astype(np.uint8)
        pair = np.hstack((one, other))
        scale = 2000 / pair.shape[1]
        pair = cv2.resize(pair, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)[..., ::-1]
        cls.image = np.ascontiguousarray(pair.astype(np.uint16) * 257)
        S._RECENT.clear()
        with patch.object(scene, 'model_file', lambda: None), patch.object(ai_masks, '_cutout', lambda gpu=True, again=False: None):
            cls.cache = {}
            cls.people = S.persons(cls.image, known=cls.cache)
            cls.mattes = ai_masks.resolve_ai_mattes(cls.image, tuple(S.mask_for(person) for person in cls.people), cls.cache)
            cls.parts = S.parts_of(cls.image, S.find(cls.image, cls.cache), cls.cache)

    def test_two_people_each_on_his_side_with_a_face(self):
        faces = [person for person in self.people if person.face is not None]
        self.assertEqual(len(faces), 2)
        self.assertEqual(S.find(self.image, self.cache).finder, 'pose')
        for person in faces:
            matte = self.mattes[S.kind_of(person.place)]
            middle = matte.shape[1] // 2
            side = np.s_[:, :middle] if person.place[0] < .5 else np.s_[:, middle:]
            self.assertGreater(float(matte[side].sum() / matte.sum()), .97)
            self.assertGreater(float(matte.mean()), .05)
            self.assertEqual(person.picture.shape, (96, 96, 3))

    def test_the_parts_that_were_found(self):
        for number, person in enumerate(self.people):
            if person.face is None:
                continue
            for part in ('face_skin', 'hair', 'brows', 'sclera', 'iris', 'lips'):
                self.assertIn(part, person.parts, (number, person.parts))
            own = self.parts[number]
            self.assertEqual(set(own), {'whole', *person.parts})
            for part in person.parts:
                self.assertLessEqual(float((own[part] - own['whole']).max()), 1e-4, part)       # (a part of him lies on him)
            h, w = own['whole'].shape
            x0, y0, x1, y1 = person.face
            inside = np.s_[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]
            for part in ('brows', 'sclera', 'iris', 'lips'):
                self.assertGreater(float(own[part][inside].sum() / own[part].sum()), .98, part)  # (on his face)
            self.assertGreater(float(own['face_skin'][inside].sum() / own['face_skin'].sum()), .6)
            features = np.maximum(own['iris'], own['lips'])
            self.assertLess(float((own['face_skin'] * features).sum() / features.sum()), .1)     # (eyes and lips are not skin)
            self.assertLess(float(own['iris'].sum()), float(own['lips'].sum()))

    def test_preview_and_export_are_handed_the_same(self):
        with patch.object(scene, 'model_file', lambda: None), patch.object(ai_masks, '_cutout', lambda gpu=True, again=False: None):
            mask = S.mask_for(self.people[0], ('hair',))
            shown = ai_masks.resolve_ai_mattes(self.image, (mask,), self.cache)[mask.kind]
            S._RECENT.clear()
            written = ai_masks.resolve_ai_mattes(self.image, (mask,), {}, require_active=True)[mask.kind]    # an export: no cache
        np.testing.assert_array_equal(shown, written)
        self.assertGreater(float(shown.sum()), 100.)


if __name__ == '__main__':
    unittest.main()
