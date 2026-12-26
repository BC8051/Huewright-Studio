"""Same-scene precise match (research toggle, default off): routing, recipe, replay, batch, editor.

Port of AI Color Matching P1 route-3. Fixtures are procedural (no external assets): one clean
scene with fixed-seed sensor-like noise, regraded / re-cropped / re-sized copies of the same
exposure, a burst frame (same scene, independent noise) and an unrelated scene.
"""
from dataclasses import replace
import hashlib
import json
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import zlib

import cv2
import numpy as np
from PIL import Image

from tone_relay import same_scene as S
from tone_relay.exports import Formats
from tone_relay.batch import BatchPhoto, BatchReference, SameSceneBatch, process_batch
from tone_relay.color import Match, as_float, build_cube, apply_cube, fit_match
from tone_relay.edit_state import EditSettings, decode_state, encode_state
from tone_relay.film_negative import Negative
from tone_relay.imaging import Optics
from tone_relay.raw_engine import LEGACY, RawOptions
from tone_relay.retouch import Retouch
from tone_relay.color import Color


def clean(seed, shape=(360, 480)):
    rng = np.random.default_rng(seed)
    h, w = shape
    base = np.zeros((h, w, 3), np.float32)
    for _ in range(14):
        c = rng.uniform(.15, .85, 3)
        x0, y0, r = rng.integers(0, w), rng.integers(0, h), rng.integers(20, 120)
        cv2.circle(base, (int(x0), int(y0)), int(r), c.tolist(), -1, cv2.LINE_AA)
    for _ in range(10):
        c = rng.uniform(.1, .9, 3)
        p = rng.integers(0, [w, h], (2, 2))
        cv2.rectangle(base, tuple(map(int, p[0])), tuple(map(int, p[1])), c.tolist(), -1)
    yy, xx = np.mgrid[:h, :w] / max(h, w)
    base += .25 * np.stack([xx, yy, 1 - xx], -1)
    base += .03 * cv2.GaussianBlur(rng.normal(0, 1, (h, w)).astype(np.float32), (0, 0), 3)[..., None]
    return np.clip(base / base.max(), 0, 1)


def noisy(img, seed, sigma=.012):
    return np.clip(img + np.random.default_rng(seed).normal(0, sigma, img.shape), 0, 1)


def grade(img):
    return np.clip(np.clip(img, 0, 1) ** .85 * [1.06, .98, .88] + [0, .01, .03], 0, 1)


def u16(x):
    return np.rint(np.clip(x, 0, 1) * 65535).astype(np.uint16)


def u8(x):
    return np.rint(np.clip(x, 0, 1) * 255).astype(np.uint8)


SOURCE = noisy(clean(1), 11)
CASES = {
    'identity': SOURCE,
    'crop-ungraded': SOURCE[12:-10, 9:-14],
    'graded-crop': grade(SOURCE)[8:-6, 10:-4],
    'graded-resized': cv2.resize(grade(SOURCE)[5:-5, 5:-5], (400, 293), interpolation=cv2.INTER_AREA),
    'burst-graded': grade(noisy(clean(1), 99)),
    'other-scene': grade(noisy(clean(2), 12)),
}
EXPECTED = {'identity': 'identity', 'crop-ungraded': 'identity', 'graded-crop': 'same-scene-paired',
            'graded-resized': 'same-scene-paired', 'burst-graded': 'cross-scene', 'other-scene': 'cross-scene'}


