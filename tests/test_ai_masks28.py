"""Studio 2.8: AI selections that keep to what they name (owner 2026-12-25: "it easily takes in the foreground or the
background, or things around the character").

People, sky, buildings, plants, mountains, water and ground come from one scene model (EoMT Small); the subject network
gives people their edges; the subject drops surroundings. What the networks answer is given here, so that every test
runs everywhere; the comparison on real photos is in docs/studio/AI-MASKS-2.8.md.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import unittest
from unittest.mock import patch

import numpy as np

from tone_relay import ai_masks, scene
from tone_relay.model_store import BIREFNET, FULL_PACKAGE_MODELS, SCENE, SUBJECT, ModelStore

ROWS, COLUMNS = 100, 160                    # cells of a 1600 x 1000 photo
SKY, TREE, FLOOR, WALL, BOTTLE, BACKPACK, CUP, BENCH, CAT = 119, 116, 122, 131, 39, 24, 41, 13, 15


def scores_of(**areas):
    """The model's shares for a photo: a wall, and on it the given classes: name=(class, y0, y1, x0, x1)."""
    scores = np.full((133, ROWS, COLUMNS), .02 / 132, np.float32)
    scores[WALL] = .98
    for kind, y0, y1, x0, x1 in areas.values():
        scores[:, y0:y1, x0:x1] = .02 / 132
        scores[kind, y0:y1, x0:x1] = .98
    return scores


def cells(matte):
    """The matte at the middle of each cell."""
    h, w = matte.shape
    return matte[np.ix_(((np.arange(ROWS) + .5) * h / ROWS).astype(int), ((np.arange(COLUMNS) + .5) * w / COLUMNS).astype(int))]


def photo(value=30000):
    return np.full((1000, 1600, 3), value, np.uint16)


PERSON = (0, 20, 90, 60, 90)


class People(unittest.TestCase):
    def matte(self, scores, cutout=None, image=None):
        return cells(ai_masks.person_matte(photo() if image is None else image, scores, cutout))

    def test_only_the_person_is_selected_not_what_stands_around(self):
        everything = lambda crop: np.ones((64, 64), np.float32)         # a cutout that takes the whole crop
        found = self.matte(scores_of(person=PERSON, bench=(BENCH, 60, 90, 92, 130)), everything)
        self.assertGreater(found[25:85, 62:88].min(), .95)
        self.assertLess(found[70, 96:].max(), .05)                      # the bench beside the person
        self.assertLess(found[:, :50].max(), .05)                       # the wall, away from it
        self.assertLess(found[:10].max(), .05)

    def test_things_worn_or_carried_belong_to_the_person_and_a_table_does_not(self):
        found = self.matte(scores_of(person=PERSON, pack=(BACKPACK, 40, 65, 90, 102)))
        self.assertGreater(found[45:60, 92:100].min(), .9)
        found = self.matte(scores_of(person=PERSON, pack=(BACKPACK, 40, 65, 120, 132)))     # one that stands apart
        self.assertLess(found[45:60, 122:130].max(), .05)
        found = self.matte(scores_of(person=PERSON, cups=(CUP, 40, 80, 90, 120)))           # a counter full of cups
        self.assertLess(found[45:75, 95:118].max(), .05)
        found = self.matte(scores_of(person=PERSON, costume=(CAT, 40, 60, 66, 84)))         # a costume taken for a cat
        self.assertGreater(found[42:58, 68:82].min(), .9)
        found = self.matte(scores_of(person=PERSON, cat=(CAT, 75, 90, 90, 110)))            # a cat beside the person
        self.assertLess(found[77:88, 94:108].max(), .05)

    def test_the_edge_is_the_cutouts_and_what_it_leaves_out_is_filled(self):
        def cutout(crop):                                               # hair a little past the cells; the legs missing
            h, w = crop.shape[:2]
            alpha = np.zeros((h, w), np.float32)
            left, top = 60 - .12 * 70, 20 - .12 * 70                    # the crop begins 12 % outside the person
            at = lambda y, x: (round((y - top) * 10), round((x - left) * 10))
            y0, x0 = at(18.6, 59)
            y1, x1 = at(68, 91)
            alpha[max(0, y0):y1, max(0, x0):x1] = 1.
            return alpha
        matte = ai_masks.person_matte(photo(), scores_of(person=PERSON), cutout)
        found = cells(matte)
        self.assertGreater(found[30, 59], .5)                           # outside the person's cells, on the cutout
        self.assertGreater(found[85, 75], .95)                          # the legs, from the scene model
        self.assertLess(found[30, 56], .05)

    def test_people_the_cutout_passes_over_and_small_ones_stay(self):
        def front_only(crop):
            alpha = np.ones(crop.shape[:2], np.float32)
            alpha[:, round(crop.shape[1] * .72):] = 0
            return alpha
        two = scores_of(person=PERSON, behind=(0, 30, 60, 91, 100))
        self.assertGreater(self.matte(two, front_only)[35:55, 93:98].min(), .8)
        runs = []
        far = scores_of(small=(0, 50, 62, 20, 25), other=(0, 50, 60, 130, 134))
        found = self.matte(far, lambda crop: runs.append(crop.shape) or np.zeros((8, 8), np.float32))
        self.assertEqual(runs, [])                                      # too small to be worth the slow network
        self.assertGreater(found[53:59, 22].min(), .8)
        self.assertGreater(found[53:57, 132].min(), .8)

    def test_a_cutout_of_something_else_is_not_used(self):
        def table(crop):                                                # the crop's most striking thing is not the person
            alpha = np.zeros(crop.shape[:2], np.float32)
            alpha[round(crop.shape[0] * .9):] = 1
            return alpha
        plain = self.matte(scores_of(person=PERSON))
        self.assertLess(np.abs(self.matte(scores_of(person=PERSON), table) - plain).max(), 1e-6)

    def test_no_person_selects_nothing_and_a_speck_is_no_person(self):
        self.assertEqual(self.matte(scores_of(), lambda crop: self.fail('no crop')).max(), 0.)
        self.assertEqual(self.matte(scores_of(speck=(0, 50, 51, 50, 52))).max(), 0.)


