"""3.2: 角色色彩範本 - the colours of a character kept under a name and laid on other photos (colour_template.py, its panel)."""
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

import test_shortcuts25 as keys  # noqa: E402
from tone_relay import colour_template as T, i18n, light_scene, match_region as M, one_person as P  # noqa: E402
from tone_relay import colour_template_panel as panel  # noqa: E402
from tone_relay.batch import BatchPhoto, BatchReference, process_batch  # noqa: E402
from tone_relay.color import (Color, apply_cube, as_float, build_cube, fit_match, lab_to_rgb, linear_to_srgb, rgb_to_lab,  # noqa: E402
                              srgb_to_linear, to_u16)
from tone_relay.edit_state import EditSettings, decode_state, encode_state  # noqa: E402
from tone_relay.exports import Formats, export_photo  # noqa: E402
from tone_relay.film import BUILTINS, Film  # noqa: E402
from tone_relay.imaging import Optics, load_photo, resize_photo  # noqa: E402
from tone_relay.preview import PreviewRenderer  # noqa: E402
from tone_relay.retouch import Retouch, analyze  # noqa: E402

ASSETS = Path(__file__).resolve().parents[1] / 'tone_relay' / 'assets'
PERSON = ASSETS / 'demo_source.jpg'
MODELS = unittest.skipUnless((ASSETS / 'portrait.onnx').is_file() and PERSON.is_file(), 'the pinned models are staged from the source package')
SKIN, HAIR, BLACK, JACKET, RED = (.72, .05, .055), (.55, .13, -.06), (.24, .0, -.012), (.80, .012, .035), (.50, .16, .08)
WARM, COOL = ((1.3, 1., .6), -.5), ((.75, 1., 1.4), .4)


class Flat:
    """An outline that is there for every pixel of a mask."""
    strands = None

    def __init__(self, mask):
        self.mask = mask.astype(np.float32)

    def rows(self, guide, shape, y, stop):
        there = self.shares(guide, shape, y, stop)
        return there and there[:2]

    def shares(self, guide, shape, y, stop):
        return 0, cv2.resize(self.mask, shape[::-1], interpolation=cv2.INTER_NEAREST)[y:stop], None


def person(clothes=((BLACK, .5), (JACKET, .4), (RED, .1)), light=None, seed=3):
    """A photo of flat parts with folds and grain, side by side: skin, hair, then the materials of a costume by their shares."""
    chance = np.random.default_rng(seed)
    h, w = 160, 400
    lab, masks = np.zeros((h, w, 3)), {part: np.zeros((h, w), bool) for part in M.PARTS}
    columns = [('skin', SKIN, 80), ('hair', HAIR, 80)] + [('clothes', colour, round(240 * share)) for colour, share in clothes]
    x = 0
    for part, colour, width in columns:
        lab[:, x:x + width] = colour
        masks[part][:, x:x + width] = True
        x += width
    shade = (.12 * np.sin(np.linspace(0, 9, h))[:, None] + chance.normal(0, .012, (h, w)))[..., None]
    lab = lab * (1 + shade) + chance.normal(0, .004, (h, w, 3))
    rgb = np.clip(lab_to_rgb(lab.astype(np.float32)), 0, 1)
    if light is not None:
        rgb = lit(rgb, light)
    picture = to_u16(rgb)
    return M.Parts({part: Flat(mask) for part, mask in masks.items() if mask.any()}, picture)


def lit(rgb, light):
    gains, stops = light
    return linear_to_srgb(np.clip(srgb_to_linear(rgb) * np.array(gains, np.float32) * 2 ** stops, 0, 1))


def middle(rgb, own):
    return np.median(rgb_to_lab(as_float(rgb))[own], axis=0)


def finished(photo, match, regions=M.PARTS, strengths=(1., 1., 0.), grade=None, film=None):
    plain = build_cube(None, *strengths, grade, film=film)
    return np.clip(M.plan(photo, M.cubes(match, regions, *strengths, grade, film=film), plain).whole(photo.picture, plain), 0, 1)


def template(photo, grade=None, film=None, name='角色'):
    done = to_u16(np.clip(apply_cube(photo.picture, build_cube(None, 1., 1., 0., grade, film=film)), 0, 1))
    return T.Template(name, T.measure(photo, done))


