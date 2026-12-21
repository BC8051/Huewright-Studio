"""Studio 2.5, owner feedback of 2026-12-21 on the workspace build:

1. slider tracks in one panel start and end at the same place;
2. the edit page is grouped like Lightroom's cloud edit panel (設定檔, 亮度, 顏色, 效果, 細節, 遮罩);
3. a double-click in the grid always opens the photo;
4. the pointer on a preset previews it on the photo without a click;
5. grid / photo / compare sits in the header in both workspaces and a photo opens on the edited view;
6. a lamp's beam (頂部光柱, 舞台聚光燈) has a width the user sets, by slider or by dragging its edge on the photo;
7. every category has a 重設 that puts back that category only.
"""
import os
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

import numpy as np
from PIL import Image

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import creative_rays as R  # noqa: E402
from tone_relay.color import Color  # noqa: E402
from tone_relay.imaging import Optics  # noqa: E402
from tone_relay.widgets import Knob  # noqa: E402

LEFT, NONE = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier


def picture(seed, h=240, w=360):
    rng = np.random.default_rng(seed)
    img = rng.integers(30, 150, (h, w, 3), np.uint8)
    img[:24, 120:240] = 250
    return img


PRESS, MOVE, RELEASE, DOUBLE = (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease,
                                QEvent.Type.MouseButtonDblClick)


def mouse(widget, kind, spot, modifiers=NONE):
    """Deliver one pointer event to the widget itself. (The test library's simulated pointer goes through the
    platform window under the position; in a one-process run another module's window can still be there, and
    moves then never arrive.)"""
    spot = QPointF(spot)
    button = Qt.MouseButton.NoButton if kind == MOVE else LEFT
    held = Qt.MouseButton.NoButton if kind == RELEASE else LEFT
    QApplication.sendEvent(widget, QMouseEvent(kind, spot, QPointF(widget.mapToGlobal(spot.toPoint())), button,
                                               held, modifiers))


def hover_move(widget, spot):
    spot = QPointF(spot)
    QApplication.sendEvent(widget, QMouseEvent(MOVE, spot, QPointF(widget.mapToGlobal(spot.toPoint())),
                                               Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, NONE))


class Base(unittest.TestCase):
    photos = 2
    workspace = None

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def pump(self, ms=120):
        end = monotonic() + ms / 1000
        while monotonic() < end:
            self.app.processEvents()
            sleep(.003)

    def wait(self, predicate, message='timeout', seconds=90):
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
        self.assertFalse(w.preview_failed, w.status.text())

    def setUp(self):
        from tone_relay.desktop import MainWindow
        # Windows: a thumbnail worker can still hold a photo for a moment after the window closes (run 50713413595);
        # the other window tests clean up the same way.
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        settings = QSettings(str(self.root / 'preferences.ini'), QSettings.Format.IniFormat)
        if self.workspace:
            settings.setValue('workspace/mode', self.workspace)
        self.w = MainWindow(settings=settings, data_dir=folder.name)
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        self.w.resize(1500, 950)
        self.w.show()
        self.addCleanup(self.close_window)
        paths = []
        for i in range(self.photos):
            path = self.root / f'p{i:02d}.png'
            Image.fromarray(picture(i)).save(path)
            paths.append(str(path))
        self.w.add_files(paths)
        self.wait(lambda: self.w.current is not None and self.w.preview_pixels is not None, 'first photo')
        self.settle()

    def close_window(self):
        w = self.w
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'saves and thumbnails')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()
        # unittest keeps every finished test case until the run ends; without this each one keeps its window,
        # photo and render caches (about 0.3 GB), and the hosted test job runs all modules in one process.
        self.w = None
        del w
        import gc
        for _ in range(3):
            self.app.processEvents()
        gc.collect()