class RouteTests(unittest.TestCase):
    def test_routes(self):
        for name, reference in CASES.items():
            with self.subTest(name):
                route = S.analyse(u16(SOURCE), [u16(reference)])
                self.assertEqual(route.status, EXPECTED[name])
                self.assertEqual(route.cube is not None, route.status == 'same-scene-paired')

    def test_burst_frame_is_rejected_by_the_noise_fingerprint(self):
        route = S.analyse(u16(SOURCE), [u16(CASES['burst-graded'])])
        entry = route.references[0]
        self.assertGreater(entry['ecc'], .95)          # registers like the same photo ...
        self.assertLess(entry['noise'], S.NOISE_MIN)   # ... but carries independent noise
        self.assertEqual(entry['note'], 'noise-different-exposure')

    def test_paired_cube_reproduces_the_regrade(self):
        reference = grade(SOURCE)
        route = S.analyse(u16(SOURCE), [u16(reference[8:-6, 10:-4])])
        out = apply_cube(as_float(u16(SOURCE)), route.cube)
        self.assertLess(float(np.abs(out - reference).mean()), .01)
        self.assertGreater(float(np.abs(SOURCE - reference).mean()), .04)

    def test_same_scene_wins_and_cross_scene_references_are_reported(self):
        route = S.analyse(u16(SOURCE), [u16(CASES['other-scene']), u16(CASES['graded-crop'])])
        self.assertEqual(route.status, 'same-scene-paired')
        self.assertIn('cross-scene-ignored', route.reasons)
        self.assertEqual([e['kind'] for e in route.references], ['cross-scene', 'same-scene'])

    def test_identity_beside_cross_scene_falls_back_to_cross_scene(self):
        route = S.analyse(u16(SOURCE), [u16(SOURCE), u16(CASES['other-scene'])])
        self.assertEqual(route.status, 'cross-scene')
        self.assertIn('identity-ignored', route.reasons)

    def test_repeated_analysis_is_bit_identical_and_reads_only_the_original(self):
        source, reference = u16(SOURCE), u16(CASES['graded-crop'])
        before = (source.copy(), reference.copy())
        first = S.analyse(source, [reference])
        second = S.analyse(source, [reference])
        self.assertEqual(first.cube.tobytes(), second.cube.tobytes())
        np.testing.assert_array_equal(source, before[0])
        np.testing.assert_array_equal(reference, before[1])
        # Re-analysing the output against the same reference converges instead of stacking.
        once = u16(apply_cube(as_float(source), first.cube))
        again = S.analyse(once, [reference])
        self.assertEqual(again.status, 'identity')

    def test_inverting_regrade_never_produces_a_negative(self):
        # A matched output must stay monotone along the neutral axis (the old "second match turns
        # into a negative" report): fit, render, fit again from the original, render again.
        route = S.analyse(u16(SOURCE), [u16(CASES['graded-resized'])])
        ramp = np.linspace(0, 1, 64, dtype=np.float32)[:, None].repeat(3, 1)
        for _ in range(3):
            route = S.analyse(u16(SOURCE), [u16(CASES['graded-resized'])])
            mapped = apply_cube(ramp, route.cube)
            self.assertTrue((np.diff(mapped.mean(1)) > -1e-4).all())

    def test_invalid_inputs_fail_clearly(self):
        source = u16(SOURCE)
        for bad in ((), [source] * 9):
            with self.assertRaises(ValueError):
                S.analyse(source, list(bad))
        with self.assertRaises(ValueError):
            S.analyse(source, [source], [0.])
        with self.assertRaises(ValueError):
            S.analyse(source, [source], cube_size=17)
        with self.assertRaises(ValueError):
            S.analyse(source[:8, :8], [source])

    def test_cube_size_64(self):
        route = S.analyse(u16(SOURCE), [u16(CASES['graded-crop'])], cube_size=64)
        self.assertEqual(route.cube.shape, (64, 64, 64, 3))