class Numbers(unittest.TestCase):
    def off(self, photo, match, like, part, **settings):
        own = photo.core(part)
        return float(np.linalg.norm(middle(finished(photo, match, **settings), own) - middle(like.picture, like.core(part))))

    def test_another_light_gives_the_same_wig(self):
        like = person()
        made = template(like)
        for light in (WARM, COOL, ((1., 1., 1.), -1.)):
            photo = person(light=light, seed=8)
            before = np.linalg.norm(middle(photo.picture, photo.core('hair')) - middle(like.picture, like.core('hair')))
            match = T.fit(made, photo)
            self.assertGreater(before, .05)
            self.assertLess(self.off(photo, match, like, 'hair'), .012, light)
            self.assertLess(self.off(photo, match, like, 'skin'), .03, light)
            self.assertLess(self.off(photo, match, like, 'hair', strengths=(.65, .85, .4)), .5 * before, light)

    def test_the_finished_colours_count_not_what_the_grade_gets(self):
        like, photo = person(), person(light=WARM, seed=8)
        film = Film.for_preset(next(iter(BUILTINS.values())))
        for grade, look in ((Color(warmth=.35, contrast=.2), None), (Color(exposure=-.3), film)):
            aware, blind = T.fit(template(like), photo, grade, look), T.fit(template(like), photo)
            self.assertLess(self.off(photo, aware, like, 'hair', grade=grade, film=look), .015)
            self.assertLess(self.off(photo, aware, like, 'hair', grade=grade, film=look), .4 * self.off(photo, blind, like, 'hair', grade=grade, film=look))
        # and the template is that of the finished picture: a pale wig that was graded to be vivid is kept as vivid
        vivid = template(like, Color(saturation=.6))
        self.assertGreater(np.hypot(*vivid.parts['hair'].centres[2]), 1.15 * np.hypot(*template(like).parts['hair'].centres[2]))

    def test_a_costume_that_is_half_out_of_the_frame_keeps_its_materials(self):
        like = person()
        photo = person(clothes=((BLACK, .1), (JACKET, .8), (RED, .1)), light=WARM, seed=8)
        truth = person(clothes=((BLACK, .1), (JACKET, .8), (RED, .1)), seed=8)
        match, own = T.fit(template(like), photo), photo.core('clothes')
        goal = rgb_to_lab(as_float(truth.picture[own]))

        def error(rgb):
            return float(np.linalg.norm(rgb_to_lab(rgb[own]) - goal, axis=1).mean())
        before, after = error(as_float(photo.picture)), error(finished(photo, match))
        self.assertGreater(before, .06)
        self.assertLess(after, .025)
        spread = fit_match(photo.picture, like.picture, 'distribution', (own, like.core('clothes')), M.REACH['clothes'])
        former = error(finished(photo, replace(match, parts=(M.PartFit('clothes', spread),)), ('clothes',)))
        self.assertGreater(former, 2 * after)                       # what the match on parts does with a photo as the reference

    def test_the_sun_behind_the_hair_is_left_as_it_is(self):
        photo = person(light=WARM)
        own = next(item.match for item in T.fit(template(person()), photo).parts if item.part == 'hair')
        lab = np.array([[1., 0., 0.], [.98, .01, .02]], np.float32)
        self.assertLess(float(np.abs(own.desired(lab)[:, 1:] - lab[:, 1:]).max()), 1e-6)

    def test_only_the_parts_that_are_there(self):
        like, photo = person(), person(light=WARM)
        hair = T.Template('x', {'hair': template(like).parts['hair']})
        self.assertEqual([item.part for item in T.fit(hair, photo).parts], ['hair'])
        bald = M.Parts({part: outline for part, outline in photo.outlines.items() if part != 'hair'}, photo.picture)
        self.assertEqual([item.part for item in T.fit(template(like), bald).parts], ['skin', 'clothes'])
        none = T.fit(hair, bald)
        self.assertEqual(none.parts, ())
        self.assertFalse(T.only_parts(none))
        self.assertTrue(T.only_parts(T.fit(hair, photo)))
        self.assertFalse(T.only_parts(fit_match(like.picture, photo.picture, 'distribution')))
        self.assertFalse(T.only_parts(None))

    def test_the_record_is_the_fit_and_changes_nothing_else(self):
        photo = person(light=WARM)
        match = T.fit(template(person()), photo)
        state = EditSettings(match=match, match_regions=M.PARTS, fitted_mode='scene')
        back = decode_state(encode_state(state))
        self.assertTrue(np.array_equal(finished(photo, match), finished(photo, back.match)))
        self.assertTrue(T.only_parts(back.match))
        written = zlib.decompress(encode_state(state)).decode()
        self.assertNotIn('角色', written)                           # (nothing of the template: it can go)
        self.assertLess(len(encode_state(state)), 12000)
        # A version that does not know the parts takes the match of the whole photo: none.
        whole = build_cube(replace(back.match, parts=None), 1., 1., 0.)
        self.assertLess(float(np.abs(whole - build_cube(None, 1., 1., 0.)).max()), 2e-3)