class EditPanel(Base):
    def test_slider_tracks_line_up(self):
        w = self.w
        w._change_page(1)
        for fold in w.fine_folds.values():
            fold.set_expanded(True)
        w.mixer_mode.group.button(3).click()                     # every mixer slider
        self.pump()
        knobs = [k for k in w.pages.widget(1).findChildren(Knob) if k.isVisible()]
        self.assertGreater(len(knobs), 40)
        self.assertIn(w.grade_knobs['warmth'], knobs)
        self.assertIn(w.grade_knobs['tint'], knobs)
        edges = {(k.mapTo(w, k.slider.geometry().topLeft()).x(), k.mapTo(w, k.slider.geometry().topRight()).x())
                 for k in knobs}
        self.assertEqual(len(edges), 1, sorted(edges))           # one left edge and one right edge for all of them
        self.assertEqual({k.box.width() for k in knobs}, {Knob.VALUE_WIDTH})
        # The warmth slider keeps its 0.001 steps; only the shown value is to 0.01.
        warm = w.grade_knobs['warmth']
        warm.slider.setValue(12345)
        self.assertAlmostEqual(warm.value, 12.345)
        self.assertEqual(warm.box.text(), '12.35')

    def test_categories_follow_the_cloud_edit_panel(self):
        w = self.w
        self.assertEqual(list(w.fine_folds), ['profile', 'light', 'curve', 'color', 'mixer', 'grading', 'effects',
                                              'detail', 'mask'])
        self.assertEqual(w.fine_parents, {'curve': 'light', 'mixer': 'color', 'grading': 'color'})
        self.assertEqual([w.fine_folds[k].title for k in ('profile', 'light', 'color', 'effects', 'detail', 'mask')],
                         ['設定檔', '亮度', '顏色', '效果', '細節', '遮罩'])
        home = {'light': ('exposure', 'contrast', 'highlights', 'shadows', 'whites', 'blacks'),
                'color': ('warmth', 'tint', 'vibrance', 'saturation')}
        for key, names in home.items():
            for name in names:
                self.assertTrue(w.fine_folds[key].body.isAncestorOf(w.grade_knobs[name]), name)
        for name in ('texture', 'clarity', 'dehaze', 'vignette', 'grain', 'glow'):
            self.assertTrue(w.fine_folds['effects'].body.isAncestorOf(w.optical_knobs[name]), name)
        self.assertTrue(w.fine_folds['detail'].body.isAncestorOf(w.optical_knobs['denoise']))
        self.assertTrue(w.fine_folds['light'].body.isAncestorOf(w.curve_editor))
        self.assertTrue(w.fine_folds['color'].body.isAncestorOf(w.color_wheel))
        self.assertTrue(w.fine_folds['profile'].body.isAncestorOf(w.profile_picker))
        # Tool search still lands on the right section, opening its category.
        w.fine_folds['color'].set_expanded(False)
        w._open_tool('hsl')
        self.assertTrue(w.fine_folds['color'].expanded and w.fine_folds['mixer'].expanded)
        self.assertTrue(w.mixer_knobs[0, 0].isVisible())
        w._open_tool('exposure')
        self.assertTrue(w.fine_folds['light'].expanded)

    def edited(self):
        """A photo with something changed in every category and in three other tools."""
        w = self.w
        shot = w.current
        hsl = tuple((.1, -.2, .05) if i == 2 else band for i, band in enumerate(shot.grade.hsl))
        grade = replace(shot.grade, exposure=.6, contrast=.2, whites=.1, warmth=12., tint=-8., vibrance=.3,
                        saturation=-.2, hsl=hsl, blending=.8)
        from tone_relay.imaging import LightMask
        optics = replace(shot.optics, texture=.3, dehaze=.2, vignette=-.4, grain=.25, glow=.2, denoise=.35,
                         bloom=.5, diffusion_amount=.4, rays=R.new_edit('stage'),
                         masks=(LightMask('radial', (.5, .5), (.8, .5), exposure=.4),))
        self.assertTrue(w._change_photo('test edits', grade=grade, optics=optics))
        w._sync()
        w._queue_preview(1)
        self.settle()
        return w.current.grade, w.current.optics

    def test_each_category_resets_only_itself(self):
        w = self.w
        w._change_page(1)
        grade, optics = self.edited()
        plain_grade, plain_optics = Color(), Optics()
        groups = type(w).GRADE_GROUPS
        for key in ('light', 'color', 'effects', 'detail', 'mask'):
            fold = w.fine_folds[key]
            self.assertTrue(fold.reset_button.isVisible() or not fold.isVisible(), key)
            self.assertEqual(fold.reset_button.text(), '重設')
            steps = len(w.undo_history)
            fold.reset_button.click()
            self.settle()
            self.assertEqual(len(w.undo_history), steps + 1, key)           # one step
            now_grade, now_optics = w.current.grade, w.current.optics
            for name in (f for f in vars(plain_grade)):
                expect = getattr(plain_grade, name) if name in groups[key] else getattr(grade, name)
                self.assertEqual(getattr(now_grade, name), expect, (key, name))
            for name in (f for f in vars(plain_optics)):
                expect = getattr(plain_optics, name) if name in groups[key] else getattr(optics, name)
                self.assertEqual(getattr(now_optics, name), expect, (key, name))
            w._undo()
            self.settle()
            self.assertEqual((w.current.grade, w.current.optics), (grade, optics), key)
        # Sub-categories keep their double-click reset and show no button.
        for key in ('curve', 'mixer', 'grading'):
            self.assertTrue(w.fine_folds[key].reset_button.isHidden(), key)
        self.assertEqual(w.grade_knobs['exposure'].value, 60)               # the sliders show the restored photo
        # Nothing to reset: no history entry.
        w.fine_folds['light'].reset_button.click()
        self.settle()
        steps = len(w.undo_history)
        w.fine_folds['light'].reset_button.click()
        self.assertEqual(len(w.undo_history), steps)

    def test_profile_and_page_resets_stay_in_their_own_tool(self):
        w = self.w
        w._change_page(1)
        w.profile_picker.setCurrentIndex(1)
        w.profile_picker.activated.emit(1)
        self.settle()
        self.assertIsNotNone(w.current.film.preset)
        grade, optics = self.edited()
        w.fine_folds['profile'].reset_button.click()
        self.settle()
        self.assertIsNone(w.current.film.preset)
        self.assertEqual((w.current.grade, w.current.optics), (grade, optics))
        # 重設細部調色 puts back the edit page and leaves the other tools (it used to clear all of them).
        w._reset_grade()
        self.settle()
        after = w.current.optics
        self.assertEqual(w.current.grade, Color())
        self.assertEqual((after.texture, after.vignette, after.grain, after.denoise, after.masks), (0., 0., 0., 0., ()))
        self.assertEqual((after.rays, after.bloom, after.diffusion_amount), (optics.rays, .5, .4))
        w._undo()
        self.settle()
        # 光學效果 has its own reset.
        w._reset_grade_group('optical')
        self.settle()
        now = w.current.optics
        self.assertEqual((now.bloom, now.diffusion_amount), (0., 0.))
        self.assertEqual((now.texture, now.rays, w.current.grade), (optics.texture, optics.rays, grade))


