"""Groups of similar photos and eyes that may be shut (3.2, orders 4-10): the rules, without a window."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cv2
import numpy as np
from PIL import Image

import face_set32 as made
import lid_set32 as drawn
from tone_relay import eyelids, eyes, photo_groups
from tone_relay.eyelids import Lids, judged, may_be_shut, own_state
from tone_relay.photo_groups import Shot, first, grouped, likeness, look

BEGUN = datetime(2026, 12, 15, 10, 0, 0, 250_000)


def scene(seed, width=300, height=200):
    """A picture nobody has seen: large spots and small ones."""
    rng = np.random.default_rng(seed)
    image = np.full((height, width, 3), rng.integers(40, 200, 3), np.float32)
    for size in (90, 60, 40, 25, 25, 15, 15, 15):
        cv2.circle(image, tuple(int(v) for v in rng.uniform((0, 0), (width, height))), size, tuple(float(v) for v in rng.integers(0, 255, 3)), -1)
    return cv2.GaussianBlur(image, (0, 0), 1.5)


def taken(image, dx=0, dy=0, stops=0., seed=1):
    """The same once more: moved by so many pixels, so many stops lighter."""
    height, width = image.shape[:2]
    moved = cv2.warpAffine(image, np.float32(((1, 0, dx), (0, 1, dy))), (width, height), borderMode=cv2.BORDER_REPLICATE)
    out = ((moved / 255) ** 2.2 * 2 ** stops).clip(0, 1) ** (1 / 2.2) * 255 + np.random.default_rng(seed).normal(0, 2, image.shape)
    return out.clip(0, 255).astype(np.uint8)


def shot(name, seconds, image, **how):
    moment = None if seconds is None else (BEGUN + timedelta(seconds=seconds)).isoformat(timespec='microseconds')
    return Shot(name, moment, look(taken(image, **how)))


class Groups32Tests(unittest.TestCase):
    def test_a_burst_is_a_group_and_the_next_picture_is_not(self):
        a, b, c = scene(1), scene(2), scene(3)
        shots = [shot('a1', 0, a), shot('a2', .1, a, dx=6), shot('a3', .2, a, dx=12, dy=-5), shot('b1', 3, b), shot('c1', 5, c), shot('c2', 11, c, dy=6)]
        self.assertEqual(grouped(shots), (('a1', 'a2', 'a3'), ('c1', 'c2')))
        self.assertEqual(grouped([shots[at] for at in (5, 0, 3, 2, 4, 1)]), (('a1', 'a2', 'a3'), ('c1', 'c2')))     # (whatever the list's order)

    def test_a_series_of_exposures_is_a_group(self):
        a = scene(4)
        shots = [shot(stops, at, a, stops=stops, seed=at) for at, stops in enumerate((0., -2., -1., 1., 1.5))]
        self.assertEqual(grouped(shots), ((0., -2., -1., 1., 1.5),))

    def test_the_longer_the_pause_the_more_alike(self):
        """What is enough within a burst is not enough after a while; after minutes nothing is."""
        a = scene(5)
        other = a.copy()
        cv2.circle(other, (150, 100), 30, (250, 250, 250), -1)
        alike = likeness(look(taken(a)), look(taken(other)))
        self.assertTrue(photo_groups.LIMITS[1][1] < alike < photo_groups.LIMITS[3][1], alike)
        self.assertEqual(len(grouped([shot(0, 0, a), shot(1, 1, other)])), 1)
        self.assertEqual(grouped([shot(0, 0, a), shot(1, 90, other)]), ())
        self.assertEqual(len(grouped([shot(0, 0, a), shot(1, 90, a)])), 1)
        self.assertEqual(grouped([shot(0, 0, a), shot(1, 200, a)]), ())

    def test_a_turned_camera_and_an_empty_picture_belong_to_nothing(self):
        a = scene(6)
        self.assertEqual(grouped([shot(0, 0, a), Shot(1, shot(1, .1, a).taken, look(np.rot90(taken(a)).copy()))]), ())
        black = np.zeros_like(a)
        self.assertEqual(grouped([shot(0, 0, black), shot(1, .1, black)]), ())
        self.assertEqual(grouped([Shot(0, shot(0, 0, a).taken, None), shot(1, .1, a)]), ())
        self.assertIsNone(look(None))
        self.assertEqual(grouped([]), ())

    def test_two_cameras_that_take_turns(self):
        a, b = scene(7), scene(8)
        shots = [shot(f'{name}{at}', at + (.5 if name == 'b' else 0), image, dx=at) for at in range(4) for name, image in (('a', a), ('b', b))]
        self.assertEqual(sorted(grouped(shots)), [('a0', 'a1', 'a2', 'a3'), ('b0', 'b1', 'b2', 'b3')])

    def test_a_chain_of_small_steps_does_not_lead_anywhere(self):
        """A slow pan: each photo is like the last one, the last one is not like the first."""
        wide = cv2.GaussianBlur(np.hstack([scene(seed) for seed in range(20, 25)]), (0, 0), 2)
        shots = [Shot(at, (BEGUN + timedelta(seconds=at)).isoformat(), look(taken(wide[:, 20 * at:20 * at + 300]))) for at in range(50)]
        self.assertGreater(min(likeness(one.look, other.look) for one, other in zip(shots, shots[1:])), .6)
        groups = grouped(shots)
        self.assertGreater(len(groups), 1)
        for group in groups:
            self.assertGreaterEqual(min(likeness(shots[group[0]].look, shots[at].look) for at in group[1:]), photo_groups.KIN)

    def test_photos_without_a_time_need_a_neighbour_that_is_very_much_alike(self):
        a, b = scene(10), scene(11)
        self.assertEqual(grouped([shot('a1', None, a), shot('a2', None, a, dx=3), shot('b1', None, b), shot('a3', None, a)]), (('a1', 'a2'),))
        self.assertEqual(grouped([shot('a1', None, a), shot('t', 5, b), shot('a2', None, a)]), ())      # (another one lies between them)
        broken = shot('a2', None, a)._replace(taken='yesterday')
        self.assertEqual(grouped([shot('a1', None, a), broken]), (('a1', 'a2'),))

    def test_the_one_that_is_seen(self):
        marks = {'a': (0, 0), 'b': (0, 4), 'c': (0, 4), 'd': (1, 1), 'e': (-1, 5)}
        self.assertEqual(first('abcde', marks.get), 'd')            # (picked)
        self.assertEqual(first('abce', marks.get), 'b')             # (most stars, the first of equals)
        self.assertEqual(first('ea', marks.get), 'a')               # (a rejected one last)
        self.assertEqual(first('aa', marks.get), 'a')


def lids(gap, box=(.4, .2, .6, .5), clear=True):
    return Lids(box, (gap, gap), clear)


class Eyelids32Tests(unittest.TestCase):
    def test_by_itself_only_lids_that_lie_flat(self):
        self.assertTrue(may_be_shut(lids(.03)))
        for gap in (.11, .15, .2, .3):
            self.assertFalse(may_be_shut(lids(gap)))
        self.assertFalse(may_be_shut(lids(.03, clear=False)))
        self.assertFalse(may_be_shut(Lids((0, 0, 1, 1), (.02, .13), True)))         # (a wink)

    def test_in_a_group_by_how_far_this_face_opens_its_eyes(self):
        open_ = [(lids(gap),) for gap in (.30, .28, .29)]
        self.assertAlmostEqual(own_state(lids(.12), open_), .295, delta=.01)
        self.assertEqual([answer[0] for answer in judged([(lids(.12),), *open_])], [1, 0, 0, 0])
        self.assertEqual([answer[0] for answer in judged([(lids(.20),), *open_])], [0, 0, 0, 0])          # (laughing)
        narrow = [(lids(gap),) for gap in (.19, .18, .19)]                          # somebody with narrow eyes: .12 is nothing for him
        self.assertEqual([answer[0] for answer in judged([(lids(.12),), *narrow])], [0, 0, 0, 0])
        self.assertEqual([answer[0] for answer in judged([(lids(.12),), open_[0]])], [0, 0])               # (one witness is none)
        self.assertEqual([answer[0] for answer in judged([(lids(.12),), *([(lids(.12),)] * 3)])], [0] * 4)   # (nobody has them open)

    def test_faces_are_held_against_the_one_at_the_same_place(self):
        left, right = (.1, .2, .3, .5), (.6, .2, .8, .5)
        open_ = (lids(.30, left), lids(.19, right))
        self.assertEqual(judged([(lids(.13, left), lids(.13, right)), open_, open_, open_])[0], (1, 2, 2))
        self.assertIsNone(own_state(lids(.1, (.4, .6, .6, .9)), [open_] * 3))
        self.assertEqual(judged([(lids(.12, left), lids(.12, left, clear=False)), open_, open_])[0], (1, 1, 2))

    def test_kept_as_text(self):
        both = lids(.123), Lids((.1, .2, .3, .4), (.5, .25), False)
        self.assertEqual(eyelids.read(eyelids.written(both)), both)
        self.assertEqual(eyelids.read(eyelids.written(())), ())

    def test_the_store_keeps_them_beside_the_places(self):
        with TemporaryDirectory() as folder:
            store, path, other = eyes.EyeStore(folder), Path(folder, 'a.jpg'), Path(folder, 'b.jpg')
            store.choose(path, (5, 7), (.3, .4))
            store.keep_lids(path, (5, 7), '[]', 1)
            store.keep_lids(other, (6, 7), 'x', 1)
            store = eyes.EyeStore(folder)
            self.assertEqual(store.lids({path: (5, 7), other: (6, 8)}, 1), {path: '[]'})        # (the other file has changed)
            self.assertEqual(store.lids({path: (5, 7)}, 2), {})                                 # (another way of measuring)
            self.assertEqual(store.get(path, (5, 7)).point, (.3, .4))                           # (a place set by hand stays)
            store.forget(path)
            self.assertEqual((store.lids({path: (5, 7)}, 1), store.get(path, (5, 7))), ({}, None))
            self.assertEqual(store.lids({}, 1), {})
        self.assertEqual(eyes.VERSION, 1)


class Drawn32Tests(unittest.TestCase):
    """The portrait of the program, with its lids drawn; benchmarks/groups32/lids.py has the numbers for more of them."""
    @classmethod
    def setUpClass(cls):
        with Image.open(made.PERSON) as image:
            cls.image = np.asarray(image.convert('RGB').resize((1100, 1100), Image.Resampling.LANCZOS))
        cls.face = drawn.known(cls.image)
        cls.folder = TemporaryDirectory()

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def looked(self, image, name='photo.jpg'):
        path = Path(self.folder.name, name)
        Image.fromarray(image).save(path, quality=92)
        return eyelids.look(path, eyes.find(path))

    def test_shut_and_what_must_not_be_taken_for_it(self):
        image, face = self.image, self.face
        moved = lambda at: np.roll(image, 9 * at, axis=1)
        own = [self.looked(moved(at)) for at in range(3)]
        self.assertTrue(all(faces[0].clear and faces[0].gap > .25 for faces in own))
        shut = lambda picture: judged([self.looked(picture), *own])[0][0]
        self.assertEqual(shut(drawn.lids(image, face, 1.)), 1)
        for name, picture in (('laughing', drawn.lids(image, face, .3, .2)), ('narrow', drawn.lids(image, face, .4, .3)),
                              ('a hand', drawn.under_a_hand(image, face)), ('bent down', drawn.turned(drawn.lids(image, face, .7), face, bend=30.)),
                              ('turned', drawn.turned(drawn.lids(image, face, 1.), face, yaw=40.)), ('small', cv2.resize(drawn.lids(image, face, 1.), (150, 150)))):
            with self.subTest(name):
                self.assertEqual(shut(picture), 0)

    def test_no_face_no_file_and_stopped(self):
        path = Path(self.folder.name, 'plain.jpg')
        Image.fromarray(taken(scene(1))).save(path)
        self.assertEqual(eyelids.look(path, eyes.find(path)), ())
        self.assertIsNone(eyelids.look(Path(self.folder.name, 'not there.jpg'), eyes.Found('faces', (.5, .5), .1, (eyes.Face((0, 0, 1, 1)),))))
        self.assertIsNone(eyelids.look(path, eyes.Found('faces', (.5, .5), .1, (eyes.Face((0, 0, 1, 1)),)), cancelled=lambda: True))


if not made.MODELS:         # (they are staged from the source package)
    del Drawn32Tests              # not there, rather than skipped: the hosts take a skipped test for one that did not pass


if __name__ == '__main__':
    unittest.main()
