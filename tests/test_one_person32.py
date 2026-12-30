"""3.2: retouching one person of a photo that shows several (one_person.py, one_person_panel.py)."""
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

import test_shortcuts25 as keys  # noqa: E402
from test_skin_steps33 import analysis_of, face_row, grainy_skin, photo, stain  # noqa: E402

from tone_relay import copy_settings, frame_change, i18n, light_scene, match_region as M, one_person as P  # noqa: E402
from tone_relay import one_person_panel as panel  # noqa: E402
from tone_relay.batch import BatchPhoto, BatchReference, process_batch  # noqa: E402
from tone_relay.color import Color, build_cube  # noqa: E402
from tone_relay.edit_state import EditSettings, decode_state, encode_state, look_digest, newer_features  # noqa: E402
from tone_relay.exports import Formats, export_photo  # noqa: E402
from tone_relay.film import Film  # noqa: E402
from tone_relay.geometry import Geometry  # noqa: E402
from tone_relay.imaging import Optics, load_photo, resize_photo  # noqa: E402
from tone_relay.portrait_v2 import studio as pv2  # noqa: E402
from tone_relay.preview import PreviewRenderer  # noqa: E402
from tone_relay.reshape import Reshape  # noqa: E402
from tone_relay.retouch import Retouch, analyze, needs_method, render_retouch, retouch_warp  # noqa: E402

ASSETS = Path(__file__).resolve().parents[1] / 'tone_relay' / 'assets'
PERSON = ASSETS / 'demo_source.jpg'
MODELS = unittest.skipUnless((ASSETS / 'portrait.onnx').is_file() and (ASSETS / 'person_detection_mediapipe_2023mar.onnx').is_file()
                             and PERSON.is_file(), 'pinned models and demo_source.jpg are staged from the source package')
LEFT, RIGHT = (.25, .5), (.75, .5)


def record(state):
    return json.loads(zlib.decompress(encode_state(state)))['settings']


def two_faces():
    """Two faces of skin side by side, and the persons told apart: the left half is one's, the right half the other's."""
    def row(x):
        return face_row((x - .15, .15, .3, .7), ((x - .06, .4), (x + .06, .4)), (x, .55), ((x - .04, .68), (x + .04, .68)))
    analysis = analysis_of((600, 1000), [row(.25), row(.75)])
    labels = np.ones((600, 1000), np.uint8)
    labels[:, 500:] = 2
    analysis.found['people'] = P.People((P.Person(LEFT, 0, (.1, .15, .4, .85), .4), P.Person(RIGHT, 1, (.6, .15, .9, .85), .4)), labels)
    return analysis


def spotted(h=600, w=1000):
    rgb = grainy_skin(h, w, .02)
    for x in (.18, .32, .68, .82):
        stain(rgb, x, .58, 7, (.2, .9, .8))
    rgb[:, :, 0] *= np.linspace(.9, 1.1, h, dtype=np.float32)[:, None]
    return photo(np.clip(rgb, 0, 1))