class Grid(Base):
    photos = 8

    def double_click(self, row, between=None, modifiers=NONE):
        """What the system sends for a double-click: press, release, double-click, release."""
        w = self.w
        view = w.gallery.viewport()
        spot = w.gallery.visualRect(w.gallery.model().index(row, 0)).center()
        mouse(view, PRESS, spot, modifiers)
        self.pump(15)
        mouse(view, RELEASE, spot, modifiers)
        self.pump(60)
        if between is not None:
            between()
        mouse(view, DOUBLE, spot, modifiers)
        self.pump(10)
        mouse(view, RELEASE, spot, modifiers)
        self.pump(250)

    def test_double_click_opens_the_photo(self):
        w = self.w
        for row in (3, 3, 6, 0):
            w._set_gallery(True)
            self.pump(200)
            self.double_click(row)
            self.assertFalse(w.gallery_open, row)
            self.assertEqual(w.list.currentRow(), row)
            self.assertIs(w.stage_stack.currentWidget(), w.canvas)
            self.settle()

    def test_double_click_opens_when_the_list_was_rebuilt_between_the_clicks(self):
        """Reproduced 2026-12-21: Qt drops the double-click when its pressed index no longer exists — the list is
        rebuilt when added photos arrive or a filter refreshes — and the grid stayed."""
        w = self.w
        for row in (5, 2):
            w._set_gallery(True)
            self.pump(200)
            self.double_click(row, between=lambda: w._display_photos(w.display_paths))
            self.assertFalse(w.gallery_open, row)
            self.assertEqual(w.list.currentRow(), row)
            self.settle()

    def test_double_click_on_empty_space_does_not_open(self):
        w = self.w
        w._set_gallery(True)
        self.pump(200)
        view = w.gallery.viewport()
        blank = QPoint(view.width() - 6, view.height() - 6)
        self.assertFalse(w.gallery.indexAt(blank).isValid())
        for kind in (PRESS, RELEASE, DOUBLE, RELEASE):
            mouse(view, kind, blank)
        self.pump(100)
        self.assertTrue(w.gallery_open)

    def test_return_still_opens(self):
        w = self.w
        w._set_gallery(True)
        self.pump(200)
        w.list.setCurrentRow(2)
        w.gallery.activated.emit(w.gallery.model().index(2, 0))
        self.assertFalse(w.gallery_open)