class Paint(unittest.TestCase):
    """The upper half of the skin is the face."""

    def photo(self, face=None, light=None):
        whole = person(light=light)
        picture = whole.picture.copy()
        kinds = np.zeros((2, *picture.shape[:2]), bool)
        kinds[0, :80, :80] = kinds[1, 80:, :80] = True
        if face is not None:
            rgb = lab_to_rgb(np.tile(np.array(face, np.float32), (80, 80, 1)))
            picture[:80, :80] = to_u16(np.clip(rgb if light is None else lit(np.clip(rgb, 0, 1), light), 0, 1))
        return M.Parts(whole.outlines, picture, {'skin': tuple(kinds)})

    def test_what_is_paint(self):
        for name, face, wanted in (('skin', None, False), ('white', (.95, .004, .008), True), ('pale', (.93, .014, .018), True), ('blue', (.6, -.03, -.1), True),
                                   ('green', (.65, -.1, .06), True), ('red', (.5, .17, .09), True), ('in the sun', (.86, .06, .066), False),
                                   ('in the shade', (.45, .034, .036), False), ('blush', (.72, .068, .05), False)):
            for light in (None, WARM, COOL):
                with self.subTest(name, light=light):
                    self.assertEqual(T.painted(self.photo(face, light)), wanted)

    def test_without_a_neck_or_arms_nothing_is_said(self):
        photo = self.photo((.95, .004, .008))
        self.assertFalse(T.painted(M.Parts(photo.outlines, photo.picture, {'skin': (photo.held['skin'][0], np.zeros((160, 400), bool))})))
        self.assertFalse(T.painted(M.Parts(photo.outlines, photo.picture)))

    def test_whose_choice_it_is(self):
        every = M.PARTS
        self.assertEqual(T.without_paint(every, (), True), ('hair', 'clothes'))
        self.assertEqual(T.without_paint(every, (), False), every)
        self.assertEqual(T.without_paint(every, ('skin',), True), every)        # chosen on this photo
        self.assertEqual(T.without_paint(('skin',), (), True), ('skin',))       # (a template of the skin alone)


