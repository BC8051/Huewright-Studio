"""Content-preserving soft style suggestion (P2 content guard), optional and off by default."""
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock
import zlib

import numpy as np
from PIL import Image

from tone_relay import content_guard as C
from tone_relay.batch import BatchPhoto, BatchReference, process_batch
from tone_relay.color import Color, Match, as_float, build_cube, fit_match, rgb_to_lab
from tone_relay.lut_input import CubeLook
from tone_relay.edit_state import EditSettings, decode_state, encode_state
from tone_relay.exports import Formats
from tone_relay.imaging import Optics, load_photo, render_color
from tone_relay.retouch import Retouch

ASSETS = Path(__file__).resolve().parents[1] / 'tone_relay' / 'assets'


def scene(seed, shape=(240, 320)):
    rng = np.random.default_rng(seed)
    h, w = shape
    yy, xx = np.mgrid[:h, :w] / max(h, w)
    base = np.stack([.25 + .5 * xx, .3 + .3 * yy, .6 - .3 * xx], -1)
    base[60:180, 80:200] = [.85, .18, .1]                              # a saturated block
    base[:40] = [.55, .55, .56]                                        # a neutral band
    base[-40:] = [.06, .05, .07]                                       # a dark band
    return np.rint(np.clip(base, 0, 1) * 65535).astype(np.uint16)


SOURCE = scene(1)
REFERENCE = np.rint(np.clip(as_float(scene(2)) ** .8 * [1.1, .95, .8], 0, 1) * 65535).astype(np.uint16)
MATCH = fit_match(SOURCE, REFERENCE, 'scene')
GRADE = Color(warmth=.2, exposure=.1)


_AXIS = np.linspace(0, 1, 33, dtype=np.float32)
_GRID = np.stack(np.meshgrid(_AXIS, _AXIS, _AXIS, indexing='ij'), -1)
# A reference look with a clear cast everywhere (Scene 2.2 deliberately moves neutrals very little).
CAST = Match(lut=CubeLook('cast', np.clip(_GRID * [1.08, .97, .82] + [.0, .02, .06], 0, 1).astype(np.float32),
                          np.zeros(3, np.float32), np.ones(3, np.float32)))


def cubes(match=CAST):
    full = build_cube(match, 1., 1., 0., GRADE)
    base = build_cube(None, 1., 1., 0., GRADE, size=len(full))
    return full, base


class GuardRecordTests(unittest.TestCase):
    def test_defaults_are_the_frozen_p2_candidate(self):
        g = C.ContentGuard()
        self.assertEqual((g.strength, g.person, g.hair, g.clothes, g.sky, g.vegetation),
                         (.75, .9, .5, .5, .5, .4))
        self.assertAlmostEqual(g.person * C.BODY_SKIN_RATIO, .8)
        self.assertEqual((g.neutral, g.dark, g.saturated), (0., 0., 0.))

    def test_round_trip_and_old_catalogs(self):
        guard = C.ContentGuard(strength=.5, neutral=.3)
        state = EditSettings(match=MATCH, match_guard=guard)
        self.assertEqual(decode_state(encode_state(state)).match_guard, guard)
        payload = json.loads(zlib.decompress(encode_state(EditSettings())))
        self.assertIsNone(payload['settings']['match_guard'])
        del payload['settings']['match_guard']
        self.assertIsNone(decode_state(zlib.compress(json.dumps(payload).encode())).match_guard)

    def test_bad_records_turn_the_mode_off(self):
        payload = json.loads(zlib.decompress(encode_state(EditSettings(match=MATCH, match_guard=C.ContentGuard()))))
        for bad in ({'schema': 'x'}, {**payload['settings']['match_guard'], 'sky': 3},
                    {**payload['settings']['match_guard'], 'hair': True}, 'text'):
            with self.subTest(bad):
                payload['settings']['match_guard'] = bad
                decoded = decode_state(zlib.compress(json.dumps(payload).encode()))
                self.assertIsNone(decoded.match_guard)
                self.assertIsNotNone(decoded.match)

    def test_settings_are_validated(self):
        with self.assertRaises(ValueError):
            C.ContentGuard(strength=1.2)


