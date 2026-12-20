"""Studio 2.5 smooth drag: native colour core, device-pixel drag frames, steady layout.

Owner report (2026-12-20): dragging is not as smooth as Lightroom, the picture loses resolution while dragging,
is resized and visibly re-renders afterwards. Record: docs/studio/SMOOTH-DRAG-2.5.md.

Procedural images only. The native library must be built (`python scripts/build_color_native.py`); the cases
that need it fail, not skip, when it is missing, because a missing library silently means the slow path.

What is exact and what is not (first hosted run, 2026-12-20):
- The native cube lookup equals the NumPy lookup bit for bit on every platform.
- A drag frame equals the settled frame bit for bit when both run on the CPU. With the GPU cube (macOS runners)
  the settled frame is within one 16-bit code of it (color_gpu's own tolerance).
- A region equals the same pixels of the full render bit for bit on the Linux development machine (AVX-512) and
  within one 16-bit code elsewhere: BLAS and NumPy kernels treat the last elements of a run differently.
"""
import os
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cv2
import numpy as np

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from tone_relay import color as color_module
from tone_relay import color_native, live_view
from tone_relay.color import (Color, GradeWheel, _apply_cube, apply_cube, build_cube, channel_max, channel_min,
                              fit_match, to_u16)
from tone_relay.curves import Curves
from tone_relay.imaging import LightMask, Optics, kelvin_matrix, quick_kelvin_preview, render_color, resize_photo
from tone_relay.preview import BaseFrame, PreviewRenderer
from tone_relay.retouch import Retouch


def codes_apart(a, b):
    return int(np.abs(np.asarray(a).astype(np.int64) - np.asarray(b).astype(np.int64)).max())


def gpu_cube_in_use():
    from tone_relay.color_gpu import accelerator
    return bool(accelerator.enabled and accelerator.mapper is not None)


class CpuCube(unittest.TestCase):
    """Settled frames on the CPU cube for the duration of a test (the GPU cube has its own tolerance test)."""

    def setUp(self):
        from tone_relay.color_gpu import accelerator
        was = accelerator.enabled
        accelerator.set_enabled(False)
        self.addCleanup(accelerator.set_enabled, was)


def scene(seed, shape=(300, 450)):
    rng = np.random.default_rng(seed)
    h, w = shape
    img = np.zeros((h, w, 3), np.float32)
    img[:] = np.linspace(.03, .97, w, dtype=np.float32)[None, :, None]
    for _ in range(24):
        cv2.circle(img, (int(rng.integers(0, w)), int(rng.integers(0, h))), int(rng.integers(8, 80)),
                   rng.uniform(0, 1, 3).tolist(), -1, cv2.LINE_AA)
    return (np.clip(img + rng.normal(0, .01, img.shape), 0, 1) * 65535).astype(np.uint16)


GRADES = (
    Color(exposure=.6, contrast=.3, highlights=-.4, shadows=.4, saturation=.2, warmth=.3),
    Color(exposure=-.4, hsl=tuple((.2, -.3, .1) for _ in color_module.HUE_CENTERS)),
    Color(curves=Curves(rgb=((0., 0.), (.3, .22), (.7, .8), (1., 1.)), luma=((0., .02), (.5, .56), (1., 1.)))),
    Color(wheels=(GradeWheel(30, .4, .1), GradeWheel(200, .3, -.1), GradeWheel(), GradeWheel(90, .2, 0.)),
          neutral_balance=(1.1, 1., .9)),
)