class Files(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.made = template(person(), name='初音 ミク')

    def content(self, **changes):
        return {**json.loads(T.write(self.made)), **changes}

    def test_written_and_read(self):
        back = T.read(T.write(self.made))
        self.assertEqual((back.name, set(back.parts)), ('初音 ミク', set(M.PARTS)))
        for part, colours in self.made.parts.items():
            for first, second in zip(colours, back.parts[part]):
                self.assertTrue(np.array_equal(first, second), part)
        self.assertEqual(back.swatches(), self.made.swatches())
        hair = np.array(back.swatches()['hair']) / 255
        self.assertLess(float(np.linalg.norm(rgb_to_lab(hair.astype(np.float32)[None])[0] - HAIR)), .04)
        black = rgb_to_lab(np.array(back.swatches()['clothes'], np.float32)[None] / 255)[0]
        self.assertLess(float(np.linalg.norm(black - BLACK)), .05)          # (the material there is most of, no mixture)

    def test_there_is_no_photo_in_it(self):
        data = T.write(self.made)
        self.assertLess(len(data), 6000)
        content = json.loads(data)
        self.assertEqual(set(content), {'kind', 'version', 'name', 'parts'})
        count = 0
        for part, numbers in content['parts'].items():
            self.assertEqual(set(numbers), {'palette'} if part == 'clothes' else {'light', 'centres', 'spreads'})
            count += np.concatenate([np.ravel(value) for value in numbers.values()]).size
        self.assertLessEqual(count, 2 * 36 + 4 * T.MATERIALS)       # (the photo has 192,000 numbers)
        # The same pixels in other places give the same template: where a colour was is not in it.
        photo, chance = person(), np.random.default_rng(5)
        mixed = photo.picture.copy()
        for part in M.PARTS:
            own = photo.outlines[part].mask > 0
            mixed[own] = chance.permutation(mixed[own])
        first, second = (template(M.Parts(photo.outlines, picture)) for picture in (photo.picture, mixed))
        for part in ('skin', 'hair'):
            whole = [T.Colours.of(rgb_to_lab(as_float(picture[photo.outlines[part].mask > 0]))) for picture in (photo.picture, mixed)]
            self.assertLess(max(float(np.abs(a - b).max()) for a, b in zip(*whole)), 1e-6)
            self.assertLess(float(np.abs(first.parts[part].light - second.parts[part].light).max()), .02)

    def test_a_file_from_somebody_else(self):
        good = T.write(self.made)
        deep = b'[' * 60000
        part = self.content()['parts']
        spoilt = {
            'nothing': b'', 'a picture': b'\xff\xd8\xff\xe0' + bytes(200), 'half': good[:len(good) // 2], 'too deep': deep,
            'too large': good + b' ' * T.MOST_BYTES, 'another kind': json.dumps(self.content(kind='x')).encode(),
            'a list': b'[1, 2]', 'version 0': json.dumps(self.content(version=0)).encode(), 'version true': json.dumps(self.content(version=True)).encode(),
            'newer': json.dumps(self.content(version=2)).encode(), 'no name': json.dumps(self.content(name='\u202e\n\x07 ')).encode(),
            'name is a number': json.dumps(self.content(name=5)).encode(), 'no parts': json.dumps(self.content(parts={})).encode(),
            'parts is a list': json.dumps(self.content(parts=['hair'])).encode(), 'not a number': good.replace(b'"light": [\n', b'"light": [NaN,', 1),
            'infinite': json.dumps(self.content(parts={'hair': {**part['hair'], 'light': [1e999] * 11}})).encode(),
        }
        for name, change in {
            'eleven lights': {'light': part['hair']['light'][:-1]}, 'falling': {'light': part['hair']['light'][::-1]},
            'true': {'light': [True] * 11}, 'text': {'light': ['.5'] * 11}, 'too bright': {'light': [2.] * 11},
            'too vivid': {'centres': [[3., 0.]] * 5}, 'no spread': {'spreads': [[0., 0., 0.]] * 5}, 'impossible spread': {'spreads': [[.01, .2, .01]] * 5},
            'nested': {'centres': [[[.1], .1]] * 5}, 'an object': {'light': {'0': .5}},
        }.items():
            spoilt[name] = json.dumps(self.content(parts={'hair': {**part['hair'], **change}})).encode()
        for name, rows in {'no colour': [], 'too many': [[.05, .5, 0., 0.]] * 20, 'more than all': [[.8, .5, 0., 0.]] * 3, 'below nothing': [[-.2, .5, 0., 0.], [1.2, .5, 0, 0]],
                           'a wild colour': [[1., .5, .9, 0.]]}.items():
            spoilt[name] = json.dumps(self.content(parts={'clothes': {'palette': rows}})).encode()
        for name, data in spoilt.items():
            with self.subTest(name), self.assertRaises(T.TemplateError):
                T.read(data)
        self.assertIn('較新版本', str(self.refusal(spoilt['newer'])))
        kept = T.read(json.dumps(self.content(name='\u202e' + 'A\x00\nB' + 'x' * 500, more=1, parts={**part, 'eyes': 3})).encode())
        self.assertEqual((kept.name[:4], len(kept.name), set(kept.parts)), ('A Bx', T.NAME, set(M.PARTS)))

    def refusal(self, data):
        try:
            T.read(data)
        except T.TemplateError as error:
            return error

    def test_the_folder(self):
        kept = T.Templates(self.folder / 'colour-templates')
        self.assertEqual(kept.all(), ([], []))                      # (nothing is made before something is saved)
        self.assertFalse(kept.folder.exists())
        kept.save(self.made)
        (kept.folder / 'broken.hwcolor').write_bytes(b'{')
        (kept.folder / 'notes.txt').write_text('x')
        items, problems = kept.all()
        self.assertEqual([item.name for item in items], ['初音 ミク'])
        self.assertEqual(items[0].id, self.made.id)
        self.assertEqual([name for name, _ in problems], ['broken.hwcolor'])
        gift = self.folder / 'gift.hwcolor'
        T.write_file(gift, self.made)
        taken = kept.take_in(gift)
        self.assertEqual((taken.name, taken.id != self.made.id), ('初音 ミク 2', True))
        self.assertEqual(kept.free_name('x' * 80), 'x' * T.NAME)
        kept.remove(taken)
        kept.remove(taken)                                          # (gone already: no error)
        self.assertEqual(len(kept.all()[0]), 1)

    def test_a_crash_while_writing_leaves_the_former_file(self):
        kept = T.Templates(self.folder)
        kept.save(self.made)
        before = (self.folder / f'{self.made.id}.hwcolor').read_bytes()
        for broken in ('os.replace', 'os.fsync'):
            with mock.patch(broken, side_effect=OSError('disk full')), self.assertRaises(OSError):
                kept.save(replace(self.made, name='other'))
            self.assertEqual([path.name for path in self.folder.iterdir()], [f'{self.made.id}.hwcolor'])
        self.assertEqual((self.folder / f'{self.made.id}.hwcolor').read_bytes(), before)


class Beside(unittest.TestCase):
    """The hair takes a piece of what is beside it along: 20 of its 60 columns, and the photo goes on after them."""

    def photo(self, wall):
        whole = person(light=WARM)
        picture = whole.picture.copy()
        x = np.arange(80, 160) if wall is None else np.arange(160, 240)
        picture[:, 120:160] = picture[:, x[40:]] if wall is None else to_u16(np.clip(lab_to_rgb(np.tile(np.array(wall, np.float32), (160, 40, 1))), 0, 1))
        hair = np.zeros(picture.shape[:2], bool)
        hair[:, 80:140] = True
        return M.Parts({**whole.outlines, 'hair': Flat(hair)}, picture)

    def said(self, photo, regions=M.PARTS, strengths=(.65, .85, .4), subject=None, like=None):
        if subject is None:
            subject = np.ones(photo.picture.shape[:2], np.float32)
            subject[:, 120:160] = 0
        match = T.fit(template(like or person()), photo)
        with mock.patch.object(T, '_u2net', return_value=subject):
            return T.beside(photo, match, regions, strengths)

    def test_a_wall_in_the_colour_of_the_wig(self):
        found = self.said(self.photo(None))
        self.assertEqual(set(found), {'hair'})
        self.assertAlmostEqual(found['hair'], 1 / 3, delta=.05)
        self.assertEqual(self.said(self.photo(None), ('skin',)), {})
        self.assertEqual(self.said(self.photo(None), strengths=(0., 0., 0.)), {})           # (nothing changes: nothing to say)
        self.assertEqual(self.said(self.photo(None), subject=np.ones((160, 400), np.float32)), {})

    def test_what_the_subject_network_leaves_out_is_not_enough(self):
        photo = self.photo(None)
        photo.picture[:, 140:160] = to_u16(np.array([.1, .5, .1]))  # the photo does not go on in the same colour: boots, a sleeve
        self.assertEqual(self.said(photo), {})

    def test_hair_and_dress_of_one_colour(self):
        same = person(clothes=((HAIR, 1.),), light=WARM)
        everybody = np.ones((160, 400), np.float32)
        self.assertEqual(set(self.said(same, ('hair',), subject=everybody)), {'edge'})      # one changes, the other does not
        self.assertEqual(self.said(same, subject=everybody, like=person(clothes=((HAIR, 1.),))), {})    # both change alike


@MODELS
class OnAPhoto(unittest.TestCase):
    """The person of the program's own photo, in two lights."""

    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        rgb = as_float(load_photo(PERSON).image)
        rgb = cv2.resize(rgb, None, fx=2400 / max(rgb.shape), fy=2400 / max(rgb.shape), interpolation=cv2.INTER_CUBIC)
        cls.paths = []
        for name, light in (('hall', None), ('lamp', WARM)):
            cls.paths.append(cls.folder / f'{name}.png')
            cv2.imwrite(str(cls.paths[-1]), to_u16(lit(np.clip(rgb, 0, 1), light) if light else np.clip(rgb, 0, 1))[..., ::-1])
        cls.first, cls.photo = (load_photo(path, 1560).image for path in cls.paths)
        found = M.on_photo(cls.first, Retouch(), (), None)
        cls.template = T.Template('角色', T.measure(found, cls.first))
        cls.grade = Color(warmth=.15, contrast=.1)
        cls.found = M.on_photo(cls.photo, Retouch(), (), None)
        cls.match = T.fit(cls.template, cls.found, cls.grade)

    def test_the_wig_gets_the_colour_it_has_on_the_other_photo(self):
        first = M.on_photo(self.first, Retouch(), (), None)
        done = finished(self.found, self.match, grade=self.grade)
        ungraded = apply_cube(self.found.picture, build_cube(None, 1., 1., 0., self.grade))
        for part, least in (('hair', .015), ('skin', .03)):
            goal, own = middle(first.picture, first.core(part)), self.found.core(part)
            after, before = (float(np.linalg.norm(middle(rgb, own) - goal)) for rgb in (done, ungraded))
            self.assertLess(after, least, part)
            self.assertLess(after, .5 * before, part)

    def test_preview_full_size_file_and_a_photo_nobody_opened(self):
        colour = self.match, .65, .85, .4, self.grade, None, M.PARTS
        full = load_photo(self.paths[1]).image
        view = PreviewRenderer(gpu=False, scopes=False).render(full, colour, Optics(), Retouch(), (), None, Film(), origin=self.photo)[0]
        state = EditSettings(self.grade, match=self.match, match_regions=M.PARTS)
        file, = export_photo(self.paths[1], self.folder, 'opened', Formats(tiff=True), build_cube(self.match, .65, .85, .4, self.grade),
                             Optics(), Retouch(), (), None, state=state)
        # (An Apple chip takes the table for a file on its GPU and for this view on the CPU: one step of 65535, as in test_match_region33.)
        self.assertLessEqual(np.abs(view.astype(np.int32) - load_photo(file).image).max(), 1)
        preview = PreviewRenderer(gpu=False, scopes=False).render(self.photo, colour, Optics(), Retouch(), (), None, Film())[0]
        self.assertLess((np.abs(preview.astype(np.int32) - resize_photo(view, 1560)).max(-1) > 4 * 257).mean(), .01)
        # A batch over a photo that was never opened: the template is fitted there, on the same picture, to the same match.
        anchor = BatchPhoto(self.paths[0], self.first, Color(), Optics(), Retouch(), (), None, None, .65, .85, .4, match_regions=M.PARTS)
        unseen = replace(anchor, source=self.paths[1], preview=None, grade=self.grade, match_regions=())
        run = T.ForBatch(self.template, M.PARTS, (.65, .85, .4))
        result, = process_batch((unseen,), BatchReference(run, 'scene', anchor, .65, .85, .4), destination=self.folder, suffix='-batch',
                                formats=Formats(tiff=True))
        self.assertEqual(result.problems, [])
        self.assertTrue(np.array_equal(load_photo(file).image, load_photo(result.outputs[0]).image))
        self.assertIs(run.done[self.paths[1]][0], result.fit)

    def test_the_colours_of_one_of_several_people(self):
        first, second = (resize_photo(photo, 1100) for photo in (self.first, self.photo[:, ::-1]))
        pair = np.hstack((first, second))
        found = M.on_photo(pair, Retouch(), (), None)
        measured, people = T.measure_each(found, pair, pair)        # (nobody has looked for faces yet)
        self.assertEqual([number for number, *_ in measured][:3], [None, 0, 1])
        for number, parts, painted in measured[1:]:
            self.assertFalse(painted)
            left = people.persons[number].place[0] < .5
            like = T.measure(M.on_photo(first if left else second, Retouch(), (), None), first if left else second)
            off = [float(np.linalg.norm(T._middle(parts[part]) - T._middle(like[part]))) for part in ('skin', 'hair')]
            self.assertLess(max(off), .03, number)
        self.assertGreater(float(np.linalg.norm(T._middle(measured[1][1]['skin']) - T._middle(measured[2][1]['skin']))), .05)
        self.assertEqual(T.measure_each(self.found, self.photo, self.photo)[1], None)

    def test_a_photo_without_a_person_is_left_alone(self):
        path = self.folder / 'wall.png'
        cv2.imwrite(str(path), np.full((600, 800, 3), (90, 120, 160), np.uint8))
        anchor = BatchPhoto(path, None, Color(), Optics(), Retouch(), (), None, None, .65, .85, .4)
        run = T.ForBatch(self.template, M.PARTS, (.65, .85, .4))
        result, = process_batch((anchor,), BatchReference(run, 'scene', replace(anchor, match_regions=M.PARTS), .65, .85, .4))
        self.assertEqual((result.fit, result.problems, run.without, run.done), (None, [], [path], {}))


def thirds(image):
    """In the place of the models: the parts of the pictures of `person`."""
    small = resize_photo(image, 400)
    return M.Parts({part: outline for part, outline in person().outlines.items()}, small)


class Window(keys.Window):
    def setUp(self):
        for target, name, value in ((M, 'look', thirds), (T, '_u2net', lambda image, _: np.ones(image.shape[:2], np.float32))):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        super().setUp()
        self.w._request_detection = lambda *_, **__: None           # (no model runs here)
        self.people = []
        for name, light in (('hall', None), ('lamp', WARM), ('shade', COOL)):
            path = self.folder / f'{name}.png'
            cv2.imwrite(str(path), cv2.resize(person(light=light).picture, (1000, 400))[..., ::-1])
            self.people.append(path)
        self.w.add_files([str(path) for path in self.people])
        self.wait(lambda: len(self.w.photos) == 6, 'photos')
        self.settled()
        self.w._change_page(0)
        self.row('hall')

    def row(self, name):
        self.show(next(i for i, shot in enumerate(self.w.photos) if shot.path.stem == name))
        self.w._sync()
        return self.w.current

    def answer(self, name=None, parts=M.PARTS, code=None):
        """What the user does with the window that asks for the name."""
        def asked(dialog, *_):
            if isinstance(dialog, panel.SaveTemplate):
                self.asked = dialog
                if name is not None:
                    dialog.name.setText(name)
                for part, (box, _) in dialog.parts.items():
                    if box.isChecked() != (part in parts):
                        box.click()
                return panel.QDialog.DialogCode.Accepted if code is None else code
            self.fail(f'unexpected question: {dialog}')
        return mock.patch.object(panel, 'exec_localized', asked)

    def save(self, name='初音', **more):
        with self.answer(name, **more):
            self.w.template_save.click()
            self.wait(lambda: self.w._template() is not None and self.w._template().name == name and not self.w.jobs, 'template saved')

    def apply(self):
        self.w.match_button.click()
        self.wait(lambda: not self.w.matching, 'template laid on the photo')
        self.settled()

    def test_saved_from_one_photo_and_laid_on_another(self):
        w = self.w
        self.assertFalse(w.template_hint.isHidden())
        self.save()
        self.assertEqual([path.suffix for path in w.templates.folder.iterdir()], ['.hwcolor'])
        self.assertEqual((w.template_list.count(), w.template_list.currentRow(), w.template_list.item(0).text()), (1, 0, '初音'))
        self.assertTrue(w.template_hint.isHidden() and w.mode_combo.isHidden() and w.same_scene_toggle.isHidden())
        self.assertIsNone(w.current.match)                          # (saving changes no photo)
        shot, goal = self.row('lamp'), middle(person().picture, person().core('hair'))
        self.assertEqual(w.match_button.text(), '套用範本')
        self.assertIn('初音', w.match_note.text())
        before = float(np.linalg.norm(middle(resize_photo(w.preview_pixels, 400), person().core('hair')) - goal))
        steps = len(w.undo_history)
        self.apply()
        self.assertEqual((len(w.undo_history), w.undo_history[-1].title), (steps + 1, '套用角色色彩範本'))
        self.assertTrue(T.only_parts(shot.match))
        self.assertEqual((shot.match_regions, shot.tone, shot.chroma, shot.skin), (M.PARTS, 65, 85, 40))
        after = float(np.linalg.norm(middle(resize_photo(w.preview_pixels, 400), person().core('hair')) - goal))
        self.assertLess(after, .5 * before)
        self.assertIn('已套用到', w.match_note.text())
        self.apply()
        self.assertEqual(len(w.undo_history), steps + 1)            # (the same again: nothing to do)
        # The template goes; the photo keeps what it has, also when it is read again.
        shown, match = w.preview_pixels.copy(), shot.match
        with mock.patch.object(panel, 'exec_localized', lambda box, *_: box.buttons()[0].click() if box.buttons()[0].text() == '刪除' else box.buttons()[1].click()):
            w._delete_template(w._template())
        self.wait(lambda: not w.jobs and w.template_list.count() == 0, 'template deleted')
        self.assertEqual((list(w.templates.folder.iterdir()), w.reference, shot.match is match), ([], None, True))
        w._queue_preview(1)
        self.settled()
        self.assertTrue(np.array_equal(shown, w.preview_pixels))
        back = decode_state(encode_state(EditSettings(match=shot.match, match_regions=shot.match_regions)))
        self.assertTrue(T.only_parts(back.match))
        w._undo()
        self.assertEqual((shot.match, shot.match_regions), (None, ()))

    def test_only_the_parts_that_are_wanted(self):
        w = self.w
        self.save('髮色', parts=('hair', 'clothes'))
        shot = self.row('lamp')
        buttons = [w.region_row.group.button(index) for index in range(4)]
        self.assertEqual([b.isEnabled() for b in buttons], [False, False, True, True])
        self.assertEqual([b.isChecked() for b in buttons], [False, False, True, True])
        w._region_clicked(3)
        self.assertEqual(shot.match_regions, ('hair',))
        w._region_clicked(2)                                        # the last one stays
        self.assertEqual(shot.match_regions, ('hair',))
        self.apply()
        self.assertEqual((shot.match_regions, [item.part for item in shot.match.parts]), (('hair',), ['hair', 'clothes']))
        own = person().core('clothes')
        self.assertTrue(np.array_equal(resize_photo(w.preview_pixels, 400)[own], resize_photo(shot.photo.image, 400)[own]))
        w._region_clicked(3)                                        # the clothes too: they have been fitted already
        self.settled()
        self.assertFalse(np.array_equal(resize_photo(w.preview_pixels, 400)[own], resize_photo(shot.photo.image, 400)[own]))
        w._region_clicked(0)
        self.assertEqual(shot.match_regions, ('hair', 'clothes'))   # (the whole photo has no colours of a template)

    def test_a_batch_does_what_the_button_does(self):
        w = self.w
        self.save()
        shot = self.row('lamp')
        self.apply()
        alone = shot.match
        w._undo()
        self.row('hall')
        notices = []
        with mock.patch.object(self.desktop, 'exec_localized', lambda box, *_: notices.append(box.text())):
            w.match_batch_button.click()
            self.wait(lambda: notices and not w.jobs, 'batch')
        self.assertEqual([other.match is not None for other in w.photos if other.path in self.people], [True] * 3)
        self.assertTrue(np.array_equal(finished(person(), alone), finished(person(), shot.match)))
        self.assertEqual((shot.match_regions, shot.match_mode), (M.PARTS, 'scene'))
        self.assertIn('6 / 6', notices[0])

    def test_a_painted_face_keeps_its_paint(self):
        w = self.w
        self.save()
        shot, notices = self.row('lamp'), []
        lamp = resize_photo(load_photo(self.people[1], 1560).image, 400)
        with mock.patch.object(T, 'painted', lambda found: np.array_equal(found.picture, lamp)):
            self.apply()
            self.assertEqual((shot.match_regions, [item.part for item in shot.match.parts]), (('hair', 'clothes'), list(M.PARTS)))
            self.assertIn('沒有套用皮膚', w.match_note.text())
            w._region_clicked(1)                                    # wanted all the same: it has been fitted
            self.settled()
            self.assertEqual(shot.match_regions, M.PARTS)
            self.assertNotIn('沒有套用皮膚', w.match_note.text())
            w._undo()
            w._undo()
            self.row('hall')
            with mock.patch.object(self.desktop, 'exec_localized', lambda box, *_: notices.append(box.text())):
                w.match_batch_button.click()
                self.wait(lambda: notices and not w.jobs, 'batch')
        self.assertIn('沒有套用皮膚：\nlamp.png', notices[0])
        self.assertEqual([other.match_regions for other in w.photos if other.path in self.people], [M.PARTS, ('hair', 'clothes'), M.PARTS])

    def test_a_batch_names_the_photos_that_need_a_look(self):
        w = self.w
        self.save()
        notices = []
        lamp = resize_photo(load_photo(self.people[1], 1560).image, 400)

        def beside(found, *_):
            return {'hair': .31} if np.array_equal(found.picture, lamp) else {}

        def look(image):                                            # one of the photos shows nobody
            return M.Parts({}, resize_photo(image, 400)) if np.ptp(image[::9, ::9].astype(int)) < 9000 else thirds(image)
        with (mock.patch.object(self.desktop, 'exec_localized', lambda box, *_: notices.append(box.text())),
              mock.patch.object(T, 'beside', beside), mock.patch.object(M, 'look', look)):
            light_scene._known.clear()
            w.match_batch_button.click()
            self.wait(lambda: notices and not w.jobs, 'batch')
        self.assertIn('lamp.png', notices[0])
        self.assertIn('同色', notices[0])
        self.assertNotIn('shade.png', notices[0])
        shot = self.row('lamp')
        self.assertIn('頭髮的範圍裡約 31%', w.match_note.text())
        w._region_clicked(2)                                        # without the hair there is nothing beside it
        self.assertNotIn('範圍裡', w.match_note.text())
        self.assertIsNotNone(shot.match)

    def test_saved_again_renamed_and_given_away(self):
        w = self.w
        self.save()
        first = w._template()
        self.row('lamp')
        with self.answer(), mock.patch.object(w, '_ask_replace', return_value=True) as asked:
            w._save_template(first)
            self.wait(lambda: w._template() is not None and w._template() is not first and not w.jobs, 'saved again')
        asked.assert_not_called()                                   # (it is the one that is to be replaced)
        self.assertEqual((self.asked.name.text(), w._template().id, len(list(w.templates.folder.iterdir()))), ('初音', first.id, 1))
        self.assertNotEqual(w._template().swatches(), first.swatches())
        with self.answer('初音'), mock.patch.object(w, '_ask_replace', return_value=True) as asked:
            w.template_save.click()
            self.wait(lambda: asked.called and not w.jobs, 'asked')
        self.assertEqual(len(list(w.templates.folder.iterdir())), 1)
        with mock.patch.object(panel.QInputDialog, 'getText', return_value=(' 巡音\n ', True)):
            w._rename_template(w._template())
            self.wait(lambda: w._template().name == '巡音' and not w.jobs, 'renamed')
        gift = self.folder / 'out' / '巡音.hwcolor'
        gift.parent.mkdir()
        with mock.patch.object(panel.file_dialogs, 'getSaveFileName', return_value=(str(gift.with_suffix('')), '')) as asked:
            w._export_template(w._template())
            self.wait(lambda: gift.exists() and not w.jobs, 'exported')
        self.assertTrue(asked.call_args[0][2].endswith('巡音.hwcolor'))
        bad = gift.with_name('bad.hwcolor')
        bad.write_bytes(b'{}')
        told = []
        w._alert = lambda title, text: told.append((title, text))
        with mock.patch.object(panel.file_dialogs, 'getOpenFileNames', return_value=([str(gift), str(bad)], '')):
            w._import_templates()
            self.wait(lambda: w.template_list.count() == 2 and not w.jobs, 'imported')
        self.assertEqual([w.template_list.item(row).text() for row in range(2)], ['巡音', '巡音 2'])
        self.assertEqual((told[0][0], 'bad.hwcolor' in told[0][1]), ('有範本沒有匯入', True))

    def test_whose_colours(self):
        w, colours = self.w, template(person()).parts
        other = {'hair': colours['hair']}
        people = P.People((P.Person((.2, .5), 0, (.1, .2, .3, .4), .4), P.Person((.7, .5), 1, (.5, .1, .9, .9), .4)), np.ones((4, 4), np.uint8))
        measured = [(None, colours, False), (0, other, False), (1, colours, True)]
        self.assertEqual(w._whose(w.current, measured, people), 2)  # (the larger one)
        w.current.match_regions = M.at(('hair',), (.2, .5))
        self.assertEqual(w._whose(w.current, measured, people), 1)  # the one who is chosen
        self.assertEqual(w._whose(w.current, measured[:1], None), 0)
        w.current.match_regions = ()
        dialog = panel.SaveTemplate(w, [('a', colours, False), ('b', colours, True)], 1)
        self.assertEqual((dialog.parts['skin'][0].isChecked(), dialog.parts['hair'][0].isChecked(), dialog.paint.isHidden()), (False, True, False))
        dialog.who.setCurrentIndex(0)                               # (not painted: all of it)
        self.assertEqual((dialog.parts['skin'][0].isChecked(), dialog.paint.isHidden()), (True, True))
        dialog.who.setCurrentIndex(1)
        dialog.parts['skin'][0].click()                             # wanted all the same
        self.assertEqual(set(dialog.taken()), set(M.PARTS))
        dialog.deleteLater()
        with self.answer('一號'):
            w._ask_template(measured, 1, None)
            self.wait(lambda: w._template() is not None and not w.jobs, 'saved')
        self.assertEqual([self.asked.who.itemText(row) for row in range(3)], ['所有人', '第 1 人', '第 2 人'])
        self.assertEqual(set(w._template().parts), {'hair'})

    def test_a_reference_photo_takes_over_again(self):
        w = self.w
        self.save()
        shot = self.row('lamp')
        self.apply()
        w._load_reference(self.people[2])
        self.wait(lambda: not w.reference_loading and not w.jobs, 'reference')
        self.assertIsNone(w._template())
        self.assertEqual((w.template_list.currentRow(), w.match_button.text(), w.mode_combo.isHidden()), (-1, '分析並追色', False))
        self.assertTrue(T.only_parts(shot.match))
        w.template_list.itemClicked.emit(w.template_list.item(0))
        self.assertEqual(w._template().name, '初音')
        self.assertFalse(w.region_row.group.button(0).isEnabled())

    def test_three_languages(self):
        w = self.w
        self.save()
        self.row('lamp')
        w.resize(1030, 670)
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        for language, title, button in (('en', 'Character Colors', 'Apply Template'), ('zh-Hans', '角色色彩模板', '应用模板'), ('zh-Hant', '角色色彩範本', '套用範本')):
            w._select_language(language)
            self.app.processEvents()
            self.assertIn(title, w.template_fold.header.text())
            self.assertEqual(w.match_button.text(), button)
            self.assertEqual(w.template_list.item(0).text(), '初音')
            # (The Windows host draws without fonts, every letter as wide as an M: English is wider there than the smallest
            # window has room for, also in rows that are older than this one.)
            letters = w.match_button.fontMetrics()
            if letters.horizontalAdvance('i') < letters.horizontalAdvance('M'):
                for child in (w.template_save, w.template_more, w.template_list, w.match_button):
                    self.assertGreaterEqual(child.width(), child.minimumSizeHint().width(), language)


for name in dir(keys.Window):           # (the former tests of that window run in their own file)
    if name.startswith('test_') and name not in Window.__dict__:
        setattr(Window, name, None)


if __name__ == '__main__':
    unittest.main()