class RecipeTests(unittest.TestCase):
    def setUp(self):
        self.source = u16(SOURCE)
        self.route = S.analyse(self.source, [u16(CASES['graded-crop'])], files=('a' * 64,))
        self.decode = S.decode_digest(LEGACY, Negative())
        self.record = S.record(self.route, self.source, self.decode, 'b' * 64)
        self.match = S.make_match(self.route)

    def state(self, **values):
        return EditSettings(match=self.match, tone=100, chroma=100, skin=0, match_p1=self.record, **values)

    def test_record_round_trips_with_the_cube_in_match_lut(self):
        decoded = decode_state(encode_state(self.state()))
        self.assertEqual(decoded.match_p1, S.load_record(self.record))
        self.assertEqual(S.cube_sha(decoded.match.lut.table), self.record['cube']['sha256'])
        self.assertIsNone(S.problem(decoded.match_p1, decoded.match, file_sha='b' * 64, decode=self.decode))
        np.testing.assert_array_equal(build_cube(decoded.match, 1, 1, 0), build_cube(self.match, 1, 1, 0))

    def test_reader_without_match_p1_reproduces_the_global_look(self):
        payload = json.loads(zlib.decompress(encode_state(self.state())))
        del payload['settings']['match_p1']
        old = decode_state(zlib.compress(json.dumps(payload).encode()))
        self.assertIsNone(old.match_p1)
        np.testing.assert_array_equal(build_cube(old.match, old.tone / 100, old.chroma / 100, old.skin / 100),
                                      build_cube(self.match, 1, 1, 0))

    def test_catalog_written_before_this_change_still_decodes(self):
        payload = json.loads(zlib.decompress(encode_state(EditSettings())))
        del payload['settings']['match_p1']
        self.assertIsNone(decode_state(zlib.compress(json.dumps(payload).encode())).match_p1)

    def test_unreadable_record_keeps_match_lut(self):
        payload = json.loads(zlib.decompress(encode_state(self.state())))
        payload['settings']['match_p1']['schema'] = 'other/9'
        decoded = decode_state(zlib.compress(json.dumps(payload).encode()))
        self.assertIsNone(decoded.match_p1)
        self.assertIsNotNone(decoded.match.lut)

    def test_problems_refuse_the_record(self):
        record = S.load_record(self.record)
        self.assertEqual(S.problem(record, self.match, file_sha='c' * 64, decode=self.decode), 'source-changed')
        other = S.decode_digest(RawOptions('fp32'), Negative())
        self.assertEqual(S.problem(record, self.match, file_sha='b' * 64, decode=other), 'decode-changed')
        tampered = Match(lut=replace(self.match.lut, table=self.match.lut.table * .99))
        self.assertEqual(S.problem(record, tampered, file_sha='b' * 64, decode=self.decode), 'cube-mismatch')
        self.assertEqual(S.problem(dict(record, route_version='p1-route-2'), self.match), 'route-version')
        for key in S.PROBLEM_TEXT:
            self.assertTrue(S.PROBLEM_TEXT[key])

    def test_record_validation_rejects_bad_shapes(self):
        for change in ({'status': 'maybe'}, {'source_file': 'x'}, {'cube': None},
                       {'references': []}, {'references': [{'evil': 1}]}):
            with self.subTest(change):
                with self.assertRaises(ValueError):
                    S.load_record(dict(self.record, **change))


def write(path, image):
    Image.fromarray(u8(image)).save(path)
    return path


def entry(path, **values):
    return BatchPhoto(Path(path), None, Color(), Optics(), Retouch(), (), None, None, .65, .85, .4, **values)


