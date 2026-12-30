"""Studio 2.8 (2026-12-24): the AI RAW noise reduction on screen.

Owner (MacBook Pro M4, model installed): AI RAW 降噪 at 80 and the picture on screen is "exactly like the original",
while his export at 80 has 60 % less grain. Every route a RAW takes to the screen was followed with a stand-in
network. Three of them showed the photo without the step, or showed nothing of it:

* 原圖 and 比較: the comparison side was developed with the noise reduction as well, so both sides were the same.
  It is now the photo without it (`desktop._comparison_options`).
* After a change of the noise amounts beside a Kelvin edit the comparison frame stayed as it was; when the white
  balance went back to As Shot that old frame was taken for the developed photo, without the noise amounts the
  photo (and its export) has. The comparison frame now knows its settings (`Edit.compare_options`).
* A preview developed while the model was missing kept the name of its settings: it stayed on screen without the
  step after the model had arrived, also when the photo was selected again. `Photo.ai_missing` now says so, the
  status line says so, and the photo is developed again once the model is there.

The window tests develop a synthetic "RAW" (no file of a camera is needed); one class repeats the main route on the
CC0 X-T5 file with the real develop and a stand-in network.
"""
from dataclasses import replace
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from tone_relay import imaging, raw_denoise  # noqa: E402
from tone_relay.compute import CPU  # noqa: E402
from tone_relay.imaging import AsShotWB, Photo  # noqa: E402
from tone_relay.model_store import ModelStore  # noqa: E402
from tone_relay.raw_denoise_ui import SHOWN  # noqa: E402
from tone_relay.raw_engine import LEGACY  # noqa: E402

QA = Path(os.environ.get('TR_RAW_QA', '/nonexistent'))
FULL = 2600, 3900               # the synthetic sensor (h, w): its half-size frame is larger than the preview


def grain(image):
    """Mean size of what is finer than two pixels, in 16-bit steps."""
    image = image.astype(np.float32)
    return float(np.abs(image - cv2.GaussianBlur(image, (0, 0), 2.)).mean())


class Sensor:
    """Stands in for `desktop.load_photo`: a noisy frame whose develop follows the settings in ways that can be told
    apart (AI: the noise goes, by the amount; Kelvin: red; colour noise amount: blue)."""

    def __init__(self, full=FULL):
        self.full = full
        rng = np.random.default_rng(28)
        self.frame = rng.integers(0, 9000, (*full, 3), dtype=np.uint16)             # the noise,
        self.frame += (16000 + 8000 * np.sin(np.arange(full[1]) / 300.)).astype(np.uint16)[None, :, None]
        self.frame += (6000 + 5000 * np.cos(np.arange(full[0]) / 260.)).astype(np.uint16)[:, None, None]
        self.model = True               # whether the network's file is there
        self.broken = False             # whether the network fails
        self.gate = Event()             # cleared: the network waits
        self.gate.set()
        self.loads = []                 # (preview side or 'full', AI amount, Kelvin, colour noise amount)
        self.cleaned = {}

    def develop(self, side, raw):
        """The frame the settings ask for, whatever the model's state."""
        frame = self.frame if side == 'full' else self.frame[::2, ::2]
        if raw.ai_denoise > 0:
            if side not in self.cleaned:
                self.cleaned[side] = cv2.GaussianBlur(frame, (0, 0), 3.)
            frame = cv2.addWeighted(self.cleaned[side], raw.ai_denoise, frame, 1 - raw.ai_denoise, 0.)
        frame = frame.astype(np.float32)
        if raw.wb_kelvin:
            frame[..., 0] *= (raw.wb_kelvin / 5600.) ** .3
        frame[..., 2] += raw.colour_noise * 4000.
        return np.clip(frame, 0, 65535).astype(np.uint16)

    def load_photo(self, path, preview_side=None, *, raw_options=LEGACY, negative=None, progress=None,
                   native_cancel=None, keep_wide=False):
        side = preview_side or 'full'
        self.loads.append((side, raw_options.ai_denoise, raw_options.wb_kelvin, raw_options.colour_noise))
        missing = False
        if raw_options.ai_denoise > 0:
            if not self.model:
                if not preview_side:
                    raise raw_denoise.ModelMissing(raw_denoise.MISSING)
                missing = True
            else:
                for done in range(4):
                    if progress is not None:
                        progress('AI RAW 降噪', done, 3)        # (it may raise: the job was cancelled)
                    if not self.gate.wait(60):
                        raise TimeoutError('the test left the network waiting')
                if self.broken:
                    raise RuntimeError('AI RAW 降噪無法執行。')
        image = self.develop(side, replace(raw_options, ai_denoise=0.) if missing else raw_options)
        wide = None
        if preview_side:
            if keep_wide and max(image.shape[:2]) >= preview_side * imaging.WIDE_MIN:
                wide = image
            image = imaging.resize_photo(image, preview_side)
        return Photo(Path(path).name, np.ascontiguousarray(image), self.full[::-1], True, None,
                     AsShotWB(5600, 'camera', False, True), wide, wide.shape[:2] if wide is not None else None, missing)


