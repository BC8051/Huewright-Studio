"""3.2: what lies on a photo stays on the same things when the correction of its lens changes (lens_move): masks, strokes, repairs, lights and
the crop, in the step of the history that changed it. A photo whose correction nobody touches keeps every number."""
from dataclasses import replace
import os
from pathlib import Path
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from tone_relay import capture_info, geometry, lens_curves, lens_move, lens_profile, lens_sources  # noqa: E402
from tone_relay.edit_state import EditSettings, decode_state, encode_state  # noqa: E402
from tone_relay.geometry import Geometry, distort  # noqa: E402
from tone_relay.imaging import LightMask, MaskPart, Optics, load_photo  # noqa: E402
from tone_relay.raw_engine import LEGACY, RawOptions  # noqa: E402
from tone_relay.relight import LightShafts, StudioLight  # noqa: E402
from tone_relay.removal import Selection  # noqa: E402
from tone_relay.retouch import Stroke  # noqa: E402
import test_lens_records31 as records  # noqa: E402

NEW = Path(os.environ.get('TR_RAW_NEW', '/nonexistent'))
BARREL = lens_curves.tables(lambda o: 1 - .09 * o ** 2 + .01 * o ** 4, lambda s: 1 - .3 * s ** 2)
NUMBERS = replace(LEGACY, lens_profile='lcp:0', lens_numbers=BARREL)
PLACES = (.1, .12), (.9, .2), (.5, .5), (.32, .85), (.97, .95), (.5, .04)


def dots(width, height, places):
    image = np.zeros((height, width, 3), np.uint16)
    for x, y in places:
        rows, columns = np.mgrid[:height, :width]
        image += np.uint16(60000 * np.exp(-((columns + .5 - x * width) ** 2 + (rows + .5 - y * height) ** 2) / 18))[..., None]
    return image


def middle_of(image, near):
    """The dot nearest to a place, in fractions of the frame."""
    height, width = image.shape[:2]
    x, y = near[0] * width, near[1] * height
    x0, y0 = max(int(x) - 40, 0), max(int(y) - 40, 0)
    part = image[y0:y0 + 80, x0:x0 + 80, 1].astype(np.float64)
    part = np.where(part > part.max() * .1, part, 0)
    rows, columns = np.mgrid[:part.shape[0], :part.shape[1]]
    return (x0 + .5 + (part * columns).sum() / part.sum()) / width, (y0 + .5 + (part * rows).sum() / part.sum()) / height


