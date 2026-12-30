"""3.2 (1-5): with several masks the window stood still at every press of B, for 160 to 280 ms on the owner's photo.

One press worked the coverage of the chosen mask out seven times, six of them for the same mask: `_sync`, `_open_fine` and
the new mask ask for the overlay each for itself (`_refresh_grade_overlay`). The last two overlays are kept now. What is
shown must be, pixel for pixel, what a fresh calculation gives, after every step that can change it. The time itself is
measured by benchmarks/masks32/mask_key.py; here the work is counted."""
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtGui import QImage, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import desktop  # noqa: E402
from tone_relay.color import PointColor, as_float, point_color_mask, rgb_to_lab  # noqa: E402
from tone_relay.imaging import LightMask, MaskPart, resize_photo  # noqa: E402

STROKES = ((.05, False, ((.2, .3), (.6, .5))), (.03, True, ((.4, .4), (.5, .45))))
MASKS = (LightMask('linear', (.2, .2), (.7, .6), feather=.4),
         LightMask('radial', (.5, .5), (.8, .7), inverted=True, parts=(MaskPart('linear', 'subtract', (.1, .1), (.6, .7)),)),
         LightMask('brush', (0., 0.), (1., 1.), strokes=STROKES, feather=.5),
         LightMask('sky', (.5, .5), (.75, .5), feather=.3, parts=(MaskPart('subject', 'intersect', feather=.2),)),
         LightMask('linear', (.8, .1), (.3, .9), operation='subtract', operand='subject'))


def fresh(w):
    """The overlay as 3.1.0 worked it out, every time anew."""
    image = w.current.photo.image
    h, w_ = image.shape[:2]
    tab, opacity = w.fine_tabs.currentIndex(), None
    if (tab == 2 and w.color_tools.currentIndex() == 3 and w.show_point_range.isChecked()
            and (point := w._active_point_color()) is not None):
        opacity = cv2.resize(point_color_mask(rgb_to_lab(as_float(resize_photo(image, 750))), point), (w_, h))
    if tab == 4 and (mask := w._active_light_mask()) is not None:
        matte = w.display_ai_mattes.get(mask.kind)
        if w.show_light_range.isChecked() and (matte is not None or not mask.is_ai):
            primary, secondary = mask.matte_inputs(w.display_ai_mattes)
            opacity = mask.coverage((h, w_), matte=primary, operand=secondary)
    warning = w.clipping_toggle.isChecked() and w.preview_pixels is not None
    if opacity is None and not warning:
        return QImage()
    rgba = np.zeros((h, w_, 4), np.uint8)
    if opacity is not None:
        rgba[..., :3] = (52, 211, 178)
        rgba[..., 3] = (np.clip(opacity, 0, 1) * 130).astype(np.uint8)
    if warning:
        rgba[np.all(w.preview_pixels == 0, axis=2)] = (71, 113, 255, 195)
        rgba[np.any(w.preview_pixels == 65535, axis=2)] = (255, 64, 65, 190)
    return QPixmap.fromImage(QImage(rgba.data, w_, h, rgba.strides[0], QImage.Format.Format_RGBA8888).copy()).toImage()


