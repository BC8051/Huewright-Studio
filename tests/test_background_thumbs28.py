"""Studio 2.8 (2026-12-24): thumbnails of photos whose settings changed without being shown.

Gap of the 2.5 "edited" badge: an edited photo's thumbnail was the settled preview of the photo on screen, so
a photo that got its settings another way (settings pasted onto a selection, a selection reset, a catalog whose
kept picture had been trimmed) carried the badge but the plain thumbnail until it was opened.

Now the window draws such a thumbnail in the background: one photo at a time, only while the editor is idle,
with the photo's own settings, geometry and crop, small (tone_relay/look_thumbnail.py). It stops when work
begins and when the window is closed, a photo that failed is not tried again, and settings that need a model
or an analysis of the photo are not drawn (the plain thumbnail stays, with the badge).
"""
from concurrent.futures import CancelledError
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import look_thumbnail, photo_grid  # noqa: E402
from tone_relay.edit_state import EditSettings, look_digest  # noqa: E402
from tone_relay.geometry import Geometry  # noqa: E402
from tone_relay.imaging import LightMask  # noqa: E402
from tone_relay.retouch import Stroke  # noqa: E402


def colourful(width=600, height=400, turn=0):
    y, x = np.mgrid[0:height, 0:width]
    return np.stack([x / width * 200 + 30, y / height * 180 + 40, (x + y + 60 * turn) % 160 + 60], -1).astype(np.uint8)


def spread(pixels):
    """How colourful a picture is: the mean spread of its channels (0 for a grey picture)."""
    pixels = np.asarray(pixels).astype(int)
    return float((pixels.max(2) - pixels.min(2)).mean())


def colour(icon):
    image = icon.pixmap(168, 168).toImage().convertToFormat(QImage.Format.Format_RGB888)
    rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    return spread(rows[:, :image.width() * 3].reshape(image.height(), image.width(), 3))


def grey(settings):
    return replace(settings, grade=replace(settings.grade, saturation=-1.))