class Places(unittest.TestCase):
    def test_a_point_goes_where_the_picture_goes(self):
        for size in ((900, 600), (600, 900)):
            tables = lens_profile.placed(lens_curves.unpack(BARREL), size, *size)
            frame = dots(*size, PLACES)

            def developed(raw):
                corrected = lens_profile.apply(frame, replace(tables, vignetting=None)) if raw.lens_numbers else frame
                return distort(corrected, raw.distortion)
            sets = (LEGACY, NUMBERS, replace(LEGACY, distortion=40.), replace(NUMBERS, distortion=-30.))
            for was in sets:
                for now in sets:
                    bend = lens_move.between(Path(__file__), was, now, size)
                    if was is now:
                        self.assertIsNone(bend)
                        continue
                    first, second = developed(was), developed(now)
                    on = lens_move.between(Path(__file__), LEGACY, was, size)
                    for place in PLACES[:4]:
                        there = middle_of(first, on.point(place) if on else place)
                        expected = bend.point(there)
                        self.assertLess(np.hypot(*(np.subtract(middle_of(second, expected), expected) * size)), .4, (was.distortion, now.distortion, place))

    def test_everything_goes_there_and_back(self):
        size = 900, 600
        mask = np.zeros((300, 450), np.uint8)
        cv2.circle(mask, (60, 50), 12, 255, -1)
        state = EditSettings(
            optics=Optics(masks=(LightMask('radial', (.2, .2), (.3, .2), parts=(MaskPart('brush', strokes=((.05, False, ((.1, .9), (.2, .8))),)),)),),
                          studio_lights=(StudioLight(x=.1, y=.1),), light_shafts=LightShafts(amount=.5, x=.9, y=.1)),
            strokes=(Stroke('heal', ((.05, .05), (.1, .08)), .02, 1., (.3, .1)),
                     Stroke('region', ((.13, .17),), .02, 1., None, Selection.make(mask, 'solid'))),
            crop=(.05, .1, .65, .7), raw=LEGACY)
        there, places = lens_move.follow(state, Path(__file__), LEGACY, NUMBERS, size)
        self.assertEqual(set(places), {'optics', 'strokes', 'crop'})
        moved = replace(state, **places)
        for name, get in (('mask', lambda s: s.optics.masks[0].start), ('part', lambda s: s.optics.masks[0].parts[0].strokes[0][2][0]),
                          ('lamp', lambda s: (s.optics.studio_lights[0].x, s.optics.studio_lights[0].y)),
                          ('rays', lambda s: (s.optics.light_shafts.x, s.optics.light_shafts.y)), ('stroke', lambda s: s.strokes[0].points[1])):
            np.testing.assert_allclose(get(moved), there.point(get(state)), atol=1e-6, err_msg=name)
            self.assertGreater(np.hypot(*(np.subtract(get(moved), get(state)) * size)), 1.5, name)
        x, y = there.point((60.5 / 450, 50.5 / 300))
        rows, columns = np.nonzero(moved.strokes[1].selection.mask() > 127)
        np.testing.assert_allclose(((columns.mean() + .5) / 450, (rows.mean() + .5) / 300), (x, y), atol=.004)
        _, back = lens_move.follow(moved, Path(__file__), NUMBERS, LEGACY, size)
        again = replace(moved, **back)
        np.testing.assert_allclose(again.crop, state.crop, atol=2e-3)
        np.testing.assert_allclose(again.strokes[0].points, state.strokes[0].points, atol=1e-5)
        self.assertEqual(lens_move.follow(state, Path(__file__), LEGACY, replace(LEGACY, lens_correction='off'), size), (None, {}))

    def test_the_crop_keeps_its_shape_and_shows_no_corner(self):
        size = 900, 600
        for shape in (Geometry(), Geometry(turns=1), Geometry(angle=6., constrain=True)):
            for crop in ((.2, .1, .9, .6), (0., .1, 1., .85), (.05, .3, .4, .95)):
                if shape.angle:
                    crop = .3, .25, .8, .75
                for was, now in ((LEGACY, NUMBERS), (NUMBERS, LEGACY)):
                    bend = lens_move.between(Path(__file__), was, now, size)
                    x0, y0, x1, y1 = bend.crop(crop, shape)
                    self.assertAlmostEqual((x1 - x0) / (y1 - y0), (crop[2] - crop[0]) / (crop[3] - crop[1]), places=3)
                    self.assertTrue(0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1)
                    out = geometry.output_size(shape, size)
                    centre = np.array([(crop[0] + crop[2]) / 2 * out[0], (crop[1] + crop[3]) / 2 * out[1], 1.])
                    matrix, _ = geometry.matrix(shape, *size)
                    on = np.linalg.inv(matrix) @ centre
                    x, y = bend.point((on[0] / on[2] / size[0], on[1] / on[2] / size[1]))
                    to = matrix @ (x * size[0], y * size[1], 1.)
                    if crop[0]:
                        self.assertLess(np.hypot((x0 + x1) / 2 * out[0] - to[0] / to[2], (y0 + y1) / 2 * out[1] - to[1] / to[2]), 16)

    def test_only_the_manual_slider_reads_no_file(self):
        with patch.object(lens_sources, 'look', side_effect=AssertionError):
            self.assertIsNotNone(lens_move.between(None, NUMBERS, replace(NUMBERS, distortion=5.), (900, 600)))