class Sky(unittest.TestCase):
    def setUp(self):
        self.scores = scores_of(sky=(SKY, 0, 40, 0, 160), tree=(TREE, 0, 40, 100, 160), floor=(FLOOR, 60, 100, 0, 160))
        self.image = photo(20000)
        self.image[:400] = (20000, 30000, 52000)                        # blue
        self.image[:400, 1000:] = (6000, 9000, 4000)                    # dark leaves
        self.image[100:200, 1200:1300] = (20000, 30000, 52000)          # sky through them
        self.fine = np.ones((320, 320), np.float32)                     # a sky network that takes everything

    def test_sky_between_leaves_yes_leaves_and_floor_no(self):
        found = cells(ai_masks.sky_matte(self.image, self.scores, self.fine))
        self.assertGreater(found[5:35, 5:95].min(), .95)
        self.assertGreater(found[12:18, 122:128].min(), .9)             # the gap in the leaves
        self.assertLess(found[25:35, 110:150].max(), .05)               # the leaves
        self.assertLess(found[45:].max(), .05)                          # wall and floor

    def test_a_ceiling_neither_network_is_sure_of_is_no_sky_and_a_sure_night_sky_is(self):
        def found(share, fine):
            scores = scores_of()
            scores[SKY, :30], scores[WALL, :30] = share, .98 - share
            return cells(ai_masks.sky_matte(photo(9000), scores, np.full((320, 320), fine, np.float32)))[5:25, 5:155]
        self.assertLess(found(.52, 0.).max(), .05)
        self.assertGreater(found(.95, 0.).min(), .9)
        self.assertGreater(found(.55, .9).min(), .4)

    def test_without_sky_there_is_none(self):
        found = ai_masks.sky_matte(photo(500), scores_of(floor=(FLOOR, 50, 100, 0, 160)), self.fine)
        self.assertLess(found.max(), .05)


class Subject(unittest.TestCase):
    def test_surroundings_away_from_the_subject_are_dropped_and_it_is_whole(self):
        scores = scores_of(person=PERSON)
        taken = np.zeros((1024, 1024), np.float32)
        taken[205:800, 384:576] = 1.                                    # the person, less the feet
        taken[600:900, 700:1000] = 1.                                   # and a piece of wall
        found = cells(ai_masks.subject_matte(photo(), taken, scores))
        self.assertGreater(found[25:75, 62:88].min(), .95)
        self.assertGreater(found[80:86, 64:86].min(), .9)               # the feet
        self.assertLess(found[62:86, 115:150].max(), .05)               # the wall
        before = cells(ai_masks.subject_matte(photo(), taken, None))    # without the scene model: as the network says
        self.assertGreater(before[62:86, 115:150].min(), .95)

    def test_a_building_or_a_view_as_the_subject_is_kept(self):
        taken = np.zeros((1024, 1024), np.float32)
        taken[200:800, 300:800] = 1.
        found = cells(ai_masks.subject_matte(photo(), taken, scores_of(house=(129, 20, 80, 48, 125))))
        self.assertGreater(found[25:75, 52:120].min(), .95)