class MaskKey(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.app.setQuitOnLastWindowClosed(False)
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        rng = np.random.default_rng(4)
        for name in 'ab':
            pixels = cv2.resize(rng.integers(0, 255, (12, 16, 3), dtype=np.uint8), (480, 360), interpolation=cv2.INTER_LINEAR)
            pixels[:40], pixels[-40:] = 0, 255
            Image.fromarray(pixels).save(root / f'{name}.png')
        self.w = desktop.MainWindow(settings=QSettings(str(root / 'p.ini'), QSettings.Format.IniFormat), data_dir=root / 'data')
        self.w._alert = lambda *said: self.fail(said)
        self.addCleanup(self.close)
        self.w.show()
        self.w.add_files([str(root / 'a.png'), str(root / 'b.png')])
        self.settle()
        h, w = self.w.current.photo.image.shape[:2]
        y, x = np.mgrid[:h // 2, :w // 2].astype(np.float32)
        self.mattes = {'sky': np.clip(1.2 - y / 90, 0, 1), 'subject': np.clip(1.5 - np.hypot(x - 120, y - 90) / 60, 0, 1)}

    def close(self):
        self.w.close()
        end = monotonic() + 60
        while not self.w.closed and monotonic() < end:
            self.app.processEvents()
            sleep(.003)
        self.w.deleteLater()

    def settle(self):
        w, end = self.w, monotonic() + 90
        while monotonic() < end:
            self.app.processEvents()
            if (w.current is not None and w.current.photo is not None and w.preview_pixels is not None and not w.preview_running
                    and w.last_preview == w.preview_revision):
                return
            sleep(.003)
        self.fail('preview')

    def masks(self, *masks, row=0):
        w = self.w
        w._open_fine('mask')
        w._change_photo('masks', optics=replace(w.current.optics, masks=masks))
        w.display_ai_mattes = dict(self.mattes)         # (no model is needed: what a preview would have found)
        w._sync_light_masks(row)
        w.show_light_range.setChecked(True)

    def same(self, step):
        wanted, shown = fresh(self.w), self.w.canvas.grade_overlay.toImage()
        self.assertEqual(shown.isNull(), wanted.isNull(), step)
        self.assertTrue(shown == wanted, step)
        return not wanted.isNull()

    def test_one_press_works_it_out_once(self):
        w = self.w
        self.masks(*MASKS)
        full, plain = [], LightMask.coverage

        def counted(mask, shape, *arguments, **named):
            if tuple(shape) == w.current.photo.image.shape[:2]:
                full.append(mask.kind)
            return plain(mask, shape, *arguments, **named)
        for row, mask in enumerate(MASKS):
            if mask.kind == 'brush':
                continue
            w.light_picker.setCurrentRow(row)
            self.same(row)
            with self.subTest(mask.kind), patch.object(LightMask, 'coverage', counted):
                full.clear()
                w._mask_brush()                         # a new one: only that is worked out
                self.assertEqual(full, ['brush'])
                self.assertTrue(self.same('new'))
                self.assertEqual((w.light_picker.currentRow(), w.light_picker.count(), w.canvas.brush),
                                 (len(MASKS), len(MASKS) + 1, 'light'))
                full.clear()
                w._mask_brush()                         # taken up again: nothing
                self.assertEqual(full, [])
                self.assertTrue(self.same('again'))
            w._undo()
            w.display_ai_mattes = dict(self.mattes)
            w._sync_light_masks(row)

    def test_every_step_shows_what_a_fresh_one_would(self):
        w = self.w
        self.masks(*MASKS)
        shown = 0
        for step, act in (
                *((f'mask {row}', lambda row=row: w.light_picker.setCurrentRow(row)) for row in (0, 1, 2, 3, 4, 3, 0)),
                ('undo', w._undo), ('redo', w._redo),
                ('feather', lambda: w.light_feather.slider.setValue(77)),
                ('exposure', lambda: w.light_exposure.slider.setValue(30)),
                ('invert', lambda: w.invert_light.click()),
                ('a component', lambda: w._add_light_part('subtract', 'brush')),
                ('a stroke', lambda: w._light_stroke([(.3, .3), (.5, .6)], True)),
                ('component away', w._remove_light_part),
                ('B', w._mask_brush), ('stroke', lambda: w._light_stroke([(.2, .2), (.8, .3)], True)),
                ('another stroke', lambda: w._light_stroke([(.2, .7), (.8, .8)], True)),
                ('undo stroke', w._undo), ('redo stroke', w._redo),
                ('delete', w._remove_light_mask), ('undo delete', w._undo),
                ('hidden', lambda: w.show_light_range.setChecked(False)),
                ('shown', lambda: w.show_light_range.setChecked(True)),
                ('clipping', lambda: w.clipping_toggle.setChecked(True)),
                ('mask 1 with clipping', lambda: w.light_picker.setCurrentRow(1)),
                ('a preview with clipping', self.settle), ('no clipping', lambda: w.clipping_toggle.setChecked(False)),
                ('another photo', lambda: (w.list.setCurrentRow(1), self.settle())),
                ('back', lambda: (w.list.setCurrentRow(0), self.settle())),
                ('another page', lambda: w._change_page(2)), ('this page', lambda: w._change_page(1)),
                ('the selections are found anew', lambda: (w.light_picker.setCurrentRow(3), setattr(
                    w, 'display_ai_mattes', {kind: matte[::-1].copy() for kind, matte in self.mattes.items()}), w._refresh_grade_overlay())),
                ('not found', lambda: (setattr(w, 'display_ai_mattes', {}), w._refresh_grade_overlay()))):
            act()
            if step == 'another page':
                self.assertTrue(w.canvas.grade_overlay.isNull())
                continue
            shown += self.same(step)
        self.assertGreater(shown, 25)

    def test_a_colour_range_too(self):
        w = self.w
        w._open_fine('mixer')
        w.mixer_mode.group.button(3).click() if w.color_tools.currentIndex() != 3 else None
        points = tuple(PointColor.sample(np.array(colour, np.float32)) for colour in ((.8, .3, .2), (.2, .5, .7)))
        w._change_photo('points', grade=replace(w.current.grade, points=points))
        w._sync_points(0)
        w.show_point_range.setChecked(True)
        if not self.same('first'):
            self.skipTest('the colour range is shown elsewhere')
        w._sync_points(1)
        self.assertTrue(self.same('second'))
        w._point_adjusted(w.point_knobs[next(iter(w.point_knobs))])
        self.settle()
        w._sync_points(0)
        self.assertTrue(self.same('first again'))

    def test_what_is_kept_goes_with_the_page(self):
        w = self.w
        self.masks(*MASKS)
        self.assertTrue(0 < len(w.grade_tints) <= 2)
        w._change_page(2)
        self.assertEqual(w.grade_tints, [])


if __name__ == '__main__':
    unittest.main()