class GuardRenderTests(unittest.TestCase):
    def test_without_a_plan_render_is_unchanged(self):
        full, _ = cubes()
        np.testing.assert_array_equal(render_color(SOURCE, full, use_gpu=False),
                                      render_color(SOURCE, full, use_gpu=False, guard=None))

    def test_full_strength_and_no_protection_is_the_plain_match(self):
        full, base = cubes()
        guard = C.ContentGuard(strength=1., protection=0.)
        plan = C.GuardPlan(guard, base, None)
        np.testing.assert_array_equal(render_color(SOURCE, full, use_gpu=False, guard=plan),
                                      render_color(SOURCE, full, use_gpu=False))

    def test_zero_strength_keeps_the_users_grade_without_the_match(self):
        full, base = cubes()
        plan = C.GuardPlan(C.ContentGuard(strength=0., protection=0.), base, None)
        out = render_color(SOURCE, full, use_gpu=False, guard=plan)
        np.testing.assert_allclose(as_float(out), as_float(render_color(SOURCE, base, use_gpu=False)), atol=2 / 65535)

    def test_protection_withdraws_only_the_match_chroma(self):
        full, base = cubes()
        ones = Image.fromarray(np.ones(SOURCE.shape[:2], np.float32), 'F')
        plan = C.GuardPlan(C.ContentGuard(strength=1.), base, ones)
        out = rgb_to_lab(as_float(render_color(SOURCE, full, use_gpu=False, guard=plan)))
        looked = rgb_to_lab(as_float(render_color(SOURCE, full, use_gpu=False)))
        graded = rgb_to_lab(as_float(render_color(SOURCE, base, use_gpu=False)))
        inside = (looked[..., 0] > .05) & (looked[..., 0] < .95)
        self.assertLess(np.abs(out[..., 1:] - graded[..., 1:])[inside].max(), .004)   # user's grade kept
        self.assertLess(np.abs(out[..., 0] - looked[..., 0])[inside].max(), .004)    # match lightness kept
        self.assertGreater(np.abs(looked[..., 1:] - graded[..., 1:])[inside].mean(), .002)

    def test_colour_class_weights_select_their_pixels(self):
        x = as_float(SOURCE)
        for name, rows, others in (('neutral', slice(0, 40), slice(60, 180)), ('dark', slice(-40, None), slice(0, 40)),
                                   ('saturated', slice(60, 180), slice(0, 40))):
            with self.subTest(name):
                w = C.colour_weight(x, C.ContentGuard(**{name: 1.}))
                block = w[rows, 80:200] if name == 'saturated' else w[rows]
                self.assertGreater(float(block.mean()), .95)
                self.assertLess(float(w[others, 80:200].mean()), .05)

    def test_colour_classes_withdraw_the_match_chroma(self):
        full, base = cubes()
        looked = as_float(render_color(SOURCE, full, use_gpu=False))
        graded = as_float(render_color(SOURCE, base, use_gpu=False))
        for name, rows in (('neutral', slice(0, 40)), ('dark', slice(-40, None))):
            with self.subTest(name):
                guard = C.ContentGuard(strength=1., person=0, hair=0, clothes=0, sky=0, vegetation=0, **{name: 1.})
                out = as_float(render_color(SOURCE, full, use_gpu=False, guard=C.GuardPlan(guard, base, None)))
                ab = lambda x: rgb_to_lab(x[rows])[..., 1:]
                before = np.abs(ab(looked) - ab(graded)).mean()
                after = np.abs(ab(out) - ab(graded)).mean()
                self.assertGreater(before, .001)
                self.assertLess(after, before * .5)

    def test_missing_models_keep_colour_and_strength(self):
        with mock.patch.object(C, 'model_status', return_value={'portrait.onnx': None, 'skyseg.onnx': None}):
            self.assertEqual(set(C.missing_models()), {'portrait.onnx', 'skyseg.onnx'})
            planes, _ = C.region_planes(SOURCE)
            self.assertEqual(set(planes), {'vegetation'})
            self.assertIsNotNone(C.spatial_weight(SOURCE, C.ContentGuard()))


@unittest.skipUnless((ASSETS / 'portrait.onnx').is_file() and (ASSETS / 'demo_source.jpg').is_file(),
                     'pinned portrait.onnx and demo_source.jpg are staged from the source package')
class GuardModelTests(unittest.TestCase):
    def test_people_are_protected_on_a_real_portrait(self):
        from tone_relay.portrait_segments import segment_portrait
        image = load_photo(ASSETS / 'demo_source.jpg', 900).image
        weight = C.spatial_weight(image, C.ContentGuard())
        seg = segment_portrait(image, [])
        face = seg.face_skin > .6
        self.assertGreater(face.sum(), 500)
        self.assertGreater(float(weight[face].mean()), .8)
        off = C.spatial_weight(image, C.ContentGuard(protection=0.))
        self.assertIsNone(off)