class Resolve(unittest.TestCase):
    """resolve_ai_mattes with the networks replaced: which are asked, how often, and what happens without them."""

    def resolve(self, kinds, scores, cache=None, **options):
        self.asked = []
        ask = lambda name, value: lambda *a, **k: self.asked.append(name) or value
        with (patch.object(scene, 'model_file', return_value=None if scores is None else Path('weights')),
              patch.object(scene, 'analyze', ask('scene', scores)), patch.object(ai_masks, '_cutout', return_value=None),
              patch.object(ai_masks, '_u2net', ask('skyseg', np.zeros((320, 320), np.float32))),
              patch.object(ai_masks, 'person_matte_tiles', ask('tiles', np.zeros((100, 160), np.float32))),
              patch.object(ai_masks, '_selected_subject', return_value=(BIREFNET, Path('b'))),
              patch.object(ai_masks, 'subject_probability',
                           ask('subject', (np.zeros((1024, 1024), np.float32), 'CPU', BIREFNET)))):
            masks = [SimpleNamespace(kind=kind) for kind in kinds]
            return ai_masks.resolve_ai_mattes(photo(), masks, cache, **options)

    def test_the_scene_is_looked_at_once_for_all_selections_of_a_photo(self):
        cache = {}
        scores = scores_of(person=PERSON, sky=(SKY, 0, 15, 0, 160), floor=(FLOOR, 92, 100, 0, 160))
        found = self.resolve(('person', 'sky', 'ground', 'architecture', 'subject', 'background'), scores, cache)
        self.assertEqual(self.asked.count('scene'), 1)
        self.assertNotIn('tiles', self.asked)
        self.assertEqual(set(found), {'person', 'sky', 'ground', 'architecture', 'subject', 'background'})
        self.assertGreater(cells(found['ground'])[95:98, 5:155].min(), .9)
        self.assertLess(cells(found['ground'])[:88].max(), .05)
        self.assertLess(found['architecture'].max(), .05)
        self.assertLess(np.abs(found['background'] + found['subject'] - 1).max(), 1e-6)
        self.resolve(('person', 'water'), scores, cache)                # the same photo again
        self.assertEqual(self.asked, [])
        self.resolve(('person',), None, cache)                          # the model removed: nothing of it is kept
        self.assertEqual(self.asked, ['tiles'])

    def test_without_the_model_people_and_sky_use_the_earlier_networks_and_an_export_of_the_rest_says_so(self):
        found = self.resolve(('person', 'sky', 'water'), None)
        self.assertEqual(sorted(self.asked), ['skyseg', 'tiles'])
        self.assertEqual(set(found), {'person', 'sky'})
        with self.assertRaisesRegex(ValueError, 'EoMT Small'):
            self.resolve(('water',), None, require_active=True)

    def test_a_scene_model_that_fails_does_not_stop_the_photo(self):
        with (patch.object(scene, 'model_file', return_value=Path('weights')),
              patch.object(scene, 'analyze', side_effect=RuntimeError('no memory')),
              patch.object(ai_masks, 'person_matte_tiles', return_value=np.zeros((100, 160), np.float32))):
            cache = {}
            found = ai_masks.resolve_ai_mattes(photo(), [SimpleNamespace(kind='person')], cache)
        self.assertIn('person', found)
        self.assertIsNone(cache['_scene'])