class Settings(unittest.TestCase):
    everybody = Retouch(smooth=.3, lips=.2, shape=Reshape(jaw=.4))

    def own(self, base=None, place=LEFT, main=False, **values):
        base = self.everybody if base is None else base
        return P.kept(base, place, replace(P.seen(base, place, main), **values), main)

    def test_a_photo_without_persons_has_the_record_of_before(self):
        for state in (EditSettings(), EditSettings(portrait=self.everybody), EditSettings(match_regions=('skin',))):
            text = json.dumps(record(state))
            self.assertNotIn('people', text)
            self.assertEqual(decode_state(encode_state(state)).portrait, state.portrait)

    def test_only_what_differs_is_kept_and_follows_the_others(self):
        cfg = self.own(smooth=.8)
        self.assertEqual(cfg.people, ((LEFT, (('smooth', .8),)),))
        self.assertEqual(cfg.smooth, .3)
        self.assertEqual((P.seen(cfg, LEFT).smooth, P.seen(cfg, LEFT).lips, P.seen(cfg, RIGHT).smooth), (.8, .2, .3))
        cfg = P.kept(cfg, None, replace(cfg, lips=.6))              # everybody's lips: his follow
        self.assertEqual((P.seen(cfg, LEFT).lips, P.seen(cfg, LEFT).smooth), (.6, .8))
        self.assertEqual(self.own(cfg, smooth=.3).people, ())       # as everybody again: nothing of his own
        self.assertEqual(P.released(cfg, LEFT), replace(self.everybody, lips=.6))

    def test_the_shape_of_the_face(self):
        # What stands in the settings of everybody shapes the main person only. Another one starts from none.
        self.assertEqual(P.seen(self.everybody, RIGHT).shape.jaw, 0)
        self.assertEqual(P.seen(self.everybody, LEFT, main=True).shape.jaw, .4)
        other = self.own(place=RIGHT, shape=Reshape(eyes=.5))
        self.assertEqual(other.shape.people, ((RIGHT, (('eyes', .5),)),))
        self.assertEqual(other.shape.jaw, .4)
        self.assertEqual(other.people, ())
        main = self.own(main=True, shape=Reshape(jaw=0., eyes=.5))
        self.assertEqual(P.seen(main, LEFT, main=True).shape.jaw, 0)
        self.assertEqual(self.own(main=True).shape, self.everybody.shape)
        self.assertEqual(self.own(shape=Reshape(waist=.5)).shape, self.everybody.shape)      # (the body is not his to set here)

    def test_stored_and_read(self):
        cfg = self.own(smooth=.8, shape=Reshape(nose=-.4))
        cfg = replace(cfg, v2=pv2.PortraitV2(True, (('smooth', .2),), 'main', ((RIGHT, (('waist', -.5),)),)))
        state = EditSettings(portrait=cfg)
        self.assertEqual(decode_state(encode_state(state)).portrait, cfg)
        self.assertEqual(record(state)['features']['people'], 1)
        self.assertEqual(newer_features(record(state)), {})
        self.assertEqual(look_digest(state), look_digest(decode_state(encode_state(state))))
        self.assertNotEqual(look_digest(state), look_digest(EditSettings(portrait=self.everybody)))
        self.assertEqual(P.places(cfg), (LEFT, RIGHT))
        self.assertTrue(needs_method(Retouch(shape=Reshape(people=((LEFT, (('jaw', .2),)),))), ()))     # (so it is found on the shared frame)

    def test_a_damaged_list_loses_only_what_is_damaged(self):
        settings = record(EditSettings(portrait=self.own(smooth=.8)))
        for value in (None, 5, 'x', [[LEFT]], [[[.1, 'a'], []]], [[[float('inf'), 0], [['smooth', 1]]]], {'a': 1}):
            settings['portrait']['people'] = value
            packed = zlib.compress(json.dumps({'version': 1, 'settings': settings}).encode())
            self.assertEqual(decode_state(packed).portrait.people, (), value)
        settings['portrait']['people'] = [[[.2, 7], [['smooth', 9], ['nothing', 1], ['method', 1], ['lips', .5]]], 3]
        packed = zlib.compress(json.dumps({'version': 1, 'settings': settings}).encode())
        self.assertEqual(decode_state(packed).portrait.people, (((.2, 1.), (('lips', .5), ('smooth', 1.))),))

    def test_another_photo_gets_none_of_them_and_keeps_its_own(self):
        source = EditSettings(portrait=self.own(smooth=.8, shape=Reshape(nose=-.4)), match_regions=M.at(('skin',), LEFT))
        plain, held = EditSettings(), EditSettings(portrait=self.own(Retouch(), RIGHT, lips=.9))
        for groups in (copy_settings.IDS, {'portrait', 'match'}):
            copied = copy_settings.chosen(source, plain, groups)
            self.assertEqual(copied['portrait'], self.everybody)
            self.assertEqual(copied['match_regions'], ('skin',))
            kept = copy_settings.chosen(source, held, groups)['portrait']
            self.assertEqual((kept.smooth, kept.people), (.3, held.portrait.people))
        self.assertEqual(copy_settings.portrait_for(source.portrait, held).people, held.portrait.people)

    def test_the_places_go_along_to_another_frame(self):
        change = frame_change.Change((1000, 1000), (800, 1000))
        state = EditSettings(portrait=self.own(smooth=.8, shape=Reshape(nose=-.4)), match_regions=M.at(('skin',), LEFT))
        self.assertTrue(frame_change.placed(EditSettings(portrait=state.portrait)))
        moved = frame_change.moved(state, change)
        there = (.3125, .5)
        self.assertEqual((P.places(moved.portrait), M.who(moved.match_regions)), ((there,), there))

    def test_the_parts_of_one_person(self):
        self.assertEqual(M.clean(['hair', '@0.25000,0.50000', 'skin']), ('skin', 'hair', '@0.25000,0.50000'))
        self.assertEqual(M.who(M.at(('skin',), LEFT)), LEFT)
        for value in (['@.2,.5'], ['skin', '@2,0'], ['skin', '@a,b'], ['skin', '@']):
            self.assertIsNone(M.who(M.clean(value)), value)
        self.assertEqual(M.at(M.at(('skin',), LEFT), None), ('skin',))
        self.assertEqual(M.listed(M.at(('skin',), LEFT)), '皮膚')