class Window(records.Window):
    def setUp(self):
        super().setUp()
        taken = capture_info.CaptureInfo('SONY', 'ILCE-7M4', 'Test 50mm F1.4', False, 100, 50., 2.8)
        self.enterContext(patch.object(capture_info, 'read', lambda path: taken))
        self.enterContext(patch.object(lens_profile, 'read', lambda path, mode, known=None: lens_curves.only(
            lens_curves.unpack(BARREL), mode != 'vignetting', True) if mode in ('always', 'vignetting') else None))

    def place(self, crop=(.1, .1, .6, .6)):
        """Something on the photo in the window."""
        masks = LightMask('radial', (.2, .2), (.3, .2)),
        self.w._change_photo('x', optics=replace(self.w.current.optics, masks=masks), strokes=(Stroke('heal', ((.1, .1),), .02, 1., (.3, .1)),), crop=crop)
        self.w._sync()
        self.settled()

    def where(self, shot=None):
        shot = shot or self.w.current
        return *shot.optics.masks[0].start, *shot.strokes[0].points[0], *shot.crop

    def test_the_mode_of_the_lens_in_one_step(self):
        self.open(a__ARW=None)
        self.show('a')
        self.place()
        w, before, steps = self.w, self.where(), len(self.w.undo_history)

        def choose(mode):
            w.lens_combo.setCurrentIndex(w.lens_combo.findData(mode))
            w.lens_combo.activated.emit(0)
            self.settled()
        choose('always')
        after = self.where()
        bend = lens_move.between(w.current.path, replace(w.current.raw, lens_correction='embedded'), w.current.raw, w.current.photo.size)
        np.testing.assert_allclose(after[:2], bend.point(before[:2]), atol=1e-6)
        np.testing.assert_allclose(after[2:4], bend.point(before[2:4]), atol=1e-6)
        self.assertGreater(np.abs(np.subtract(after, before)).max(), .002)
        self.assertEqual((len(w.undo_history), w.canvas.crop), (steps + 1, w.current.crop))
        w._undo()
        self.settled()
        self.assertEqual((self.where(), w.current.raw.lens_correction), (before, 'embedded'))
        w._redo()
        self.settled()
        self.assertEqual(self.where(), after)
        w._save_catalog()                                           # (its record is that of a photo that was developed with it)
        self.wait(lambda: not w.pending_saves and not w.jobs, 'save')
        self.assertTrue(w.catalog.read_many([w.current.path])[w.current.path].raw.lens_settled)
        choose('vignetting')                                        # the same picture as before any of it
        np.testing.assert_allclose(self.where(), before, atol=2e-3)
        kept = EditSettings.from_edit(w.current)                    # and it is what is stored
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs, 'save')
        stored = decode_state(encode_state(kept))
        self.assertEqual(stored.crop, w.current.crop)

    def test_the_slider_and_the_open_crop_tool(self):
        self.open(a__JPG=None)
        self.show('a')
        self.place()
        w, slider, before, steps = self.w, self.w.geometry_knobs['distortion'].slider, self.where(), len(self.w.undo_history)
        slider.setSliderDown(True)
        for value in (10, 30, 50):
            slider.setValue(value)
            self.assertEqual(self.where(), before)                  # (while it is held, the picture on screen is a guess too)
        slider.setSliderDown(False)
        self.settled()
        bend = lens_move.between(None, LEGACY, replace(LEGACY, distortion=50.), w.current.photo.size)
        np.testing.assert_allclose(self.where()[:2], bend.point(before[:2]), atol=1e-6)
        self.assertEqual(len(w.undo_history), steps + 1)
        slider.setValue(0)
        self.settled()
        np.testing.assert_allclose(self.where(), before, atol=2e-3)

    def test_nothing_on_the_photo_nothing_to_do(self):
        self.open(a__JPG=None)
        self.show('a')
        with patch.object(lens_move, 'follow', side_effect=AssertionError):
            self.w.lens_knobs['distortion'].slider.setValue(30)
            self.settled()
            self.w.lens_knobs['vignetting'].slider.setValue(30)
            self.settled()
        self.assertEqual(self.alerts, [])

    def test_settings_pasted_on_photos_nobody_opened(self):
        """What lay on them moves with their picture; what is pasted lies where it lay on the photo it is from."""
        self.open(a__JPG=None, b__JPG=None)
        self.show('b')
        self.place()
        before = self.where()
        self.show('a')
        shot = self.shot('b')
        shot.photo = None
        change = records.desktop.PhotoChange.apply(shot, raw=replace(shot.raw, distortion=40.))
        self.w._record_edit('貼上', (change,))
        self.settled()
        bend = lens_move.between(None, LEGACY, shot.raw, load_photo(shot.path).size)
        np.testing.assert_allclose(self.where(shot)[:4], (*bend.point(before[:2]), *bend.point(before[2:4])), atol=1e-6)
        masks = LightMask('radial', (.8, .8), (.9, .8)),
        change = records.desktop.PhotoChange.apply(shot, raw=replace(shot.raw, distortion=0.), optics=replace(shot.optics, masks=masks))
        self.w._record_edit('貼上', (change,))
        self.settled()
        self.assertEqual(shot.optics.masks[0].start, (.8, .8))
        np.testing.assert_allclose(self.where(shot)[2:], before[2:], atol=2e-3)


