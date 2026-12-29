"""追色 on parts of the person: skin, hair, clothes (match_region.py, 3.3)."""
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from types import SimpleNamespace
import unittest
from unittest import mock
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from tone_relay import i18n, light_scene, look_thumbnail, match_region as M, match_report  # noqa: E402
from tone_relay.batch import BatchPhoto, BatchReference, process_batch  # noqa: E402
from tone_relay.color import Color, Match, Reach, as_float, build_cube, fit_match, lab_to_rgb, rgb_to_lab, to_u16  # noqa: E402
from tone_relay.content_guard import ContentGuard  # noqa: E402
from tone_relay.copy_settings import chosen, modified  # noqa: E402
from tone_relay.edit_state import EditSettings, decode_state, encode_state, look_digest, newer_features  # noqa: E402
from tone_relay.exports import Formats, export_photo  # noqa: E402
from tone_relay.film import Film  # noqa: E402
from tone_relay.imaging import Optics, load_photo, render_color, resize_photo  # noqa: E402
from tone_relay.lut_input import CubeLook  # noqa: E402
from tone_relay.preview import PreviewRenderer  # noqa: E402
from tone_relay.retouch import Retouch  # noqa: E402

ASSETS = Path(__file__).resolve().parents[1] / 'tone_relay' / 'assets'
PERSON = ASSETS / 'demo_source.jpg'
MODELS = unittest.skipUnless((ASSETS / 'portrait.onnx').is_file() and PERSON.is_file(),
                             'pinned portrait.onnx and demo_source.jpg are staged from the source package')


def recoloured(frame, channels=(2, 0, 1), light=.9):
    """The same people in other colours (the channels exchanged): a wig of another colour."""
    return to_u16(as_float(frame)[..., list(channels)] ** light)


def fields_of(state):
    return json.loads(zlib.decompress(encode_state(state)))['settings']


def with_fields(state, **changes):
    payload = json.loads(zlib.decompress(encode_state(state)))
    payload['settings'].update(changes)
    return zlib.compress(json.dumps(payload).encode())


def noise(seed, shape=(120, 160)):
    return np.random.default_rng(seed).integers(3000, 62000, (*shape, 3), dtype=np.uint16)


class Records(unittest.TestCase):
    def setUp(self):
        self.whole = fit_match(noise(1), noise(2), 'scene')
        self.hair = fit_match(noise(3), noise(4), 'distribution')
        self.fitted = replace(self.whole, parts=(M.PartFit('hair', self.hair), M.PartFit('clothes', self.whole, False)))

    def test_a_photo_matched_as_a_whole_has_the_record_of_before(self):
        plain = EditSettings(match=self.whole)
        self.assertNotIn('match_regions', fields_of(EditSettings()))
        self.assertNotIn('match_regions', fields_of(plain))
        self.assertNotIn('match', fields_of(plain).get('features', {}))
        tried = EditSettings(match=self.fitted)                         # parts were tried and given up again
        self.assertEqual(encode_state(tried), encode_state(plain))
        self.assertEqual(look_digest(tried), look_digest(plain))
        self.assertIsNone(decode_state(encode_state(tried)).match.parts)

    def test_parts_and_their_fits_are_stored(self):
        state = EditSettings(match=self.fitted, match_regions=('hair', 'clothes'))
        read = decode_state(encode_state(state))
        self.assertEqual(read.match_regions, ('hair', 'clothes'))
        self.assertEqual([(fit.part, fit.shown) for fit in read.match.parts], [('hair', True), ('clothes', False)])
        np.testing.assert_array_equal(read.match.parts[0].match.chroma, self.hair.chroma)
        self.assertIsNotNone(read.match.scene)                          # what an earlier version shows
        self.assertTrue(read.says_the_same(state))
        self.assertNotEqual(look_digest(state), look_digest(replace(state, match_regions=('hair',))))

    def test_an_earlier_version_is_told(self):
        features = fields_of(EditSettings(match=self.fitted, match_regions=('hair',)))['features']
        self.assertEqual(features['match'], 2)
        with mock.patch.dict('tone_relay.edit_state.FEATURES', match=1):
            self.assertEqual(newer_features({'features': features}), {'match': 2})

    def test_malformed_records_are_read_safely(self):
        state = EditSettings(match=self.fitted, match_regions=('hair',))
        for value, expected in (('hair', ()), (5, ()), (None, ()), ({'hair': 1}, ()), (['wings'], ()), ([['hair']], ()),
                                (['clothes', 'hair', 'hair', 'wings'], ('hair', 'clothes'))):
            with self.subTest(value):
                read = decode_state(with_fields(state, match_regions=value))
                self.assertEqual(read.match_regions, expected)
                self.assertIsNotNone(read.match)
        good = fields_of(state)['match']
        for parts in ('hair', 3, [4], [{'part': 'hair'}], [{'part': 'hair', 'match': {'chroma': 1}, 'shown': True}],
                      [{'part': 'hair', 'match': {'luminance': [[2, 2], '<f8', '!!'], 'chroma': None}, 'shown': True}]):
            with self.subTest(parts):
                read = decode_state(with_fields(state, match={**good, 'parts': parts}))
                self.assertIsNone(read.match.parts)
                self.assertIsNotNone(read.match.scene)
        unknown = decode_state(with_fields(state, match={**good, 'parts': [{**good['parts'][0], 'part': 'wings'}]}))
        self.assertEqual(unknown.match.parts, ())

    def test_the_setting_goes_with_the_match(self):
        source = EditSettings(match=self.fitted, match_regions=('hair',))
        self.assertEqual(chosen(source, EditSettings(), {'match'})['match_regions'], ('hair',))
        self.assertNotIn('match_regions', chosen(source, EditSettings(), {'tone'}))
        self.assertEqual(modified(replace(source, match=None)), {'match'})

    def test_no_thumbnail_is_drawn_in_the_background(self):
        self.assertIsNone(look_thumbnail.plan(EditSettings(match=self.fitted, match_regions=('hair',)))[0])
        self.assertIsNotNone(look_thumbnail.plan(EditSettings(match=self.fitted))[0])
        self.assertIsNotNone(look_thumbnail.plan(EditSettings(match_regions=('hair',)))[0])