class Synthetic(unittest.TestCase):
    """The window with a synthetic RAW: runs wherever the tests run."""
    size = 1300, 850
    sensor_size = FULL

    @classmethod
    def setUpClass(cls):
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

    def pump(self, ms=300):
        end = monotonic() + ms / 1000
        while monotonic() < end:
            self.app.processEvents()
            sleep(.004)

    def quiet(self):
        w = self.w
        return (w.current is not None and w.current.photo is not None and not w.preview_running
                and not w.preview_timer.isActive() and w.last_preview == w.preview_revision
                and w.detail_target is None and not w.detail_timer.isActive())

    def sharp(self):
        """The settled preview of the photo's settings and, where the view needs one, its sharp frame."""
        w = self.w
        self.wait(lambda: (self.quiet() and w.preview_pixels is not None and not w.preview_failed
                           and w.current.decoded_options == (w.current.raw, w.current.negative)
                           and (not w.canvas.needs_detail() or (w.detail_revision == w.preview_revision
                                                                and not w._detail_short()))), 'sharp frame')

    def setUp(self):
        import tone_relay.desktop as desktop
        self.desktop = desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.sensor = sensor = Sensor(self.sensor_size)
        self.addCleanup(sensor.gate.set)
        for target, name, stand_in in (
                (desktop, 'load_photo', sensor.load_photo),
                (desktop, 'thumbnail_photo', lambda path, side=112: np.full((side * 2 // 3, side, 3), 30000, np.uint16)),
                (desktop, 'quick_preview', lambda path, side=1600: None),
                (raw_denoise, 'model_path', lambda: (self.folder / 'm.onnx') if sensor.model else None)):
            patcher = patch.object(target, name, stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)
        previous = raw_denoise._CACHE
        self.addCleanup(lambda: raw_denoise.configure_cache(previous))
        self.w = w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                        data_dir=folder.name)
        w.warm_full = False                     # (a machine with four cores would develop ahead: not this test's subject)
        w._alert = lambda title, error: self.fail(f'{title}: {error}')
        w.resize(*self.size)
        w.show()
        self.addCleanup(self.close_window)
        for name in ('DSCF0001.RAF', 'DSCF0002.RAF'):
            (self.folder / name).write_bytes(b'not a camera file: the develop is a stand-in ' + name.encode())
        w.add_files([str(self.folder / 'DSCF0001.RAF')])
        self.sharp()
        self.shot = w.current
        self.knob = w.noise_knobs['ai_denoise']

    def close_window(self):
        w = self.w
        self.sensor.gate.set()
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        # A closed window stays alive in a one-process test run: it does not keep this test's full-size frames.
        w.full_frames = {}
        w.detail_source = w.detail_renderer = None
        w.canvas.detail_before = w.canvas.detail_after = w.canvas.live_after = None
        for shot in w.photos:
            shot.photo = shot.compare_photo = None
        self.sensor.frame = None                # (the test case object lives until the run ends)
        self.sensor.cleaned = {}
        w.deleteLater()

    def let_go_at(self, knob, value):
        knob.slider.setSliderDown(True)
        knob.slider.setValue(value)
        knob.slider.setSliderDown(False)            # emits sliderReleased

    def set_raw(self, title, **values):
        """A change of the develop settings that does not come from the Detail panel (pasted, a Kelvin edit)."""
        w = self.w
        self.assertTrue(w._change_photo(title, raw=replace(w.current.raw, **values)))
        w._sync()
        w._queue_preview()

    def frame(self, side=1560, **values):
        """What the stand-in develop gives for these settings at the preview's size."""
        return imaging.resize_photo(self.sensor.develop(side, replace(LEGACY, **values)), 1560)

    def previews(self):
        return [load for load in self.sensor.loads if load[0] != 'full']

    def test_the_amount_shows_on_the_edited_side_and_the_original_side_stays_without_it(self):
        w, shot, sensor = self.w, self.shot, self.sensor
        self.assertTrue(self.knob.isEnabled())
        plain = self.frame()
        np.testing.assert_array_equal(shot.photo.image, plain)
        first, shown = w.preview_pixels.copy(), []
        stages = w.stage_stack.currentChanged
        stages.connect(shown.append)
        self.addCleanup(stages.disconnect, shown.append)

        self.let_go_at(self.knob, 80)
        self.assertEqual(shot.raw.ai_denoise, .8)
        self.sharp()
        np.testing.assert_array_equal(shot.photo.image, self.frame(ai_denoise=.8))      # the developed photo has it
        self.assertFalse(shot.photo.ai_missing)
        self.assertLess(grain(w.preview_pixels), .5 * grain(first))                     # and so has the picture
        # 原圖 / 比較: the other side is the photo without it (before 2.8 the same frame as the edited side).
        np.testing.assert_array_equal(shot.compare_photo.image, plain)
        self.assertEqual(shot.compare_options, (LEGACY, shot.negative))
        self.assertEqual(self.previews(), [(1560, 0., 0, .25), (1560, .8, 0, .25)])     # developed once, with it
        self.assertEqual(shown, [])                                 # the canvas stayed: no quick look, no reload
        self.assertEqual(w.raw_denoise_row.note.text(), SHOWN['applied'])
        self.assertEqual(w.preview_caption.text(), '預覽處理完成')

        # Another amount: developed again (the real develop mixes the network's kept answer), the original stays.
        self.let_go_at(self.knob, 40)
        self.sharp()
        np.testing.assert_array_equal(shot.photo.image, self.frame(ai_denoise=.4))
        np.testing.assert_array_equal(shot.compare_photo.image, plain)
        # Off again: the frame without it is there already.
        count = len(sensor.loads)
        self.let_go_at(self.knob, 0)
        self.sharp()
        np.testing.assert_array_equal(shot.photo.image, plain)
        np.testing.assert_array_equal(w.preview_pixels, first)
        self.assertEqual(len(sensor.loads), count)
        self.assertEqual(w.raw_denoise_row.note.text(), '')

    def test_it_says_what_it_is_doing_while_the_first_pass_runs_and_the_picture_stays(self):
        w, sensor = self.w, self.sensor
        sensor.gate.clear()
        self.let_go_at(self.knob, 80)
        self.wait(lambda: w.preview_caption.text().startswith('AI RAW 降噪'), 'the stage in the status line')
        self.assertIn(' / 3', w.preview_caption.text())
        self.assertTrue(w.preview_bar.isVisible())
        self.assertFalse(w.stop_preview.isHidden())                 # it can be stopped
        self.assertEqual(w.raw_denoise_row.note.text(), SHOWN['pending'])
        self.assertIs(w.stage_stack.currentWidget(), w.canvas)
        sensor.gate.set()
        self.sharp()
        self.assertEqual(w.raw_denoise_row.note.text(), SHOWN['applied'])

    def test_a_failure_is_said_and_not_tried_again_by_itself(self):
        w, shot, sensor = self.w, self.shot, self.sensor
        plain = shot.photo.image
        sensor.broken = True
        self.let_go_at(self.knob, 80)
        self.wait(lambda: self.quiet() and w.preview_failed, 'the failure')
        self.assertEqual(w.preview_caption.text(), '預覽處理失敗')
        self.assertIn('AI RAW 降噪無法執行', w.status.text())
        self.assertFalse(w.retry_preview.isHidden())
        self.assertEqual(w.raw_denoise_row.note.text(), SHOWN['failed'])
        self.assertIs(shot.photo.image, plain)                      # what is on screen is still the old frame,
        self.assertNotEqual(shot.decoded_options, (shot.raw, shot.negative))    # and it is not taken for the new one
        count = len(sensor.loads)
        self.pump(500)
        self.assertEqual(len(sensor.loads), count)                  # no loop
        sensor.broken = False
        w.retry_preview.click()
        self.sharp()
        np.testing.assert_array_equal(shot.photo.image, self.frame(ai_denoise=.8))

    def test_the_full_size_frame_of_the_100_percent_view_follows_the_amount(self):
        w, shot, sensor, canvas = self.w, self.shot, self.sensor, self.w.canvas
        plain = sensor.develop('full', LEGACY)
        self.let_go_at(self.knob, 80)
        self.sharp()
        canvas.actual_size()
        self.sharp()
        self.assertEqual(w.detail_level, 'full')
        np.testing.assert_array_equal(canvas.detail_after.pixels, sensor.develop('full', replace(LEGACY, ai_denoise=.8)))
        np.testing.assert_array_equal(canvas.detail_before.pixels, plain)        # 原圖 at 100 %: without it
        self.assertEqual(w.preview_caption.text(), '原尺寸預覽完成')
        self.assertEqual(sorted(load[1] for load in sensor.loads if load[0] == 'full'), [0., .8])
        # Another amount while zoomed in: the frame is developed again and the old one is not shown for it.
        old = canvas.detail_after
        self.let_go_at(self.knob, 30)
        self.sharp()
        self.assertIsNot(canvas.detail_after, old)
        np.testing.assert_array_equal(canvas.detail_after.pixels, sensor.develop('full', replace(LEGACY, ai_denoise=.3)))
        np.testing.assert_array_equal(canvas.detail_before.pixels, plain)
        self.assertEqual([load[1] for load in sensor.loads if load[0] == 'full'].count(0.), 1)   # (not developed twice)
        # A drag frame of the zoomed-in view is cut from that frame.
        plan = w._live_plan(shot)
        self.assertIsNotNone(plan[2])
        self.assertIs(plan[2][0].image, w.detail_source)
        self.assertIs(plan[1].image, shot.photo.image)

    def test_a_drag_of_another_slider_works_on_the_frame_that_has_it(self):
        from tone_relay.widgets import Knob
        w, shot = self.w, self.shot
        self.let_go_at(self.knob, 80)
        self.sharp()
        exposure = next(k for k in w.findChildren(Knob) if k.name == '曝光度' and k.isEnabled())
        exposure.slider.setSliderDown(True)
        self.addCleanup(exposure.slider.setSliderDown, False)
        revision = w.live_revision
        exposure.slider.setValue(exposure.slider.value() + 30)
        self.wait(lambda: w.live_revision > revision and not w.live_running, 'drag frame')
        self.assertIs(w.preview_renderer.base.image, shot.photo.image)          # the base of the drag frames
        np.testing.assert_array_equal(shot.photo.image, self.frame(ai_denoise=.8))
        image = w.canvas.after if w.canvas.live_after is None else None
        if image is not None:                                                   # (a fit view at device pixels: a tile)
            rows = np.frombuffer(image.constBits(), np.uint16).reshape(image.height(), image.bytesPerLine() // 2)
            pixels = rows[:, :image.width() * 4].reshape(image.height(), image.width(), 4)[..., :3]
            self.assertLess(grain(pixels), .6 * grain(imaging.resize_photo(self.frame(), max(pixels.shape[:2]))))
        exposure.slider.setSliderDown(False)
        self.sharp()

    def test_a_drag_of_the_raw_white_balance_works_on_the_frame_that_has_it(self):
        """The fast path of a Kelvin drag (`quick_kelvin_preview`, `KelvinPreview`) starts from the developed photo."""
        w, shot, desktop = self.w, self.shot, self.desktop
        self.let_go_at(self.knob, 80)
        self.sharp()
        developed, sources = shot.photo.image, []
        real = desktop.quick_kelvin_preview
        with patch.object(desktop, 'quick_kelvin_preview', lambda image, *rest: sources.append(image) or real(image, *rest)):
            self.assertFalse(w.kelvin_knob.isHidden())
            w.kelvin_knob.slider.setSliderDown(True)
            self.addCleanup(w.kelvin_knob.slider.setSliderDown, False)
            revision = w.live_revision
            w.kelvin_knob.slider.setValue(4200)
            self.wait(lambda: w.live_revision > revision and not w.live_running, 'drag frame')
            self.assertEqual(w._kelvin_change(shot), (5600, 4200))
            self.assertIs(shot.photo.image, developed)              # nothing is developed during the drag
            self.assertIs(w.preview_renderer.base.image, developed)
            self.assertTrue(all(image is developed for image in sources))
            w.kelvin_knob.slider.setSliderDown(False)
            self.sharp()
        np.testing.assert_array_equal(shot.photo.image, self.frame(ai_denoise=.8, wb_kelvin=4200))  # let go: both
        np.testing.assert_array_equal(shot.compare_photo.image, self.frame())                       # 原圖: neither
        self.assertEqual(self.previews()[-1], (1560, .8, 4200, .25))

    def test_a_photo_read_ahead_has_it_and_a_photo_kept_is_shown_with_it(self):
        w, first, sensor = self.w, self.shot, self.sensor
        self.let_go_at(self.knob, 80)
        self.sharp()
        # A second photo whose settings ask for it (from the catalog, say) is read ahead of the view.
        path = (self.folder / 'DSCF0002.RAF').resolve()
        w._register_photos((path,), {}, {})
        second = w.photo_index[path]
        second.raw, second.settings_ready = replace(LEGACY, ai_denoise=.6), True
        w._display_photos((*w.display_paths, path))                 # in the strip, beside the photo on screen
        self.assertIs(w.current, first)
        self.assertEqual(w.photos, [first, second])
        w._prefetch_neighbours()
        self.wait(lambda: second.photo is not None and not w.loading, 'read ahead')
        np.testing.assert_array_equal(second.photo.image, self.frame(ai_denoise=.6))
        np.testing.assert_array_equal(second.compare_photo.image, self.frame())
        self.assertEqual(second.compare_options, (LEGACY, second.negative))
        count = len(sensor.loads)
        w.list.setCurrentItem(second.entry)
        self.wait(lambda: w.current is second, 'second photo')
        self.sharp()
        self.assertLess(grain(w.preview_pixels), .7 * grain(self.frame()))
        # Back to the first: its kept preview is shown, with the step, without developing anything.
        w.list.setCurrentItem(first.entry)
        self.wait(lambda: w.current is first, 'first photo')
        self.sharp()
        np.testing.assert_array_equal(first.photo.image, self.frame(ai_denoise=.8))
        np.testing.assert_array_equal(first.compare_photo.image, self.frame())
        self.assertLess(grain(w.preview_pixels), .5 * grain(self.frame()))
        self.assertEqual(len(sensor.loads), count)

    def test_the_one_pass_x_trans_switch_shows_the_photo_again_with_it(self):
        w, shot, sensor = self.w, self.shot, self.sensor
        self.addCleanup(os.environ.__setitem__ if 'TONERELAY_XTRANS_PASSES' in os.environ else os.environ.pop,
                        'TONERELAY_XTRANS_PASSES', os.environ.get('TONERELAY_XTRANS_PASSES'))
        self.let_go_at(self.knob, 80)
        self.sharp()
        w.canvas.actual_size()
        self.sharp()
        full = [load for load in sensor.loads if load[0] == 'full']
        self.assertEqual(sorted(load[1] for load in full), [0., .8])
        # The other way of developing full-size frames, whichever is the default: the frames are dropped.
        w._set_xtrans_fast(not w.xtrans_fast_action.isChecked())
        self.sharp()
        w.canvas.actual_size()
        self.sharp()
        np.testing.assert_array_equal(shot.photo.image, self.frame(ai_denoise=.8))
        np.testing.assert_array_equal(w.canvas.detail_after.pixels, sensor.develop('full', replace(LEGACY, ai_denoise=.8)))
        np.testing.assert_array_equal(w.canvas.detail_before.pixels, sensor.develop('full', LEGACY))
        self.assertEqual(len([load for load in sensor.loads if load[0] == 'full']), 2 * len(full))

    def test_the_white_balance_going_back_to_as_shot_keeps_the_noise_reduction(self):
        """Kelvin edit, then the amount, then Kelvin back to As Shot: the frame from before the amount was shown."""
        w, shot, sensor = self.w, self.shot, self.sensor
        self.set_raw('RAW 色溫', wb_kelvin=4200)
        self.sharp()
        self.let_go_at(self.knob, 80)
        self.sharp()
        np.testing.assert_array_equal(shot.photo.image, self.frame(ai_denoise=.8, wb_kelvin=4200))
        np.testing.assert_array_equal(shot.compare_photo.image, self.frame())
        self.set_raw('RAW 色溫', wb_kelvin=0)
        self.sharp()
        np.testing.assert_array_equal(shot.photo.image, self.frame(ai_denoise=.8))
        self.assertLess(grain(w.preview_pixels), .5 * grain(self.frame()))
        self.assertEqual(self.previews()[-1], (1560, .8, 0, .25))

    def test_the_original_side_follows_the_other_noise_amounts_and_is_never_taken_for_another_frame(self):
        w, shot, sensor = self.w, self.shot, self.sensor
        self.let_go_at(self.knob, 80)
        self.sharp()
        self.let_go_at(w.noise_knobs['colour_noise'], 60)
        self.sharp()
        np.testing.assert_array_equal(shot.photo.image, self.frame(ai_denoise=.8, colour_noise=.6))
        np.testing.assert_array_equal(shot.compare_photo.image, self.frame(colour_noise=.6))   # developed again
        self.assertEqual(shot.compare_options, (replace(LEGACY, colour_noise=.6), shot.negative))
        self.assertEqual(self.previews()[-2:], [(1560, .8, 0, .6), (1560, 0., 0, .6)])
        self.let_go_at(self.knob, 0)                                # the frame without it is the photo now:
        self.sharp()
        np.testing.assert_array_equal(shot.photo.image, self.frame(colour_noise=.6))    # the one of these amounts
        # The same beside a Kelvin edit, without the AI step (the fault was there before the AI step existed).
        self.set_raw('RAW 色溫', wb_kelvin=4200)
        self.sharp()
        self.let_go_at(w.noise_knobs['colour_noise'], 10)
        self.sharp()
        np.testing.assert_array_equal(shot.compare_photo.image, self.frame(colour_noise=.1))
        self.set_raw('RAW 色溫', wb_kelvin=0)
        self.sharp()
        np.testing.assert_array_equal(shot.photo.image, self.frame(colour_noise=.1))

    def test_without_the_model_the_picture_says_so_and_is_developed_again_when_the_model_arrives(self):
        w, shot, sensor = self.w, self.shot, self.sensor
        sensor.model = False
        self.set_raw('貼上設定', ai_denoise=.8)                     # (the slider itself would offer the download)
        self.sharp()
        self.assertTrue(shot.photo.ai_missing)
        np.testing.assert_array_equal(shot.photo.image, self.frame())
        self.assertEqual(w.preview_caption.text(), '預覽處理完成 · AI RAW 降噪未套用（模型未安裝）')
        self.assertIn('模型未安裝', w.raw_denoise_row.note.text())
        count = len(sensor.loads)
        w._queue_preview()                                          # an edit: nothing to develop again without it
        self.sharp()
        self.pump(300)
        self.assertEqual(len(sensor.loads), count)
        # The model arrives through the button under the slider (no amount comes with it).
        with patch.object(QMessageBox, 'exec', lambda box: QMessageBox.StandardButton.Yes), \
                patch.object(ModelStore, 'install', lambda store, model, **options: setattr(sensor, 'model', True)):
            w.raw_denoise_row.get_model()
            self.wait(lambda: w.raw_denoise_row.cancel is None and len(sensor.loads) > count, 'developed again')
        self.sharp()
        self.assertFalse(shot.photo.ai_missing)
        np.testing.assert_array_equal(shot.photo.image, self.frame(ai_denoise=.8))
        self.assertEqual(w.preview_caption.text(), '預覽處理完成')
        self.assertEqual(w.raw_denoise_row.note.text(), SHOWN['applied'])

    def test_a_photo_kept_from_before_the_model_arrived_is_developed_again_when_it_is_shown(self):
        w, sensor = self.w, self.sensor
        sensor.model = False
        self.set_raw('貼上設定', ai_denoise=.8)
        self.sharp()
        first = self.shot
        w.add_files([str(self.folder / 'DSCF0002.RAF')])
        self.wait(lambda: w.current is not first, 'second photo')
        self.sharp()
        self.assertTrue(first.photo is not None and first.photo.ai_missing)     # kept, without the step
        sensor.model = True                     # (installed in the model dialog, say)
        w.list.setCurrentItem(first.entry)
        self.wait(lambda: w.current is first, 'first photo again')
        self.sharp()
        self.wait(lambda: not first.photo.ai_missing, 'developed with the model')
        self.sharp()
        np.testing.assert_array_equal(first.photo.image, self.frame(ai_denoise=.8))

    def test_a_closed_window_starts_nothing(self):
        w, sensor = self.w, self.sensor
        sensor.model = False
        self.set_raw('貼上設定', ai_denoise=.8)
        self.sharp()
        self.close_window()
        self.assertTrue(w.closed)
        sensor.model = True
        count, revision = len(sensor.loads), w.preview_revision
        w._raw_denoise_model_arrived()
        self.pump(300)
        self.assertEqual((len(sensor.loads), w.preview_revision, len(w.jobs)), (count, revision, 0))


class LargeView(Synthetic):
    """A fit view with more device pixels than the preview has (a HiDPI display): drawn from the half-size frame."""
    size = 2600, 1700
    sensor_size = 3600, 5400            # (its half-size frame holds the view: nothing is developed at full size)

    def test_the_half_size_frame_of_a_large_fit_view_follows_the_amount(self):
        w, shot, sensor, canvas = self.w, self.shot, self.sensor, self.w.canvas
        self.assertTrue(canvas.needs_detail())
        self.assertEqual(w.detail_level, 'wide')
        half = sensor.develop(1560, LEGACY)
        np.testing.assert_array_equal(canvas.detail_after.pixels, half)
        self.let_go_at(self.knob, 80)
        self.sharp()
        self.assertEqual(w.detail_level, 'wide')
        np.testing.assert_array_equal(canvas.detail_after.pixels, sensor.develop(1560, replace(LEGACY, ai_denoise=.8)))
        np.testing.assert_array_equal(canvas.detail_before.pixels, half)
        self.assertEqual([load for load in sensor.loads if load[0] == 'full'], [])

    # (The other tests of the class above run at this size too; they do not depend on it.)
    test_the_amount_shows_on_the_edited_side_and_the_original_side_stays_without_it = None
    test_it_says_what_it_is_doing_while_the_first_pass_runs_and_the_picture_stays = None
    test_a_failure_is_said_and_not_tried_again_by_itself = None
    test_the_full_size_frame_of_the_100_percent_view_follows_the_amount = None
    test_a_drag_of_another_slider_works_on_the_frame_that_has_it = None
    test_the_white_balance_going_back_to_as_shot_keeps_the_noise_reduction = None
    test_the_original_side_follows_the_other_noise_amounts_and_is_never_taken_for_another_frame = None
    test_without_the_model_the_picture_says_so_and_is_developed_again_when_the_model_arrives = None
    test_a_photo_kept_from_before_the_model_arrived_is_developed_again_when_it_is_shown = None
    test_a_closed_window_starts_nothing = None
    test_a_drag_of_the_raw_white_balance_works_on_the_frame_that_has_it = None
    test_a_photo_read_ahead_has_it_and_a_photo_kept_is_shown_with_it = None
    test_the_one_pass_x_trans_switch_shows_the_photo_again_with_it = None


class Pieces(unittest.TestCase):
    def test_the_original_side_is_as_shot_and_without_the_ai_step_only(self):
        from tone_relay.desktop import _comparison_options, _same_frame
        raw = replace(LEGACY, wb_kelvin=4200, ai_denoise=.8, colour_noise=.6, luma_noise=.3, sharpen=.9)
        self.assertEqual(_comparison_options((raw, 'negative')),
                         (replace(LEGACY, colour_noise=.6, luma_noise=.3, sharpen=.9), 'negative'))
        self.assertEqual(_comparison_options((LEGACY, None)), (LEGACY, None))
        self.assertTrue(_same_frame(LEGACY, raw))                   # the canvas stays for all of these

    def test_the_develop_notes_on_its_own_thread_that_it_left_the_step_out(self):
        raw_denoise.take_skipped()
        self.assertFalse(raw_denoise.take_skipped())
        raw_denoise.note_skipped()
        seen = []
        other = Thread(target=lambda: seen.append(raw_denoise.take_skipped()))
        other.start()
        other.join()
        self.assertEqual(seen, [False])
        self.assertTrue(raw_denoise.take_skipped())
        self.assertFalse(raw_denoise.take_skipped())                # asked once
        self.assertFalse(Photo('a', np.zeros((2, 2, 3), np.uint16), (2, 2), True).ai_missing)

    def test_what_it_says_is_there_in_the_other_languages(self):
        from tone_relay import i18n
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        texts = [*SHOWN.values(), '預覽處理完成 · AI RAW 降噪未套用（模型未安裝）',
                 '原尺寸預覽完成 · AI RAW 降噪未套用（模型未安裝）']
        for language in ('en', 'zh-Hans'):
            i18n.set_language(language)
            for text in texts:
                self.assertNotEqual(i18n.tr(text), text, (language, text))
        self.assertEqual(i18n.tr(texts[3]), '预览处理完成 · AI RAW 降噪未应用（模型未安装）')

    def develop(self, preview_side, model, **options):
        """`imaging._develop` as far as the step's settings go, on a frame no camera made."""
        from types import SimpleNamespace
        raw = SimpleNamespace(sizes=SimpleNamespace(width=40, height=30, flip=0))
        frame = np.zeros((30, 40, 3), np.uint16)
        with TemporaryDirectory() as folder:
            source = Path(folder) / 'a.RAF'
            source.write_bytes(b'raw')
            with patch.object(raw_denoise, 'model_path', lambda: Path(folder) / 'm.onnx' if model else None), \
                    patch.object(imaging.lens_sources, 'look', lambda *a: (None, None)), \
                    patch.object(imaging, 'develop_camera_raw', return_value=frame) as develop:
                imaging._develop(raw, preview_side, True, lens_source=source, **options)
        return develop.call_args

    def test_a_preview_is_developed_with_the_step_at_its_amount_and_its_own_kept_answer(self):
        raw_denoise.take_skipped()
        preview, full = self.develop(1560, True, ai_denoise=.8), self.develop(None, True, ai_denoise=.8)
        self.assertEqual((preview.args[1], preview.kwargs['ai_denoise']), (True, .8))   # half size, the amount
        self.assertEqual((full.args[1], full.kwargs['ai_denoise']), (False, .8))
        self.assertTrue(preview.kwargs['ai_key'] and full.kwargs['ai_key'])
        self.assertNotEqual(preview.kwargs['ai_key'], full.kwargs['ai_key'])            # one answer per size
        self.assertFalse(raw_denoise.take_skipped())
        self.assertIsNone(self.develop(1560, True, ai_denoise=0.).kwargs['ai_key'])

    def test_without_the_model_a_preview_goes_on_and_says_so_and_a_full_size_frame_is_refused(self):
        raw_denoise.take_skipped()
        call = self.develop(1560, False, ai_denoise=.8)
        self.assertEqual(call.kwargs['ai_denoise'], 0.)
        self.assertTrue(raw_denoise.take_skipped())
        with self.assertRaises(raw_denoise.ModelMissing):
            self.develop(None, False, ai_denoise=.8)
        self.develop(1560, False, ai_denoise=0.)
        self.assertFalse(raw_denoise.take_skipped())                # nothing was asked for: nothing is missing


class SharedFrame(unittest.TestCase):
    """`desktop.FullFrame`: one develop for the zoomed view and the warm-up; the one that waits hears about it."""

    def setUp(self):
        import tone_relay.desktop as desktop
        self.started, self.go, self.calls = Event(), Event(), []

        def develop(path, preview_side=None, *, raw_options=None, negative=None, progress=None, **_):
            self.calls.append(path)
            self.started.set()
            if not self.go.wait(30):
                raise TimeoutError
            for done in range(3):
                progress('AI RAW 降噪', done, 2)
            return Photo('a', np.zeros((4, 6, 3), np.uint16), (6, 4), True)
        patcher = patch.object(desktop, 'load_photo', develop)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.go.set)
        self.frame = desktop.FullFrame(Path('a.RAF'), (LEGACY, None))

    def test_a_caller_that_waits_is_told_about_the_develop_another_one_runs(self):
        results, heard = [], []
        ahead = Thread(target=lambda: results.append(self.frame.get()))             # the warm-up: no listener
        ahead.start()
        self.assertTrue(self.started.wait(30))
        view = Thread(target=lambda: results.append(self.frame.get(lambda *event: heard.append(event))))
        view.start()
        end = monotonic() + 30
        while self.frame._watch is None and monotonic() < end:
            sleep(.002)
        self.go.set()
        ahead.join(30)
        view.join(30)
        self.assertEqual(heard, [('AI RAW 降噪', 0, 2), ('AI RAW 降噪', 1, 2), ('AI RAW 降噪', 2, 2)])
        self.assertEqual(len(self.calls), 1)                        # developed once
        self.assertIs(results[0], results[1])
        self.assertIsNone(self.frame._watch)

    def test_a_listener_that_gave_up_does_not_stop_the_other_callers_develop(self):
        def gone(*event):
            raise RuntimeError('cancelled')
        results = []
        ahead = Thread(target=lambda: results.append(self.frame.get()))
        ahead.start()
        self.assertTrue(self.started.wait(30))
        errors = []

        def view():
            try:
                results.append(self.frame.get(gone))
            except RuntimeError as error:           # (it would be its own develop that it stops)
                errors.append(error)
        waiting = Thread(target=view)
        waiting.start()
        end = monotonic() + 30
        while self.frame._watch is None and monotonic() < end:
            sleep(.002)
        self.go.set()
        ahead.join(30)
        waiting.join(30)
        self.assertEqual((len(results), errors, len(self.calls)), (2, [], 1))

    def test_the_caller_that_develops_can_stop_it(self):
        def stop(*event):
            raise KeyboardInterrupt
        self.go.set()
        with self.assertRaises(KeyboardInterrupt):
            self.frame.get(stop)
        self.assertIsNone(self.frame.pixels)
        self.assertIsNone(self.frame._watch)


@unittest.skipUnless((QA / 'X-T5.RAF').is_file(), 'needs TR_RAW_QA/X-T5.RAF (scripts/fetch_raw_qa.py)')
class CameraFile(Synthetic):
    """The same main route with the real develop of the CC0 X-T5 file; the network is a stand-in that blurs."""

    def setUp(self):
        import tone_relay.desktop as desktop
        self.desktop = desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.sensor = Sensor.__new__(Sensor)            # (only the gate, for `close_window`)
        self.sensor.gate, self.sensor.cleaned = Event(), {}
        self.tiles, self.loads = [], []

        def blur(tile, path, gpu):
            self.tiles.append(1)
            return np.stack([cv2.GaussianBlur(tile[0, channel], (0, 0), 3.) for channel in range(3)]), CPU
        real = desktop.load_photo

        def counted(path, preview_side=None, **options):
            self.loads.append((preview_side or 'full', options['raw_options'].ai_denoise))
            return real(path, preview_side, **options)
        for target, name, stand_in in ((raw_denoise, 'model_path', lambda: self.folder / 'm.onnx'),
                                       (raw_denoise, '_gpu', lambda: False), (raw_denoise, '_infer', blur),
                                       (desktop, 'load_photo', counted)):
            patcher = patch.object(target, name, stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)
        previous = raw_denoise._CACHE
        self.addCleanup(lambda: raw_denoise.configure_cache(previous))
        self.w = w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                        data_dir=folder.name)
        w.warm_full = False
        w._alert = lambda title, error: self.fail(f'{title}: {error}')
        w.resize(*self.size)
        w.show()
        self.addCleanup(self.close_window)
        target = self.folder / 'DSCF0001.RAF'
        shutil.copyfile(QA / 'X-T5.RAF', target)
        w.add_files([str(target)])
        self.sharp()
        self.shot = w.current
        self.knob = w.noise_knobs['ai_denoise']

    def wait(self, predicate, message, seconds=600):
        super().wait(predicate, message, seconds)

    def test_the_preview_has_it_and_the_original_side_does_not(self):
        w, shot = self.w, self.shot
        plain, first = shot.photo.image.copy(), w.preview_pixels.copy()
        self.let_go_at(self.knob, 80)
        self.sharp()
        half = len(self.tiles)
        self.assertGreater(half, 20)                                # the network saw the half-size frame
        self.assertFalse(shot.photo.ai_missing)
        self.assertLess(grain(w.preview_pixels), .7 * grain(first))
        np.testing.assert_array_equal(shot.compare_photo.image, plain)
        self.assertEqual(self.loads, [(1560, 0.), (1560, .8)])
        at_80 = w.preview_pixels.copy()
        # Another amount: the kept answer is mixed, the network does not run again.
        self.let_go_at(self.knob, 40)
        self.sharp()
        self.assertEqual(len(self.tiles), half)
        self.assertGreater(grain(w.preview_pixels), grain(at_80))
        self.assertLess(grain(w.preview_pixels), grain(first))
        self.let_go_at(self.knob, 80)
        self.sharp()
        np.testing.assert_array_equal(w.preview_pixels, at_80)

    def test_the_100_percent_view_has_it_and_its_original_side_does_not(self):
        w, canvas = self.w, self.w.canvas
        self.let_go_at(self.knob, 80)
        self.sharp()
        half = len(self.tiles)
        canvas.actual_size()
        self.sharp()
        self.assertEqual(w.detail_level, 'full')
        self.assertGreater(len(self.tiles), half + 100)             # the network saw the full-size frame
        centre = np.s_[2000:2800, 3200:4400]
        after, before = canvas.detail_after.pixels[centre], canvas.detail_before.pixels[centre]
        self.assertLess(grain(after), .7 * grain(before))
        self.assertEqual(sorted(load[1] for load in self.loads if load[0] == 'full'), [0., .8])

    def test_without_the_model_the_loaded_photo_says_that_the_step_is_missing(self):
        options = replace(LEGACY, ai_denoise=.8)
        with patch.object(raw_denoise, 'model_path', lambda: None):
            self.assertTrue(imaging.load_photo(QA / 'X-T5.RAF', 600, raw_options=options).ai_missing)
        self.assertFalse(imaging.load_photo(QA / 'X-T5.RAF', 600).ai_missing)

    test_the_amount_shows_on_the_edited_side_and_the_original_side_stays_without_it = None
    test_it_says_what_it_is_doing_while_the_first_pass_runs_and_the_picture_stays = None
    test_a_failure_is_said_and_not_tried_again_by_itself = None
    test_the_full_size_frame_of_the_100_percent_view_follows_the_amount = None
    test_a_drag_of_another_slider_works_on_the_frame_that_has_it = None
    test_the_white_balance_going_back_to_as_shot_keeps_the_noise_reduction = None
    test_the_original_side_follows_the_other_noise_amounts_and_is_never_taken_for_another_frame = None
    test_without_the_model_the_picture_says_so_and_is_developed_again_when_the_model_arrives = None
    test_a_photo_kept_from_before_the_model_arrived_is_developed_again_when_it_is_shown = None
    test_a_closed_window_starts_nothing = None
    test_a_drag_of_the_raw_white_balance_works_on_the_frame_that_has_it = None
    test_a_photo_read_ahead_has_it_and_a_photo_kept_is_shown_with_it = None
    test_the_one_pass_x_trans_switch_shows_the_photo_again_with_it = None


if __name__ == '__main__':
    unittest.main()