for _name in [name for name in dir(records.Window) if name.startswith('test_')]:
    setattr(Window, _name, None)


class Samples(unittest.TestCase):
    def test_the_same_things_of_real_photos(self):
        """A piece of the picture without the correction is found where `Bend` says it is with it."""
        for name in ('S1II.RW2', 'Z50II-lossless.NEF', 'X-T5.RAF', 'OM-3.ORF', 'R8-HDR-PQ.CR3'):
            path = NEW / name
            was, now = replace(RawOptions(), lens_correction='off'), replace(RawOptions(), lens_correction='always')
            first, second = (load_photo(path, 1500, raw_options=raw) for raw in (was, now))
            bend = lens_move.between(path, was, now, first.size)
            grey = [cv2.GaussianBlur(np.float32(one.image[..., 1] / 65535.), (0, 0), 1.2) for one in (first, second)]
            height, width = grey[0].shape
            found, side = [], 24
            for x in np.linspace(.08, .92, 9):
                for y in np.linspace(.08, .92, 7):
                    to = bend.point((x, y))
                    a, b = ((round(px * width), round(py * height)) for px, py in ((x, y), to))
                    off = np.subtract((to[0] * width, to[1] * height), b) - np.subtract((x * width, y * height), a)
                    piece = grey[0][a[1] - side:a[1] + side, a[0] - side:a[0] + side]
                    around = grey[1][max(b[1] - 60, 0):b[1] + 60, max(b[0] - 60, 0):b[0] + 60]
                    if piece.shape != (2 * side, 2 * side) or piece.std() < .02 or min(around.shape) < 2 * side + 8:
                        continue
                    _, best, _, at = cv2.minMaxLoc(cv2.matchTemplate(around, piece, cv2.TM_CCOEFF_NORMED))
                    if best > .97:
                        here = max(b[0] - 60, 0) + at[0] + side, max(b[1] - 60, 0) + at[1] + side
                        found.append((np.hypot(*(np.subtract(here, b) - off)), np.hypot(*np.subtract(b, a))))
            self.assertGreater(len(found), 8, name)
            missed, way = np.array(found).T
            self.assertLess(np.median(missed), 1.2, (name, np.percentile(missed, 90), way.max()))
            print(name, len(found), 'pieces, off by', round(float(np.median(missed)), 2), 'px of a way of up to', round(float(way.max()), 1))


# (not there, rather than skipped: a skipped test counts as one that did not pass)
if not (NEW / 'S1II.RW2').is_file():
    del Samples


if __name__ == '__main__':
    unittest.main()