class GuardBatchTests(unittest.TestCase):
    def test_refitted_photos_take_the_anchor_guard_and_export_it(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            paths = []
            for index in range(2):
                path = root / f'photo{index}.png'
                Image.fromarray((as_float(scene(10 + index)) * 255 + .5).astype(np.uint8)).save(path)
                paths.append(path)
            guard = C.ContentGuard(strength=.6, neutral=.5)
            entries = [BatchPhoto(p, None, Color(), Optics(), Retouch(), (), None, None, .65, .85, .4) for p in paths]
            anchor = replace(entries[0], match_guard=guard)
            reference = BatchReference(REFERENCE, 'scene', anchor, .65, .85, .4)
            out = root / 'out'
            out.mkdir()
            results = process_batch(tuple(entries), reference, destination=out, formats=Formats(tiff=True))
            self.assertTrue(all(r.outputs and not r.problems for r in results), [r.problems for r in results])
            plain = root / 'plain'
            plain.mkdir()
            process_batch(tuple(entries), replace(reference, anchor=entries[0]), destination=plain,
                          formats=Formats(tiff=True))
            for result in results:
                tiff = next(Path(p) for p in result.outputs if str(p).endswith('.tif'))
                other = plain / tiff.name
                a = np.asarray(load_photo(tiff).image, np.int64)
                b = np.asarray(load_photo(other).image, np.int64)
                self.assertGreater(np.abs(a - b).mean(), 10)          # the guard reached the export


class GuardEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def wait(self, predicate, message):
        from time import monotonic, sleep
        end = monotonic() + 60
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.01)
        raise AssertionError(message)

    def window(self, root):
        from PySide6.QtCore import QSettings
        from tone_relay.desktop import MainWindow
        win = MainWindow(settings=QSettings(str(root / 'p.ini'), QSettings.Format.IniFormat), data_dir=str(root))
        self.errors = []
        win._alert = lambda title, error: self.errors.append((title, error))
        win.show()
        return win

    def settled(self, win):
        return win.last_preview == win.preview_revision and win.preview_pixels is not None

    def test_toggle_knobs_undo_redo_and_reopen(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder
            source, ref = root / 'source.png', root / 'ref.png'
            Image.fromarray((as_float(SOURCE) * 255 + .5).astype(np.uint8)).save(source)
            Image.fromarray((as_float(REFERENCE) * 255 + .5).astype(np.uint8)).save(ref)
            win = self.window(root)
            self.assertFalse(win.guard_toggle.isChecked())
            self.assertFalse(win.guard_box.isVisible())
            win.add_files([str(source)])
            self.wait(lambda: win.current is not None and self.settled(win), 'source')
            win._load_reference(ref)
            self.wait(lambda: win.reference is not None and not win.reference_loading, 'reference')
            win.match_button.click()
            self.wait(lambda: win.current.match is not None and self.settled(win), 'match')
            matched = win.preview_pixels.copy()

            win.guard_toggle.setChecked(True)
            self.wait(lambda: win.current.match_guard is not None and self.settled(win), 'guard on')
            self.assertEqual(win.current.match_guard, C.ContentGuard())
            self.assertEqual(win.undo_history[-1].title, '柔和風格建議')
            guarded = win.preview_pixels.copy()
            self.assertGreater(np.abs(guarded.astype(int) - matched.astype(int)).mean(), 2)

            knob = win.guard_knobs['strength']
            knob.set_value(40)
            knob.changed.emit()
            win._finish_drag_edit()
            self.wait(lambda: win.current.match_guard.strength == .4 and self.settled(win), 'strength')
            weaker = win.preview_pixels.copy()

            win._undo()
            self.wait(lambda: win.current.match_guard.strength == .75 and self.settled(win), 'undo knob')
            np.testing.assert_array_equal(win.preview_pixels, guarded)
            win._undo()
            self.wait(lambda: win.current.match_guard is None and self.settled(win), 'undo toggle')
            np.testing.assert_array_equal(win.preview_pixels, matched)
            self.assertFalse(win.guard_toggle.isChecked())
            win._redo()
            win._redo()
            self.wait(lambda: win.current.match_guard is not None and win.current.match_guard.strength == .4
                      and self.settled(win), 'redo')
            np.testing.assert_array_equal(win.preview_pixels, weaker)
            self.assertTrue(win.guard_toggle.isChecked())
            win._mark_saved([win.current])
            win._save_catalog()
            self.wait(lambda: not win.pending_saves, 'saved')
            for _ in range(50):
                self.app.processEvents()
            win.close()

            win = self.window(root)
            win.add_files([str(source)])
            self.wait(lambda: win.current is not None and win.current.match_guard is not None
                      and self.settled(win), 'reopen')
            self.assertEqual(win.current.match_guard.strength, .4)
            np.testing.assert_array_equal(win.preview_pixels, weaker)
            win.close()
            self.assertFalse(self.errors, self.errors)


if __name__ == '__main__':
    unittest.main()