class Fits(unittest.TestCase):
    def test_a_fit_sees_the_chosen_pixels_only(self):
        a, b = noise(1), noise(2)
        left = np.zeros(a.shape[:2], bool)
        left[:, :70] = True
        for mode in ('distribution', 'aligned'):
            with self.subTest(mode):
                c = to_u16(as_float(a) ** 1.2) if mode == 'aligned' else b
                fit = fit_match(a, c, mode, (left, left))
                other_a, other_c = a.copy(), c.copy()
                other_a[:, 80:], other_c[:, 80:] = noise(7)[:, 80:] // 3 + 20000, noise(7)[:, 80:] // 3 + 20000
                again = fit_match(other_a, other_c, mode, (left, left))
                for name in ('luminance', 'chroma', 'coefficients'):
                    np.testing.assert_array_equal(getattr(fit, name), getattr(again, name))

    def test_the_reach_is_the_usual_one_unless_asked(self):
        a, b = noise(1) // 4 + 40000, noise(2) // 4
        usual, near = fit_match(a, b), fit_match(a, b, reach=Reach(.5))
        np.testing.assert_array_equal(usual.chroma, near.chroma)
        self.assertLess(np.abs(near.luminance[1] - near.luminance[0]).max(), np.abs(usual.luminance[1] - usual.luminance[0]).max())

    def test_pale_colours_go_a_part_of_the_way(self):
        """The half of a pixel that is sky does not get the colour of the wig."""
        pink = np.random.default_rng(5).normal((.88, .50, .64), .03, (60, 80, 3))
        teal = np.random.default_rng(6).normal((.30, .72, .74), .03, (60, 80, 3))
        fit = fit_match(to_u16(pink), to_u16(teal), 'distribution', reach=M.REACH['hair'])
        match = Match(scene=None, parts=(M.PartFit('hair', fit),))
        cube = M.cubes(match, ('hair',), 1., 1., 0.)['hair']
        hair, sky = np.array([.88, .50, .64]), np.array([.80, .84, .93])

        def moved(colour):
            pixel = to_u16(colour)[None, None]
            return np.linalg.norm(rgb_to_lab(as_float(render_color(pixel, cube, use_gpu=False))) - rgb_to_lab(as_float(pixel)))
        self.assertGreater(moved(hair), .12)
        self.assertLess(moved(hair * .3 + sky * .7), .55 * moved(hair))
        self.assertLess(moved(sky), .02)