class NativeColourCore(unittest.TestCase):
    def setUp(self):
        color_native._reset(True)
        self.addCleanup(color_native._reset, True)
        self.assertTrue(color_native.available(), color_native.status())

    def test_every_mode_equals_numpy_bit_for_bit(self):
        rng = np.random.default_rng(7)
        image = scene(1, (211, 317))
        image[0, :3] = ((0, 0, 0), (65535, 65535, 65535), (30000, 30000, 30000))
        for n in (2, 9, 17, 33, 64):
            cube = (rng.random((n, n, n, 3), dtype=np.float32) * 1.5 - .25).astype(np.float32)
            reference = _apply_cube(image, cube)
            np.testing.assert_array_equal(color_native.lut(image, cube, 'float'), reference)
            np.testing.assert_array_equal(color_native.lut(image, cube, 'u16'), to_u16(reference))
            packed = color_native.lut(image, cube, 'rgbx')
            np.testing.assert_array_equal(packed[..., :3], to_u16(reference))
            self.assertTrue((packed[..., 3] == 65535).all())

    def test_threads_strides_and_fallback(self):
        image = scene(2, (480, 400))
        cube = build_cube(None, .65, .85, .4, GRADES[0])
        expected = to_u16(_apply_cube(image, cube))
        for threads in (1, 2, 5):
            color_native.set_threads(threads)
            np.testing.assert_array_equal(color_native.lut(image, cube, 'u16'), expected)
        color_native.set_threads(0)
        np.testing.assert_array_equal(color_native.lut(image[::2, ::3], cube, 'u16'), expected[::2, ::3])
        np.testing.assert_array_equal(color_native.lut(image[40:300, 17:351], cube, 'u16'), expected[40:300, 17:351])
        self.assertIsNone(color_native.lut(image.astype(np.float32), cube))          # not RGB16: NumPy path
        self.assertIsNone(color_native.lut(image, cube.astype(np.float64)))
        color_native._reset(False)
        self.assertIsNone(color_native.lut(image, cube, 'u16'))
        np.testing.assert_array_equal(to_u16(apply_cube(image, cube)), expected)      # apply_cube still works

    def test_apply_cube_and_render_color_are_unchanged(self):
        image = scene(3, (900, 1700))               # above the 1.5 MP worker threshold
        for grade in GRADES:
            cube = build_cube(None, .65, .85, .4, grade)
            with_core = apply_cube(image, cube)
            direct = render_color(image, cube, Optics(), use_gpu=False)
            tiles = render_color(image, cube, replace(Optics(), vignette=1e-9), use_gpu=False)   # tile loop
            color_native._reset(False)
            np.testing.assert_array_equal(with_core, apply_cube(image, cube))
            np.testing.assert_array_equal(direct, render_color(image, cube, Optics(), use_gpu=False))
            np.testing.assert_array_equal(tiles, render_color(image, cube, replace(Optics(), vignette=1e-9),
                                                              use_gpu=False))
            color_native._reset(True)


class ThreadedCube(unittest.TestCase):
    def test_runs_of_lattice_points_equal_one_pass(self):
        source, reference = scene(4), scene(5)
        matches = (None, fit_match(source, reference, 'distribution'))
        for grade in GRADES:
            for match in matches:
                cube = build_cube(match, .65, .85, .4, grade)
                n = len(cube)
                axis = np.linspace(0, 1, n, dtype=np.float32)
                flat = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), axis=-1).reshape(-1, 3)
                whole = color_module._cube_points(flat, match, None, .65, .85, .4, None, grade,
                                                  match is not None, False, True)
                self.assertGreater(len(flat), color_module._CUBE_CHUNK)
                np.testing.assert_array_equal(cube.reshape(-1, 3), whole)


class GpuCube(unittest.TestCase):
    def test_settled_frame_on_the_gpu_cube_is_within_one_code_of_the_drag_frame(self):
        """Where a GPU is used for the settled frame (not on this project's Linux or Windows runners), the drag
        frame from the native core differs by at most one 16-bit code: 1/257 of an 8-bit step."""
        from tone_relay.color_gpu import accelerator
        was = accelerator.enabled
        accelerator.set_enabled(True)
        self.addCleanup(accelerator.set_enabled, was)
        image = scene(41, (420, 640))
        for grade in GRADES:
            renderer = PreviewRenderer()
            pixels, *_ = renderer.render(image, (None, .65, .85, .4, grade, None), Optics(), Retouch(), (), None)
            drag = color_native.lut(renderer.base.image, build_cube(None, .65, .85, .4, grade), 'u16')
            self.assertIsNotNone(drag)
            self.assertLessEqual(codes_apart(drag, pixels), 1, f'GPU cube in use: {gpu_cube_in_use()}')