class Views(Base):
    workspace = 'classic'

    def test_header_switch_in_both_workspaces_and_edited_view_first(self):
        w = self.w
        self.assertEqual(w.canvas.mode, 'after')                              # a photo opens on the edit
        self.assertTrue(w.modes.button(2).isChecked())
        self.assertTrue(w.view_group.button(1).isChecked())
        for mode in ('classic', 'simple'):
            w._set_workspace_mode(mode)
            self.pump(50)
            self.assertTrue(w.view_switch.isVisible(), mode)
            self.assertFalse(w.gallery_toggle.isVisible(), mode)
            w.view_group.button(2).click()
            self.assertEqual(w.canvas.mode, 'split')
            w.view_group.button(0).click()
            self.assertTrue(w.gallery_open)
            w.view_group.button(1).click()
            self.assertFalse(w.gallery_open)
            self.assertEqual(w.canvas.mode, 'after')
        self.assertEqual(w.workspace_tabs.isVisible(), False)
        w._set_workspace_mode('classic')
        self.assertTrue(w.workspace_tabs.isVisible())


class PresetHover(Base):
    def hover(self, row):
        w = self.w
        w.film_list.itemEntered.emit(w.film_list.item(row))      # what the view emits when the pointer enters a preset
        self.pump(200)
        self.settle()

    def leave(self):
        w = self.w
        self.app.sendEvent(w.film_list.viewport(), QEvent(QEvent.Type.Leave))
        self.pump(120)
        self.settle()

    def test_pointer_on_a_preset_previews_it_without_applying(self):
        w = self.w
        w._change_page(3)
        self.settle()
        plain = w.preview_pixels.copy()
        history, saved = tuple(w.undo_history), w.current.film
        self.assertTrue(w.film_hover_toggle.isChecked())                      # on unless switched off
        self.hover(2)
        first = w.preview_pixels.copy()
        title = w.film_list.item(2).data(Qt.ItemDataRole.UserRole).title
        self.assertTrue(np.any(first != plain))
        self.assertEqual(w.film_current.text(), f'預覽 · {title}')
        self.hover(5)
        self.assertTrue(np.any(w.preview_pixels != first))
        # Nothing was applied, selected or recorded.
        self.assertEqual((w.current.film, tuple(w.undo_history), w.film_list.currentRow()), (saved, history, 0))
        self.leave()
        self.assertTrue(np.array_equal(w.preview_pixels, plain))
        self.assertNotIn('預覽', w.film_current.text())
        # Over the preset that is applied, the photo simply stays as it is.
        w.film_list.setCurrentRow(2)
        w.film_apply.click()
        self.settle()
        applied = w.preview_pixels.copy()
        self.hover(2)
        self.assertTrue(np.array_equal(w.preview_pixels, applied))
        self.hover(5)
        self.assertTrue(np.any(w.preview_pixels != applied))
        # Leaving the page or changing the photo ends it too.
        w._change_page(1)
        self.settle()
        self.assertIsNone(w.film_hover)
        self.assertTrue(np.array_equal(w.preview_pixels, applied))
        w._change_page(3)
        self.settle()
        self.hover(4)
        self.assertIsNotNone(w.film_hover)
        w.list.setCurrentRow(1)
        self.settle()
        self.assertIsNone(w.film_hover)

    def test_hover_preview_can_be_switched_off_and_the_choice_is_kept(self):
        w = self.w
        w._change_page(3)
        self.settle()
        plain = w.preview_pixels.copy()
        w.film_hover_toggle.click()
        self.assertFalse(w.settings.value('presets/hover_preview', True, type=bool))
        self.hover(3)
        self.assertIsNone(w.film_hover)
        self.assertTrue(np.array_equal(w.preview_pixels, plain))


