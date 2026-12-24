"""Studio 2.8: the scopes over the sliders follow a drag, and Export is for the selected photos (owner 2026-12-24).

"When I pull exposure or contrast the graph above should change with it, not after the render: as it is I have to
guess whether a channel clips." Every drag frame brings the scopes of the whole picture: the exact colour frame, the
frame with effects on it, and the frame of a zoomed-in view. "I have selected all and still have to press Batch
export": with several photos selected, 匯出… is the export of those, as in Lightroom.
"""
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
from PySide6.QtCore import QItemSelectionModel

import test_shortcuts25 as keys
from tone_relay.widgets import Knob


class Scopes(unittest.TestCase):
    setUpClass = classmethod(keys.Window.setUpClass.__func__)
    settled, show, key, close_window = keys.Window.settled, keys.Window.show, keys.Window.key, keys.Window.close_window

    def wait(self, predicate, message, seconds=60):
        keys.Window.wait(self, predicate, message, seconds)

    def setUp(self):
        keys.Window.setUp(self)
        self.show(0)
        self.settled()

    def knob(self, name):
        return next(k for k in self.w.findChildren(Knob) if k.name == name and k.isEnabled())

    def pull(self, name, change, steps=3):
        """Hold the slider `name` and move it; the scopes after every drag frame, the button still down."""
        w, slider = self.w, self.knob(name).slider
        seen = []
        slider.setSliderDown(True)
        for step in range(steps):
            slider.setValue(slider.value() + change)
            revision = w.preview_revision
            self.wait(lambda: w.live_revision >= revision, f'drag frame {step}')
            self.assertIsNotNone(w.drag_edit)
            self.assertNotEqual(w.last_preview, w.preview_revision)     # no settled preview has come in between
            seen.append(w.scopes.data)
        return slider, seen

    def release(self, slider):
        slider.setSliderDown(False)
        slider.sliderReleased.emit()
        self.settled()

    def mean(self, data):
        counts = data.histogram.sum(axis=0)
        return float((counts * range(256)).sum() / counts.sum())

    def test_the_scopes_follow_a_colour_drag_and_end_as_the_settled_ones(self):
        w = self.w
        first = w.scopes.data
        slider, seen = self.pull('曝光度', 40)                        # +0.4 EV a step
        means = [self.mean(first), *(self.mean(data) for data in seen)]
        self.assertEqual(means, sorted(means))
        self.assertGreater(means[-1], means[0] + 20)                # brighter at every frame, while the button is down
        self.assertIs(w.curve_editor.histogram, seen[-1].histogram)     # the histogram behind the curve too
        self.assertIn(f'{seen[-1].whites:.1%}', w.clip_readout.text())  # and the clipped shares
        dragged = seen[-1]
        self.release(slider)
        settled = w.scopes.data
        self.assertIsNot(settled, dragged)
        self.assertEqual(settled.histogram.tolist(), dragged.histogram.tolist())    # the same pixels counted
        self.assertEqual((settled.blacks, settled.whites), (dragged.blacks, dragged.whites))

    def test_with_an_effect_on_the_photo_and_in_a_zoomed_in_view(self):
        w = self.w
        slider, _ = self.pull('紋理', 30, steps=1)                    # an effect: drag frames are rendered, not a cube
        self.release(slider)
        first = w.scopes.data
        slider, seen = self.pull('曝光度', 40)
        means = [self.mean(first), *(self.mean(data) for data in seen)]
        self.assertEqual(means, sorted(means))
        self.assertGreater(means[-1], means[0] + 20)
        self.release(slider)
        self.assertAlmostEqual(self.mean(w.scopes.data), means[-1], delta=2.5)

    def test_a_zoomed_in_drag_frame_brings_the_scopes_of_the_whole_picture(self):
        w, canvas = self.w, self.w.canvas
        rng = np.random.default_rng(5)
        large = self.folder / 'large.png'
        # The upper half dark, the lower half bright: a part of it on screen does not have the whole's histogram.
        frame = np.concatenate([rng.integers(20, 70, (850, 2550, 3)), rng.integers(150, 215, (850, 2550, 3))]).astype(np.uint8)
        Image.fromarray(frame).save(large)
        w.add_files([str(large)])
        self.wait(lambda: len(w.photos) == 4, 'the large photo listed')
        self.show(3)

        def settled():
            done = (w.last_preview == w.preview_revision and w.preview_pixels is not None
                    and not w.preview_running and not w.live_running)
            if done and canvas.needs_detail():
                done = w.detail_revision == w.preview_revision and w.detail_target is None
            return done
        w.modes.button(2).click()
        canvas.actual_size()
        self.wait(settled, 'full-size view')
        self.assertTrue(canvas.needs_detail())
        first = w.scopes.data
        self.assertGreater(first.histogram.sum(axis=0)[:80].sum(), 0)
        self.assertGreater(first.histogram.sum(axis=0)[140:].sum(), 0)      # both halves are in the scopes
        with patch.object(w.scope_renderer, 'render', wraps=w.scope_renderer.render) as whole:
            slider, seen = self.pull('紋理', 12)
        self.assertEqual(whole.call_count, 3)                       # each frame was a part of the full-size frame
        self.assertIsNone(canvas.live_after.spec.grid)
        for data in seen:
            counts = data.histogram.sum(axis=0)
            self.assertGreater(counts[:80].sum(), .3 * counts.sum())        # the scopes are of the whole picture
            self.assertGreater(counts[140:].sum(), .3 * counts.sum())
        self.assertNotEqual(seen[0].histogram.tolist(), first.histogram.tolist())
        dragged = seen[-1]
        slider.setSliderDown(False)
        slider.sliderReleased.emit()
        self.wait(settled, 'settled after release')
        self.assertAlmostEqual(self.mean(w.scopes.data), self.mean(dragged), delta=1.5)