class BatchTests(unittest.TestCase):
    def test_each_photo_routes_from_its_own_original_in_any_order(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            reference = write(root / 'reference.png', CASES['graded-crop'])
            photos = {'same': write(root / 'same.png', SOURCE), 'other': write(root / 'other.png', clean(5)),
                      'graded': write(root / 'graded.png', grade(SOURCE)[8:-6, 10:-4])}
            sha = {k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in photos.items()}
            ref_pixels = np.asarray(Image.open(reference)).astype(np.uint16) * 257
            spec = SameSceneBatch(paths=(reference,), images=(ref_pixels,))
            anchor = entry(photos['same'])
            ref = BatchReference(ref_pixels, 'scene', anchor, .65, .85, .4, spec)
            runs = []
            for order in (('same', 'other', 'graded'), ('graded', 'same', 'other')):
                results = process_batch(tuple(entry(photos[k]) for k in order), ref)
                runs.append({r.photo.source.stem: r for r in results})
            for name, status in (('same', 'same-scene-paired'), ('other', 'cross-scene'), ('graded', 'identity')):
                a, b = runs[0][name], runs[1][name]
                self.assertEqual(a.match_p1['status'], status)
                self.assertEqual(a.match_p1['source_file'], sha[name])
                self.assertEqual(json.dumps(a.match_p1, sort_keys=True), json.dumps(b.match_p1, sort_keys=True))
            self.assertEqual(runs[0]['same'].fit.lut.table.tobytes(), runs[1]['same'].fit.lut.table.tobytes())
            self.assertEqual(runs[0]['same'].strength, (1., 1., 0.))
            self.assertIsNone(runs[0]['graded'].fit)
            self.assertIsNotNone(runs[0]['other'].fit.scene)    # existing Scene 2.2 path
            for k, p in photos.items():
                self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), sha[k])

    def test_toggle_off_batch_is_unchanged(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = write(root / 'photo.png', SOURCE)
            ref_pixels = u16(CASES['other-scene'])
            anchor = entry(path)
            plain, = process_batch((anchor,), BatchReference(ref_pixels, 'scene', anchor, .65, .85, .4))
            pixels = np.asarray(Image.open(path)).astype(np.uint16) * 257
            expected = fit_match(pixels, ref_pixels, 'scene')
            self.assertIsNone(plain.match_p1)
            np.testing.assert_array_equal(build_cube(plain.fit, .65, .85, .4), build_cube(expected, .65, .85, .4))


class BatchKeepsOwnMatches(unittest.TestCase):
    """An export of several photos matches them to the current reference first (ticked by default). Until 2.8 that
    replaced the matches that had been made photo by photo."""

    def test_only_the_photos_without_a_match_get_the_reference(self):
        with TemporaryDirectory() as folder:
            root, out = Path(folder), Path(folder) / 'out'
            out.mkdir()
            tuned, plain = write(root / 'tuned.png', SOURCE), write(root / 'plain.png', clean(5))
            alone = write(root / 'alone.png', SOURCE)
            own = fit_match(u16(SOURCE), u16(CASES['other-scene']), 'distribution')
            first = replace(entry(tuned, match_mode='distribution', fitted_mode='distribution'),
                            match=own, tone=.9, chroma=.5, protect=.1)
            ref = BatchReference(u16(clean(7)), 'scene', first, .65, .85, .4)
            formats = Formats(png=True)
            kept, matched = process_batch((first, entry(plain)), ref, destination=out, formats=formats, keep_matched=True)
            self.assertEqual((kept.problems, matched.problems), ([], []))
            self.assertIsNone(kept.fit)                         # (nothing for the editor to change)
            self.assertIsNotNone(matched.fit)
            # ... and the file is the one the photo gives by itself
            expected, = process_batch((replace(first, source=alone),), None, destination=out, formats=formats)
            with Image.open(kept.outputs[0]) as a, Image.open(expected.outputs[0]) as b:
                np.testing.assert_array_equal(np.asarray(a), np.asarray(b))
            # The button 批次追色 is a request for all of them, as before.
            for result in process_batch((first, entry(plain)), ref):
                self.assertIsNotNone(result.fit)


class EditorTests(unittest.TestCase):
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
        settings = QSettings(str(root / 'profile.ini'), QSettings.Format.IniFormat)
        win = MainWindow(settings=settings, data_dir=str(root))
        self.errors = []
        win._alert = lambda title, error: self.errors.append((title, error))
        # (3.0: a photo changed by another program is asked about, test_changed_apply30; here the answer is no)
        win._ask_changed = lambda text: self.errors.append(('照片先前的編輯', text)) or False
        win.show()
        return win

    def settled(self, win):
        return win.last_preview == win.preview_revision and win.preview_pixels is not None

    def close(self, win):
        win._save_catalog()
        self.wait(lambda: not win.pending_saves and not getattr(win, 'jobs', None), 'catalog saved')
        win.close()
        self.wait(lambda: not win.isVisible(), 'window closed')

    def test_toggle_identity_same_scene_undo_redo_save_reopen_and_refusal(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder
            source = write(root / 'original.png', SOURCE)
            regrade = write(root / 'regrade.png', CASES['graded-crop'])
            original_bytes = source.read_bytes()
            win = self.window(root)
            self.assertTrue(win.same_scene_toggle.isChecked())        # (on by default since 2.8)
            win.add_files([str(source)])
            self.wait(lambda: win.current is not None and self.settled(win), 'source preview')
            original = win.preview_pixels.copy()

            # Identity: the same file as reference leaves the photo unchanged.
            win.same_scene_toggle.setChecked(True)
            win._load_reference(source)
            self.wait(lambda: win.reference is not None and not win.reference_loading, 'reference')
            win.match_button.click()
            self.wait(lambda: win.current.match_p1 is not None and self.settled(win), 'identity route')
            self.assertEqual(win.current.match_p1['status'], 'identity')
            self.assertIsNone(win.current.match)
            np.testing.assert_array_equal(win.preview_pixels, original)

            # Same photo, regraded and cropped: paired cube.
            win._load_reference(regrade)
            self.wait(lambda: win.reference is not None and not win.reference_loading, 'regrade reference')
            win.match_button.click()
            self.wait(lambda: (win.current.match_p1 or {}).get('status') == 'same-scene-paired'
                      and self.settled(win), 'same-scene route')
            matched = win.preview_pixels.copy()
            self.assertGreater(np.abs(matched.astype(int) - original.astype(int)).mean(), 5)
            self.assertEqual((win.current.tone, win.current.chroma, win.current.skin), (100, 100, 0))
            self.assertEqual(win.undo_history[-1].title, '同場景追色')
            history = len(win.undo_history)
            win.match_button.click()                                   # no repeat stacking
            self.app.processEvents()
            self.assertEqual(len(win.undo_history), history)

            win._undo()
            self.wait(lambda: win.current.match_p1['status'] == 'identity' and self.settled(win), 'undo')
            np.testing.assert_array_equal(win.preview_pixels, original)
            win._redo()
            self.wait(lambda: win.current.match_p1['status'] == 'same-scene-paired' and self.settled(win), 'redo')
            np.testing.assert_array_equal(win.preview_pixels, matched)
            record = win.current.match_p1
            win._mark_saved([win.current])
            self.close(win)

            # Save and reopen in a new window: the record and the render come back.
            win = self.window(root)
            win.add_files([str(source)])
            self.wait(lambda: win.current is not None and win.current.match_p1 is not None
                      and self.settled(win), 'reopen')
            self.assertEqual(win.current.match_p1, record)
            self.assertIsNone(win._same_scene_problem(win.current))
            np.testing.assert_array_equal(win.preview_pixels, matched)

            # Decode settings change after the match: the paired cube is refused, not re-applied.
            from tone_relay.desktop import PhotoChange
            shot = win.current
            PhotoChange.apply(shot, raw=RawOptions('fp32'))
            self.assertEqual(win._same_scene_problem(shot), 'decode-changed')
            self.assertIsNone(win._effective_match(shot))
            self.assertIsNone(win._snapshot(shot).match)
            win._sync()
            self.assertEqual(win.match_note.text(), S.PROBLEM_TEXT['decode-changed'])
            PhotoChange.apply(shot, raw=LEGACY)
            self.assertIsNone(win._same_scene_problem(shot))
            self.close(win)

            # The original file changes: the catalog no longer pairs the old recipe with it.
            write(source, noisy(clean(1), 12))
            win = self.window(root)
            win.add_files([str(source)])
            self.wait(lambda: win.current is not None and self.settled(win), 'changed source')
            self.assertIsNone(win.current.match_p1)
            self.assertIsNone(win.current.match)
            self.close(win)
            # (2.8: the user is told that the edits of a file changed by another program were not applied)
            self.assertEqual([title for title, _ in self.errors], ['照片先前的編輯'], self.errors)
            self.assertNotEqual(source.read_bytes(), original_bytes)   # only the test rewrote it

    def test_toggle_off_matches_the_existing_path(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder
            source = write(root / 'original.png', SOURCE)
            regrade = write(root / 'regrade.png', CASES['graded-crop'])
            win = self.window(root)
            win.add_files([str(source)])
            self.wait(lambda: win.current is not None and self.settled(win), 'source preview')
            win._load_reference(regrade)
            win.same_scene_toggle.setChecked(False)
            self.wait(lambda: win.reference is not None and not win.reference_loading, 'reference')
            win.match_button.click()
            self.wait(lambda: win.current.match is not None and self.settled(win), 'scene fit')
            self.assertIsNone(win.current.match_p1)
            expected = fit_match(win.current.photo.image, win.reference.image, 'scene')
            np.testing.assert_array_equal(build_cube(win.current.match, .65, .85, .4),
                                          build_cube(expected, .65, .85, .4))
            self.close(win)
            self.assertFalse(self.errors, self.errors)


if __name__ == '__main__':
    unittest.main()