class Pixels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image, cls.analysis = spotted(), two_faces()

    def render(self, cfg, image=None):
        return render_retouch(self.image if image is None else image, cfg, (), self.analysis, detect_pose=False).astype(np.int32)

    def test_each_slider_changes_him_as_it_changes_everybody_and_nobody_else(self):
        used = 0
        for method in (1, 2):
            base = Retouch(smooth=.2, method=method)
            before = self.render(base)
            for name in P.LOCAL:
                cfg = P.kept(base, LEFT, replace(P.seen(base, LEFT), **{name: .9}))
                after, everybody = self.render(cfg), self.render(replace(base, **{name: .9}))
                self.assertEqual(int(np.abs(after - before)[:, 500:].max()), 0, (method, name))
                self.assertLessEqual(int(np.abs(after - everybody)[:, :480].max()), 2, (method, name))
                used += bool(np.abs(after - before)[:, :480].any())
        self.assertGreater(used, 24)

    def test_several_with_values_of_their_own(self):
        base = Retouch(acne=.5, redness=.4)
        cfg = P.kept(base, LEFT, replace(base, smooth=.9, acne=0.))
        both = P.kept(cfg, RIGHT, replace(base, smooth=.4))
        first, second, plain = self.render(cfg), self.render(both), self.render(base)
        self.assertEqual(int(np.abs(first - second)[:, :500].max()), 0)
        self.assertGreater(int(np.abs(first - second)[:, 500:].max()), 0)
        self.assertEqual(int(np.abs(first - plain)[:, 500:].max()), 0)

    def test_the_full_size_does_not_spill_either(self):
        large = cv2.resize(self.image, None, fx=3.3, fy=3.3, interpolation=cv2.INTER_CUBIC)
        base = Retouch(smooth=.2)
        cfg = P.kept(base, LEFT, replace(base, smooth=1., lips=1., acne=1., redness=1., eye_light=1.))
        self.assertEqual(int(np.abs(self.render(cfg, large) - self.render(base, large))[:, 1650:].max()), 0)

    def test_a_person_who_is_not_there_changes_nothing(self):
        people = self.analysis.found['people']
        alone = replace(people.persons[0], box=(.1, .15, .4, .85))
        with mock.patch.dict(self.analysis.found, people=P.People((alone,), np.where(people.labels == 1, 1, 0).astype(np.uint8))):
            base = Retouch(smooth=.2)
            cfg = P.kept(base, RIGHT, replace(base, smooth=1.))
            self.assertTrue(np.array_equal(self.render(cfg), self.render(base)))

    def test_the_face_of_one(self):
        shape = self.image.shape[:2]
        plain = Retouch(shape=Reshape(jaw=.5))                      # (the first face, the larger of equals)
        other = P.kept(plain, RIGHT, replace(plain, shape=Reshape(eyes=.8, jaw=-.7)))
        # (the first one's shoulder reaches up to the second one's cheek: what a change of that face moves ends there)
        near = P.People(self.analysis.found['people'].persons, np.where(np.arange(1000)[None] < 620, 1, 2).repeat(600, 0).astype(np.uint8))
        with mock.patch.dict(self.analysis.found, people=near):
            before, after = (retouch_warp(shape, cfg, (), self.analysis).offsets for cfg in (plain, other))
        edge = int(.62 * before.shape[1])
        self.assertTrue(np.array_equal(before[:, :edge], after[:, :edge]))
        self.assertGreater(np.abs(after - before)[:, edge:].max(), 0)
        main = P.kept(plain, LEFT, replace(plain, shape=Reshape()), main=True)       # none for him, and nothing is left of 0.5
        self.assertIsNone(retouch_warp(shape, main, (), self.analysis))
        steep = P.kept(plain, RIGHT, replace(plain, shape=Reshape(**dict.fromkeys(('face_width', 'jaw', 'cheeks', 'eyes'), -1.))))
        offsets = retouch_warp(shape, steep, (), self.analysis).offsets
        bend = np.abs(np.gradient(offsets[..., 0] * offsets.shape[1], axis=1)).max()
        self.assertLess(bend, 1.)                                   # (nothing folds over)

    def test_the_lamps_know_that_a_face_was_shaped(self):
        plain = Retouch(smooth=.5)
        self.assertEqual(light_scene._content(plain, ())[0], light_scene._content(P.kept(plain, LEFT, replace(plain, smooth=.9)), ())[0])
        shaped = P.kept(plain, LEFT, replace(plain, shape=Reshape(jaw=.5)))
        self.assertNotEqual(light_scene._content(plain, ())[0], light_scene._content(shaped, ())[0])

    def test_nobody_grows_up_to_the_ear_of_another(self):
        # Two persons apart, between them a crowd without an edge: the first one grew through it up to the second one's hair.
        shape = 200, 400
        y, x = np.mgrid[:200, :400].astype(np.float32)
        skulls = [np.hypot((x - at) / 30, (y - 100) / 40) for at in (80, 300)]
        marks = np.zeros(shape, np.int32)
        marks[skulls[0] < 1.2] = 2
        marks[(x > 110) & (x < 262)] = 2
        marks[skulls[1] < .5] = 3
        costs = [np.hypot(x - at, y - 100) / 40 for at in (80, 300)]
        picture = np.full((*shape, 3), 30000, np.uint16)
        for arm, owner in ((None, 2), (x < 262, 1)):                # (a body seen there keeps its arm)
            labels = P._grown(picture, marks, np.ones(shape, bool), costs, skulls, [arm, None])
            self.assertEqual(int(labels[100, 258]), owner)
            self.assertEqual((int(labels[100, 80]), int(labels[100, 180]), int(labels[100, 300])), (1, 1, 2))

    def test_who_is_meant(self):
        people = self.analysis.found['people']
        self.assertEqual(people.match((LEFT, RIGHT)), {LEFT: 0, RIGHT: 1})
        self.assertEqual(people.match(((.27, .46),)), {(.27, .46): 0})              # a little beside: another lens correction
        self.assertEqual(people.match((LEFT, (.26, .5))), {LEFT: 0})                # one place each
        self.assertEqual(people.at((.9, .1)), 1)