class Drawn(unittest.TestCase):
    """look_thumbnail: what is drawn, what is left out, what is not drawn at all."""

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name).resolve() / 'a.jpg'
        Image.fromarray(colourful()).save(self.path, quality=92)

    def test_the_settings_are_drawn_small(self):
        from tone_relay.color_gpu import accelerator
        used = []
        with patch.object(accelerator, 'apply', lambda *args, **kwargs: used.append(1)):
            plain = look_thumbnail.render(self.path, EditSettings())
            self.assertEqual((plain.dtype, plain.shape), (np.uint16, (112, 168, 3)))
            self.assertGreater(spread(plain >> 8), 40)
            self.assertLess(spread(look_thumbnail.render(self.path, grey(EditSettings())) >> 8), 6)
            vignette = replace(EditSettings(), optics=replace(EditSettings().optics, vignette=.8))
            dark = look_thumbnail.render(self.path, vignette)       # (an effect: the tile loop, not the direct core)
            self.assertLess(int(dark[:8, :8].mean()), int(plain[:8, :8].mean()) - 2000)
        self.assertEqual(used, [])              # the graphics device is left to the photo on screen

    def test_crop_and_geometry_are_those_of_the_photo(self):
        cropped = look_thumbnail.render(self.path, replace(EditSettings(), crop=(.25, 0., .75, 1.)))
        self.assertEqual(cropped.shape[:2], (168, 126))             # half the width of a 3 : 2 picture, upright
        turned = look_thumbnail.render(self.path, replace(EditSettings(), geometry=Geometry(turns=1)))
        self.assertEqual(turned.shape[:2], (168, 112))
        plain = look_thumbnail.render(self.path, EditSettings())
        # A quarter turn clockwise: the picture's left edge is the thumbnail's top edge.
        self.assertLess(np.abs(turned[2].astype(int) - plain[::-1, 2].astype(int)).mean(), 1500)

    def test_the_last_step_is_the_one_the_preview_thumbnail_uses(self):
        frame = np.zeros((400, 600, 3), np.uint16)
        frame[:, 300:] = 60000
        self.assertEqual(look_thumbnail.view(frame, Geometry(), (0., 0., 1., 1.)).shape, (112, 168, 3))
        right = look_thumbnail.view(frame, Geometry(), (.5, 0., 1., 1.))
        self.assertEqual(right.shape, (168, 126, 3))
        self.assertGreater(right.min(), 59000)
        small = np.zeros((40, 60, 3), np.uint16)
        self.assertEqual(look_thumbnail.view(small, Geometry(), (0., 0., 1., 1.)).shape, (40, 60, 3))  # never enlarged

    def test_it_stops_between_two_steps(self):
        with self.assertRaises(CancelledError):
            look_thumbnail.render(self.path, EditSettings(), cancelled=lambda: True)
        asked = []

        def after_two():
            asked.append(1)
            return len(asked) > 2
        with self.assertRaises(CancelledError):
            look_thumbnail.render(self.path, grey(EditSettings()), cancelled=after_two)

    def test_the_denoisers_are_left_out_and_the_rest_is_drawn(self):
        plain = EditSettings()
        both = replace(grey(plain), optics=replace(plain.optics, denoise=.5),
                       raw=replace(plain.raw, ai_denoise=.8))
        drawn, why = look_thumbnail.plan(both)
        self.assertEqual(why, '')
        self.assertEqual((drawn.optics.denoise, drawn.raw.ai_denoise), (0., 0.))
        self.assertEqual(drawn.grade.saturation, -1.)
        self.assertEqual(replace(drawn.optics, denoise=.5), both.optics)       # nothing else of it changes
        self.assertEqual(replace(drawn.raw, ai_denoise=.8), both.raw)
        self.assertIs(look_thumbnail.plan(plain)[0], plain)
        calls = []
        import tone_relay.preview as preview
        real = preview.denoise_rgb
        preview.denoise_rgb = lambda *args, **kwargs: calls.append(1) or real(*args, **kwargs)
        self.addCleanup(setattr, preview, 'denoise_rgb', real)
        self.assertLess(spread(look_thumbnail.render(self.path, both) >> 8), 6)
        self.assertEqual(calls, [])                                 # no network ran for the thumbnail

    def test_settings_that_need_a_model_or_an_analysis_are_not_drawn(self):
        from tone_relay.creative_rays import default_scene
        research = patch.dict(os.environ, {'TONERELAY_PORTRAIT_V2_RESEARCH': '1'})  # (Portrait V2 is off without it)
        research.start()
        self.addCleanup(research.stop)
        plain = EditSettings()
        optics, portrait = plain.optics, plain.portrait
        cases = {
            'lens blur': replace(plain, optics=replace(optics, lens=replace(optics.lens, enabled=True, amount=.5))),
            'creative rays': replace(plain, optics=replace(optics, rays=replace(optics.rays, enabled=True)
                                                           .with_scene(default_scene()))),
            'portrait retouch': replace(plain, portrait=replace(portrait, smooth=.4)),
            'portrait v2': replace(plain, portrait=replace(portrait, v2=replace(portrait.v2, enabled=True)
                                                           .with_value('smooth', .5))),
            'ai removal': replace(plain, strokes=(Stroke('ai_remove', ((.5, .5),), .05, 1.),)),
            'ai mask': replace(plain, optics=replace(optics, masks=(LightMask('subject', (0., 0.), (1., 1.), exposure=.5),))),
            'depth': replace(plain, optics=replace(optics, relight=.5)),
        }
        for why, settings in cases.items():
            with self.subTest(why):
                if why == 'lens blur':
                    self.assertTrue(settings.optics.lens.active)
                if why == 'creative rays':
                    self.assertTrue(settings.optics.rays.active)
                if why == 'portrait v2':
                    self.assertTrue(settings.portrait.v2.active)
                self.assertEqual(look_thumbnail.plan(settings), (None, why))
                with self.assertRaises(ValueError):
                    look_thumbnail.render(self.path, settings)
        # What a brush or a gradient does without a network is drawn.
        light = replace(plain, strokes=(Stroke('dodge', ((.5, .5),), .05, 1.),),
                        optics=replace(optics, vignette=.4, masks=(LightMask('linear', (0., 0.), (1., 1.), exposure=.5),)))
        self.assertIsNotNone(look_thumbnail.plan(light)[0])
        self.assertEqual(look_thumbnail.render(self.path, light).shape, (112, 168, 3))