class TheEdgeOfAWig(unittest.TestCase):
    """A pink wig before a grey-blue wall with a blurred edge, a red ribbon on it: drawn, so the share of the hair is known."""

    @classmethod
    def setUpClass(cls):
        h, w = 700, 900
        across = np.linspace(0, w, w, dtype=np.float32)[None].repeat(h, 0)
        cls.true = np.clip((430 - across) / 30, 0, 1)                   # hair on the left, 30 px of thinning ends
        cls.pink, cls.wall, cls.red = np.array([[.88, .52, .66], [.62, .70, .80], [.86, .10, .14]], np.float32)
        lab = lambda colour: rgb_to_lab(colour[None])[0]                # noqa: E731
        mixed = lab(cls.pink) * cls.true[..., None] + lab(cls.wall) * (1 - cls.true[..., None])
        photo = lab_to_rgb(mixed)
        photo[308:322, :430] = cls.red
        cls.photo = to_u16(photo + np.random.default_rng(3).normal(0, .004, photo.shape))
        mask = (across < 415).astype(np.float32)                        # (what a network says: a hard edge, the ribbon is hair)
        guide = M._Guide(cls.photo)
        outline = M.Outline(guide.planes(mask), mask)
        parts = M.Parts({'hair': outline}, cls.photo)
        cls.guided = parts.share('hair')
        outline.take(M.Strands(cls.photo, mask, cls.guided, np.zeros_like(mask)))
        cls.parts = parts
        axis = np.linspace(0, 1, 33, dtype=np.float32)
        cls.plain = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1)
        shift = rgb_to_lab(np.array([.30, .72, .74], np.float32)) - lab(cls.pink)
        cls.teal = lab_to_rgb(rgb_to_lab(cls.plain) + shift)
        cls.result = rgb_to_lab(M.plan(parts, {'hair': cls.teal}, cls.plain).whole(cls.photo, cls.plain))
        cls.shift = shift
        cls.moved = (cls.result - rgb_to_lab(as_float(cls.photo)))[..., 1:] @ shift[1:] / (shift[1:] @ shift[1:])

    def test_each_pixel_moves_by_the_hair_in_it(self):
        rows = np.r_[80:260, 380:640]
        error = np.abs(self.moved - self.true)[rows]
        self.assertLess(error[:, 50:].mean(), .03)
        thin = (self.true[rows] > .15) & (self.true[rows] < .85)
        self.assertLess(error[thin].mean(), .12)
        self.assertLess(self.moved[rows][:, 460:].max(), .05)           # the wall
        self.assertLess(self.moved[rows].max(), 1.2)                    # and no rim in more of the new colour

    def test_a_ribbon_on_the_wig_keeps_its_colour(self):
        ribbon = np.abs(self.result - rgb_to_lab(as_float(self.photo)))[311:319, 100:380]
        self.assertGreater(self.guided[311:319, 100:380].mean(), .8)    # (the outline alone takes it for hair)
        self.assertLess(ribbon.mean(), .01)


class SkinStaysSkin(unittest.TestCase):
    def test_the_hue_is_held_and_grey_is_not_reached(self):
        row = lambda light, own, to: np.r_[light, own, np.subtract(to, own), np.zeros(4)]     # noqa: E731
        fit = Match(luminance=np.array([[0, 1], [0, 1]]), chroma=np.array([row(.5, (.045, .035), (.0, .06)), row(.6, (.045, .035), (-.01, .0)),
                                                                          row(.7, (.045, .035), (.043, .040)), row(.9, (.001, .001), (-.05, .05))]))
        held = M._still_skin(fit).chroma
        to = held[:, 1:3] + held[:, 3:5]
        hue = np.degrees(np.arctan2(to[:, 1], to[:, 0]))
        self.assertTrue((np.abs(hue[:3] - np.degrees(np.arctan2(.035, .045))) <= 18).all(), hue)
        self.assertGreater(np.hypot(*to[:3].T).min(), .7 * np.hypot(.045, .035) - 1e-6)
        np.testing.assert_allclose(to[2], (.043, .040), atol=2e-3)      # (a near one is left as it is)
        self.assertGreater(to[3, 0], 0)