class DragFrames(CpuCube):
    """The drag frame is the settled frame: same input, same cube size, same arithmetic."""

    def settled(self, image, grade, optics=Optics()):
        renderer = PreviewRenderer()
        pixels, *_ = renderer.render(image, (None, .65, .85, .4, grade, None), optics, Retouch(), (), None)
        return renderer, pixels

    def test_base_frame_is_published_and_matched_by_identity(self):
        image = scene(6)
        renderer, _ = self.settled(image, GRADES[0])
        base = renderer.base
        self.assertIsInstance(base, BaseFrame)
        self.assertIs(base.image, image)                      # no retouch: the decoded frame itself
        self.assertTrue(base.matches(image, Retouch(), (), None, 0.))
        self.assertFalse(base.matches(image.copy(), Retouch(), (), None, 0.))
        self.assertFalse(base.matches(image, Retouch(smooth=.2), (), None, 0.))
        self.assertFalse(base.matches(image, Retouch(), (), None, .3))

    def test_colour_frame_equals_the_settled_frame(self):
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        image = scene(7, (420, 640))
        for grade in GRADES:
            renderer, pixels = self.settled(image, grade)
            cube = build_cube(None, .65, .85, .4, grade)
            qimage, _ = live_view.colour_frame(renderer.base.image, cube)
            got = np.frombuffer(qimage.constBits(), np.uint16).reshape(qimage.height(), qimage.bytesPerLine() // 2)
            got = got[:, :qimage.width() * 4].reshape(qimage.height(), qimage.width(), 4)
            np.testing.assert_array_equal(got[..., :3], pixels)
            # ... and so does the live histogram.
            np.testing.assert_array_equal(live_view.histogram_counts(renderer.base.image, cube), pixels[::4, ::4])

    def test_identity_cube_frame_is_the_untouched_image(self):
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        image = scene(8, (64, 96))
        cube = build_cube(None, .65, .85, .4, Color())
        self.assertTrue(live_view.is_identity(cube))
        qimage, _ = live_view.colour_frame(image, cube)
        got = np.frombuffer(qimage.constBits(), np.uint16).reshape(64, qimage.bytesPerLine() // 2)[:, :96 * 4]
        np.testing.assert_array_equal(got.reshape(64, 96, 4)[..., :3], image)

    def test_other_stages_use_the_base_at_full_size(self):
        image = scene(9, (700, 1040))
        optics = replace(Optics(), vignette=.4, texture=.3, clarity=.2)
        settled, pixels = self.settled(image, GRADES[0], optics)
        live = PreviewRenderer(live=True)
        frame, *_ = live.render(image, (None, .65, .85, .4, GRADES[0], None), optics, Retouch(), (), None,
                                base=settled.base)
        np.testing.assert_array_equal(frame, pixels)          # full size, settled cube: the settled pixels
        small, *_ = live.render(image, (None, .65, .85, .4, GRADES[0], None), optics, Retouch(), (), None,
                                base=settled.base, side=520)
        self.assertEqual(max(small.shape[:2]), 520)
        legacy, *_ = PreviewRenderer(live=True).render(image, (None, .65, .85, .4, GRADES[0], None), optics,
                                                       Retouch(), (), None)
        self.assertEqual(max(legacy.shape[:2]), 520)          # without a base: the 2.4.0 drag frame

    def test_colour_only_classification(self):
        self.assertTrue(live_view.colour_only(Optics(), None, False, False))
        self.assertTrue(live_view.colour_only(replace(Optics(), denoise=.5), None, False, False))  # part of the base
        for name in ('vignette', 'texture', 'clarity', 'dehaze', 'grain', 'glow', 'bloom'):
            self.assertFalse(live_view.colour_only(replace(Optics(), **{name: .2}), None, False, False), name)
        self.assertFalse(live_view.colour_only(Optics(), None, True, False))                       # content guard

    def test_kelvin_preview_at_full_size(self):
        image = scene(10, (347, 520))                          # already 520 px: quick_kelvin_preview keeps it
        matrix = kelvin_matrix(5200, 6500)
        self.assertIsNone(kelvin_matrix(5200, 5200))
        self.assertIsNone(live_view.KelvinPreview.between(5200, 5200))
        pre = live_view.KelvinPreview.between(5200, 6500)
        np.testing.assert_allclose(np.asarray(pre.matrix, np.float32), matrix)
        reference = quick_kelvin_preview(image, 5200, 6500).astype(np.int32)
        for enabled in (True, False):                          # native core and the NumPy stand-in
            color_native._reset(enabled)
            self.addCleanup(color_native._reset, True)
            got = pre.apply(image).astype(np.int32)
            self.assertEqual(got.shape, image.shape)
            self.assertLessEqual(np.abs(got - reference).max(), 16)     # 0.02 % of full scale
        color_native._reset(True)
        large = scene(14, (700, 1040))
        self.assertEqual(pre.apply(large).shape, large.shape)           # 2.4.0: reduced to 520 px

    def test_pace_steps_down_and_back(self):
        pace = live_view.Pace()
        self.assertIsNone(pace.side(1560, 'a'))
        pace.record(.30, 1.6e6)
        self.assertEqual(pace.side(1560, 'a'), 1170)
        pace.record(.20, .9e6)
        self.assertEqual(pace.side(1560, 'a'), 780)
        pace.record(.01, .4e6)
        self.assertEqual(pace.side(1560, 'a'), 1170)
        self.assertIsNone(pace.side(1560, 'b'))               # other stages: measured again from full size
        for _ in range(8):
            pace.record(.5, 1.6e6)
        self.assertGreaterEqual(pace.side(1560, 'b'), 520)


class Tiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_large_frame_tile_lands_on_device_pixels(self):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QImage, QPainter
        from tone_relay.widgets import DetailImage, view_tile, tile_pixels
        frame = scene(11, (1200, 1800))
        for dpr in (1., 2.):
            box = QRectF(17.3, 9.6, 450., 300.)               # fractional origin, as when centred
            visible = box
            spec = view_tile(frame.shape, box, visible, dpr)
            self.assertEqual(spec.grid, (round(450 * dpr), round(300 * dpr)))
            self.assertEqual(spec.rel, (0, 0, *spec.grid))
            self.assertEqual(spec.region, (0, 0, 1800, 1200))
            self.assertEqual(spec.size, spec.grid)
            detail = DetailImage(frame)
            self.assertFalse(detail.ready_for(box, visible, dpr))
            self.assertTrue(detail.prepare(box, visible, dpr))
            self.assertTrue(detail.ready_for(box, visible, dpr))
            self.assertFalse(detail.ready_for(QRectF(17.3, 9.6, 460., 306.67), visible, dpr))   # zoomed
            # Painted 1:1: the device pixels are the tile's pixels, not a resample of them.
            target = QImage(round(500 * dpr), round(330 * dpr), QImage.Format.Format_RGBX64)
            target.setDevicePixelRatio(dpr)
            target.fill(0)
            painter = QPainter(target)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            self.assertTrue(detail.draw(painter, box, visible, dpr))
            painter.end()
            got = np.frombuffer(target.constBits(), np.uint16).reshape(target.height(), target.bytesPerLine() // 2)
            got = got[:, :target.width() * 4].reshape(target.height(), target.width(), 4)
            x, y = round(17.3 * dpr), round(9.6 * dpr)
            expected = tile_pixels(frame, spec)
            np.testing.assert_array_equal(got[y:y + spec.size[1], x:x + spec.size[0], :3], expected)

    def test_zoomed_in_tile_keeps_frame_pixels_and_small_pans(self):
        from PySide6.QtCore import QRectF
        from tone_relay.widgets import DetailImage, view_tile
        frame = scene(12, (600, 900))
        box = QRectF(-400., -300., 1800., 1200.)              # 200 %
        visible = QRectF(0., 0., 500., 320.)
        spec = view_tile(frame.shape, box, visible, 1.)
        self.assertIsNone(spec.grid)
        self.assertEqual(spec.size, spec.region[2:])
        detail = DetailImage(frame)
        self.assertTrue(detail.prepare(box, visible, 1.))
        self.assertTrue(detail.ready_for(box.translated(-30, 20), visible, 1.))       # inside the 48 px margin
        self.assertFalse(detail.ready_for(box.translated(-400, 0), visible, 1.))
        tile = DetailImage.tile(detail.image, frame.shape, spec)
        self.assertTrue(tile.ready_for(box, visible, 1.))
        self.assertFalse(tile.prepare(box.translated(-400, 0), visible, 1.))          # a tile cannot re-cut itself


class Regions(CpuCube):
    """A zoomed-in drag frame is one region of the full-size frame and equals the settled full-size render there
    (to one 16-bit code: see the module text)."""
    MASKS = (LightMask('radial', (.3, .3), (.6, .7), exposure=.6, contrast=.3, saturation=.2, temperature=.3),
             LightMask('linear', (.1, .2), (.8, .9), exposure=-.4, highlights=.3, shadows=.2, tint=.2, inverted=True))
    EFFECTS = dict(texture=dict(texture=.6), soften=dict(texture=-.5), clarity=dict(clarity=.6),
                   dehaze=dict(dehaze=.5), vignette=dict(vignette=.6), grain=dict(grain=.6),
                   glow=dict(glow=.5, halation=.4), bloom=dict(bloom=.5), masks=dict(masks=MASKS),
                   together=dict(texture=.4, clarity=.4, dehaze=.3, vignette=.4, grain=.5, glow=.3, halation=.3,
                                 bloom=.3, masks=MASKS),
                   cube_only={})

    def test_region_equals_the_same_pixels_of_the_full_render(self):
        image = scene(21, (1100, 1650))
        h, w = image.shape[:2]
        cube = build_cube(None, .65, .85, .4, GRADES[0])
        regions = ((0, 0, 300, 200), (w - 333, h - 211, w, h), (417, 303, 1203, 801), (1, 7, w - 5, 90),
                   (1000, 0, 1032, h))
        for name, fields in self.EFFECTS.items():
            optics = replace(Optics(), **fields)
            full = render_color(image, cube, optics, use_gpu=False)
            for workers in (1, 2):
                for x0, y0, x1, y1 in regions:
                    with self.subTest(effect=name, region=(x0, y0, x1, y1), workers=workers):
                        part = render_color(image, cube, optics, use_gpu=False, region=(x0, y0, x1, y1),
                                            workers=workers, maps_source=resize_photo(image, 1100))
                        self.assertEqual(part.shape, (y1 - y0, x1 - x0, 3))
                        expected = full[y0:y1, x0:x1]
                        self.assertLessEqual(codes_apart(part, expected), 1,
                                             f'{int((part != expected).sum())} of {part.size} values differ')
        identity = build_cube(None, .65, .85, .4, Color())
        np.testing.assert_array_equal(render_color(image, identity, region=(5, 6, 70, 80)), image[6:80, 5:70])

    def test_region_refuses_whole_frame_stages(self):
        image = scene(22)
        cube = build_cube(None, .65, .85, .4, GRADES[0])
        with self.assertRaises(ValueError):
            render_color(image, cube, replace(Optics(), denoise=.4), use_gpu=False, region=(0, 0, 50, 50))
        with self.assertRaises(ValueError):
            render_color(image, cube, replace(Optics(), texture=.4), use_gpu=False, region=(0, 0, 500, 50))

    def test_drag_renderer_region_equals_the_settled_frame(self):
        image = scene(23, (900, 1350))
        optics = replace(Optics(), texture=.5, clarity=.3, vignette=.3, grain=.2, masks=self.MASKS)
        colour = (None, .65, .85, .4, GRADES[0], None)
        settled = PreviewRenderer(scopes=False)
        pixels, *_ = settled.render(image, colour, optics, Retouch(), (), None)
        live = PreviewRenderer(live=True)
        for x0, y0, x1, y1 in ((200, 100, 900, 640), (0, 0, 1350, 900), (1001, 333, 1350, 900)):
            frame, *_ = live.render(image, colour, optics, Retouch(), (), None, base=settled.base,
                                    region=(x0, y0, x1, y1), workers=2)
            expected = pixels[y0:y1, x0:x1]
            self.assertLessEqual(codes_apart(frame, expected), 1,
                                 f'{int((frame != expected).sum())} of {frame.size} values differ')
        self.assertIs(live.live_maps[0], settled.base.image)          # the effect-map source is kept for the drag

    def test_pace_keeps_region_frames_while_they_fit(self):
        pace = live_view.Pace()
        self.assertTrue(pace.fits(3_000_000, 'a'))                     # nothing measured yet
        self.assertFalse(pace.fits(13_000_000, 'a'))
        pace.side(1560, 'a')
        pace.record(.03, 1_000_000)                                    # 30 ms per megapixel
        self.assertTrue(pace.fits(3_000_000, 'a'))                     # 90 ms
        self.assertFalse(pace.fits(8_000_000, 'a'))                    # 240 ms: a softer frame instead
        self.assertTrue(pace.fits(8_000_000, 'b'))                     # other stages: measure again

    def test_channel_helpers_are_the_numpy_reductions(self):
        rng = np.random.default_rng(3)
        values = rng.standard_normal((64, 80, 3), dtype=np.float32)
        specials = np.array([np.nan, np.inf, -np.inf, 0., -0., 1.], np.float32)
        values[:6] = specials[rng.integers(0, 6, (6, 80, 3))]
        for a in (values, values.reshape(-1, 3), values.astype(np.float64)):
            self.assertEqual(channel_min(a).tobytes(), a.min(axis=-1).tobytes())
            self.assertEqual(channel_max(a).tobytes(), a.max(axis=-1).tobytes())


def same_picture(test, shown, dragged):
    """Screen grabs (8 bit) before and after the settled frame arrives. On the CPU cube they are the same bytes.
    With the GPU cube the frames are one 16-bit code apart at most, which can round a few values one 8-bit step
    apart."""
    if not gpu_cube_in_use():
        np.testing.assert_array_equal(shown, dragged)
        return
    test.assertLessEqual(codes_apart(shown, dragged), 1)
    test.assertLess(float((shown != dragged).mean()), .02)


class Editor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def wait(self, predicate, message, limit=90):
        from time import monotonic, sleep
        end = monotonic() + limit
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.003)
        raise AssertionError(message)

    def test_zoomed_in_effect_drag_shows_full_size_pixels(self):
        """100 % view, a spatial effect (texture): 2.4.0 showed a 520 px frame enlarged; now the visible region of
        the full-size frame, identical to the settled full-size render."""
        from PIL import Image
        from PySide6.QtCore import QSettings
        from PySide6.QtGui import QImage
        from tone_relay.desktop import MainWindow
        from tone_relay.widgets import Knob
        self.assertTrue(color_native.available(), color_native.status())
        with TemporaryDirectory() as folder:
            root = Path(folder)
            os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder
            photo = root / 'large.png'
            Image.fromarray((scene(31, (1700, 2550)) >> 8).astype(np.uint8)).save(photo)
            win = MainWindow(settings=QSettings(str(root / 'p.ini'), QSettings.Format.IniFormat), data_dir=folder)
            win._alert = lambda title, error: self.fail(f'{title}: {error}')
            win.show()
            win.resize(1500, 950)
            win.add_files([str(photo)])
            canvas = win.canvas

            def settled():
                done = (win.last_preview == win.preview_revision and win.preview_pixels is not None
                        and not win.preview_running and not win.live_running)
                if done and canvas.needs_detail():
                    done = win.detail_revision == win.preview_revision and win.detail_target is None
                return done
            self.wait(lambda: win.current is not None and settled(), 'first preview')
            win.modes.button(2).click()
            canvas.actual_size()
            self.wait(settled, 'full-size view')
            self.assertTrue(canvas.needs_detail())
            knob = next(k for k in win.findChildren(Knob) if k.name == '紋理' and k.isEnabled())
            slider = knob.slider
            slider.setSliderDown(True)
            for step in range(1, 7):
                slider.setValue(slider.value() + 6)
                revision = win.preview_revision
                self.wait(lambda: win.live_revision >= revision, f'drag frame {step}')
                tile = canvas.live_after
                self.assertIsNotNone(tile, 'the drag frame is a tile of the full-size frame')
                self.assertTrue(tile.ready_for(*canvas.view()))
                self.assertIsNone(tile.spec.grid)                       # the frame's own pixels, not a reduction
                self.assertEqual(tile.shape, (1700, 2550))
                self.assertGreaterEqual(tile.image.width(), canvas.width())

            def shot():
                image = canvas.grab().toImage().convertToFormat(QImage.Format.Format_RGB888)
                rows_ = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
                return rows_[:, :image.width() * 3].copy()
            for _ in range(20):
                self.app.processEvents()
            dragged = shot()
            slider.setSliderDown(False)
            self.wait(settled, 'settled after release')
            for _ in range(20):
                self.app.processEvents()
            self.assertIsNotNone(canvas.detail_after)
            self.assertTrue(canvas.detail_after.ready_for(*canvas.view()))
            same_picture(self, shot(), dragged)                         # the settled full-size frame
            win._undo()
            self.wait(settled, 'undo')
            win._save_catalog()
            self.wait(lambda: not win.pending_saves and not win.jobs, 'saves')
            win.close()
            self.wait(lambda: not win.isVisible(), 'close')

    def test_drag_keeps_size_resolution_and_matches_release(self):
        from PIL import Image
        from PySide6.QtCore import QSettings
        from PySide6.QtGui import QImage
        from tone_relay.desktop import MainWindow
        from tone_relay.widgets import Knob
        self.assertTrue(color_native.available(), color_native.status())
        with TemporaryDirectory() as folder:
            root = Path(folder)
            os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder
            photo = root / 'photo.png'
            Image.fromarray((scene(13, (800, 1200)) >> 8).astype(np.uint8)).save(photo)
            win = MainWindow(settings=QSettings(str(root / 'p.ini'), QSettings.Format.IniFormat), data_dir=folder)
            win._alert = lambda title, error: self.fail(f'{title}: {error}')
            win.show()
            win.resize(1500, 950)
            win.add_files([str(photo)])
            settled = lambda: (win.last_preview == win.preview_revision and win.preview_pixels is not None
                               and not win.preview_running and not win.live_running)
            self.wait(lambda: win.current is not None and settled(), 'first preview')
            win.modes.button(2).click()
            self.wait(settled, 'effect view')
            canvas = win.canvas
            size = canvas.size()
            row = win.preview_activity.height()
            knob = next(k for k in win.findChildren(Knob) if k.name == '曝光度' and k.isEnabled())
            slider = knob.slider
            history = len(win.undo_history)
            sizes, rows, frames = set(), set(), []
            slider.setSliderDown(True)
            for step in range(1, 13):
                slider.setValue(slider.value() + 3)
                revision = win.preview_revision
                self.wait(lambda: win.live_revision >= revision, f'drag frame {step}')
                tile = canvas.live_after
                self.assertIsNotNone(tile, 'the drag frame is a device-pixel tile')
                self.assertTrue(tile.ready_for(*canvas.view()))
                frames.append((tile.image.width(), tile.image.height()))
                sizes.add((canvas.width(), canvas.height()))
                rows.add((win.preview_activity.isVisible(), win.preview_activity.height()))
            # Every drag frame has one pixel per screen pixel of the photo (2.4.0: a 520 px frame, enlarged).
            box, _, dpr = canvas.view()
            self.assertEqual(set(frames), {(round(box.width() * dpr), round(box.height() * dpr))})
            self.assertLess(frames[0][0], win.preview_pixels.shape[1])       # the preview is larger than the view

            def shot():
                image = canvas.grab().toImage().convertToFormat(QImage.Format.Format_RGB888)
                rows_ = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
                return rows_[:, :image.width() * 3].copy()
            for _ in range(20):
                self.app.processEvents()
            dragged = shot()
            slider.setSliderDown(False)
            self.wait(settled, 'settled after release')
            for _ in range(20):
                self.app.processEvents()
            sizes.add((canvas.width(), canvas.height()))
            rows.add((win.preview_activity.isVisible(), win.preview_activity.height()))
            # The photo never changes size (2.4.0: the progress row grew 8 px during a render) ...
            self.assertEqual(sizes, {(size.width(), size.height())})
            self.assertEqual({h for _, h in rows}, {row})
            # ... and nothing on screen changes when the settled render arrives.
            same_picture(self, shot(), dragged)
            # The settled preview itself (shown after the next view change) is the same pixels: both are coloured
            # at preview size and averaged to device pixels by widgets.reduced_image.
            canvas.live_after = None
            canvas.repaint()
            same_picture(self, shot(), dragged)
            self.assertEqual(len(win.undo_history), history + 1)       # one undo step for the whole drag
            win._undo()
            self.wait(settled, 'undo')
            win._save_catalog()
            self.wait(lambda: not win.pending_saves and not getattr(win, 'jobs', None), 'catalog saved')
            win.close()
            self.wait(lambda: not win.isVisible(), 'window closed')


if __name__ == '__main__':
    unittest.main()