class V2(unittest.TestCase):
    def test_values_go_to_the_person_at_the_place(self):
        from types import SimpleNamespace as N

        def person(number, x):
            mesh = np.array([[x - 5, 40], [x + 5, 60]], np.float32)
            return N(id=number, background=False, window=(x - 10, 30, x + 10, 90), mask=np.ones((60, 20), np.float32), regions={},
                     parsing=np.ones(1), face=N(source='mesh', mesh=mesh), corrections={}, protect={})
        photo_ = N(people=[person(1, 25), person(2, 75)], scale=1.)
        found = pv2.Analysis(photo_, np.zeros((100, 100, 3), np.uint8), 100)
        edit = pv2.PortraitV2(True, (('smooth', .3),), 'all').kept(RIGHT, pv2.PortraitV2(True, (('smooth', .9),), 'all'), False)
        self.assertEqual(edit.people, ((RIGHT, (('smooth', .9),)),))
        self.assertEqual(edit.kept(RIGHT, pv2.PortraitV2(True, (('smooth', .3),), 'all'), False).people, ())
        with mock.patch.object(pv2, 'replace', lambda source, scale: N(**{**vars(source), 'scale': scale})):
            people = pv2._people(found, edit, 1.).people
            self.assertEqual([p.retouch for p in people], [{'smooth': .3}, {'smooth': .9}])
            main = pv2._people(found, replace(edit, scope='main'), 1.).people
            self.assertEqual([p.retouch for p in main], [{'smooth': .3}, {'smooth': .9}])
        self.assertEqual(found.standing(((.5, .95),)), {})
        with mock.patch.dict(os.environ, TONERELAY_PORTRAIT_V2_RESEARCH='1'):
            self.assertTrue(pv2.PortraitV2(True, (), 'main', ((RIGHT, (('smooth', .5),)),)).active)