class Failures(unittest.TestCase):
    """QA 2026-12-25: a network that cannot run costs its own selection at most, says so, and an export never
    quietly uses another selection than the preview."""

    def run_with(self, kinds, scores=None, *, scene_fails=False, cutout=None, sky_fails=False, cache=None, **options):
        boom = RuntimeError('std::bad_alloc')

        def network(image, kind, path=None):
            if kind == 'sky' and sky_fails:
                raise boom
            return np.zeros((320, 320), np.float32)
        with (patch.object(scene, 'model_file', return_value=Path('weights')),
              patch.object(scene, 'analyze', side_effect=boom if scene_fails else None, return_value=scores),
              patch.object(ai_masks, '_cutout', return_value=cutout), patch.object(ai_masks, '_u2net', network),
              patch.object(ai_masks, '_selected_subject', return_value=(SUBJECT, Path('u'))),
              patch.object(ai_masks, 'person_matte_tiles', return_value=np.zeros((100, 160), np.float32))):
            return ai_masks.resolve_ai_mattes(photo(), [SimpleNamespace(kind=kind) for kind in kinds], cache, **options)

    def test_a_scene_model_that_cannot_run_is_named_and_the_other_masks_stay(self):
        found = self.run_with(('water', 'bright_range', 'person'), scene_fails=True)
        self.assertNotIn('water', found)
        self.assertIn('EoMT Small', found['_failed']['water'])
        self.assertIn('bright_range', found)
        self.assertEqual(found['_coarse'], {'person'})
        for kind in ('water', 'person', 'sky'):
            with self.assertRaisesRegex(ValueError, '無法執行'):        # (not "install it": it is installed)
                self.run_with((kind,), scene_fails=True, require_active=True)

    def test_people_keep_the_scene_models_outline_when_the_cutout_cannot_run(self):
        def cutout(crop):
            raise RuntimeError('std::bad_alloc')
        scores = scores_of(person=PERSON)
        found = self.run_with(('person',), scores, cutout=cutout)
        self.assertGreater(cells(found['person'])[30:80, 65:85].min(), .9)
        self.assertEqual(found['_coarse'], {'person'})
        with self.assertRaisesRegex(ValueError, '無法執行'):
            self.run_with(('person',), scores, cutout=cutout, require_active=True)

    def test_the_sky_keeps_its_outline_without_the_sky_network(self):
        scores = scores_of(sky=(SKY, 0, 40, 0, 160))
        for export in (False, True):
            found = self.run_with(('sky',), scores, sky_fails=True, require_active=export)
            self.assertGreater(cells(found['sky'])[5:35, 5:155].min(), .9)

    def test_a_stopped_preview_is_not_a_failed_selection(self):
        from concurrent.futures import CancelledError

        def stop(_):
            raise CancelledError('stopped')
        cache = {}
        with self.assertRaises(CancelledError):
            self.run_with(('person',), scores_of(person=PERSON), cache=cache, progress=stop)
        self.assertEqual(cache['_failed'], {})
        self.assertIn('person', self.run_with(('person',), scores_of(person=PERSON), cache=cache))

    def test_lite_does_not_run_the_large_subject_network_for_people(self):
        with TemporaryDirectory() as folder:
            manager = ModelStore(folder)
            with (patch.object(ModelStore, 'bundled_directory', lambda self, model: Path('x')),
                  patch.object(ModelStore, 'model_fits', lambda self, model: True),
                  patch.object(ai_masks, 'store', return_value=manager)):
                self.assertIsNotNone(ai_masks._cutout(False))
                manager.set_quality_profile('lite')
                self.assertIsNone(ai_masks._cutout(False))


class Model(unittest.TestCase):
    def test_the_graph_reads_every_tensor_at_its_place_in_the_weights_file(self):
        """With a stand-in for the 96 MB of weights: the session opens, takes the photo and answers in the shapes
        the selections use, and every tensor lies inside the file, one after another."""
        index = json.loads((scene.ASSETS / 'scene_eomt.json').read_text(encoding='utf-8'))
        self.assertEqual((index['size'], index['sha256']), (SCENE.files[0].size, SCENE.files[0].sha256))
        spans = sorted((offset, offset + 4 * int(np.prod(shape))) for _, offset, shape in index['tensors'])
        self.assertTrue(all(a[1] <= b[0] for a, b in zip(spans, spans[1:])))
        self.assertLessEqual(spans[-1][1], index['size'])
        self.assertGreater(sum(b - a for a, b in spans), .999 * index['size'] - 40_000)
        with TemporaryDirectory() as folder:
            weights = Path(folder) / 'model.safetensors'
            np.random.default_rng(3).normal(0, .02, index['size'] // 4).astype(np.float32).tofile(weights)
            self.addCleanup(scene.clear_session)
            for image in (photo(), np.zeros((901, 607, 3), np.uint8)):
                scores = scene.analyze(image, weights)
                h, w = image.shape[:2]
                side = 640 / max(h, w)
                self.assertEqual(scores.shape, (133, round(h * side / 4), round(w * side / 4)))
                self.assertLess(np.abs(scores.sum(0) - 1).max(), 1e-3)
            scene.clear_session()
            weights.write_bytes(b'short')
            with self.assertRaises(ValueError):
                scene.analyze(photo(), weights)

    def test_the_package_carries_it_and_the_fine_subject_network_is_the_default(self):
        self.assertIn(SCENE, FULL_PACKAGE_MODELS)
        with TemporaryDirectory() as folder:
            manager = ModelStore(folder)
            here = {BIREFNET, SCENE, SUBJECT}
            with (patch.object(ModelStore, 'bundled_directory', lambda self, model: Path('x') if model in here else None),
                  patch.object(ModelStore, 'model_fits', lambda self, model: True)):
                self.assertIs(manager.active('scene'), SCENE)
                self.assertIs(manager.active('subject'), BIREFNET)      # until 2.8 the default profile chose U²-Net-P
                manager.set_quality_profile('lite')
                self.assertIs(manager.active('subject'), SUBJECT)
                manager.set_quality_profile('balanced')
                here.discard(BIREFNET)
                self.assertIs(manager.active('subject'), SUBJECT)


if __name__ == '__main__':
    unittest.main()
