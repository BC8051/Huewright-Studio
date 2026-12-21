"""Studio 2.5, owner report of 2026-12-21 on Portrait V2:

1. while a slider is dragged the picture turns very blurred;
2. after a face-shape drag the picture takes half a minute to a minute to settle (on the owner's Mac);
3. V2 shows no masks, unlike the first-generation tool.

Measured causes and what changed: docs/studio/PORTRAIT-V2-SPEED-2.5.md.
"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('TONERELAY_PORTRAIT_V2_RESEARCH', '1')
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay.portrait_v2 import layer, matting, studio as pv2  # noqa: E402

FIXTURE = Path(__file__).resolve().parents[1] / 'tone_relay' / 'assets' / 'demo_source.jpg'   # NASA portrait, public domain
READY = bool(os.environ.get('TONERELAY_PORTRAIT_V2_MODELS')) and not pv2.missing() and FIXTURE.is_file()
NEEDS = 'Portrait V2 research models are not staged (TONERELAY_PORTRAIT_V2_MODELS)'


def edit(**values):
    out = pv2.PortraitV2(enabled=True)
    for key, value in values.items():
        out = out.with_value(key, value)
    return out


def portrait(side):
    image = cv2.imread(str(FIXTURE))[..., ::-1]
    return np.ascontiguousarray(cv2.resize(image, (side, side), interpolation=cv2.INTER_CUBIC))


class Counted:
    """Stand-ins that count: the matting network, and the background repair (returns the window as it is, so a test
    does not spend seven seconds a window on the real model).

    `network` False: the matting network is not loaded either; every crop counts as "all subject", so the matte is
    the instance mask's margin. The network needs gigabytes while it runs, and the hosted test job runs every
    module in one process; the tests that are about the matte itself use the real one."""

    def __init__(self, network=False):
        self.predictions = self.repairs = self.analyses = 0
        self.network = network
        self._predict, self._analyze = matting._predict, pv2.analyze

    def predict(self, session, rgb8):
        self.predictions += 1
        if not self.network:
            return np.ones((matting.SIDE, matting.SIDE), np.float32)
        return self._predict(session, rgb8)

    def repair(self, rgb, hole):
        self.repairs += 1
        return rgb.copy()

    def analyze(self, image, **kwargs):
        self.analyses += 1
        return self._analyze(image, **kwargs)

    def __enter__(self):
        self.patches = [patch.object(matting, '_predict', self.predict), patch.object(layer, 'lama_repair', self.repair),
                        patch.object(pv2, 'analyze', self.analyze)]
        if not self.network:
            self.patches.append(patch.object(matting, '_open', lambda: None))
        for item in self.patches:
            item.start()
        return self

    def __exit__(self, *_):
        for item in self.patches:
            item.stop()


@unittest.skipUnless(READY, NEEDS)
class Caches(unittest.TestCase):          # (named to run before the window tests: its one real matting run then
    # meets the smallest footprint of this module)
    def setUp(self):
        pv2.clear()
        self.addCleanup(pv2.clear)

    def test_the_network_and_the_repair_run_once_for_every_frame_size(self):
        """Before: the preview and the full-size frame each analysed, matted and repaired (94 s for a first face
        edit on a Retina-sized window, 2 cores)."""
        small, big = portrait(640), portrait(1920)
        change = edit(face_width=-.5, jaw=-.3)
        with Counted(network=True) as count:
            found = pv2.prepare(small)
            self.assertEqual((count.analyses, count.predictions), (1, 1))
            self.assertTrue(pv2.prepared(small))
            self.assertIs(pv2.prepare(small), found)                         # nothing to do the second time
            self.assertEqual((count.analyses, count.predictions), (1, 1))
            first = pv2.apply(small, change, found)
            repaired = count.repairs
            self.assertGreater(repaired, 0)
            self.assertTrue(np.any(first != small))
            large = pv2.apply(big, change, found)                            # the same photo, three times the size
            self.assertEqual((count.analyses, count.predictions, count.repairs), (1, 1, repaired))
            self.assertTrue(np.any(large != big))
            self.assertEqual(len(found.mattes), 2)                           # one outline per frame size ...
            sizes = sorted(matte.shape[0] for matte, _ in found.mattes.values())
            self.assertGreater(sizes[1], 2 * sizes[0])                       # ... the larger frame gets the finer one
            self.assertEqual(len(found.plates), 1)                           # ... over one repaired background
            # The two frames show the same edit: the large one reduced is the small one, to resampling.
            reduced = cv2.resize(large, (640, 640), interpolation=cv2.INTER_AREA).astype(np.int32)
            self.assertLess(float(np.abs(reduced - first).mean()), 1.2)
            # Another slider on the same person: nothing is run again.
            pv2.apply(small, edit(face_width=-.5, jaw=-.3, chin_length=.4), found)
            self.assertEqual((count.predictions, count.repairs), (1, repaired))
            self.reduced_grid_matte_stays_close_to_the_exact_one(found)
            self.assertEqual(count.predictions, 1)

    def reduced_grid_matte_stays_close_to_the_exact_one(self, found):
        """(Part of the test above: it shares that test's one run of the real network, which needs gigabytes.)

        The grow / shrink / blur of the instance mask took 19 of 29 s on a 4096 px matte; on a reduced grid it is
        under a second. Measured on three photos (matte 2048 to 4096 px): mean difference 0.00001 to 0.00012,
        maximum 0.012 to 0.035 of 1, no pixel above 0.1."""
        image = portrait(2048)
        people = found.targets('main')
        k = found.photo.scale * image.shape[1] / found.width
        size = found.work.shape[1::-1]
        quick, scale = matting.build(people, image, size, k, probabilities=found.probabilities)
        with patch.object(matting, 'GRID_RADIUS', 10 ** 9):
            exact, _ = matting.build(people, image, size, k, probabilities=found.probabilities)
        self.assertGreater(matting.MARGIN * max(people[0].box[2] - people[0].box[0], people[0].box[3] - people[0].box[1])
                           * scale, 2 * matting.GRID_RADIUS)                  # the reduced grid is in use here
        difference = np.abs(quick - exact)
        self.assertLess(float(difference.mean()), .0005)
        self.assertLess(float(difference.max()), .08)
        self.assertLess(float((difference > .02).mean()), .005)
        self.assertLess(float(((quick == 0) != (exact == 0)).mean()), .002)   # "nothing" stays nothing, to a hair

    def test_repair_can_follow_the_edit(self):
        """The interactive preview shows the edit over the smooth estimate at once; the repair runs afterwards."""
        image = portrait(640)
        change = edit(face_width=-.6)
        with Counted() as count:
            found = pv2.prepare(image)
            info = {}
            quick = pv2.apply(image, change, found, defer=True, info=info)
            self.assertEqual(count.repairs, 0)                               # nothing waited for
            self.assertGreater(info['windows_waiting'], 0)
            self.assertTrue(np.any(quick != image))                          # and the edit is there
            stamp = pv2.REPAIRS[0]
            self.assertEqual(pv2.repair_background(found, change), 0)
            self.assertEqual(count.repairs, info['windows_waiting'])
            self.assertEqual(pv2.REPAIRS[0], stamp + 1)                      # renders made before are out of date
            info = {}
            done = pv2.apply(image, change, found, defer=True, info=info)
            self.assertEqual((info['windows_waiting'], count.repairs), (0, count.repairs))
            # Exactly what a render that waits produces (export, batch).
            self.assertTrue(np.array_equal(done, pv2.apply(image, change, found)))
            pv2.clear()
            fresh = pv2.analysis_for(image)
            self.assertTrue(np.array_equal(done, pv2.apply(image, change, fresh)))
            self.assertEqual(pv2.repair_background(found, change), 0)        # nothing left: no stamp
            self.assertEqual(pv2.REPAIRS[0], stamp + 1)

    def test_a_drag_frame_is_the_settled_frame_once_the_photo_is_prepared(self):
        image = portrait(900)
        change = edit(face_width=-.5, eye_size=.4)
        with Counted() as count:
            found = pv2.analysis_for(image)
            coarse = pv2.apply(image, change, found, live=True)              # before anything is prepared
            self.assertTrue(np.any(coarse != image))
            self.assertEqual((count.predictions, count.repairs), (0, 0))     # a drag never runs a model
            settled = pv2.apply(image, change, found)
            runs = count.predictions, count.repairs
            live = pv2.apply(image, change, found, live=True)
            self.assertEqual((count.predictions, count.repairs), runs)
            difference = np.abs(live.astype(np.int32) - settled)
            self.assertLess(float(difference.mean()), .15)                   # of 255 (bilinear against bicubic)
            self.assertLess(float(np.percentile(difference, 99)), 4)
            # A drag changes one control: the other groups' fields are kept from the frame before.
            both = edit(face_width=-.5, eye_size=.4, waist=-.3)
            pv2.apply(image, both, found, live=True)
            context = pv2._context(found, image, True)
            body = [key for key in context.fields if key[0] == 'body']
            self.assertEqual(len(body), 1)
            held = context.fields[body[0]]
            pv2.apply(image, both.with_value('face_width', -.55), found, live=True)
            self.assertIs(pv2._context(found, image, True).fields[body[0]], held)

    def test_work_is_limited_to_the_edited_region_without_changing_a_pixel(self):
        image = portrait(900)
        with Counted():
            found = pv2.prepare(image)
            for change in (edit(face_width=-.5, jaw=-.3), edit(upper_arms=-.4)):
                boxed = pv2.apply(image, change, found, defer=True)
                with patch.object(layer, 'REACH', 10 ** 6):                   # the whole analysis frame, as before
                    whole = pv2.apply(image, change, found, defer=True)
                self.assertTrue(np.any(boxed != image))
                self.assertTrue(np.array_equal(boxed, whole))

@unittest.skipUnless(READY, NEEDS)
class Masks(unittest.TestCase):
    def test_what_v2_found_can_be_shown(self):
        image = portrait(640)
        pv2.clear()
        self.addCleanup(pv2.clear)
        found = pv2.analysis_for(image)
        self.assertEqual([key for key, _ in pv2.MASKS], ['body', 'hair', 'skin', 'clothes', 'pose', 'flyaway'])
        areas = {}
        for kind in ('body', 'hair', 'skin', 'clothes'):
            kind_, mask = pv2.mask_layer(found, kind, image.shape[:2])
            self.assertEqual((kind_, mask.shape, mask.dtype), ('mask', image.shape[:2], np.float32))
            self.assertTrue(0 <= float(mask.min()) and float(mask.max()) <= 1.0001)
            areas[kind] = float((mask > .5).mean())
            self.assertGreater(areas[kind], .005, kind)
        self.assertGreater(areas['body'], max(areas['hair'], areas['skin'], areas['clothes']))   # the parts are inside it
        for part in ('hair', 'skin', 'clothes'):
            inside = (pv2.mask_layer(found, part, image.shape[:2])[1] > .5) & (pv2.mask_layer(found, 'body', image.shape[:2])[1] < .2)
            self.assertLess(float(inside.mean()), .02, part)
        # Hair and skin are different places.
        hair, skin = (pv2.mask_layer(found, kind, image.shape[:2])[1] > .5 for kind in ('hair', 'skin'))
        self.assertLess(float((hair & skin).sum()), .1 * float(min(hair.sum(), skin.sum())))
        kind, lines, markers = pv2.mask_layer(found, 'pose', image.shape[:2])
        self.assertEqual(kind, 'guides')
        self.assertGreater(len(lines), 40)                                    # skeleton and face outline
        points = np.array([point for line in lines for point in line])
        self.assertTrue(points.min() > -.2 and points.max() < 1.2)            # normalised to the frame
        self.assertTrue({label for label, _ in markers} <= {'胸部', '腰部', '臀部'})
        # Stray hair: nothing to show until a settled render has looked for it in this frame.
        self.assertIsNone(pv2.mask_layer(found, 'flyaway', image.shape[:2], frame=image))
        with Counted():
            pv2.apply(image, edit(flyaway=1.), found)
            shown = pv2.mask_layer(found, 'flyaway', image.shape[:2], frame=image)
            if shown is not None:                                             # (this portrait may have no strands)
                self.assertEqual((shown[0], shown[1].shape), ('mask', image.shape[:2]))
            # With the layer's own outline made, "body" shows that one for the people being edited.
            pv2.prepare(image)
        self.assertGreater(float((pv2.mask_layer(found, 'body', image.shape[:2])[1] > .5).mean()), .9 * areas['body'])


@unittest.skipUnless(READY, NEEDS)
class Editor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def pump(self, ms=80):
        end = monotonic() + ms / 1000
        while monotonic() < end:
            self.app.processEvents()
            sleep(.003)

    def wait(self, predicate, message, seconds=150):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def settle(self):
        w = self.w
        self.wait(lambda: (w.current is not None and w.preview_pixels is not None and not w.preview_running
                           and w.last_preview == w.preview_revision), 'preview')

    def setUp(self):
        from PIL import Image
        from tone_relay.desktop import MainWindow
        pv2.clear()
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.addCleanup(pv2.clear)
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.count = Counted()
        self.count.__enter__()
        self.addCleanup(lambda: (self.count.__exit__(), setattr(self, 'count', None)))
        path = Path(folder.name) / 'portrait.png'
        Image.fromarray(portrait(1100)).save(path)
        self.w = MainWindow(settings=QSettings(str(Path(folder.name) / 'p.ini'), QSettings.Format.IniFormat),
                            data_dir=folder.name)
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        self.w.resize(1500, 950)
        self.w.show()
        self.addCleanup(self.close_window)
        self.w.add_files([str(path)])
        self.wait(lambda: self.w.current is not None and self.w.preview_pixels is not None, 'photo')
        self.settle()

    def close_window(self):
        w = self.w
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def open_v2(self):
        w = self.w
        w._change_page(2)
        w.portrait_tabs.button(4).click()
        self.pump()
        return w.portrait_v2_panel

    def drag(self, knob, values):
        """A slider held down and moved, then let go. Returns the sizes of the frames shown during the drag."""
        w = self.w
        shown = []
        knob.slider.setSliderDown(True)
        for value in values:
            revision = w.preview_revision
            knob.slider.setValue(value)
            self.wait(lambda: w.live_revision > revision and not w.live_running, 'drag frame', 60)
            shown.append((w.canvas.after.width(), w.canvas.after.height()))
        knob.slider.setSliderDown(False)
        w._finish_drag_edit()
        return shown

    def test_opening_the_tool_prepares_the_photo_and_a_drag_stays_sharp(self):
        w, count = self.w, self.count
        source = w.current.photo.image
        panel = self.open_v2()
        # Analysis and matting start with the tab, on a worker, before any slider is touched.
        self.assertIs(w.v2_preparing, source)
        self.assertIn('正在分析人物', panel.status.text())
        self.wait(lambda: w.v2_preparing is None, 'prepared')
        self.assertTrue(pv2.prepared(source))
        self.assertEqual((count.analyses, count.predictions), (1, 1))
        self.assertIn('偵測到 1 位人物', panel.status.text())
        steps = len(w.undo_history)
        preview = w.preview_pixels.shape[1], w.preview_pixels.shape[0]
        plain = w.preview_pixels.copy()
        shown = self.drag(panel.knobs['face_width'], (-15, -30, -45))
        # Every drag frame has the settled preview's size (it was 520 px, on any photo).
        self.assertEqual(set(shown), {preview})
        self.assertGreater(min(preview), 1000)
        self.assertTrue(w.live_renderer.live_base[0].live_v2)                 # V2 on the frame from before V2
        self.settle()
        self.assertTrue(np.any(w.preview_pixels != plain))
        self.assertEqual(len(w.undo_history), steps + 1)                      # one drag, one step
        # The edit was shown without waiting for the background repair; that follows on a worker and the
        # picture is rendered again when it is there.
        self.wait(lambda: count.repairs > 0, 'repair started')
        self.wait(lambda: not w.v2_repairing, 'repair finished')
        self.settle()
        self.assertIsNone(w.preview_renderer.v2_waiting)
        self.assertEqual((count.analyses, count.predictions), (1, 1))
        repaired = count.repairs
        # More of the same: nothing is run again, and the next drag is sharp from its first frame.
        shown = self.drag(panel.knobs['jaw'], (-20, -40))
        self.assertEqual(set(shown), {preview})
        self.settle()
        self.pump(200)
        self.assertFalse(w.v2_repairing)
        self.assertEqual((count.analyses, count.predictions, count.repairs), (1, 1, repaired))
        w._undo()
        w._undo()
        self.settle()
        self.assertTrue(np.array_equal(w.preview_pixels, plain))

    def test_full_size_frame_reuses_the_previews_analysis_matte_and_repair(self):
        from tone_relay.preview import PreviewRenderer
        w, count = self.w, self.count
        panel = self.open_v2()
        self.wait(lambda: w.v2_preparing is None, 'prepared')
        self.drag(panel.knobs['face_width'], (-40,))
        self.settle()
        self.wait(lambda: count.repairs > 0 and not w.v2_repairing, 'repair')
        self.settle()
        before = count.analyses, count.predictions, count.repairs
        shot = w.current
        native = np.ascontiguousarray(cv2.resize(shot.photo.image, None, fx=1.6, fy=1.6, interpolation=cv2.INTER_CUBIC))
        renderer = PreviewRenderer(scopes=False, defer_v2=True)               # as the editor's full-size pass
        started = monotonic()
        pixels = renderer.render(native, *w._render_snapshot(shot)[1:], frame_shape=native.shape[:2],
                                 origin=shot.photo.image)[0]
        # (The editor does this on a worker; here it runs on the test's thread. Run 50775486446, Windows: the
        # interface thread was held 35 s in this test. The time is printed so the next log says how much is this.)
        print(f'full-size V2 frame {native.shape[1]} x {native.shape[0]}: {monotonic() - started:.1f} s', flush=True)
        self.assertEqual((count.analyses, count.predictions, count.repairs), before)
        self.assertIsNone(renderer.v2_waiting)
        self.assertEqual(pixels.shape[:2], native.shape[:2])
        reduced = cv2.resize(pixels, w.preview_pixels.shape[1::-1], interpolation=cv2.INTER_AREA).astype(np.int32)
        self.assertEqual(pixels.dtype, np.uint16)
        self.assertLess(float(np.abs(reduced - w.preview_pixels).mean()) / 257, 1.5)    # the same edit, larger (of 255)
        # Export still analyses the frame it writes and waits for its repair (PreviewRenderer's default).
        self.assertFalse(PreviewRenderer(scopes=False).defer_v2)

    def test_masks_on_the_v2_tab(self):
        w = self.w
        picker = w.retouch_mask_picker
        first = [picker.itemData(i) for i in range(picker.count())]
        self.assertEqual(first, ['skin', 'flyaway', 'body', 'pose', 'clothes'])       # the first-generation tool's
        self.open_v2()
        self.assertEqual([picker.itemData(i) for i in range(picker.count())], [key for key, _ in pv2.MASKS])
        self.assertEqual([picker.itemText(i) for i in range(picker.count())],
                         ['人物', '頭髮', '皮膚', '衣物', '骨架與塑形定位', '待去雜毛'])
        w.mask_toggle.setChecked(True)                                        # asked before the analysis is there
        self.wait(lambda: w.v2_preparing is None, 'prepared')
        self.pump()
        self.assertEqual(self.count.analyses, 1)                              # V2's own; no first-generation detection
        self.assertNotIn(w.current, w.detecting)
        seen = {}
        for kind in ('body', 'hair', 'skin', 'clothes'):
            picker.setCurrentIndex(picker.findData(kind))
            self.pump(30)
            self.assertTrue(w.canvas.show_mask, kind)
            image = w.canvas.mask.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
            self.assertEqual((image.width(), image.height()), w.current.photo.image.shape[1::-1])
            # `image` stays referenced while its bytes are read, row by row with the row stride, and copied.
            # (Run 50775486446: reading the bits of a temporary image ended the Windows test process.)
            rows = np.frombuffer(image.constBits(), np.uint8, image.sizeInBytes()).reshape(image.height(), image.bytesPerLine())
            alpha = rows[:, :image.width() * 4].reshape(image.height(), image.width(), 4)[..., 3].copy()
            seen[kind] = float((alpha > 40).mean())
            self.assertGreater(seen[kind], .005, kind)
        self.assertGreater(seen['body'], seen['hair'])
        picker.setCurrentIndex(picker.findData('pose'))
        self.pump(30)
        self.assertFalse(w.canvas.show_mask)
        self.assertGreater(len(w.canvas.pose_guides[0]), 40)
        picker.setCurrentIndex(picker.findData('flyaway'))                     # none looked for yet: nothing, no error
        self.pump(30)
        self.assertFalse(w.canvas.show_mask)
        w.grab()                                                              # the overlay paints
        # Back on a first-generation tab the list and the masks are that tool's again.
        w.portrait_tabs.button(0).click()
        self.pump()
        self.assertEqual([picker.itemData(i) for i in range(picker.count())], first)
        w.mask_toggle.setChecked(False)
        self.assertFalse(w.canvas.show_mask)

    def test_without_models_nothing_is_started(self):
        w = self.w
        with patch.object(pv2, 'missing', lambda: ['parsing_b2']):
            panel = self.open_v2()
            self.assertIsNone(w.v2_preparing)
            w.mask_toggle.setChecked(True)
            self.pump()
            self.assertFalse(w.canvas.show_mask)
            panel.knobs['face_width'].slider.setValue(-30)
            self.settle()
            self.assertEqual(self.count.analyses, 0)
            w.mask_toggle.setChecked(False)


if __name__ == '__main__':
    unittest.main()