class BeamWidth(unittest.TestCase):
    """The helpers and the engine: one width for a lamp's beam."""

    def test_fields_for_a_width(self):
        column, cone, window = R.preset_light('top_column'), R.preset_light('stage'), R.preset_light('window')
        self.assertTrue(R.has_beam_width(column) and R.has_beam_width(cone))
        self.assertFalse(R.has_beam_width(window))
        self.assertEqual((R.beam_kind(column), R.beam_kind(cone)), ('column', 'cone'))
        # The presets are a width of the control, so opening the panel changes nothing.
        self.assertAlmostEqual(R.beam_width(column), 10.)
        self.assertEqual(R.beam_width_fields(column, 10.), {'spread': 18., 'source_size': .08})
        self.assertAlmostEqual(R.beam_width(cone), 30.)
        self.assertEqual(R.beam_width_fields(cone, 30.), {'spread': 30.})
        # A column moves its source with its width (alone, either one stops at the other); limits hold.
        wide = R.beam_width_fields(column, 40.)
        self.assertAlmostEqual(wide['spread'], 72.)
        self.assertAlmostEqual(wide['source_size'], .32)
        self.assertEqual(R.beam_width_fields(column, 500.)['spread'], 180.)
        self.assertEqual(R.beam_width_fields(column, 500.)['source_size'], .5)
        self.assertEqual(R.beam_width_fields(cone, 0.)['spread'], 2.)
        for light, value in ((column, 37.), (cone, 75.)):
            self.assertAlmostEqual(R.beam_width(light.with_(**R.beam_width_fields(light, value))), value)

    def test_the_beam_gets_wider_in_the_picture(self):
        if not R.status()[0]:
            self.skipTest('creative rays core is not built here')
        h, w = 240, 360
        rng = np.random.default_rng(1)
        photo = (np.full((h, w, 3), 7000, np.int32) + rng.integers(-150, 150, (h, w, 3))).astype(np.uint16)

        def lit(mode, value):
            edit = R.new_edit(mode)
            edit = R.set_light(edit, 0, x=.5, **R.beam_width_fields(edit.parsed().lights[0], value))
            out = np.asarray(R.render(photo.copy(), photo.copy(), edit, quality='final'), np.float32)
            gain = (out - photo).mean(axis=2) / 65535
            return int((gain[int(h * .7)] > .01).sum())
        column = [lit('top_column', v) for v in (4, 10, 25, 50, 100)]
        cone = [lit('stage', v) for v in (8, 30, 60, 100)]
        self.assertEqual(column, sorted(column))
        self.assertEqual(cone, sorted(cone))
        self.assertGreater(column[2], 1.8 * column[1])          # 25 % is far wider than the preset's 10 %
        self.assertGreater(column[4], 5 * column[1])
        self.assertGreater(column[1], 1.5 * column[0])
        self.assertGreater(cone[2], 1.5 * cone[1])
        self.assertGreater(cone[1], 3 * cone[0])
        # What the owner met: the old "width" slider does not change a lamp's width (it is the streak width).
        edit = R.new_edit('top_column')
        thin, thick = (np.asarray(R.render(photo.copy(), photo.copy(), R.set_light(edit, 0, x=.5, beam_width=v),
                                           quality='final'), np.float32) for v in (0., 1.))
        rows = [int((((img - photo).mean(axis=2) / 65535)[int(h * .7)] > .01).sum()) for img in (thin, thick)]
        self.assertLess(abs(rows[0] - rows[1]), 4)


