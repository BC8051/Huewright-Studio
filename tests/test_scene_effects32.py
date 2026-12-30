"""場景特效 (3.2): scene_effects.py, scene_effects_panel.py. No model is needed: `Known` says what is near and where the face is."""
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, BrokenBarrierError
from time import monotonic, sleep
import unittest
from unittest import mock
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from tone_relay import ai_masks, depth, i18n, light_scene, look_thumbnail, parts_final, scene_effects as fx, sky  # noqa: E402
from tone_relay.batch import BatchPhoto, process_batch  # noqa: E402
from tone_relay.color import Color, as_float, build_cube, srgb_to_linear  # noqa: E402
from tone_relay.copy_settings import DEFAULT, IDS, chosen, modified  # noqa: E402
from tone_relay.edit_state import EditSettings, decode_state, encode_state, look_digest, newer_features  # noqa: E402
from tone_relay.exports import Formats, export_photo  # noqa: E402
from tone_relay.film import Film  # noqa: E402
from tone_relay.geometry import Geometry  # noqa: E402
from tone_relay.imaging import Optics, load_photo, render_color, resize_photo  # noqa: E402
from tone_relay.preview import PreviewRenderer  # noqa: E402
from tone_relay.retouch import Retouch  # noqa: E402

H, W = 420, 640
FACE = (.62, .30, .06, .075)                            # (middle, half axes) in fractions of the long side


def photo(h=H, w=W, value=9000):
    """Dark, a little lighter to the right."""
    row = np.linspace(value, value * 1.5, w)[None, :, None] * np.array((1., .9, .8))
    return np.uint16(np.broadcast_to(row, (h, w, 3))).copy()


def scene(near=None, faces=(FACE,), how='depth'):
    return fx.Scene((H, W), np.zeros((H, W), np.float32) if near is None else near, how, .6, faces)


def edit(kind='snow', **values):
    return replace(fx.start(kind), **values)


def places(pieces):
    return {(round(float(x), 9), round(float(y), 9)) for x, y in zip(pieces.x, pieces.y)}


class Pieces(unittest.TestCase):
    def test_the_numbers_are_the_same_everywhere(self):
        """They are the photo's arrangement: with other ones every finished photo would look another way."""
        np.testing.assert_allclose(fx._random(1, 0, 2, 3), NUMBERS, atol=1e-6)
        np.testing.assert_array_equal(fx._random(5, 1, 40, 10)[:7], fx._random(5, 1, 7, 10))

    def test_more_of_them_move_none(self):
        for kind in fx.KINDS:
            few, many = (fx.pieces(edit(kind, amount=amount), (H, W)) for amount in (.3, .7))
            self.assertGreater(len(few), 20)
            self.assertGreater(len(many), 2 * len(few))
            self.assertLessEqual(places(few), places(many))

    def test_only_the_arrangement_changes_where_they_are(self):
        for kind in fx.KINDS:
            first = places(fx.pieces(edit(kind), (H, W)))
            for change in (dict(size=2.), dict(angle=70.), dict(motion=1.), dict(focus=0.), dict(colour='#00ff00'), dict(face=False),
                           dict(view=(0., -1., 1., 0.))):
                self.assertEqual(places(fx.pieces(edit(kind, **change), (H, W))), first, change)
            self.assertFalse(places(fx.pieces(edit(kind, seed=2), (H, W))) & first)

    def test_they_fall_down_in_the_finished_picture(self):
        for shape in (Geometry(), Geometry(turns=1), Geometry(turns=3, flip=True), Geometry(flip=True, angle=8.), Geometry(turns=2)):
            for kind, down in (('rain', 1), ('snow', 1), ('sparks', -1)):
                turned = fx.facing(Optics(scene_effects=edit(kind, angle=30.)), shape).scene_effects
                way = fx.pieces(turned, (H, W)).along
                if turned.view:
                    way = way @ np.array(turned.view).reshape(2, 2).T
                mean = way.mean(0) / np.linalg.norm(way.mean(0))
                np.testing.assert_allclose(mean, (.5, down * .866), atol=.06)
        self.assertEqual(fx.facing(Optics(), Geometry(turns=1)), Optics())

    def test_near_ones_are_larger_and_far_ones_paler(self):
        for kind in fx.KINDS:
            found = fx.pieces(edit(kind, amount=1.), (H, W))
            self.assertTrue((np.diff(found.near) >= 0).all())
            far, near = found.near < .2, found.near > 1
            self.assertGreater(far.sum(), 20)
            self.assertGreater(near.sum(), 5)
            self.assertGreater(np.median(found.radius[near]), 2.5 * np.median(found.radius[far]))
            self.assertGreater(np.median(found.alpha[near]), 1.15 * np.median(found.alpha[far]))
            self.assertGreater(np.median(found.blur[near]), np.median(found.blur[far]))