@MODELS
class OnAPhoto(unittest.TestCase):
    """Two people side by side, told apart by the models of the program."""

    @classmethod
    def setUpClass(cls):
        cls.folder = TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(cls.folder.cleanup)
        one = cv2.imread(str(PERSON))
        other = np.clip(one[:, ::-1].astype(np.float32) * (1.1, .95, .85), 0, 255).astype(np.uint8)
        pair = np.hstack((one, other))
        scale = 2600 / pair.shape[1]
        cls.path = Path(cls.folder.name) / 'pair.png'
        cv2.imwrite(str(cls.path), cv2.resize(pair, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC))
        cls.full, cls.small = load_photo(cls.path).image, load_photo(cls.path, 1560).image
        cls.analysis = analyze(cls.small)
        cls.people = P.of(cls.analysis)

    def edit(self, **values):
        base = Retouch(smooth=.2)
        return P.kept(base, self.people.persons[0].place, replace(base, **values))

    def test_two_persons_each_on_his_side(self):
        faces = [person for person in self.people.persons if person.face is not None]
        self.assertGreaterEqual(len(faces), 2)
        labels, middle = self.people.labels, self.people.labels.shape[1] // 2
        for person in faces:
            side = np.s_[:, :middle] if person.place[0] < .5 else np.s_[:, middle:]
            own = labels == self.people.persons.index(person) + 1
            self.assertGreater(own[side].sum() / own.sum(), .97)
        self.assertIs(P.of(self.analysis), self.people)             # (found once)

    def test_window_file_and_a_photo_nobody_opened(self):
        cfg = self.edit(smooth=.9, redness=.8, lips=.6, acne=.7, eye_light=.5)
        cfg = replace(cfg, shape=P.kept(Retouch(), self.people.persons[0].place, Retouch(shape=Reshape(jaw=-.4))).shape)
        plain = (None, .65, .85, .4, Color())
        view = PreviewRenderer(gpu=False, scopes=False).render(self.full, plain, Optics(), cfg, (), self.analysis, Film(), origin=self.small)[0]
        written = []
        for name, analysis in (('opened', self.analysis), ('unseen', None)):
            file, = export_photo(self.path, Path(self.folder.name), name, Formats(tiff=True), build_cube(*plain), Optics(), cfg, (), analysis,
                                 state=EditSettings(portrait=cfg))
            written.append(load_photo(file).image)
        self.assertTrue(np.array_equal(view, written[0]))
        self.assertTrue(np.array_equal(*written))
        preview = PreviewRenderer(gpu=False, scopes=False).render(self.small, plain, Optics(), cfg, (), self.analysis, Film())[0]
        apart = np.abs(preview.astype(np.int32) - resize_photo(view, 1560)).max(-1) > 4 * 257
        self.assertLess(apart.mean(), .004)
        drag = PreviewRenderer(live=True).render(self.small, plain, Optics(), cfg, (), self.analysis, Film(), cached_ai={})[0]
        untouched = render_retouch(resize_photo(self.small, 520), Retouch(smooth=.2), (), self.analysis, fast=True)
        half = drag.shape[1] // 2 + 8
        self.assertLessEqual(int(np.abs(drag[:, half:].astype(np.int32) - untouched[:, half:]).max()), 1)

    def test_a_match_on_the_parts_of_one(self):
        found = M.look(self.small)
        place = self.people.persons[0].place
        self.assertIsNone(found.of(place, known=True))              # (nobody has asked yet: no model on the interface thread)
        one = found.of(place)
        self.assertIs(found.of(None), found)
        self.assertEqual(set(one.outlines) - set(found.outlines), set())
        half = found.picture.shape[1] // 2
        for part in one.outlines:
            self.assertLess(one.share(part)[:, half + 6:].max(), .02, part)
            self.assertGreater(one.share(part)[:, :half].max(), .9, part)
        self.assertEqual(found.of((.5, .001)).outlines, {})         # nobody there: no part
        reference = M.Reference((resize_photo(self.small[:, ::-1], 700),))
        from tone_relay.color import fit_match
        whole = fit_match(self.small, self.small[::-1] // 2 + 9000, 'distribution')
        match = M.fit(whole, one, reference, 'scene')
        cubes, plain = M.cubes(match, M.at(M.PARTS, place), .65, .85, .4), build_cube(None, .65, .85, .4)
        laid = M.plan(found, cubes, plain).whole(self.small, plain)
        before = M.apply_cube(self.small, plain)
        side = self.small.shape[1] // 2 + 10
        self.assertEqual(float(np.abs(laid - before)[:, side:].max()), 0.)
        self.assertGreater(float(np.abs(laid - before)[:, :side].max()), .02)

    def test_a_match_for_many_photos_keeps_the_person_of_each(self):
        place = self.people.persons[0].place
        entry = BatchPhoto(self.path, None, Color(), Optics(), Retouch(), (), None, None, .65, .85, .4)
        other = self.small[::-1] // 2 + 9000
        reference = BatchReference(other, 'scene', replace(entry, match_regions=M.PARTS), .65, .85, .4,
                                   parts=lambda: M.Reference((other,)))
        folder = Path(self.folder.name) / 'batch'
        folder.mkdir()
        results = process_batch((replace(entry, match_regions=M.at(('hair',), place)), entry), reference, destination=folder,
                                formats=Formats(tiff=True))
        self.assertFalse([result.problems for result in results if result.problems])
        side = self.full.shape[1] // 2 + 20
        moved = [np.abs(load_photo(next(p for p in result.outputs if str(p).endswith('.tif'))).image.astype(np.int32) - self.full).max(-1)
                 for result in results]
        self.assertLessEqual(int(moved[0][:, side:].max()), 1)      # his alone
        self.assertGreater(int(moved[0][:, :side].max()), 1000)
        self.assertGreater(int(moved[1][:, side:].max()), 1000)     # nobody was chosen on that photo: everybody
        his, all_ = (next(fit.match for fit in result.fit.parts if fit.part == 'hair').chroma for result in results)
        self.assertFalse(np.array_equal(his, all_))                 # (fitted from his own hair)


class Window(keys.Window):
    def setUp(self):
        super().setUp()
        self.show(0)
        self.w._request_detection = lambda *_, **__: None           # (no model runs here)
        self.know(self.w.current)
        self.w._change_page(2)
        self.settled()

    def know(self, shot, faceless=False):
        shot.analysis = analysis = two_faces()
        if faceless:
            people = analysis.found['people']
            first = replace(people.persons[0], face=None, skin=0.)
            analysis.found['people'] = P.People((first, people.persons[1]), people.labels)

    def click(self, place):
        canvas = self.w.canvas
        spot = canvas._guide_pos(place).toPoint()
        QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=QPoint(spot))
        self.app.processEvents()

    def slide(self, name, value):
        self.w.retouch_knobs[name].slider.setValue(value)
        self.settled()

    def test_a_click_chooses_and_the_sliders_are_his(self):
        w = self.w
        self.slide('smooth', 20)
        self.assertIsNone(w.canvas.people)
        w.person_row.pick.click()
        self.assertEqual([w.person_row.who.itemText(i) for i in range(3)], ['所有人', '第 1 人', '第 2 人'])
        self.click(RIGHT)
        self.assertEqual((w._person(), w.person_row.who.currentIndex()), (RIGHT, 2))
        self.assertEqual(w.retouch_knobs['smooth'].value, 20)       # (what everybody has)
        self.slide('smooth', 70)
        self.assertEqual((w.current.portrait.smooth, w.current.portrait.people), (.2, ((RIGHT, (('smooth', .7),)),)))
        self.app.processEvents()
        self.assertIn('紋理磨皮', w.person_row.note.text())
        self.assertFalse(w.person_row.back.isHidden())
        self.click(LEFT)
        self.assertEqual((w._person(), w.retouch_knobs['smooth'].value), (LEFT, 20))
        w.person_row.who.setCurrentIndex(0)
        w._choose_person(None)
        self.slide('smooth', 40)                                    # everybody's: his own stays
        self.assertEqual((w.current.portrait.smooth, w.current.portrait.people), (.4, ((RIGHT, (('smooth', .7),)),)))
        self.click(RIGHT)
        w.person_row.back.click()
        self.assertEqual((w.current.portrait.people, w.retouch_knobs['smooth'].value), ((), 40))
        w._undo()
        self.assertEqual(w.current.portrait.people, ((RIGHT, (('smooth', .7),)),))
        self.assertEqual(w.retouch_knobs['smooth'].value, 70)

    def test_the_same_person_on_a_turned_mirrored_and_cropped_photo(self):
        w = self.w
        w.person_row.pick.click()
        for geometry, crop in ((Geometry(turns=1), (0., 0., 1., 1.)), (Geometry(turns=2, flip=True, angle=5.), (.05, .1, .95, .95)),
                               (Geometry(flip=True), (0., 0., .5, 1.))):
            w._change_photo('幾何', geometry=geometry, crop=crop)
            w._sync()
            self.settled()
            w._choose_person(None)
            self.click(RIGHT)
            self.assertEqual(w._person(), RIGHT, geometry)
            w.canvas.grab()                                         # (the marks are drawn through the geometry)

    def test_a_drag_on_a_person_does_what_it_does_without(self):
        w = self.w
        w.person_row.pick.click()
        w.modes.button(1).click()                                   # 比較: a drag moves the dividing line
        canvas, start = w.canvas, w.canvas._guide_pos(RIGHT).toPoint()
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=start)
        for step in range(1, 6):
            QTest.mouseMove(canvas, start - QPoint(12 * step, 0))
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=start - QPoint(60, 0))
        self.assertIsNone(w._person())
        self.assertLess(canvas.split, .75)
        self.assertNotEqual(canvas.split, .5)

    def test_what_cannot_be_one_persons_is_grey_and_says_why(self):
        w = self.w
        knob, tip = w.retouch_knobs['backdrop_even'], w.retouch_knobs['backdrop_even'].toolTip()
        self.assertTrue(tip)
        self.know(w.current, faceless=True)
        w.person_row.pick.click()
        w._choose_person(RIGHT)
        self.assertFalse(knob.isEnabled())
        self.assertEqual(knob.toolTip(), panel.WHOLE_TIP)
        self.assertTrue(w.retouch_knobs['acne'].isEnabled() and w.shape_knobs['jaw'].isEnabled())
        self.assertFalse(w.shape_knobs['waist'].isEnabled())
        w._choose_person(LEFT)                                      # no face, no skin
        self.assertFalse(w.retouch_knobs['acne'].isEnabled() or w.retouch_knobs['smooth'].isEnabled() or w.shape_knobs['jaw'].isEnabled())
        self.assertIn('沒有找到臉', w.person_row.note.text())
        w.portrait_tabs.button(2).click()
        self.assertIn(panel.BODY_TIP, w.person_row.note.text())
        w.portrait_tabs.button(0).click()
        w._choose_person(None)
        self.assertTrue(knob.isEnabled() and w.retouch_knobs['acne'].isEnabled())
        self.assertEqual(knob.toolTip(), tip)

    def test_the_choice_ends_with_the_photo_and_pasting_leaves_it_behind(self):
        w = self.w
        w.person_row.pick.click()
        w._choose_person(RIGHT)
        self.slide('smooth', 70)
        w._choose_person(None)
        self.slide('redness', 30)
        w._copy_photo_settings()
        self.show(1)
        self.know(w.current)
        w._sync()
        self.assertIsNone(w._person())
        w._paste_photo_settings()
        self.assertEqual((w.current.portrait.redness, w.current.portrait.people), (.3, ()))
        self.show(0)
        self.assertEqual(w.current.portrait.people, ((RIGHT, (('smooth', .7),)),))

    def test_a_person_who_is_not_found_any_more(self):
        w = self.w
        w.current.portrait = replace(Retouch(), people=(((.25, .02), (('smooth', .7),)),))
        people = w.current.analysis.found['people']
        w.current.analysis.found['people'] = P.People(people.persons, np.where(np.arange(600)[:, None] < 60, 0, people.labels).astype(np.uint8))
        w._sync()
        self.assertEqual(w.person_row.who.itemText(3), '找不到的人 1')
        w._choose_person((.25, .02))
        self.assertEqual(w.person_row.note.text(), panel.NOTES['lost'])
        w.person_row.back.click()
        self.assertEqual(w.current.portrait.people, ())

    def test_presets_and_the_mask_are_his(self):
        w = self.w
        w.person_row.pick.click()
        w._choose_person(RIGHT)
        w._portrait_preset()
        own = dict(w.current.portrait.people)[RIGHT]
        self.assertEqual((dict(own)['acne'], w.current.portrait.acne), (.63, 0.))
        mask = np.ones((60, 100), np.float32)
        self.assertEqual((w._person_mask(mask)[:, :50].max(), w._person_mask(mask)[:, 60:].min()), (0., 1.))
        w._apply_face_preset()
        self.assertEqual(w.current.portrait.shape, replace(Reshape(), people=w.current.portrait.shape.people))

    def test_the_match_of_one_person(self):
        w = self.w
        w._change_page(0)
        self.assertTrue(w.match_person_row.isHidden())
        w._region_clicked(1)
        self.assertFalse(w.match_person_row.isHidden())
        w.match_person_row.pick.click()
        self.click(RIGHT)
        self.assertEqual(w.current.match_regions, ('skin', '@0.75000,0.50000'))
        w._region_clicked(3)                                        # another part: the same person
        self.assertEqual(w.current.match_regions, ('skin', 'clothes', '@0.75000,0.50000'))
        self.assertEqual(w.match_person_row.who.currentIndex(), 2)
        w._match_person(None)
        self.assertEqual(w.current.match_regions, ('skin', 'clothes'))
        w._region_clicked(0)
        self.assertEqual(w.current.match_regions, ())

    def test_a_batch_leaves_the_person_who_was_chosen(self):
        from tone_relay.batch import BatchResult
        from tone_relay.color import Match
        w = self.w
        w.current.match_regions = M.at(('skin', 'hair'), RIGHT)
        w.reference, table = self.w.current.photo.image, np.zeros((5, 9))
        fit = Match(chroma=table)
        asked = []

        def batch(photos, reference, **_):
            asked.append((reference.anchor.match_regions, [photo_.match_regions for photo_ in photos]))
            return [BatchResult(photo_, fit) for photo_ in photos]
        self.w.reference = mock.Mock(image=w.current.photo.image)
        with mock.patch.object(self.desktop, 'process_batch', batch), mock.patch('tone_relay.desktop.exec_localized'):
            w._run_batch(w.photos, w._batch_reference(w.current))
            self.wait(lambda: w.batch_job is None and not w.matching, 'batch')
        self.assertEqual(asked[0][0], ('skin', 'hair'))
        self.assertEqual([shot.match_regions for shot in w.photos], [M.at(('skin', 'hair'), RIGHT), ('skin', 'hair'), ('skin', 'hair')])
        w.reference = None

    def test_three_languages(self):
        w = self.w
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        w.person_row.pick.click()
        w._choose_person(RIGHT)
        self.slide('smooth', 70)
        for language, first, own in (('en', 'Everyone', 'Texture Smoothing'), ('zh-Hans', '所有人', '纹理磨皮')):
            i18n.set_language(language)
            w._sync()
            self.assertEqual(w.person_row.who.itemText(0), first)
            self.assertIn(own, w.person_row.note.text())


if __name__ == '__main__':
    unittest.main()