class ExportSelected(unittest.TestCase):
    setUpClass = classmethod(keys.Window.setUpClass.__func__)
    settled, show, key, close_window = keys.Window.settled, keys.Window.show, keys.Window.key, keys.Window.close_window

    def wait(self, predicate, message, seconds=60):
        keys.Window.wait(self, predicate, message, seconds)

    def setUp(self):
        keys.Window.setUp(self)
        self.show(0)
        self.settled()

    def choose(self, *rows):
        w = self.w
        w.list.setCurrentRow(rows[0], QItemSelectionModel.SelectionFlag.ClearAndSelect)
        for row in rows[1:]:
            w.list.setCurrentRow(row, QItemSelectionModel.SelectionFlag.Select)
        self.wait(lambda: w.current is w.photos[rows[-1]], 'photo shown')
        self.settled()

    def asked(self, command):
        """What the export dialog was asked for by `command` (the dialog itself is not opened)."""
        calls = []
        with patch.object(self.w, '_ask_export', lambda shot, *a, batch=None, **k: calls.append((shot, batch))):
            command()
            self.app.processEvents()
        (call,) = calls
        return call

    def test_export_is_for_the_selected_photos(self):
        w = self.w
        self.assertEqual(w.export_button.text(), '匯出…')
        shot, batch = self.asked(w._export)
        self.assertEqual((shot, batch), (w.current, None))          # one photo: as before
        self.choose(0, 2)
        self.assertEqual(w.export_button.text(), '匯出 2 張…')
        for command in (w._export, w.export_button.click, w._export_previous):
            shot, batch = self.asked(command)
            self.assertEqual(batch, (w.photos[0], w.photos[2]))
        w.list.selectAll()
        self.app.processEvents()
        self.assertEqual(w.export_button.text(), f'匯出 {len(w.photos)} 張…')
        self.assertEqual(self.asked(w._export)[1], tuple(w.photos))
        self.assertEqual(self.asked(w._export_batch)[1], tuple(w.photos))
        self.choose(1)
        self.assertEqual(w.export_button.text(), '匯出…')
        self.assertEqual(self.asked(w._export_batch)[1], tuple(w.photos))      # 批次匯出… is still every photo
        self.assertIsNone(self.asked(w._export)[1])


if __name__ == '__main__':
    unittest.main()