NUMBERS = [[0.646764, 0.79008, 0.281932], [0.011702, 0.601527, 0.879515]]


def blobs(before, after, side):
    """The middles (fractions) of what was drawn, and how many pixels of a picture of `side` px each has."""
    changed = (np.abs(after.astype(int) - before).max(-1) > 2500).astype(np.uint8)
    _, _, boxes, middles = cv2.connectedComponentsWithStats(changed)
    h, w = changed.shape
    return [((x + .5) / w, (y + .5) / h, area * (side / w) ** 2) for (x, y), area in zip(middles[1:], boxes[1:, 4])]


class Drawing(unittest.TestCase):
    def test_every_piece_is_at_its_place_in_every_size(self):
        for kind in fx.KINDS:
            one = edit(kind, amount=.12, size=2.5, focus=0., motion=.1)
            plan = fx.Plan(scene(faces=()), one)
            small, large = photo(), photo(H * 4, W * 4)
            first, second = blobs(small, plan.lay(small), W), blobs(large, plan.lay(large), W)
            clear = [spot for spot in first if spot[2] > 12]
            self.assertGreater(len(clear), 4, kind)
            for x, y, _ in clear:
                nearest = min(((x - u) * W) ** 2 + ((y - v) * H) ** 2 for u, v, _ in second) ** .5
                self.assertLess(nearest, 2.5, kind)
            reduced = cv2.resize(plan.lay(large), (W, H), interpolation=cv2.INTER_AREA)
            self.assertLess(np.abs(reduced.astype(int) - plan.lay(small)).mean() / 257, .6, kind)

    def test_what_is_nearer_hides_them(self):
        near = np.zeros((H, W), np.float32)
        near[:, :W // 2] = 1.                           # (as near as the nearest thing of the photo)
        image = photo()
        for kind in fx.KINDS:
            one = edit(kind, amount=1.)
            pieces = fx.Plan(scene(near, ()), one).pieces
            painter = fx.Painter(fx.Plan(scene(near, ()), one), (H, W), fx.Light(image))
            behind = (pieces.near < .9) & (painter.cx + painter.half[:, 0] < W // 2 - 10)
            self.assertGreater(behind.sum(), 10)
        # Behind, nothing of them is seen: with only those the photo stays as it is.
        plan = fx.Plan(scene(near, ()), edit('snow', amount=1.))
        kept = plan.pieces.near < .9
        plan.pieces = fx.Pieces(*(getattr(plan.pieces, name)[kept] for name in fx.Pieces.__dataclass_fields__))
        out = plan.lay(image)
        self.assertTrue(np.array_equal(out[:, :W // 2 - 20], image[:, :W // 2 - 20]))
        self.assertFalse(np.array_equal(out[:, W // 2:], image[:, W // 2:]))

    def test_a_face_stays_free(self):
        ys, xs = np.mgrid[:H, :W]
        x, y, rx, ry = FACE
        face = np.hypot((xs + .5 - x * W) / (rx * W), (ys + .5 - y * W) / (ry * W)) < .9
        image = photo()
        for kind in ('petals', 'snow', 'sparks'):
            one = edit(kind, amount=1., size=2.)
            free, covered = (fx.Plan(scene(), replace(one, face=on)).lay(image) for on in (True, False))
            self.assertTrue(np.array_equal(free[face], image[face]), kind)
            self.assertGreater((np.abs(covered[face].astype(int) - image[face]).max(-1) > 1500).mean(), .02, kind)
        rain = edit('rain', amount=1., size=2.)                                     # (its haze is in the air before a face as well)
        free, covered = (cv2.Laplacian(as_float(fx.Plan(scene(), replace(rain, face=on)).lay(image)), cv2.CV_32F)[face].std() for on in (True, False))
        self.assertLess(free, .15 * covered)

    def test_the_rest_keeps_its_very_pixels(self):
        image = photo()
        for kind in ('petals', 'snow', 'sparks'):
            out = fx.Plan(scene(), edit(kind, amount=.3)).lay(image)
            same = (out == image).all(-1).mean()
            self.assertGreater(same, .8, kind)
            self.assertLess(same, .999, kind)
        self.assertIs(fx.Plan(scene(), fx.EffectEdit()).lay(image), image)
        self.assertIs(fx.Plan(scene(), edit(amount=0.)).lay(image), image)

    def test_sparks_give_light_and_the_rest_takes_that_of_the_photo(self):
        image = photo()
        out = fx.Plan(scene(), edit('sparks', amount=1.)).lay(image)
        self.assertTrue((out.astype(int) - image >= -1).all())
        self.assertGreater(out[..., 0].max(), 60000)
        dark, light = (fx.Plan(scene(), edit('snow', amount=1.)).lay(photo(value=value)).max() for value in (2500, 30000))
        self.assertLess(dark, .5 * light)
        warm = photo()
        warm[..., 2] //= 4
        lit = fx.Light(warm).at(np.array([.5]), np.array([.5]))[0]
        self.assertGreater(lit[0], 1.4 * lit[2])

    def test_a_colour_of_ones_own(self):
        image = photo()
        out = fx.Plan(scene(), edit('petals', amount=1., colour='#2040ff')).lay(image).astype(int)
        changed = np.abs(out - image).max(-1) > 8000
        self.assertGreater((out[changed][:, 2] > out[changed][:, 0]).mean(), .95)

    def test_worked_on_in_strips(self):
        image = photo(H * 2, W * 2)
        for kind in fx.KINDS:
            with mock.patch.object(fx, 'STRIP', 4096):
                whole = fx.Plan(scene(), edit(kind)).lay(image)
            with mock.patch.object(fx, 'STRIP', 37), mock.patch.object(fx.Painter, 'PIXELS', 900):
                parts = fx.Plan(scene(), edit(kind)).lay(image)
            self.assertLess(np.abs(whole.astype(int) - parts).max(), 700, kind)     # (OpenCV places a petal to 1/32 px)
            self.assertLess(np.abs(whole.astype(int) - parts).mean(), .5, kind)

    def test_several_threads_make_one_picture(self):
        """Petals that lie over the border of two strips are taken up by two threads at once."""
        image, one = photo(H * 2, W * 2), edit('petals', amount=1.)
        real, meet = cv2.resize, Barrier(2)

        def slow(*given, **named):              # both are in the middle of the same thing, as often as it can be
            try:
                meet.wait(.002)
            except BrokenBarrierError:
                meet.reset()
            return real(*given, **named)
        with mock.patch.object(fx, 'STRIP', 40), mock.patch.object(fx.Plan, 'LAYER', 0):
            first = fx.Plan(scene(), one).lay(image)
            with mock.patch.object(fx.cv2, 'resize', slow):
                for _ in range(2):
                    self.assertTrue(np.array_equal(fx.Plan(scene(), one).lay(image), first))

    def test_what_is_laid_is_kept(self):
        image, plan = photo(), fx.Plan(scene(), edit('petals'))
        out = plan.lay(image)
        self.assertIs(plan.lay(image), out)
        self.assertFalse(out.flags.writeable)
        # Another frame of the same photo with the same light: what lies over it is not drawn again.
        with mock.patch.object(fx, 'Painter', side_effect=AssertionError):
            self.assertTrue(np.array_equal(plan.lay(image.copy()), out))
        self.assertIs(plan.of(plan.edit), plan)
        self.assertFalse(np.array_equal(plan.of(replace(plan.edit, seed=9)).lay(image), out))


class Finding(unittest.TestCase):
    """What is near and what is far, with the models there are."""

    def looked(self, ready, matte):
        def subject(image, _kind, path=None):
            if matte is None:
                raise RuntimeError('no network')
            return matte
        near = np.tile(np.linspace(0, 1, W, dtype=np.float32), (H, 1))
        with (mock.patch.object(depth, 'ready', return_value=ready), mock.patch.object(ai_masks, '_u2net', subject),
              mock.patch.object(depth, 'depth_map', lambda *a, **k: (near, 'CPU')), self.assertLogs(ai_masks._LOG, 'WARNING') if matte is None
              else mock.MagicMock()):
            return fx.look(photo())

    def test_with_depth_a_subject_or_nothing(self):
        matte = np.zeros((H, W), np.float32)
        matte[100:400, 300:420] = 1
        full = self.looked(True, matte)
        self.assertEqual((full.how, full.near.size, full.faces), ('depth', (W, H), ()))
        self.assertAlmostEqual(full.focus, .56, delta=.04)                          # (where the person stands)
        alone = self.looked(False, matte)
        self.assertEqual(alone.how, 'subject')
        found = fx.pieces(edit('snow', amount=1.), (H, W), how='subject').near
        self.assertGreater((found < 1).mean(), .8)                                  # most behind the person, a few in front
        self.assertGreater((found > 1).sum(), 20)
        self.assertEqual(self.looked(False, None).how, 'none')
        self.assertEqual(self.looked(True, None).how, 'depth')
        image = photo()
        far = fx.Plan(alone, edit('snow', amount=1.))
        kept = far.pieces.near < 1
        far.pieces = fx.Pieces(*(getattr(far.pieces, name)[kept] for name in fx.Pieces.__dataclass_fields__))
        out = far.lay(image)
        self.assertTrue(np.array_equal(out[130:370, 330:390], image[130:370, 330:390]))
        self.assertFalse(np.array_equal(out[130:370, 30:250], image[130:370, 30:250]))


class Records(unittest.TestCase):
    STATE = EditSettings(optics=Optics(scene_effects=edit('sparks', amount=.7, angle=-40., colour='#aa3311', seed=1234, face=False)))

    def test_a_photo_without_them_has_the_record_of_before(self):
        self.assertNotIn(b'scene_effects', zlib.decompress(encode_state(EditSettings(optics=Optics(vignette=.2)))))
        self.assertNotIn(b'scene_effects', zlib.decompress(encode_state(EditSettings(optics=Optics(scene_effects=edit('snow', amount=0.))))))

    def test_it_comes_back_as_it_was(self):
        data = encode_state(self.STATE)
        self.assertEqual(decode_state(data).optics, self.STATE.optics)
        self.assertIn(b'"scene_effects":1', zlib.decompress(data).replace(b' ', b''))
        self.assertFalse(newer_features(data))
        self.assertNotEqual(look_digest(self.STATE), look_digest(EditSettings()))
        turned = replace(self.STATE, optics=fx.facing(self.STATE.optics, Geometry(turns=1)))
        self.assertEqual(decode_state(encode_state(turned)).optics, self.STATE.optics)            # (how it is turned follows from the geometry)

    def test_a_strange_record_does_no_harm(self):
        good = fx.encode(self.STATE.optics.scene_effects)
        self.assertEqual(fx.decode(good), self.STATE.optics.scene_effects)
        for strange in (None, 5, [], {}, {'kind': 'frogs'}, {'kind': 3}):
            self.assertEqual(fx.decode(strange), fx.EffectEdit())
        wild = fx.decode({**good, 'amount': 7, 'size': float('nan'), 'angle': 'x', 'colour': 'red', 'seed': -5, 'motion': True, 'face': None})
        self.assertEqual((wild.amount, wild.size, wild.angle, wild.colour, wild.seed, wild.motion, wild.face), (1., 1., 0., '', 1, .2, True))
        self.assertEqual(fx.decode({**good, 'seed': 10 ** 30}).seed, fx.SEEDS)

    def test_they_are_copied_when_asked_for(self):
        self.assertIn('scene_effects', IDS)
        self.assertNotIn('scene_effects', DEFAULT)
        self.assertEqual(modified(self.STATE), {'scene_effects'})
        own = self.STATE.optics.scene_effects
        first, second = (chosen(self.STATE, EditSettings(), {'scene_effects'})['optics'].scene_effects for _ in range(2))
        self.assertEqual(replace(first, seed=own.seed), own)
        self.assertNotEqual(first.seed, second.seed)            # (every photo has an arrangement of its own)
        there = EditSettings(optics=Optics(scene_effects=edit('snow', seed=77)))
        self.assertEqual(chosen(self.STATE, there, {'scene_effects'})['optics'].scene_effects, replace(own, seed=77))
        self.assertNotIn('optics', chosen(self.STATE, EditSettings(), {'tone'}))
        self.assertEqual(look_thumbnail.plan(self.STATE), (None, 'scene effects'))


class Known:
    """A photo whose near and far are known without a model."""

    def __init__(self, case):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        case.addCleanup(folder.cleanup)
        self.folder, self.looked, self.how = Path(folder.name), 0, 'depth'
        near = np.zeros((H, W), np.float32)
        near[:, 200:330] = .8

        def look(image):
            self.looked += 1
            return fx.Scene(image.shape[:2], cv2.resize(near, image.shape[1::-1]), self.how, .6, (FACE,))
        for target, name, value in ((fx, 'look', look), (light_scene, '_known', [])):
            patch = mock.patch.object(target, name, value)
            patch.start()
            case.addCleanup(patch.stop)
        self.path = self.folder / 'photo.png'
        cv2.imwrite(str(self.path), photo(H * 3, W * 3)[..., ::-1])


class Pictures(unittest.TestCase):
    """The preview, the 100 % view and the file."""
    COLOUR = (None, .65, .85, .4, EditSettings().grade, None, ())

    def setUp(self):
        self.known = Known(self)

    def rendered(self, image, optics, **options):
        renderer = PreviewRenderer(scopes=False, gpu=False, keep_going=True)
        return renderer.render(image, self.COLOUR, optics, Retouch(), (), None, Film(), frame_shape=(H * 3, W * 3), **options), renderer

    def file(self, optics, geometry=Geometry(), **options):
        folder = self.known.folder / f'out{len(list(self.known.folder.iterdir()))}'
        folder.mkdir()
        done = export_photo(self.known.path, folder, 'a', Formats(png=True), build_cube(), optics,
                            state=EditSettings(optics=optics, geometry=geometry), **options)
        return cv2.imread(str(done[0]), cv2.IMREAD_UNCHANGED)[..., ::-1]

    def test_the_view_and_the_file_are_the_same(self):
        for kind in fx.KINDS:
            optics = Optics(scene_effects=edit(kind), vignette=.4)
            small, full = load_photo(self.known.path, 1560), load_photo(self.known.path).image
            (shown, *_), _ = self.rendered(small.image, optics)
            looked = self.known.looked
            (view, *_), _ = self.rendered(full, optics, origin=small.image)
            self.assertEqual(self.known.looked, looked)                             # (found once per photo)
            self.assertTrue(np.array_equal(view, self.file(optics, light_frame=small.image)), kind)
            light_scene.forget()
            self.assertTrue(np.array_equal(view, self.file(optics)), kind)          # exported without having been opened
            self.assertLess(np.abs(resize_photo(view, 1560).astype(int) - shown).mean() / 257, .5, kind)

    def test_a_batch_of_photos_nobody_has_opened(self):
        photos = [BatchPhoto(self.known.path, None, Color(), Optics(scene_effects=one), Retouch(), (), None, None, .65, .85, .4)
                  for one in (edit('snow'), fx.EffectEdit())]
        folder = self.known.folder / 'batch'
        folder.mkdir()
        first, plain = (cv2.imread(str(done.outputs[0]), cv2.IMREAD_UNCHANGED)[..., ::-1]
                        for done in process_batch(photos, destination=folder, formats=Formats(png=True)))
        self.assertTrue(np.array_equal(first, self.file(Optics(scene_effects=edit('snow')))))
        self.assertFalse(np.array_equal(first, plain))

    def test_a_cropped_or_turned_photo_keeps_the_arrangement(self):
        """Turned, the pieces are at the same places of the photo; only the way they fall is another."""
        one = edit('snow', amount=.1, size=3., motion=0., focus=0.)
        upright, turned = self.file(Optics(scene_effects=one)), self.file(Optics(scene_effects=one), Geometry(turns=1))
        back = min((np.rot90(turned, k) for k in (1, 3)), key=lambda v: np.abs(v.astype(int) - upright).mean())
        self.assertLess(np.abs(back.astype(int) - upright).mean() / 257, .1)

    def test_a_drag_shows_what_the_settled_preview_will(self):
        image = load_photo(self.known.path, 1560).image
        optics = Optics(scene_effects=edit('petals'))
        (_, _, _, _, mattes), settled = self.rendered(image, optics)
        moved = replace(optics, scene_effects=replace(optics.scene_effects, amount=.8, angle=-20.))
        live = PreviewRenderer(live=True)
        options = dict(cached_ai=mattes, frame_shape=(H * 3, W * 3), base=settled.base)
        looked = self.known.looked
        for one in (optics, moved, replace(moved, vignette=.4)):
            drag = live.render(image, self.COLOUR, one, Retouch(), (), None, Film(), **options)[0]
            self.assertTrue(np.array_equal(drag, self.rendered(image, one)[0][0]))
        self.assertEqual(self.known.looked, looked)

    def test_they_lie_on_a_new_sky_and_glow(self):
        image = load_photo(self.known.path, 1560).image
        plan = fx.Plan(fx.look(image), edit('sparks', amount=1., size=2.))
        other = np.full_like(image, 21000)
        above = mock.Mock(lay=lambda frame, progress=None: other)
        laid = render_color(image, build_cube(), Optics(scene_effects=plan.edit, sky=sky.SkyEdit('ab' * 32)), use_gpu=False, sky=above, effects=plan)
        self.assertTrue(np.array_equal(laid, plan.lay(other)))
        plain, glowing = (render_color(image, build_cube(), Optics(scene_effects=one, glow=1., bloom=1., bloom_threshold=.2, glow_model=2), use_gpu=False, effects=plan)
                          for one in (fx.EffectEdit(), plan.edit))
        there = (np.abs(plan.lay(image).astype(int) - image).max(-1) > 6000).astype(np.uint8)
        beside = (cv2.dilate(there, np.ones((31, 31), np.uint8)) > 0) & ~(plan.lay(image) != image).any(-1)
        gain = srgb_to_linear(as_float(glowing[beside])).mean() / srgb_to_linear(as_float(plain[beside])).mean()
        self.assertGreater(gain, 1.05)                                              # (their light is round them too)

    def test_the_picture_drawn_as_the_file_has_the_same(self):
        image = resize_photo(load_photo(self.known.path).image, W)
        larger = cv2.resize(load_photo(self.known.path).image, (W * 2, H * 2), interpolation=cv2.INTER_AREA)
        settings = self.COLOUR, Optics(scene_effects=edit('snow')), Retouch(), (), None, Film()
        (shown, *_), _ = self.rendered(image, settings[1])
        final = parts_final.as_the_file(PreviewRenderer(scopes=False, gpu=False, keep_going=True), larger, image, settings, (H * 3, W * 3))
        self.assertLess(np.abs(final.astype(int) - shown).mean() / 257, .5)
        self.assertGreater(np.abs(final.astype(int) - image).max() / 257, 30)

    def test_what_cannot_be_found_is_said(self):
        image = load_photo(self.known.path, 1560).image
        with mock.patch.object(fx, 'look', side_effect=RuntimeError('short of memory')):
            (shown, _, _, _, mattes), _ = self.rendered(image, Optics(scene_effects=edit('snow')))
            self.assertEqual(mattes['_skipped'], {'scene_effects': 'short of memory'})
            self.assertTrue(np.array_equal(shown, image))
            with self.assertRaisesRegex(RuntimeError, 'short of memory'):           # (never a file without them)
                self.file(Optics(scene_effects=edit('snow')))


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from PySide6.QtCore import QSettings
        from tone_relay import model_store
        from tone_relay.desktop import MainWindow
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.addCleanup(setattr, model_store, '_STORE', model_store.store())
        self.window = MainWindow(settings=QSettings(str(Path(folder.name) / 'a.ini'), QSettings.Format.IniFormat),
                                 data_dir=Path(folder.name) / 'data')
        self.known = Known(self)
        self.addCleanup(self.shut)                  # (first of all: before the folders are gone)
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
        window, panel = self.window, self.window.effects_panel
        window._open_tool('scene_effects')
        self.assertTrue(panel.kinds.isVisibleTo(window))
        plain = window.preview_pixels.copy()
        self.assertFalse(panel.knobs['amount'].isVisibleTo(panel.body))
        panel.kinds.group.button(2).click()
        self.settled()
        seed = window.current.optics.scene_effects.seed
        self.assertEqual(window.current.optics.scene_effects, edit('snow', seed=seed))
        snow = window.preview_pixels.copy()
        self.assertFalse(np.array_equal(snow, plain))
        self.assertTrue(panel.knobs['amount'].isVisibleTo(panel.body))
        panel.knobs['angle'].slider.setValue(-45)
        self.settled()
        self.assertEqual(window.current.optics.scene_effects.angle, -45.)
        panel.other.click()
        self.settled()
        self.assertNotEqual(window.current.optics.scene_effects.seed, seed)
        self.assertEqual(window.current.optics.scene_effects.angle, -45.)
        for _ in range(2):
            window._undo()
        self.settled()
        self.assertTrue(np.array_equal(window.preview_pixels, snow))
        self.assertEqual(panel.knobs['angle'].value, 12)
        panel.kinds.group.button(3).click()                     # another kind begins as it looks best
        self.settled()
        self.assertEqual(window.current.optics.scene_effects, edit('sparks', seed=seed))
        panel._reset()
        self.settled()
        self.assertEqual(window.current.optics.scene_effects, fx.EffectEdit())
        self.assertTrue(np.array_equal(window.preview_pixels, plain))

    def test_a_colour_and_back(self):
        from PySide6.QtGui import QColor
        from tone_relay import scene_effects_panel as shown
        panel = self.window.effects_panel
        panel.kinds.group.button(1).click()
        for picked, stored in ((QColor('#3355ff'), '#3355ff'), (QColor(), '#3355ff'), (QColor(fx.COLOURS['petals']), '')):
            with mock.patch.object(shown.QColorDialog, 'getColor', return_value=picked):
                panel.colour.click()
            self.assertEqual(self.window.current.optics.scene_effects.colour, stored)
        with mock.patch.object(shown.QColorDialog, 'getColor', return_value=QColor('#112233')):
            panel.colour.click()
        self.assertTrue(panel.plain.isVisibleTo(panel.body))
        panel.plain.click()
        self.assertEqual(self.window.current.optics.scene_effects.colour, '')
        panel.face.click()
        self.assertFalse(self.window.current.optics.scene_effects.face)
        self.settled()

    def test_the_panel_follows_the_language(self):
        window, panel = self.window, self.window.effects_panel
        panel.kinds.group.button(2).click()
        self.settled()
        for language, kinds, other in (('en', ['None', 'Petals', 'Snow', 'Sparks', 'Rain'], 'Rearrange'),
                                       ('zh-Hans', ['无', '花瓣', '雪', '火花', '雨'], '换一种排列'),
                                       ('zh-Hant', ['無', '花瓣', '雪', '火花', '雨'], '換一種排列')):
            window._select_language(language)
            self.assertEqual([button.text() for button in panel.kinds.group.buttons()], kinds)
            self.assertEqual(panel.other.text(), other)

    def test_the_panel_says_when_near_and_far_are_not_known(self):
        panel = self.window.effects_panel
        for how, says in (('subject', '沒有安裝深度模型'), ('none', '分不出人物和背景'), ('depth', '')):
            self.known.how = how
            light_scene.forget()
            panel.kinds.group.button(4).click()
            self.settled()
            self.assertIn(says, panel.note.text())
            self.assertEqual(panel.note.isVisibleTo(panel.body), bool(says))
            panel._reset()
            self.settled()
            self.assertFalse(panel.note.isVisibleTo(panel.body))


if __name__ == '__main__':
    unittest.main()