class BeamPanel(Base):
    photos = 1

    def lamp(self, mode):
        w = self.w
        w._open_tool('rays')
        panel = w.rays_panel
        if not panel.native_ok:
            self.skipTest('creative rays core is not built here')
        self.assertTrue(panel._commit(R.set_light(R.new_edit(mode), 0, x=.5, y=.25), mode, select=0))
        self.settle()
        return panel

    def test_width_slider(self):
        panel = self.lamp('top_column')
        w = self.w
        self.assertTrue(panel.column_box.isVisible())
        self.assertFalse(panel.knobs['spread'].isVisible())                # the width replaces the coverage angle
        self.assertEqual((panel.width_knob.value, panel.width_knob.box.suffix()), (10, '%'))
        self.assertEqual(panel.knobs['intensity_ev'].name, '照射強度')
        steps = len(w.undo_history)
        panel.width_knob.slider.setValue(40)
        self.settle()
        light = w.current.optics.rays.parsed().lights[0]
        self.assertAlmostEqual(light.spread, 72.)
        self.assertAlmostEqual(light.source_size, .32)
        self.assertEqual(len(w.undo_history), steps + 1)
        self.assertEqual(w.undo_history[-1].title, '光柱寬度')
        panel.knobs['cone_softness'].slider.setValue(90)                    # edge softness is there as well
        self.settle()
        self.assertAlmostEqual(w.current.optics.rays.parsed().lights[0].cone_softness, .9)
        panel.knobs['intensity_ev'].slider.setValue(150)
        self.settle()
        self.assertAlmostEqual(w.current.optics.rays.parsed().lights[0].intensity_ev, 1.5)
        # A stage lamp: the same slider is its opening angle.
        self.assertTrue(panel._commit(R.change_mode(panel.edit, 0, 'stage'), 'stage'))
        self.settle()
        self.assertEqual((panel.width_knob.value, panel.width_knob.box.suffix()), (30, '°'))
        panel.width_knob.slider.setValue(75)
        self.settle()
        self.assertAlmostEqual(w.current.optics.rays.parsed().lights[0].spread, 75.)
        # A light that is not a lamp has no beam width to set.
        self.assertTrue(panel._commit(R.change_mode(panel.edit, 0, 'window'), 'window'))
        self.settle()
        self.assertFalse(panel.column_box.isVisible())
        self.assertTrue(panel.knobs['spread'].isVisible())

    def drag(self, start, end):
        canvas = self.w.canvas
        mouse(canvas, PRESS, start)
        for step in range(1, 7):
            spot = QPoint(round(start.x() + (end.x() - start.x()) * step / 6),
                          round(start.y() + (end.y() - start.y()) * step / 6))
            mouse(canvas, MOVE, spot)
            self.pump(15)
        mouse(canvas, RELEASE, end)
        self.pump(60)
        self.settle()

    def test_width_by_dragging_the_edge_line_on_the_photo(self):
        panel = self.lamp('top_column')
        w = self.w
        box = w.canvas.photo_rect()
        diagonal = float(np.hypot(box.width(), box.height()))

        def edge():
            _, light, origin, _, _ = panel._handles(box)[0]
            return light, origin, panel._beam_edges(light, origin, box)

        light, origin, edges = edge()
        start, grip = edges[0]                                                 # the edge on the right of a beam going down
        self.assertGreater(start.x(), origin.x())
        middle = QPoint(round((start.x() + grip.x()) / 2), round((start.y() + grip.y()) / 2))   # on the line, not the grip
        self.assertEqual(panel._hit(QPointF(middle), box), (0, 'width'))
        self.assertIsNone(panel._hit(QPointF(middle.x() + 40, middle.y()), box))
        # Pointer feedback over the line.
        hover_move(w.canvas, middle)
        self.pump(30)
        self.assertEqual(w.canvas.cursor().shape(), Qt.CursorShape.SplitHCursor)
        steps = len(w.undo_history)
        self.drag(middle, QPoint(middle.x() + 90, middle.y()))                 # pull the edge outwards
        light = w.current.optics.rays.parsed().lights[0]
        across = abs(middle.x() + 90 - origin.x())
        self.assertAlmostEqual(R.beam_width(light), across / diagonal * 360 / 1.8, delta=.6)
        self.assertGreater(R.beam_width(light), 20.)
        self.assertAlmostEqual(light.source_size, light.spread * R.COLUMN_SOURCE_PER_SPREAD, places=4)
        self.assertEqual(len(w.undo_history), steps + 1)                       # one drag, one step
        self.assertEqual(panel.width_knob.value, round(R.beam_width(light)))   # the slider follows
        # The line moved with the width: it is where the pointer let go.
        _, _, edges = edge()
        self.assertAlmostEqual(edges[0][0].x(), middle.x() + 90, delta=1.5)
        # The square grip at the end works the same, and so does a stage lamp's cone edge.
        self.drag(edges[1][1].toPoint(), QPoint(round(origin.x()) - 12, edges[1][1].toPoint().y()))   # left grip, inwards
        self.assertLess(R.beam_width(w.current.optics.rays.parsed().lights[0]), 8.)
        self.assertTrue(panel._commit(R.set_light(R.change_mode(panel.edit, 0, 'stage'), 0, direction=90.), 'stage'))
        self.settle()
        light, origin, edges = edge()
        start, grip = edges[1]
        along = QPoint(round(start.x() + (grip.x() - start.x()) * .6), round(start.y() + (grip.y() - start.y()) * .6))
        self.assertEqual(panel._hit(QPointF(along), box), (0, 'width'))
        self.assertLess(along.x(), origin.x())                                 # the cone's left edge
        target = QPoint(along.x() - 70, along.y())                             # pulled further left: a wider cone
        self.drag(along, target)
        now = w.current.optics.rays.parsed().lights[0]
        angle = abs(np.degrees(np.arctan2(target.y() - origin.y(), target.x() - origin.x())) - 90.)
        self.assertAlmostEqual(now.spread, 2 * angle, delta=1.)
        self.assertNotAlmostEqual(now.spread, light.spread, delta=5.)
        # The lamp and its arrow still take a press where they are.
        _, _, origin, tip, _ = panel._handles(box)[0]
        self.assertEqual(panel._hit(origin, box)[1], 'origin')
        self.assertEqual(panel._hit(tip, box)[1], 'direction')
        w._change_page(1)
        self.assertNotEqual(w.canvas.cursor().shape(), Qt.CursorShape.SplitHCursor)


if __name__ == '__main__':
    unittest.main()