@MODELS
class OnAPerson(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        photo = load_photo(PERSON)
        cls.small = photo.image
        # A photo larger than the preview, as the window has it: the frame at the preview's size and the file.
        cls.full = cv2.resize(cls.small, (2300, 2300), interpolation=cv2.INTER_CUBIC)
        cls.frame = resize_photo(cls.full, light_scene.SIDE)
        cls.reference = recoloured(cls.small)
        cls.parts = M.on_photo(cls.frame, Retouch(), (), None)
        cls.match = M.fit(fit_match(cls.frame, cls.reference, 'scene'), cls.parts, M.Reference((cls.reference,)), 'scene')

    def colour(self, regions, match=None, guard=None, grade=Color(exposure=.2)):
        return self.match if match is None else match, .8, .9, .3, grade, guard, regions

    def render(self, image, colour, renderer=None, **more):
        renderer = renderer or PreviewRenderer(gpu=False, scopes=False)
        return renderer.render(image, colour, Optics(), Retouch(), (), None, Film(), origin=self.frame, **more)

    def change(self, colour):
        """OKLab distance x100 between the edit with and without the match."""
        plain = self.render(self.frame, (None, *colour[1:]))[0]
        return np.linalg.norm(rgb_to_lab(as_float(self.render(self.frame, colour)[0])) - rgb_to_lab(as_float(plain)), axis=-1) * 100

    def share(self, part):
        return cv2.resize(self.parts.share(part), self.frame.shape[1::-1])

    def test_all_parts_are_found_and_fitted_to_the_same_part(self):
        self.assertEqual([fit.part for fit in self.match.parts], list(M.PARTS))
        self.assertTrue(all(fit.shown for fit in self.match.parts))
        self.assertGreater(self.share('hair')[60:200, 600:800].mean(), .9)
        self.assertLess(self.share('hair')[800:].max(), .05)

    def test_only_the_part_changes(self):
        for part in M.PARTS:
            with self.subTest(part):
                change, share = self.change(self.colour((part,))), self.share(part)
                # (skin is not taken along to the blue skin of this reference, see the next test)
                self.assertGreater(change[share > .95].mean(), match_report.SLIGHT if part == 'skin' else 4)
                away = cv2.distanceTransform((share < .02).astype(np.uint8), cv2.DIST_L2, 5) > 30
                self.assertLess(change[away].max(), .3)

    def test_a_reference_with_blue_skin_does_not_make_the_skin_blue(self):
        skin = self.share('skin') > .95
        hue = []
        for colour in (self.colour(('skin',), grade=Color()), (None, *self.colour((), grade=Color())[1:])):
            a, b = np.median(rgb_to_lab(as_float(self.render(self.frame, colour)[0]))[skin], axis=0)[1:]
            hue.append(np.degrees(np.arctan2(b, a)))
        self.assertLess(abs(hue[0] - hue[1]), 20)
        blue = np.median(rgb_to_lab(as_float(resize_photo(self.reference, 900)))[self.parts_of_reference().core('skin')], axis=0)
        self.assertGreater(abs((np.degrees(np.arctan2(blue[2], blue[1])) - hue[1] + 180) % 360 - 180), 60)

    def parts_of_reference(self):
        return M.look(self.reference)

    def test_the_whole_photo_is_drawn_as_before(self):
        for match in (self.match, replace(self.match, parts=None)):
            six = PreviewRenderer(gpu=False).render(self.frame, self.colour((), match)[:6], Optics(), Retouch(), (), None, Film())[0]
            np.testing.assert_array_equal(self.render(self.frame, self.colour((), match))[0], six)
            np.testing.assert_array_equal(six, render_color(self.frame, build_cube(match, .8, .9, .3, Color(exposure=.2), film=Film()),
                                                            use_gpu=False))

    def test_the_100_percent_view_is_the_export_and_the_drag_the_preview(self):
        from tone_relay.color_gpu import accelerator
        self.addCleanup(accelerator.set_enabled, accelerator.enabled)
        accelerator.set_enabled(False)          # (compared with a render on the CPU: the graphics device is a code of 16 bits off)
        optics = Optics(glow=.3, clarity=.2, texture=.3, vignette=.2)
        for guard in (None, ContentGuard(strength=.9, hair=.2, neutral=.3)):
            with self.subTest(guard), TemporaryDirectory() as folder:
                source = Path(folder) / 'photo.tif'
                import tifffile
                tifffile.imwrite(source, self.full, photometric='rgb')
                frame = load_photo(source, light_scene.SIDE).image
                colour = self.colour(('hair', 'clothes'), guard=guard)
                view = PreviewRenderer(gpu=False, scopes=False).render(
                    load_photo(source).image, colour, optics, Retouch(), (), None, Film(), origin=frame)[0]
                state = EditSettings(colour[4], optics, match=colour[0], tone=80, chroma=90, skin=30, match_guard=guard,
                                     match_regions=colour[6])
                files = {}
                for name, held in (('open', frame), ('never', None)):            # (a photo that was never opened)
                    out = export_photo(source, Path(folder), name, Formats(tiff=True), build_cube(*colour[:5]), optics, Retouch(),
                                       (), None, state=decode_state(encode_state(state)), light_frame=held)
                    files[name] = load_photo(next(p for p in out if str(p).endswith('.tif'))).image
                self.assertLessEqual(np.abs(files['open'].astype(int) - view).max(), 1)
                np.testing.assert_array_equal(files['open'], files['never'])
                settled = PreviewRenderer(gpu=False)
                preview, _, _, _, mattes = settled.render(frame, colour, optics, Retouch(), (), None, Film())
                near = np.abs(preview.astype(int) - cv2.resize(view, preview.shape[1::-1], interpolation=cv2.INTER_AREA)).max(-1) > 1300
                self.assertLess(near.mean(), .004)
                drag = PreviewRenderer(live=True).render(frame, colour, optics, Retouch(), (), None, Film(), cached_ai=mattes,
                                                         base=settled.base)[0]
                self.assertLess(np.abs(drag.astype(int) - preview).max(), 700)

    def test_a_drag_before_the_parts_are_known_shows_no_match(self):
        settled = PreviewRenderer(gpu=False)
        settled.render(self.frame, self.colour(()), Optics(), Retouch(), (), None, Film())
        frames = [PreviewRenderer(live=True).render(self.frame, colour, Optics(), Retouch(), (), None, Film(), base=settled.base)[0]
                  for colour in (self.colour(('hair',)), (None, *self.colour(())[1:]))]
        np.testing.assert_array_equal(*frames)

    def test_the_soft_suggestion_weakens_the_match_on_the_part(self):
        hair = self.share('hair') > .95
        full = self.change(self.colour(('hair',)))[hair].mean()
        half = self.change(self.colour(('hair',), guard=ContentGuard(strength=.5, protection=0.)))[hair].mean()
        self.assertAlmostEqual(half / full, .5, delta=.12)
        kept = self.change(self.colour(('hair',), guard=ContentGuard(strength=1., hair=1.)))[hair].mean()
        self.assertLess(kept, .75 * full)

    def test_a_lut_and_a_same_scene_table_are_laid_on_the_part(self):
        axis = np.linspace(0, 1, 9, dtype=np.float32)
        table = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1)[..., ::-1].copy()
        lut = Match(lut=CubeLook('swap', table, np.zeros(3, np.float32), np.ones(3, np.float32)))
        change, share = self.change(self.colour(('clothes',), lut)), self.share('clothes')
        self.assertGreater(change[share > .95].mean(), 10)
        self.assertLess(change[:200, 900:].max(), .1)
        self.assertIs(M.match_of(lut, 'clothes'), lut)

    def test_a_part_the_reference_does_not_show_gets_the_whole_reference(self):
        landscape = noise(9, (300, 400)) // 2 + 9000
        match = M.fit(fit_match(self.frame, landscape, 'scene'), self.parts, M.Reference((landscape,)), 'scene')
        self.assertEqual([fit.shown for fit in match.parts], [False] * 3)
        self.assertGreater(self.change(self.colour(('hair',), match))[self.share('hair') > .95].mean(), 2)
        text = match_report.part_note(match, ('hair',), self.parts, .8, .9, 0.)
        self.assertIn('參考照沒有頭髮', text)

    def test_a_photo_without_people_is_left_alone(self):
        empty = resize_photo(cv2.GaussianBlur(noise(9, (900, 1200)), (0, 0), 9), light_scene.SIDE)
        found = M.on_photo(empty, Retouch(), (), None)
        self.assertEqual(found.outlines, {})
        match = M.fit(fit_match(empty, self.reference, 'scene'), found, M.Reference((self.reference,)), 'scene')
        self.assertEqual(match.parts, ())
        pictures = [PreviewRenderer(gpu=False).render(empty, colour, Optics(), Retouch(), (), None, Film())[0]
                    for colour in (self.colour(('hair',), match), (None, *self.colour(())[1:]))]
        np.testing.assert_array_equal(*pictures)
        self.assertEqual(match_report.part_note(match, ('hair', 'skin'), found, .8, .9, 0.),
                         '這張照片沒有找到皮膚、頭髮，照片沒有改動。')

    def test_several_references_by_their_weights(self):
        other = recoloured(self.small, (1, 2, 0))
        fits = [M.fit(self.match, self.parts, M.Reference((self.reference, other), weights), 'scene').parts[1].match
                for weights in ((100, 0), (0, 100), (50, 50))]
        first, second = (M.fit(self.match, self.parts, M.Reference((image,)), 'scene').parts[1].match for image in (self.reference, other))
        np.testing.assert_allclose(fits[0].chroma, first.chroma, atol=2e-3)
        np.testing.assert_allclose(fits[1].chroma, second.chroma, atol=2e-3)
        self.assertGreater(np.abs(fits[2].chroma - fits[0].chroma).max(), .02)

    def test_the_pixels_of_the_same_composition_are_fitted_part_by_part(self):
        match = M.fit(fit_match(self.small, self.reference, 'aligned'), M.look(self.small), M.Reference((self.reference,)), 'aligned')
        self.assertTrue(all(fit.match.coefficients is not None for fit in match.parts))
        self.assertTrue(match.parts[0].shown)

    def test_a_liquified_person_is_found_where_they_are_drawn(self):
        from tone_relay.retouch import Stroke
        pull = tuple(Stroke('liquify', ((.3, .12), (.42, .12)), .12, 1.) for _ in range(3))
        moved = M.on_photo(self.frame, Retouch(), pull, None)
        self.assertGreater(np.abs(moved.share('hair') - self.parts.share('hair')).max(), .5)
        self.assertIs(M.on_photo(self.frame, Retouch(), (), None), self.parts)          # (each kept)

    def test_a_batch_takes_the_parts_of_the_current_photo(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'photo.png'
            Image.fromarray((self.small >> 8).astype(np.uint8)).save(source)
            entry = BatchPhoto(source, None, Color(), Optics(), Retouch(), (), None, None, .65, .85, .4)
            anchor = replace(entry, match_regions=('hair',))
            reference = BatchReference(self.reference, 'scene', anchor, .65, .85, .4, parts=lambda: M.Reference((self.reference,)))
            pictures = {}
            for name, wanted in (('hair', reference), ('whole', replace(reference, anchor=entry))):
                (root / name).mkdir()
                result, = process_batch((entry,), wanted, destination=root / name, formats=Formats(tiff=True, cube=True))
                self.assertFalse(result.problems)
                pictures[name] = load_photo(next(p for p in result.outputs if str(p).endswith('.tif'))).image
                self.assertEqual(result.fit.parts is not None, name == 'hair')
            self.assertEqual((root / 'hair' / 'photo_Huewright.cube').read_text(), (root / 'whole' / 'photo_Huewright.cube').read_text())
            hair = self.parts.share('hair')
            changed = np.abs(cv2.resize(pictures['hair'], hair.shape[1::-1]).astype(int) - cv2.resize(self.small, hair.shape[1::-1])).max(-1)
            self.assertGreater(changed[hair > .95].mean(), 1000)
            self.assertLess(changed[500:].max(), 260)
            # A photo with a match of its own keeps it and its parts in a batch export.
            own = replace(entry, match=self.match, match_regions=('clothes',))
            (root / 'own').mkdir()
            result, = process_batch((own,), reference, destination=root / 'own', formats=Formats(tiff=True), keep_matched=True)
            kept = load_photo(next(p for p in result.outputs if str(p).endswith('.tif'))).image
            self.assertLess(np.abs(kept[:60, 320:400].astype(int) - self.small[:60, 320:400]).max(), 260)
            self.assertGreater(np.abs(kept[300:].astype(int) - self.small[300:]).mean(), 500)


class Sentences(unittest.TestCase):
    def test_in_three_languages(self):
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        han = match_report.__dict__.get('HAN') or __import__('re').compile('[\u3400-\u9fff]')
        names = [M.listed(parts) for parts in (('hair',), ('skin', 'hair'), ('skin', 'clothes'), ('hair', 'clothes'), M.PARTS)]
        sentences = [text.format(parts=a, now='5.1', borrowed=b, absent=b) for text in match_report.PARTS.values()
                     for a in names for b in names[:3]] + [match_report.PARTS_WAIT]
        for language in ('en', 'zh-Hans'):
            i18n.set_language(language)
            for sentence in sentences:
                shown = i18n.tr(sentence)
                self.assertNotEqual((language, shown), ('en', sentence))
                if language == 'en':
                    self.assertIsNone(han.search(shown), shown)
                else:
                    self.assertNotIn('髮', shown)

    def test_the_kinds(self):
        parts = SimpleNamespace(outlines={'hair': 1, 'skin': 1}, picture=noise(1, (30, 30)), share=lambda _part: np.ones((30, 30)))
        fit = fit_match(noise(1), noise(2) // 3)
        note = lambda match, regions, found=parts, tone=1.: match_report.part_note(match, regions, found, tone, tone, 0.)   # noqa: E731
        fitted = replace(fit, parts=(M.PartFit('hair', fit), M.PartFit('skin', fit, False)))
        self.assertIn('可拖曳', note(fitted, ('hair',)))
        self.assertIn('參考照沒有皮膚', note(fitted, ('skin', 'hair')))
        self.assertIn('這張照片沒有找到服裝', note(fitted, ('hair', 'clothes')))
        self.assertIn('載入參考照', note(fit, ('hair',)))
        self.assertIn('變化很小', note(replace(fit, parts=(M.PartFit('hair', fit_match(noise(1), noise(1))),)), ('hair',)))
        self.assertEqual(note(fitted, ('hair',), tone=0.), match_report.OFF)
        self.assertEqual(note(fitted, ('hair',), None), match_report.PARTS_WAIT)


@MODELS
class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def wait(self, predicate, message, seconds=120):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def settled(self):
        w = self.w
        self.wait(lambda: (w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                           and not w.preview_running and w.last_preview == w.preview_revision
                           and not w.matching and not w.reference_loading and w.batch_job is None), 'settled preview')

    def setUp(self):
        from PySide6.QtCore import QSettings
        from tone_relay.desktop import MainWindow
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.addCleanup(os.environ.update, {name: os.environ.get(name, '') for name in ('XDG_DATA_HOME', 'XDG_CONFIG_HOME')})
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        image = load_photo(PERSON).image
        self.photo, self.other, self.empty, self.reference = (self.folder / name for name in ('a.png', 'b.png', 'c.png', 'reference.png'))
        for path, pixels in ((self.photo, image), (self.other, image[:, ::-1]), (self.reference, recoloured(image)),
                             (self.empty, cv2.GaussianBlur(noise(9, (400, 500)), (0, 0), 9))):
            Image.fromarray((pixels >> 8).astype(np.uint8)).save(path)
        self.start = lambda: MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat), data_dir=folder.name)
        self.w = self.start()
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        self.w.show()
        self.addCleanup(lambda: self.close_window())
        self.w.same_scene_toggle.setChecked(False)
        self.open(self.photo)

    def open(self, *paths):
        self.w.add_files([str(path) for path in paths])
        self.settled()

    def close_window(self):
        w = self.w
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def load_reference(self, *paths):
        self.w._load_reference(paths[0], paths=paths if len(paths) > 1 else (), weights=(100,) * len(paths) if len(paths) > 1 else ())
        self.wait(lambda: not self.w.reference_loading, 'reference')

    def press(self, index):
        self.w.region_row.group.button(index).click()

    def pressed(self):
        return [index for index in range(4) if self.w.region_row.group.button(index).isChecked()]

    def test_choosing_a_part_after_the_match_updates_it_in_one_step(self):
        w = self.w
        self.assertEqual(self.pressed(), [0])
        self.load_reference(self.reference)
        w.match_button.click()
        self.settled()
        whole, matched, steps = w.preview_pixels.copy(), w.current.match, len(w.undo_history)
        self.press(2)
        self.assertEqual((self.pressed(), w.current.match_regions), ([2], ('hair',)))
        self.assertIn('正在分析', w.match_note.text())
        self.settled()
        self.assertEqual(len(w.undo_history), steps + 1)                       # (the fit is part of that step)
        self.assertEqual({fit.part for fit in w.current.match.parts}, set(M.PARTS))
        self.assertRegex(w.match_note.text(), '^已套用到頭髮（變化量 [0-9.]+）。可拖曳')
        hair = w.preview_pixels.copy()
        original = w.current.photo.image
        self.assertLess(np.abs(hair[300:].astype(int) - original[300:]).max(), 2)
        self.assertGreater(np.abs(hair[20:60, 200:260].astype(int) - original[20:60, 200:260]).mean(), 1500)
        fitted = w.current.match
        self.press(3)                                                          # a second part: no fit needed
        self.assertEqual((self.pressed(), w.matching), ([2, 3], {}))
        self.settled()
        self.assertIs(w.current.match, fitted)
        self.assertGreater(np.abs(w.preview_pixels[300:].astype(int) - original[300:]).mean(), 500)
        w._undo()
        self.settled()
        np.testing.assert_array_equal(w.preview_pixels, hair)
        w._undo()
        self.settled()
        self.assertEqual((w.current.match_regions, self.pressed()), ((), [0]))
        self.assertIs(w.current.match, matched)
        np.testing.assert_array_equal(w.preview_pixels, whole)
        w._redo()
        self.settled()
        np.testing.assert_array_equal(w.preview_pixels, hair)
        self.press(0)
        self.settled()
        self.assertEqual(self.pressed(), [0])
        np.testing.assert_array_equal(w.preview_pixels, whole)
        self.press(0)                                                          # (整張 again: it stays pressed)
        self.assertEqual(self.pressed(), [0])

    def test_undone_while_it_is_being_fitted(self):
        w = self.w
        self.load_reference(self.reference)
        w.match_button.click()
        self.settled()
        matched = w.current.match
        self.press(2)
        self.assertTrue(w.matching)
        w._undo()
        self.assertEqual((w.current.match_regions, w.matching), ((), {}))
        self.settled()
        self.assertIs(w.current.match, matched)
        w._redo()                                                              # the fit is made then
        self.settled()
        self.assertIsNotNone(w.current.match.parts)

    def test_a_part_chosen_while_the_photo_is_being_matched(self):
        w = self.w
        self.load_reference(self.reference)
        steps = len(w.undo_history)
        w.match_button.click()
        self.press(2)
        self.settled()
        self.assertEqual({fit.part for fit in w.current.match.parts}, set(M.PARTS))
        self.assertEqual(len(w.undo_history), steps + 2)
        self.assertRegex(w.match_note.text(), '^已套用到頭髮')

    def test_a_part_chosen_first_and_a_new_session(self):
        w = self.w
        self.press(2)
        self.load_reference(self.reference, self.other)                        # (two references)
        w.match_button.click()
        self.settled()
        self.assertEqual({fit.part for fit in w.current.match.parts}, set(M.PARTS))
        shown = w.preview_pixels.copy()
        w.match_button.click()
        self.assertFalse(w.matching)                                           # already applied
        self.close_window()
        self.w = w = self.start()
        w.show()
        self.open(self.photo)
        self.assertEqual((w.current.match_regions, self.pressed()), (('hair',), [2]))
        np.testing.assert_array_equal(w.preview_pixels, shown)
        self.assertIn('已套用到頭髮', w.match_note.text())

    def test_without_the_reference_the_part_gets_the_match_of_the_whole_photo(self):
        w = self.w
        self.load_reference(self.reference)
        w.match_button.click()
        self.settled()
        w.reference, w.reference_epoch = None, w.reference_epoch + 1
        self.press(3)
        self.settled()
        self.assertIsNone(w.current.match.parts)
        self.assertIn('用的是整張照片的追色', w.match_note.text())

    def test_batch_paste_and_a_photo_without_people(self):
        w = self.w
        self.open(self.other, self.empty)
        w.list.setCurrentItem(w.photo_index[self.photo].entry)
        self.settled()
        self.load_reference(self.reference)
        self.press(2)
        w.match_button.click()
        self.settled()
        w._copy_photo_settings()
        w.list.setCurrentItem(w.photo_index[self.empty].entry)
        self.settled()
        w._paste_photo_settings()
        self.settled()
        self.assertEqual(w.current.match_regions, ('hair',))
        np.testing.assert_array_equal(w.preview_pixels, w.current.photo.image)
        w.reference_epoch = w.current.reference_epoch                           # (its own sentence, not that of an old reference)
        w._sync_match_note()
        self.assertEqual(w.match_note.text(), '這張照片沒有找到頭髮，照片沒有改動。')
        w.reference_epoch += 1
        w.list.setCurrentItem(w.photo_index[self.photo].entry)
        self.settled()
        with mock.patch('tone_relay.desktop.exec_localized'):
            w._run_batch(w.photos, w._batch_reference(w.current))
            self.settled()
        for path in (self.photo, self.other, self.empty):
            shot = w.photo_index[path]
            self.assertEqual(shot.match_regions, ('hair',))
            self.assertEqual({fit.part for fit in shot.match.parts}, set(M.PARTS) if path != self.empty else set())

    def test_three_languages(self):
        for language, titles in (('en', ['Whole photo', 'Skin', 'Hair', 'Clothes']), ('zh-Hans', ['整张', '皮肤', '头发', '服装'])):
            self.w._select_language(language)
            self.assertEqual([self.w.region_row.group.button(i).text() for i in range(4)], titles)
            self.assertNotIn('追選取', self.w.region_row.toolTip())


if __name__ == '__main__':
    unittest.main()
