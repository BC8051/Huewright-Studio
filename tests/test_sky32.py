"""換天空 (3.2): sky.py, sky_store.py, sky_panel.py. The scene model is not needed: `Known` says where the sky is."""
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest import mock
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from tone_relay import creative_rays, frame_change, i18n, light_scene, look_thumbnail, model_store, parts_final, scene, sky, sky_gaps, sky_store  # noqa: E402
from tone_relay.batch import BatchPhoto, process_batch  # noqa: E402
from tone_relay.color import Color, as_float, build_cube, linear_to_srgb, srgb_to_linear, to_u16  # noqa: E402
from tone_relay.copy_settings import IDS, chosen, modified  # noqa: E402
from tone_relay.edit_state import EditSettings, decode_state, encode_state, look_digest, newer_features  # noqa: E402
from tone_relay.exports import Formats, export_photo  # noqa: E402
from tone_relay.film import Film  # noqa: E402
from tone_relay.geometry import Geometry, apply_pixels  # noqa: E402
from tone_relay.imaging import LightMask, Optics, load_photo, render_color, resize_photo  # noqa: E402
from tone_relay.preview import PreviewRenderer  # noqa: E402
from tone_relay.retouch import Retouch  # noqa: E402

H, W = 420, 640
SKY = np.array((.80, .86, .93), np.float32)             # linear: a pale sky, brighter than anything in front of it
GROUND = np.array((.10, .07, .04), np.float32)
HAIR = np.array((.20, .05, .09), np.float32)            # a wig


def pictured(hair=True):
    """(photo uint16, share of the sky, the foreground's own light): a sky, the ground, a head whose hair ends in strands."""
    share = np.zeros((H, W), np.float32)
    share[:300] = 1
    ys, xs = np.mgrid[:H, :W].astype(np.float32)
    head = np.hypot(xs - 320, ys - 250) < 90
    own = np.where(head[..., None], HAIR, GROUND)
    solid = head.astype(np.float32)
    if hair:
        for angle in np.linspace(np.pi * 1.02, np.pi * 1.98, 60):
            start = 320 + 85 * np.cos(angle), 250 + 85 * np.sin(angle)
            end = 320 + 125 * np.cos(angle + .1), 250 + 125 * np.sin(angle + .1)
            line = np.zeros((H, W), np.uint8)
            cv2.line(line, *(tuple(int(v * 16) for v in p) for p in (start, end)), 255, 1, cv2.LINE_AA, 4)
            solid = np.maximum(solid, line.astype(np.float32) / 255 * .8)
    own = np.where((solid > 0)[..., None], HAIR, own).astype(np.float32)
    share = share * (1 - solid)
    linear = SKY * share[..., None] + own * (1 - share[..., None])
    return to_u16(linear_to_srgb(linear)), share, own