class Window(unittest.TestCase):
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

    def spin(self, seconds):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            sleep(.004)

    def settled(self, w):
        self.wait(lambda: (w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                           and not w.preview_running and w.last_preview == w.preview_revision), 'settled preview')

    def idle(self, w):
        self.wait(lambda: not w.jobs and not w.thumbnail_running and not w.thumbnail_timer.isActive()
                  and not w.loading, 'thumbnails and jobs')

    def window(self):
        import tone_relay.desktop as desktop
        w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                               data_dir=str(self.folder))
        w._alert = lambda title, error: self.fail(f'{title}: {error}')
        w.show()
        self.addCleanup(self.close_window, w)
        w.add_files(self.names)
        self.wait(lambda: len(w.photos) == len(self.names), 'photos listed')
        return w

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.names = []
        for index in range(4):
            Image.fromarray(colourful(turn=index)).save(self.folder / f'p{index}.jpg', quality=92)
            self.names.append(str(self.folder / f'p{index}.jpg'))
        # Every background render of this test, by file name (the real one runs unless a test replaces it).
        self.renders = []
        real = look_thumbnail.render

        def counted(path, settings, **kwargs):
            self.renders.append(Path(path).name)
            return self.render(path, settings, **kwargs)
        self.render = real
        look_thumbnail.render = counted
        self.addCleanup(setattr, look_thumbnail, 'render', real)

    def close_window(self, w):
        if not w.isVisible() and w.closed:
            return
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def show(self, w, row):
        w.list.setCurrentRow(row)
        self.wait(lambda: w.current is w.photos[row], 'photo chosen')
        self.settled(w)
        self.idle(w)

    def paste(self, w, shot, **values):
        """As pasting settings onto a photo that is not on screen (MainWindow._paste_photo_settings)."""
        from tone_relay.desktop import PhotoChange
        w._read_external_settings(shot)
        self.assertIsNotNone(PhotoChange.apply(shot, **values))
        shot.settings_ready = True
        w._mark_saved([shot])

    def test_settings_pasted_onto_photos_not_shown_become_their_thumbnails_without_opening_them(self):
        w = self.window()
        self.show(w, 0)
        far, last = w.photos[2], w.photos[3]            # (not next to the photo on screen: never read ahead)
        self.wait(lambda: not far.entry.icon().isNull(), 'plain thumbnail')
        self.assertGreater(colour(far.entry.icon()), 40)
        # The editor's own way: the settings of the photo on screen, copied and pasted onto a selection.
        self.assertTrue(w._change_photo('test', grade=replace(w.current.grade, saturation=-1.)))
        w._queue_preview(1)
        self.settled(w)
        w._copy_photo_settings()
        far.entry.setSelected(True)
        last.entry.setSelected(True)
        self.assertEqual(len(w._selected_photos()), 3)
        w._paste_photo_settings()
        self.assertTrue(far.edited and last.edited)
        self.assertIs(far.entry.data(photo_grid.EDITED_ROLE), True)
        self.paste(w, last, crop=(.25, 0., .75, 1.))                # (the crop is not pasted unless asked for)
        stalls = len(w.ui_watch.stalls)
        self.wait(lambda: far.thumb_look and last.thumb_look, 'background thumbnails', 60)
        self.assertLess(colour(far.entry.icon()), 6)                # the photo as edited
        self.assertLess(colour(last.entry.icon()), 6)
        size = last.entry.icon().pixmap(168, 168).size()
        self.assertAlmostEqual(size.width() / size.height(), .75, delta=.05)   # and as cropped
        self.assertEqual((far.thumb_stamp, last.thumb_stamp), (far.edit_stamp, last.edit_stamp))
        self.assertIsNone(far.photo)                                # it was not opened for this
        self.assertIsNone(last.photo)
        self.assertIs(w.current, w.photos[0])
        self.assertEqual(sorted(self.renders), ['p2.jpg', 'p3.jpg'])            # each once
        self.idle(w)
        for shot in (far, last):                                    # kept for the next session
            self.assertIsNotNone(w.thumb_cache.get_look(shot.path, shot.signature, 168,
                                                        look_digest(EditSettings.from_edit(shot))))
        self.spin(LOOK_SETTLE)
        self.assertFalse(w.look_timer.isActive())                   # nothing waits: nothing keeps looking
        self.assertEqual(len(self.renders), 2)
        self.assertEqual([stall for stall in w.ui_watch.stalls[stalls:] if stall[0] >= 2.], [])    # the interface stayed free
        # The selection reset: the plain picture comes back (no render is needed for it).
        w.list.clearSelection()
        far.entry.setSelected(True)
        w._reset_selected_photos()
        self.assertFalse(far.edited)
        self.wait(lambda: far.thumb_stamp == far.edit_stamp, 'plain thumbnail')
        self.idle(w)
        self.assertGreater(colour(far.entry.icon()), 40)
        self.spin(LOOK_SETTLE)
        self.assertEqual(len(self.renders), 2)

    def test_the_grid_view_gets_them_too_and_the_photo_on_screen_keeps_its_preview(self):
        w = self.window()
        self.show(w, 0)
        shown = w.current
        self.assertTrue(w._change_photo('test', grade=replace(shown.grade, saturation=-1.)))
        w._queue_preview(1)
        self.settled(w)
        self.idle(w)
        self.assertTrue(shown.thumb_look)                           # from its preview
        self.spin(LOOK_SETTLE)
        self.assertEqual(self.renders, [])                          # nothing is drawn twice for it
        w._set_gallery(True)
        self.paste(w, shown, grade=replace(shown.grade, saturation=-1., exposure=.3))
        self.wait(lambda: shown.thumb_look and shown.thumb_stamp == shown.edit_stamp, 'thumbnail in the grid', 60)
        self.assertEqual(self.renders, ['p0.jpg'])                  # in the grid nothing shows it: drawn here

    def test_a_trimmed_kept_picture_is_made_again_in_the_next_session(self):
        w = self.window()
        self.show(w, 2)
        self.assertTrue(w._change_photo('test', grade=replace(w.current.grade, saturation=-1.)))
        w._queue_preview(1)
        self.settled(w)
        self.idle(w)
        self.show(w, 0)
        self.close_window(w)
        kept = list((self.folder / 'thumbnails').glob('*/*.jpg'))
        self.assertTrue(kept)
        for file in kept:                                           # as after the cache was trimmed
            file.unlink()
        self.renders.clear()
        again = self.window()
        self.show(again, 0)
        shot = again.photos[2]
        self.assertTrue(shot.edited)
        self.wait(lambda: shot.thumb_look, 'the thumbnail of the earlier session is made again', 60)
        self.assertLess(colour(shot.entry.icon()), 6)
        self.assertIsNone(shot.photo)
        self.assertEqual(self.renders, ['p2.jpg'])

    def test_a_photo_that_cannot_be_drawn_is_tried_once(self):
        w = self.window()
        self.show(w, 0)
        far = w.photos[2]
        self.wait(lambda: not far.entry.icon().isNull(), 'plain thumbnail')
        self.idle(w)

        def broken(path, settings, **kwargs):
            raise OSError('the file has gone')
        self.render = broken
        self.paste(w, far, grade=replace(far.grade, saturation=-1.))
        self.wait(lambda: far in w.look_failed, 'the failure is noted', 60)
        self.spin(LOOK_SETTLE)
        self.assertEqual(self.renders, ['p2.jpg'])                  # once, not again and again
        self.assertFalse(w.look_timer.isActive())
        self.assertGreater(colour(far.entry.icon()), 40)            # the plain picture stays, with the badge
        self.assertIs(far.entry.data(photo_grid.EDITED_ROLE), True)
        # Another change of its settings does not start it again either; another photo is still drawn.
        last = w.photos[3]
        self.render = look_thumbnail_render
        self.paste(w, far, grade=replace(far.grade, saturation=-1., exposure=.2))
        self.paste(w, last, grade=replace(last.grade, saturation=-1.))
        self.wait(lambda: last.thumb_look, 'the other photo', 60)
        self.spin(LOOK_SETTLE)
        self.assertEqual(self.renders, ['p2.jpg', 'p3.jpg'])
        self.show(w, 2)                                             # opening it makes the real one, as before
        self.assertLess(colour(far.entry.icon()), 6)

    def test_settings_that_need_a_model_keep_the_plain_thumbnail(self):
        w = self.window()
        self.show(w, 0)
        far = w.photos[2]
        self.paste(w, far, grade=replace(far.grade, saturation=-1.),
                   optics=replace(far.optics, lens=replace(far.optics.lens, enabled=True, amount=.5)))
        self.wait(lambda: far.thumb_stamp == far.edit_stamp, 'thumbnail read again')
        self.idle(w)
        self.spin(LOOK_SETTLE)
        self.assertEqual(self.renders, [])
        self.assertFalse(w.look_timer.isActive())                   # and nothing keeps asking
        self.assertFalse(far.thumb_look)
        self.assertGreater(colour(far.entry.icon()), 40)
        self.assertIs(far.entry.data(photo_grid.EDITED_ROLE), True)
        # With the AI denoise alone the photo is drawn (the denoise is left out of the small picture).
        self.paste(w, far, optics=replace(far.optics, lens=type(far.optics.lens)(), denoise=.5))
        self.wait(lambda: far.thumb_look, 'drawn without the denoise', 60)
        self.assertLess(colour(far.entry.icon()), 6)

    def test_it_waits_while_the_editor_works(self):
        w = self.window()
        self.show(w, 0)
        far = w.photos[2]
        w.drag_edit = object(), 'drag', None                        # as while a slider is held
        self.paste(w, far, grade=replace(far.grade, saturation=-1.))
        self.wait(lambda: far.thumb_stamp == far.edit_stamp, 'thumbnail read again')
        self.spin(LOOK_SETTLE)
        self.assertEqual(self.renders, [])
        self.assertFalse(far.thumb_look)
        self.assertTrue(w.look_timer.isActive())                    # it looks again later
        w.drag_edit = None
        self.wait(lambda: far.thumb_look, 'drawn once the editor is idle', 60)
        for busy in ('preview_running', 'live_running', 'warming'):
            with self.subTest(busy):
                setattr(w, busy, True)
                self.assertFalse(w._editor_idle())
                setattr(w, busy, False)
                self.assertTrue(w._editor_idle())
        for job in ('export_job', 'batch_job'):
            with self.subTest(job):
                setattr(w, job, 1)
                self.assertFalse(w._editor_idle())
                setattr(w, job, None)
        w.loading.add(far)
        self.assertFalse(w._editor_idle())
        w.loading.discard(far)
        self.assertTrue(w._editor_idle())
        from PySide6.QtWidgets import QDialog
        dialog = QDialog(w)                                         # a dialog is open (export, develop): not idle
        dialog.setModal(True)
        dialog.show()
        self.app.processEvents()
        self.assertFalse(w._editor_idle())
        dialog.close()
        dialog.deleteLater()
        self.app.processEvents()
        self.assertTrue(w._editor_idle())
        other = QDialog()                                           # (another window's dialog is not its work)
        other.setModal(True)
        other.show()
        self.app.processEvents()
        self.assertTrue(w._editor_idle())
        other.close()
        other.deleteLater()
        self.app.processEvents()

    def test_it_stops_at_once_when_the_user_starts_working_and_comes_back_later(self):
        w = self.window()
        self.show(w, 0)
        far = w.photos[2]
        stopped = []

        def slow(path, settings, *, cancelled, **kwargs):
            end = monotonic() + 30
            while monotonic() < end:
                if cancelled():
                    stopped.append(monotonic())
                    raise CancelledError('stopped')
                sleep(.002)
            raise AssertionError('never stopped')
        self.render = slow
        self.paste(w, far, grade=replace(far.grade, saturation=-1.))
        self.wait(lambda: w.look_job is not None and self.renders, 'the background render is under way', 60)
        began = monotonic()
        self.assertTrue(w._change_photo('test', grade=replace(w.current.grade, exposure=.3)))    # the user edits
        w._queue_preview(1)
        self.assertTrue(w.look_job[1].is_set())                     # told to stop in the same call
        self.wait(lambda: w.look_job is None, 'the render has stopped')
        self.assertLess(stopped[0] - began, 2)
        self.assertNotIn(far, w.look_failed)                        # stopped is not failed
        self.assertFalse(far.thumb_look)
        self.assertGreater(w.look_wait, 600)                        # the next try waits longer
        self.render = look_thumbnail_render
        self.settled(w)
        self.wait(lambda: far.thumb_look, 'drawn after the edit has settled', 60)
        self.assertLess(colour(far.entry.icon()), 6)
        self.assertEqual(self.renders, ['p2.jpg', 'p2.jpg'])
        self.assertEqual(w.look_wait, 600)

    def test_any_other_job_that_starts_stops_it(self):
        w = self.window()
        self.show(w, 0)
        far = w.photos[2]

        def slow(path, settings, *, cancelled, **kwargs):
            end = monotonic() + 30                                  # (a failing test must not leave it running)
            while not cancelled() and monotonic() < end:
                sleep(.002)
            raise CancelledError('stopped')
        self.render = slow
        self.paste(w, far, grade=replace(far.grade, saturation=-1.))
        self.wait(lambda: w.look_job is not None and self.renders, 'the background render is under way', 60)
        done = []
        w._job(lambda _: 1, lambda result, error: done.append(result), busy=False)
        self.assertTrue(w.look_job[1].is_set())
        self.wait(lambda: done and w.look_job is None, 'both jobs end')
        # A press on the picture starts no job (a crop handle, a brush stroke): the render stops for it too.
        self.wait(lambda: w.look_job is not None and len(self.renders) == 2, 'the render is under way again', 60)
        QTest.mousePress(w.canvas, Qt.MouseButton.LeftButton, pos=w.canvas.rect().center())
        self.assertTrue(w.look_job[1].is_set())
        QTest.mouseRelease(w.canvas, Qt.MouseButton.LeftButton, pos=w.canvas.rect().center())
        self.wait(lambda: w.look_job is None, 'the render has stopped')
        self.assertFalse(far.thumb_look)
        self.render = look_thumbnail_render
        self.wait(lambda: far.thumb_look, 'drawn afterwards', 60)

    def test_a_closed_window_draws_nothing_and_a_closing_one_stops_its_render(self):
        w = self.window()
        self.show(w, 0)
        far, last = w.photos[2], w.photos[3]

        def slow(path, settings, *, cancelled, **kwargs):
            end = monotonic() + 30                                  # (a failing test must not leave it running)
            while not cancelled() and monotonic() < end:
                sleep(.002)
            raise CancelledError('stopped')
        self.render = slow
        self.paste(w, far, grade=replace(far.grade, saturation=-1.))
        self.paste(w, last, grade=replace(last.grade, saturation=-1.))
        self.wait(lambda: w.look_job is not None and self.renders, 'the background render is under way', 60)
        w.warm_timer.stop()
        began = monotonic()
        w.close()                                                   # with the render still running
        self.wait(lambda: not w.isVisible() and w.closed, 'the window closes', 20)
        self.assertLess(monotonic() - began, 5)
        self.assertFalse(w.look_timer.isActive())
        self.render = look_thumbnail_render
        asked = len(self.renders)
        w._queue_looks()                                            # whatever still calls in: nothing starts
        w._background_look()
        w._visible_thumbnails()
        self.spin(LOOK_SETTLE)
        self.assertEqual(len(self.renders), asked)
        self.assertFalse(w.look_timer.isActive())
        self.assertFalse(far.thumb_look or last.thumb_look)

    def test_choosing_the_next_photo_reads_settings_only_where_the_answer_is_needed(self):
        # The choice runs on the interface thread before every render. With many photos waiting outside the
        # view it looked at the settings of every one of them each time (65 to 150 ms a look with 3000, measured).
        from PySide6.QtCore import QRect
        w = self.window()
        w.background_looks = False                                  # (the choice alone: nothing is drawn)
        self.show(w, 0)
        waiting = w.photos[1:]
        for shot in waiting:
            self.paste(w, shot, grade=replace(shot.grade, saturation=-1.))
        self.wait(lambda: all(shot.thumb_stamp == shot.edit_stamp for shot in waiting), 'thumbnails read again')
        self.idle(w)
        self.assertTrue(w.list.isVisible())
        asked = []
        real = look_thumbnail.plan
        look_thumbnail.plan = lambda settings: asked.append(1) or real(settings)
        self.addCleanup(setattr, look_thumbnail, 'plan', real)
        away, here = QRect(-900, -900, 10, 10), QRect(0, 0, 10, 10)
        w.list.visualRect = lambda index: away                      # as with every waiting photo scrolled away
        self.assertIs(w._look_wanted(), waiting[0])
        self.assertEqual(len(asked), 1)                             # not once for each waiting photo
        del asked[:]
        w.list.visualRect = lambda index: here if index.row() == 3 else away
        self.assertIs(w._look_wanted(), w.photos[3])                # a visible one first
        self.assertEqual(len(asked), 2)
        del w.list.visualRect

    def test_the_switch_turns_it_off(self):
        switch = patch.dict(os.environ, {'TONERELAY_BACKGROUND_THUMBS': '0'})
        switch.start()
        self.addCleanup(switch.stop)
        w = self.window()
        self.assertFalse(w.background_looks)
        self.show(w, 0)
        far = w.photos[2]
        self.paste(w, far, grade=replace(far.grade, saturation=-1.))
        self.wait(lambda: far.thumb_stamp == far.edit_stamp, 'thumbnail read again')
        self.idle(w)
        self.spin(LOOK_SETTLE)
        self.assertEqual(self.renders, [])
        self.assertFalse(w.look_timer.isActive())
        self.assertGreater(colour(far.entry.icon()), 40)


look_thumbnail_render = look_thumbnail.render
LOOK_SETTLE = 2.2           # seconds: longer than two looks of the background render (2 x 600 ms) and a render


if __name__ == '__main__':
    unittest.main()