def network(share):
    """The selection as the model gives it: cells of ten pixels, no strands."""
    solid = cv2.morphologyEx(share, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    return cv2.GaussianBlur((solid > .5).astype(np.float32), (0, 0), 2.)


def new_sky(h=300, w=500):
    """Dark blue above, red at the horizon, darker to the left; uint8."""
    down, across = np.linspace(0, 1, h)[:, None], np.linspace(.5, 1, w)[None]
    return np.uint8(np.stack((20 + 200 * down * across, 30 + 40 * down * across, (120 - 90 * down) * across), -1))


ID = 'ab' * 32


class Laying(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.photo, cls.share, cls.own = pictured()
        cls.area = sky.Area(cls.photo, network(cls.share))
        cls.edit = sky.SkyEdit(ID, follow=0.)

    def test_the_edge_has_no_light_of_the_old_sky(self):
        new = new_sky()
        painter = sky.Painter(self.area, new, self.edit)
        laid = painter.rows((H, W), 0, H)
        truth = laid * self.share[..., None] + self.own * (1 - self.share[..., None])
        got = srgb_to_linear(as_float(sky.lay(self.area, self.photo, new, self.edit)))
        matte = cv2.GaussianBlur(network(self.share), (0, 0), 1.5)[..., None]
        faded = srgb_to_linear(as_float(self.photo)) * (1 - matte) + laid * matte
        band = (self.share > .05) & (self.share < .95) & (np.arange(H)[:, None] < 280)
        lighter = [float(np.maximum((v - truth)[band].mean(1), 0).mean()) for v in (got, faded)]
        self.assertGreater(band.sum(), 1500)
        self.assertLess(lighter[0], .02)
        self.assertGreater(lighter[1], 4 * lighter[0])          # (fading the new sky in leaves the white fringe)

    def test_the_foreground_keeps_its_pixels_and_the_sky_is_gone(self):
        out = sky.lay(self.area, self.photo, new_sky(), self.edit)
        self.assertTrue(np.array_equal(out[330:], self.photo[330:]))
        self.assertTrue(np.array_equal(out[230:270, 280:360], self.photo[230:270, 280:360]))
        self.assertLess(as_float(out[:100]).max(), .95 * as_float(self.photo[:100]).min())

    def test_the_foreground_follows_the_light_by_as_much_as_asked(self):
        at = np.s_[340:400, 100:540]
        light = [srgb_to_linear(as_float(sky.lay(self.area, self.photo, new_sky(), replace(self.edit, follow=f))[at])).mean((0, 1))
                 for f in (0., .5, 1.)]
        self.assertGreater(light[0].sum(), light[1].sum())      # (a dark sky in place of a bright one)
        self.assertGreater(light[1].sum(), light[2].sum())
        self.assertGreater(light[2].sum(), .25 * light[0].sum())            # and never into the black

    def test_a_large_frame_is_the_small_one_in_detail(self):
        big = cv2.resize(self.photo, (W * 3, H * 3), interpolation=cv2.INTER_CUBIC)
        small, large = (sky.lay(self.area, frame, new_sky(), replace(self.edit, follow=.5)) for frame in (self.photo, big))
        apart = np.abs(as_float(cv2.resize(large, (W, H), interpolation=cv2.INTER_AREA)) - as_float(small))
        self.assertLess(apart.mean(), .006)

    def test_there_is_never_a_gap(self):
        new = np.full((300, 500, 3), 120, np.uint8)
        new[:3], new[-3:], new[:, :3], new[:, -3:] = 255, 255, 255, 255     # (its border would show)
        for height in (-1, 0, 1):
            for across in (-1, 1):
                for horizon in (.4, 1.):
                    edit = replace(self.edit, height=height, across=across, horizon=horizon)
                    painter = sky.Painter(self.area, new, edit)
                    corners = np.array(((0, 0), (W, 0), (0, 300), (W, 300))) / W - np.array((.5, H / W / 2))
                    at = corners @ painter.move[:, :2].T + painter.move[:, 2]
                    self.assertGreaterEqual(at.min(), -2, edit)
                    self.assertLessEqual((at - (500, 300)).max(), 3, edit)

    def test_the_sky_stands_upright_in_the_finished_picture(self):
        """However the photo is turned: red at the horizon, blue above, darker on the left."""
        for turns, flip in ((0, False), (1, False), (2, False), (3, False), (0, True), (1, True)):
            g = Geometry(turns=turns, flip=flip)
            seen = np.zeros((H, W) if turns % 2 == 0 else (W, H), np.float32)
            seen[:seen.shape[0] // 2] = 1                       # the finished picture: sky above, ground below
            back = self._undone(seen, g)
            photo = to_u16(linear_to_srgb(np.where(back[..., None] > .5, SKY, GROUND)))
            optics = sky.facing(Optics(sky=self.edit), g)
            out = apply_pixels(sky.lay(sky.Area(photo, back), photo, new_sky(), optics.sky), g)
            top, low = as_float(out[4:12]).mean((0, 1)), as_float(out[seen.shape[0] // 2 - 20:seen.shape[0] // 2 - 8]).mean((0, 1))
            self.assertGreater(low[0], 1.5 * top[0], (turns, flip))
            self.assertGreater(top[2], 1.2 * low[2], (turns, flip))
            left, right = (as_float(out[:30, s]).mean() for s in (np.s_[:30], np.s_[-30:]))
            self.assertGreater(right, 1.1 * left, (turns, flip))

    @staticmethod
    def _undone(seen, g):
        """The frame whose finished picture is `seen`."""
        turned = np.rot90(seen, g.turns)
        return np.ascontiguousarray(turned[:, ::-1] if g.flip else turned)

    def test_little_sky_is_no_sky(self):
        share = np.zeros((H, W), np.float32)
        share[:8, :10] = 1
        area = sky.Area(self.photo, share)
        self.assertFalse(area.found)
        self.assertIs(sky.Plan(area, new_sky(), self.edit).lay(self.photo), self.photo)

    def test_what_is_laid_is_kept(self):
        plan = sky.Plan(self.area, new_sky(), self.edit)
        first = plan.lay(self.photo)
        self.assertIs(plan.lay(self.photo), first)
        moved = plan.of(replace(self.edit, height=.5))
        again = moved.lay(self.photo)
        self.assertFalse(np.array_equal(again, first))
        self.assertTrue(np.array_equal(again, sky.lay(self.area, self.photo, plan.picture, moved.edit)))     # from the kept shares
        self.assertIsNone(plan.of(replace(self.edit, photo='cd' * 32)))


class Gaps(unittest.TestCase):
    """A gap between the hair and the neck that the network took for part of the person, and a white bow beside it."""
    GAP, BOW = (300, 300, 34, 22), (350, 215, 26, 16)           # (middle, half axes) in the photo below, twice as large as `pictured`

    @classmethod
    def setUpClass(cls):
        photo, share, own = pictured()
        size = (W * 2, H * 2)
        cls.share, own = (cv2.resize(plane, size, interpolation=cv2.INTER_LINEAR) for plane in (share, own))
        cls.missed = network(cls.share)
        ys, xs = np.mgrid[:H * 2, :W * 2].astype(np.float32)
        oval = lambda at: np.clip((1 - np.hypot((xs - at[0] - 300) / at[2], (ys - at[1] - 200) / at[3])) * at[3] / 3 + .5, 0, 1)      # noqa: E731
        gap, bow = oval(cls.GAP), oval(cls.BOW)
        for x in (590, 603, 616):                       # single hairs across it
            gap = gap * (1 - .8 * np.exp(-((xs - x - (ys - 500) * .4) / 1.1) ** 2))
        cls.share = np.maximum(cls.share, gap)
        cls.own = own * (1 - bow[..., None]) + SKY * bow[..., None]
        cls.gap, cls.bow = gap, bow
        cls.photo = to_u16(linear_to_srgb(SKY * cls.share[..., None] + cls.own * (1 - cls.share[..., None])))
        cls.area = sky.Area(cls.photo, cls.missed)
        cls.place = (612.5 / (W * 2), 500.5 / (H * 2))
        cls.edit = sky.SkyEdit(ID, follow=0.)

    def lighter(self, area):
        """How much lighter than the right answer the partly transparent places in and around the gap are."""
        laid = sky.Painter(area, new_sky(), self.edit).rows((H * 2, W * 2), 0, H * 2)
        truth = laid * self.share[..., None] + self.own * (1 - self.share[..., None])
        got = srgb_to_linear(as_float(sky.lay(area, self.photo, new_sky(), self.edit)))
        return float(np.maximum((got - truth)[self.gap > .04].mean(1), 0).mean())

    def test_a_click_opens_the_gap_and_its_edge_is_clean(self):
        area = self.area.opened((self.place,))
        self.assertGreater(self.lighter(self.area), .3)
        self.assertLess(self.lighter(area), .03)
        self.assertGreater(area.sky_at(self.place), .95)
        away = cv2.dilate((self.gap > 0).astype(np.uint8), np.ones((121, 121), np.uint8)) == 0
        before, after = (sky.lay(one, self.photo, new_sky(), self.edit) for one in (self.area, area))
        self.assertTrue(np.array_equal(before[away], after[away]))              # (nothing else moves)
        self.assertLess(np.abs(after.astype(int) - before)[self.bow > .9].max(), 700)       # (the white bow beside it stays)

    def test_which_gap_a_place_is_in(self):
        area = self.area.opened((self.place,))
        self.assertEqual(area.gap_at((590 / (W * 2), 492 / (H * 2))), self.place)
        self.assertIsNone(area.gap_at((650 / (W * 2), 415 / (H * 2))))
        self.assertIsNone(self.area.gap_at(self.place))
        self.assertIs(self.area.opened(()), self.area)

    def test_what_is_as_large_as_a_wall_is_no_gap(self):
        plain = np.full((300, 400, 3), .8, np.float32)
        self.assertIsNone(sky_gaps.grow(plain, (.5, .5), (.8, .8, .8)))

    def test_the_new_sky_does_not_move_for_a_gap(self):
        first, then = (sky.Painter(one, new_sky(), self.edit).move for one in (self.area, self.area.opened((self.place,))))
        self.assertTrue(np.array_equal(first, then))

    def test_the_record(self):
        edit = replace(self.edit, gaps=((.25, .5), (.1, .9)))
        state = EditSettings(optics=Optics(sky=edit))
        self.assertEqual(decode_state(encode_state(state)).optics.sky, edit)
        self.assertNotIn('gaps', sky.encode(self.edit))
        for strange in ('x', [1], [[.1]], [[.1, 'a']], [[2., .1]], [[float('nan'), .1]], [[True, .1]], {'a': 1}, None):
            self.assertEqual(sky.decode({**sky.encode(edit), 'gaps': strange}).gaps, ())
        self.assertEqual(len(sky.decode({**sky.encode(edit), 'gaps': [[.1, .1]] * 999}).gaps), sky_gaps.MOST)

    def test_the_places_go_along_when_the_frame_changes(self):
        state = EditSettings(optics=Optics(sky=replace(self.edit, gaps=((.25, .5), (.99, .9)))))
        self.assertTrue(frame_change.placed(state))
        change = frame_change.Change((1000, 800), (960, 800))              # (a margin of 40 px at the right is gone)
        after = frame_change.moved(state, change).optics
        self.assertEqual(sky.places(after), ((.26042, .5),))                # (the second one lay in the margin)
        plain = EditSettings(optics=Optics(sky=self.edit))
        self.assertFalse(frame_change.placed(plain))
        self.assertIs(sky.moved(plain.optics, change.point), plain.optics)

    def test_another_photo_keeps_its_own(self):
        source = EditSettings(optics=Optics(sky=replace(self.edit, gaps=((.25, .5),))))
        for target in (EditSettings(), EditSettings(optics=Optics(sky=replace(self.edit, gaps=((.7, .7),))))):
            self.assertEqual(chosen(source, target, IDS)['optics'].sky.gaps, target.optics.sky.gaps)


class Records(unittest.TestCase):
    EDIT = sky.SkyEdit(ID, '夕陽.jpg', .8, .25, -.5, 1.5, True, -.75, .1, .6)

    def test_a_photo_without_another_sky_has_the_record_of_before(self):
        fields = json.loads(zlib.decompress(encode_state(EditSettings())))['settings']
        self.assertNotIn('sky', fields['optics'])
        self.assertNotIn('features', fields)

    def test_it_comes_back_as_it_was(self):
        state = EditSettings(optics=Optics(sky=self.EDIT))
        self.assertEqual(decode_state(encode_state(state)).optics.sky, self.EDIT)
        fields = json.loads(zlib.decompress(encode_state(state)))['settings']
        self.assertEqual(fields['features'], {'sky': 1})
        self.assertEqual(newer_features({'features': {'sky': 1}}), {})
        self.assertEqual(look_digest(state), look_digest(decode_state(encode_state(state))))
        turned = sky.facing(state.optics, Geometry(turns=1))
        self.assertNotIn('view', json.loads(zlib.decompress(encode_state(replace(state, optics=turned))))['settings']['optics']['sky'])

    def test_a_strange_record_does_no_harm(self):
        self.assertEqual(sky.decode({'photo': '../../secret'}), sky.SkyEdit())
        self.assertEqual(sky.decode({'photo': 7}), sky.SkyEdit())
        odd = sky.decode({'photo': ID.upper(), 'zoom': 1e9, 'height': float('nan'), 'horizon': 0, 'mirrored': 'yes', 'name': 3})
        self.assertEqual(odd, sky.SkyEdit(ID, zoom=3., horizon=.05))

    def test_it_is_a_group_of_its_own_to_copy(self):
        source, target = EditSettings(optics=Optics(sky=self.EDIT, vignette=.4)), EditSettings(optics=Optics(clarity=.2))
        self.assertEqual(modified(source), {'sky', 'effects'})
        optics = chosen(source, target, {'sky'})['optics']
        self.assertEqual((optics.sky, optics.vignette, optics.clarity), (self.EDIT, 0., .2))
        self.assertEqual(look_thumbnail.plan(source), (None, 'sky'))


class Known:
    """A data folder with a sky in it, and a scene model that knows the test picture."""

    def __init__(self, case):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        case.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        before = model_store.store()
        case.addCleanup(setattr, model_store, '_STORE', before)
        model_store.configure_store(self.folder / 'data' / 'models')
        self.looked = 0
        self.photo, self.share, _ = pictured()
        self.found = True

        def look(image, known=None, progress=None):
            self.looked += 1
            share = network(self.share) if self.found else np.zeros((H, W), np.float32)
            return sky.Area(resize_photo(image, sky.WORK), share)
        for target, name, value in ((sky, 'look', look), (light_scene, '_known', [])):
            patch = mock.patch.object(target, name, value)
            patch.start()
            case.addCleanup(patch.stop)
        self.path = self.folder / 'photo.png'
        cv2.imwrite(str(self.path), cv2.resize(self.photo, (W * 3, H * 3), interpolation=cv2.INTER_CUBIC)[..., ::-1])
        self.sky_file = self.folder / '夕陽 sky.jpg'
        Image.fromarray(new_sky(900, 1500)).save(self.sky_file, quality=95)
        self.kept = sky_store.add(self.sky_file)


class Store(unittest.TestCase):
    def setUp(self):
        self.known = Known(self)

    def test_the_file_may_be_moved(self):
        self.known.sky_file.unlink()
        self.assertEqual(sky_store.load(self.known.kept.edit()).shape, (900, 1500, 3))
        self.assertEqual([one.photo for one in sky_store.listed()], [self.known.kept.photo])
        self.assertEqual(self.known.kept.name, '夕陽 sky.jpg')

    def test_a_damaged_or_missing_copy_is_never_used_and_can_be_brought_back(self):
        edit, where = self.known.kept.edit(), sky_store.folder() / f'{self.known.kept.photo}.jpg'
        data = where.read_bytes()
        for damage in (data[:-2000], data[:3000] + b'x' + data[3001:], None):
            sky_store._HELD.clear()
            if damage is None:
                where.unlink()
            else:
                where.write_bytes(damage)
            with self.assertRaisesRegex(sky.SkyError, '夕陽 sky.jpg'):
                sky_store.load(edit)
            self.assertEqual(sky_store.add(self.known.sky_file).photo, edit.photo)
            self.assertEqual(where.read_bytes(), data)
            sky_store.load(edit)

    def test_only_the_sky_of_the_picture_is_used(self):
        share = np.ones((100, 200), np.float32)
        self.assertEqual(sky_store.horizon_of(share), 1.)
        share[70:] = 0
        self.assertAlmostEqual(sky_store.horizon_of(share), .7)
        share[10:, :20] = 0                                 # a branch high up at one side
        self.assertAlmostEqual(sky_store.horizon_of(share), .7)


class Pictures(unittest.TestCase):
    """The preview, the 100 % view and the file."""
    COLOUR = (None, .65, .85, .4, EditSettings().grade, None, ())

    def setUp(self):
        self.known = Known(self)
        self.optics = Optics(sky=self.known.kept.edit())

    def rendered(self, image, optics, **options):
        renderer = PreviewRenderer(scopes=False, gpu=False, keep_going=True)
        return renderer.render(image, self.COLOUR, optics, Retouch(), (), None, Film(), frame_shape=(H * 3, W * 3), **options), renderer

    def file(self, optics, **options):
        folder = self.known.folder / f'out{len(list(self.known.folder.iterdir()))}'
        folder.mkdir()
        done = export_photo(self.known.path, folder, 'a', Formats(png=True), build_cube(), optics,
                            state=EditSettings(optics=optics), **options)
        return cv2.imread(str(done[0]), cv2.IMREAD_UNCHANGED)[..., ::-1]

    def test_the_view_and_the_file_are_the_same(self):
        gaps = replace(self.optics.sky, gaps=((.5, .6), (.5, .95)))
        for optics in (self.optics, replace(self.optics, vignette=.5, clarity=.3), replace(self.optics, sky=gaps)):
            photo = load_photo(self.known.path, 1560)
            full = load_photo(self.known.path).image
            (_, *_), _ = self.rendered(photo.image, optics)
            looked = self.known.looked
            (view, *_), _ = self.rendered(full, optics, origin=photo.image)
            self.assertEqual(self.known.looked, looked)             # (found once per photo)
            self.assertTrue(np.array_equal(view, self.file(optics, light_frame=photo.image)))
            light_scene.forget()
            self.assertTrue(np.array_equal(view, self.file(optics)))        # exported without having been opened

    def test_a_batch_of_photos_nobody_has_opened(self):
        photos = [BatchPhoto(self.known.path, None, Color(), optics, Retouch(), (), None, None, .65, .85, .4)
                  for optics in (self.optics, Optics(), Optics(sky=replace(self.optics.sky, photo='cd' * 32, name='gone.jpg')))]
        folder = self.known.folder / 'batch'
        folder.mkdir()
        done = process_batch(photos, destination=folder, formats=Formats(png=True))
        first, plain = (cv2.imread(str(result.outputs[0]), cv2.IMREAD_UNCHANGED)[..., ::-1] for result in done[:2])
        self.assertTrue(np.array_equal(first, self.file(self.optics)))
        self.assertFalse(np.array_equal(first, plain))
        self.assertEqual(list(done[2].outputs), [])
        self.assertIn('gone.jpg', done[2].problems[0])

    def test_later_steps_see_the_new_sky_and_selections_the_old(self):
        """A warm tint for the whole picture lies on the new sky; a mask of the bright parts is that of the photo."""
        image = load_photo(self.known.path, 1560).image
        plan = sky.Plan(sky.look(image), sky_store.load(self.optics.sky), self.optics.sky)
        bright = LightMask('bright_range', (0., 0.), (1., 1.), exposure=-1., feather=0.)
        with_mask = render_color(image, build_cube(), replace(self.optics, masks=(bright,)), use_gpu=False, sky=plan)
        plain = render_color(image, build_cube(), self.optics, use_gpu=False, sky=plan)
        self.assertTrue(np.array_equal(plain, plan.lay(image)))
        # The old sky was bright: all of it is selected, although the new one is dark.
        ratio = srgb_to_linear(as_float(with_mask[20:200])).mean() / srgb_to_linear(as_float(plain[20:200])).mean()
        self.assertAlmostEqual(ratio, .5, delta=.03)

    def test_a_drag_shows_what_the_settled_preview_will(self):
        image = load_photo(self.known.path, 1560).image
        (_, _, _, _, mattes), settled = self.rendered(image, self.optics)
        moved = replace(self.optics, sky=replace(self.optics.sky, height=.6, light=.5))
        live = PreviewRenderer(live=True)
        options = dict(cached_ai=mattes, frame_shape=(H * 3, W * 3), base=settled.base)
        looked = self.known.looked
        for optics in (self.optics, moved, replace(moved, vignette=.4)):
            drag = live.render(image, self.COLOUR, optics, Retouch(), (), None, Film(), **options)[0]
            self.assertTrue(np.array_equal(drag, self.rendered(image, optics)[0][0]))
        self.assertEqual(self.known.looked, looked)
        region = live.render(image, self.COLOUR, replace(moved, vignette=.4), Retouch(), (), None, Film(), region=(100, 50, 700, 400), **options)[0]
        self.assertLessEqual(np.abs(region.astype(int) - drag[50:400, 100:700]).max(), 1)

    def test_the_picture_drawn_as_the_file_has_the_same_sky(self):
        """parts_final.py draws the photo once more on a frame of twice the size: with this sky, looked for no second time."""
        image = resize_photo(load_photo(self.known.path).image, W)
        larger = cv2.resize(load_photo(self.known.path).image, (W * 2, H * 2), interpolation=cv2.INTER_AREA)
        settings = self.COLOUR, self.optics, Retouch(), (), None, Film()
        (shown, *_), _ = self.rendered(image, self.optics)
        looked = self.known.looked
        final = parts_final.as_the_file(PreviewRenderer(scopes=False, gpu=False, keep_going=True), larger, image, settings, (H * 3, W * 3))
        self.assertEqual(self.known.looked, looked)
        self.assertLess(np.abs(final.astype(int) - shown).mean() / 257, 1.)
        self.assertGreater(np.abs(final.astype(int) - image)[:150].mean() / 257, 20)

    def test_a_missing_sky_is_said_and_never_exported(self):
        (sky_store.folder() / f'{self.known.kept.photo}.jpg').unlink()
        sky_store._HELD.clear()
        image = load_photo(self.known.path, 1560).image
        (shown, _, _, _, mattes), _ = self.rendered(image, self.optics)
        self.assertIn('夕陽 sky.jpg', mattes['_skipped']['sky'])
        self.assertTrue(np.array_equal(shown, image))
        with self.assertRaisesRegex(sky.SkyError, '夕陽 sky.jpg'):
            self.file(self.optics)

    def test_a_photo_without_a_sky_stays_as_it_is_and_says_so(self):
        self.known.found = False
        image = load_photo(self.known.path, 1560).image
        (shown, _, _, _, mattes), _ = self.rendered(image, self.optics)
        self.assertTrue(np.array_equal(shown, image))
        self.assertEqual((mattes['_sky_note'], mattes['_skipped']), (sky.NO_SKY, {}))
        said = []
        self.assertTrue(np.array_equal(self.file(self.optics, progress=said.append), load_photo(self.known.path).image))
        self.assertIn(sky.NO_SKY, said)

    def test_without_the_scene_model_it_says_which_one(self):
        with mock.patch.object(scene, 'model_file', return_value=None):
            mock.patch.stopall()
            with self.assertRaisesRegex(sky.SkyError, 'EoMT Small'):
                sky.look(self.known.photo)


class Beams(unittest.TestCase):
    """創意光束 with another sky."""
    COLOUR, setUp = Pictures.COLOUR, Pictures.setUp

    def test_beams_worked_out_behind_the_preview_come_from_the_new_sky(self):
        optics = replace(self.optics, rays=creative_rays.new_edit('smoke'))
        image = load_photo(self.known.path, 1560).image
        renderer = PreviewRenderer(scopes=False, gpu=False)
        draw = lambda who: who.render(image, self.COLOUR, optics, Retouch(), (), None, Film(), frame_shape=(H * 3, W * 3))      # noqa: E731
        with mock.patch.object(creative_rays, 'analysis_inputs', lambda *a, **k: (None, None)):
            *_, mattes = draw(renderer)
            waiting = mattes['_rays_waiting']
            self.assertIs(waiting[0], mattes['_sky'].lay(image))
            creative_rays.prepare(waiting[0], waiting[1], *waiting[2], lambda: False)
            pixels, *_, mattes = draw(renderer)
            self.assertNotIn('_rays_waiting', mattes)               # (it is the light that was worked out)
            final = draw(PreviewRenderer(scopes=False, gpu=False, rays_final=True))[0]
        self.assertTrue(np.array_equal(pixels, final))

    def test_beams_find_depth_and_subject_in_the_photo_itself(self):
        optics = replace(self.optics, rays=creative_rays.new_edit('smoke'))
        image, seen = load_photo(self.known.path, 1560).image, []
        plan = sky.Plan(sky.look(image), sky_store.load(self.optics.sky), self.optics.sky)
        with mock.patch.object(creative_rays, 'analysis_inputs', lambda frame, *a, **k: seen.append(frame) or (None, None)):
            render_color(image, build_cube(), optics, use_gpu=False, sky=plan)
        self.assertEqual([frame is image for frame in seen], [True])        # (the file, as the window does)


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from PySide6.QtCore import QSettings
        from tone_relay.desktop import MainWindow
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        before = model_store.store()
        self.addCleanup(setattr, model_store, '_STORE', before)
        self.window = MainWindow(settings=QSettings(str(Path(folder.name) / 'a.ini'), QSettings.Format.IniFormat),
                                 data_dir=Path(folder.name) / 'data')
        self.addCleanup(self.shut)
        store = model_store.store()
        self.known = Known(self)
        model_store._STORE = store
        self.known.kept = sky_store.add(self.known.sky_file)
        patch = mock.patch.object(scene, 'model_file', return_value=self.known.path)
        patch.start()
        self.addCleanup(patch.stop)
        self.window.models_checked = True
        self.window.add_files([str(self.known.path)])
        self.until(lambda: self.window.current is not None and self.window.current.photo is not None)
        self.settled()

    def until(self, ready, seconds=60):
        end = monotonic() + seconds
        while not ready():
            self.app.processEvents()
            self.assertLess(monotonic(), end)
            sleep(.005)

    def shut(self):
        """Close, and wait for it: a window with work left closes later, and stores the last edit into its folder first."""
        self.window.close()
        self.until(lambda: self.window.closed)

    def settled(self):
        window = self.window
        self.until(lambda: not window.preview_running and window.last_preview == window.preview_revision
                   and not window.preview_timer.isActive() and window.drag_edit is None)

    def test_choosing_moving_undoing_and_removing(self):
        window, panel = self.window, self.window.sky_panel
        plain = window.preview_pixels.copy()
        panel.add_file(self.known.sky_file)
        self.until(lambda: window.current.optics.sky.active)
        self.settled()
        self.assertEqual(panel.choice.currentText(), '夕陽 sky.jpg')
        self.assertFalse(np.array_equal(window.preview_pixels, plain))
        self.assertTrue(panel.knobs['height'].isVisibleTo(panel.body))
        first = window.preview_pixels.copy()
        panel.knobs['light'].slider.setValue(100)
        self.settled()
        self.assertEqual(window.current.optics.sky.light, 1.)
        self.assertFalse(np.array_equal(window.preview_pixels, first))
        window._undo()
        self.settled()
        self.assertTrue(np.array_equal(window.preview_pixels, first))
        self.assertEqual(panel.knobs['light'].value, 0)
        panel._reset()
        self.settled()
        self.assertEqual(window.current.optics.sky, sky.SkyEdit())
        self.assertTrue(np.array_equal(window.preview_pixels, plain))
        self.assertFalse(panel.knobs['height'].isVisibleTo(panel.body))

    def test_the_sky_goes_to_other_photos_with_the_settings(self):
        window = self.window
        second = self.known.folder.resolve() / 'second.png'         # (Windows gives a short name for the folder: RUNNER~1)
        cv2.imwrite(str(second), cv2.imread(str(self.known.path))[:, ::-1])
        window.sky_panel.add_file(self.known.sky_file)
        self.until(lambda: window.current.optics.sky.active)
        self.settled()
        window._copy_photo_settings()
        first = window.current
        window.add_files([str(second)])
        self.until(lambda: len(window.photos) == 2)
        self.until(lambda: window.current is not None and window.current.path == second and window.current.photo is not None)
        window._paste_photo_settings()
        self.settled()
        self.assertEqual(window.current.optics.sky, first.optics.sky)
        self.assertEqual(window.display_ai_mattes.get('_skipped'), {})
        self.assertIsNotNone(window.display_ai_mattes.get('_sky'))

    def test_a_click_on_a_missed_gap(self):
        window, panel = self.window, self.window.sky_panel
        photo = cv2.imread(str(self.known.path))
        y, x = np.mgrid[:H * 3, :W * 3]
        photo[np.hypot(x - 960, y - 760) < 40] = photo[30, 30]           # a hole in the head, as light as the sky
        cv2.imwrite(str(self.known.folder / 'gap.png'), photo)
        window.add_files([str(self.known.folder / 'gap.png')])
        self.until(lambda: window.current is not None and window.current.path.name == 'gap.png' and window.current.photo is not None)
        self.assertFalse(panel.pick.isVisibleTo(panel.body))
        panel.add_file(self.known.sky_file)
        self.until(lambda: window.current.optics.sky.active)
        self.settled()
        first = window.preview_pixels.copy()
        window._open_tool('sky')
        panel.pick.click()
        marks = window.canvas.people
        self.assertTrue(marks.over((.5, .6)))
        window.canvas.grab()
        marks.pick((.5, 760 / (H * 3)))
        self.until(lambda: window.current.optics.sky.gaps)
        self.settled()
        middle = first.shape[0] * 760 // (H * 3), first.shape[1] // 2
        self.assertGreater(int(first[middle].min()) - int(window.preview_pixels[middle].min()), 15000)
        self.assertTrue(panel.clear.isVisibleTo(panel.body))
        window.canvas.grab()
        for place in ((.5, .2), (.5, .95)):                     # the new sky itself; the ground, which is no gap
            marks.pick(place)
            self.until(lambda: not panel.growing)
            self.assertEqual(len(window.current.optics.sky.gaps), 1)
        marks.pick((.49, 770 / (H * 3)))                        # the same gap again: no more
        self.assertEqual(window.current.optics.sky.gaps, ())
        self.settled()
        self.assertTrue(np.array_equal(window.preview_pixels, first))
        window._undo()
        self.settled()
        panel.clear.click()
        self.assertEqual(window.current.optics.sky.gaps, ())
        self.assertTrue(panel.escape())
        self.assertIsNone(window.canvas.people)
        self.assertFalse(panel.escape())

    def test_what_is_said_about_the_gaps_follows_the_language(self):
        window, panel = self.window, self.window.sky_panel
        gaps = tuple((round(.01 + .03 * i, 5), .95) for i in range(sky_gaps.MOST))
        window._change_photo('換天空', optics=replace(window.current.optics, sky=replace(self.known.kept.edit(), gaps=gaps[:2])))
        window._sync()
        window._queue_preview(1)
        self.settled()
        self.assertEqual(panel.clear.text(), '清除補上的地方（2）')
        for language, clear, full in (('en', 'Clear Added Places (2)', 'Up to 24 places can be added.'),
                                      ('zh-Hans', '清除补上的地方（2）', '最多补 24 个地方。'), ('zh-Hant', '清除補上的地方（2）', '最多補 24 個地方。')):
            window._select_language(language)
            self.assertEqual(panel.clear.text(), clear)
            said = []
            many = replace(window.current.optics.sky, gaps=gaps)
            with mock.patch.object(window, '_message', lambda text: said.append(i18n.tr(text))), \
                    mock.patch.object(panel, '_edit', return_value=many):
                panel.point((.5, .2))
            self.assertEqual(said, [full])

    def test_a_turn_of_the_photo_keeps_the_sky_upright(self):
        window = self.window
        window.sky_panel.add_file(self.known.sky_file)
        self.until(lambda: window.current.optics.sky.active)
        self.settled()
        before = window.preview_pixels.copy()
        self.assertTrue(window._change_photo('turn', geometry=Geometry(turns=2)))
        self.settled()
        self.assertFalse(np.array_equal(window.preview_pixels, before))
        self.assertEqual(window.current.optics.sky.view, ())        # (not in the photo's own settings)

    def test_the_panel_says_why_there_is_no_new_sky(self):
        window, panel = self.window, self.window.sky_panel
        self.known.found = False
        light_scene.forget()
        panel.add_file(self.known.sky_file)
        self.until(lambda: window.current.optics.sky.active)
        self.settled()
        self.assertEqual(panel.note.text(), sky.NO_SKY)
        self.assertIn('換天空：' + sky.NO_SKY, window._skipped_notes())
        for language in ('en', 'zh-Hans'):
            for text in (sky.NO_SKY, sky.NO_MODEL, sky_store.missing('a.jpg'), *('換天空：' + v for v in (sky.NO_SKY, sky.NO_MODEL))):
                i18n.set_language(language)
                self.assertNotEqual(i18n.tr(text), text)
                if language == 'en':
                    self.assertFalse(any('\u3400' <= c <= '\u9fff' for c in i18n.tr(text)), i18n.tr(text))

    def test_without_the_model_the_panel_shows_the_way_to_it(self):
        with mock.patch.object(scene, 'model_file', return_value=None):
            self.window.sky_panel.display(self.window.current)
            self.assertTrue(self.window.sky_panel.model_button.isVisibleTo(self.window.sky_panel.body))
            self.assertFalse(self.window.sky_panel.add_button.isEnabled())


if not creative_rays._native_ready():
    del Beams           # (the native core of the beams is not built here: not there, rather than skipped)


if __name__ == '__main__':
    unittest.main()
