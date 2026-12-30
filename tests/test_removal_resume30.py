"""3.0 (owner, 2026-12-26): an object removal goes on when another photo is shown, and is applied when it is done.

Up to 2.8 a change of photo stopped the repair (the next photo's preview used the same single thread and would
have waited behind LaMa for up to two minutes), and the selection and the request were dropped without a word. The
3.0 audit offered the repair again on its photo; the owner asked for it to be finished in the background. A repair
has a thread of its own now: the panel lets it go, the window applies it to its photo as one step that can be
undone, and back on the photo while it runs the panel shows it again. One that could not be applied (the photo was
edited meanwhile) is offered again with a button."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import tone_relay.desktop as desktop  # noqa: E402
from tone_relay.desktop import MainWindow  # noqa: E402


class Base(unittest.TestCase):
    mocked = True

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def wait(self, ready, what):
        deadline = monotonic() + 120
        while not ready() and monotonic() < deadline:
            self.app.processEvents()
            sleep(.005)
        self.assertTrue(ready(), what)
        self.app.processEvents()

    def settle(self):
        w = self.w
        self.wait(lambda: (w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                           and w.last_preview == w.preview_revision and not w.preview_running), 'settled preview')

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        paths = []
        for index in range(2):
            pixels = np.full((240, 360, 3), 120 + 40 * index, np.uint8)
            pixels[100:130, 160:200] = 20
            paths.append(self.root / f'photo{index}.png')
            Image.fromarray(pixels).save(paths[-1])
        self.w = MainWindow(settings=QSettings(str(self.root / 'p.ini'), QSettings.Format.IniFormat), data_dir=self.root)
        self.addCleanup(self.close_window)
        self.p = self.w.removal
        self.requests = []
        if self.mocked:     # LaMa itself is not needed: the request is taken and answered by the test
            self.w._prepare_repair = lambda *request: self.requests.append(request)
        self.alerts = []
        self.w._alert = lambda *said: self.alerts.append(said)
        self.w.show()
        self.w.add_files([str(path) for path in paths])
        self.settle()
        self.w._change_page(5)
        self.app.processEvents()

    def close_window(self):
        self.w.close()
        self.wait(lambda: not self.w.jobs and not self.w.isVisible(), 'closed')
        self.w.deleteLater()

    def show(self, row):
        self.w.list.setCurrentRow(row)
        self.wait(lambda: self.w.current is self.w.photos[row], 'photo shown')
        self.settle()

    def ask(self):
        p = self.p
        p.tabs.setCurrentIndex(0)
        p.changes[100:130, 160:200] = 1
        p._refresh()
        self.assertTrue(p.apply.isEnabled())
        p._commit()
        self.assertTrue(p.repairing)
        return self.requests[-1] if self.mocked else None

class ThePanel(Base):
    def test_another_photo_does_not_stop_the_repair_and_its_photo_shows_it_again(self):
        p = self.p
        title, strokes, stop, completed, progress = self.ask()
        self.show(1)
        self.assertFalse(stop.is_set())             # it goes on
        self.assertFalse(p.repairing)               # this photo's panel is free
        self.assertEqual((p.cancel, list(p.detached)), (None, [stop]))
        self.assertTrue(p.resume.isHidden())
        self.assertIn('背景繼續', p.message.text())
        self.show(0)
        self.assertTrue(p.repairing and p.cancel is stop and not p.detached)
        self.assertIn('還在計算', p.message.text())
        self.assertFalse(p.apply.isEnabled())
        completed(None)                             # done while its photo is shown: as ever
        self.assertFalse(p.repairing)
        self.assertTrue(p.resume.isHidden())

    def test_the_page_can_be_left_too(self):
        p = self.p
        _, _, stop, _, _ = self.ask()
        self.w._change_page(1)
        self.app.processEvents()
        self.assertFalse(stop.is_set())
        self.assertEqual(list(p.detached), [stop])
        self.w._change_page(5)
        self.app.processEvents()
        self.assertTrue(p.repairing and p.cancel is stop)

    def test_done_away_it_is_said_and_nothing_is_offered(self):
        p = self.p
        _, _, _, completed, _ = self.ask()
        self.show(1)
        completed(None)
        self.assertEqual(p.detached, {})
        self.assertIn('photo0.png', self.w.status.text())
        self.assertIn('背景完成', self.w.status.text())
        self.assertIn('背景完成', p.message.text())
        self.show(0)
        self.assertTrue(p.resume.isHidden() and not p.repairing)

    def test_one_that_could_not_be_applied_is_offered_again_on_its_photo(self):
        p = self.p
        title, strokes, _, completed, _ = self.ask()
        self.show(1)
        completed('照片或設定已變更。請重試修復。')
        self.assertIn('photo0.png', self.w.status.text())
        self.assertTrue(p.resume.isHidden())        # nothing to offer on another photo
        self.show(0)
        self.assertFalse(p.resume.isHidden())
        self.assertIn('還沒有套用', p.message.text())
        p.resume.click()
        again = self.requests[-1]
        self.assertEqual((len(self.requests), again[0], again[1]), (2, title, strokes))
        self.assertTrue(p.resume.isHidden())
        again[3](None)
        self.show(1)
        self.show(0)
        self.assertTrue(p.resume.isHidden())

    def test_the_users_own_stop_and_a_changed_photo_offer_nothing(self):
        p = self.p
        _, _, stop, _, _ = self.ask()
        p._stop()
        self.assertTrue(stop.is_set())
        self.show(1)
        self.show(0)
        self.assertTrue(p.resume.isHidden() and not p.repairing)
        _, strokes, _, completed, _ = self.ask()
        self.show(1)
        self.w.photos[0].strokes = strokes[:-1] + (strokes[-1], strokes[-1])       # edited meanwhile (a paste)
        completed('照片或設定已變更。請重試修復。')
        self.show(0)
        self.assertTrue(p.resume.isHidden())

    def test_a_photo_put_back_to_how_it_came_gets_no_repair_afterwards(self):
        w, p = self.w, self.p
        _, _, first, _, _ = self.ask()
        w._reset_selected_photos()
        self.assertTrue(first.is_set() and not p.repairing)
        self.settle()
        _, _, second, _, _ = self.ask()
        self.show(1)
        w.list.setCurrentRow(1)
        _, _, other, _, _ = self.ask()
        w._selected_photos = lambda: [w.photos[0]]                  # (chosen in the strip, another one is shown)
        w._reset_selected_photos()
        self.assertTrue(second.is_set() and not other.is_set() and p.repairing and not p.detached)

    def test_delete_pressed_twice_does_not_turn_to_the_photo(self):
        """The regions that are left are worked out again, and until that is done the second Delete asked whether to
        delete the photo (with "delete" as the default), or deleted it at once where the question is switched off."""
        w, p = self.w, self.p
        for _ in range(2):
            _, strokes, _, completed, _ = self.ask()
            w.current.strokes = strokes
            completed(None)
        w._delete_photos = lambda: self.fail('the photo')
        p.history.setCurrentIndex(0)
        p.picked = True
        count = len(self.requests)
        w._delete_pressed()
        self.assertTrue(p.repairing)
        w._delete_pressed()
        self.assertEqual(len(self.requests), count + 1)
        self.assertEqual(len(self.requests[-1][1]), 1)

    def test_a_closing_window_stops_them_all(self):
        p = self.p
        _, _, first, _, _ = self.ask()
        self.show(1)
        _, _, second, _, _ = self.ask()
        p.stop_all()
        self.assertTrue(first.is_set() and second.is_set())
        self.assertEqual((p.detached, p.cancel), ({}, None))

    def test_the_words_have_their_languages(self):
        import json
        from tone_relay import i18n
        catalog = json.loads(Path(i18n.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        for language in ('en', 'zh-Hans'):
            for text in ('再修復一次', '這張照片的修復沒有完成，還沒有套用。', '修復會在背景繼續，完成後自動套用。',
                         '這張照片的修復還在計算，完成後會自動套用。', '「{name}」的修復沒有套用，回到這張照片可以再修復一次。',
                         '「{name}」的修復已在背景完成並套用，可復原。'):
                self.assertIn(text, catalog[language])


class TheWindow(Base):
    """With the window's own part: only LaMa is replaced, by a render that waits for the test."""
    mocked = False

    def setUp(self):
        gate = self.gate = Event()
        real = desktop.PreviewRenderer
        self.addCleanup(gate.set)

        class Slow:                                 # the renderer a repair makes for itself
            def render(self, *_, progress=None, **__):
                while not gate.wait(.02):
                    progress(SimpleNamespace(stage='LaMa', completed=0, total=0))   # (where it hears of a cancel)

        patched = patch.object(desktop, 'PreviewRenderer',
                               lambda **options: Slow() if options == {'scopes': False} else real(**options))
        patched.start()
        self.addCleanup(patched.stop)
        super().setUp()

    def test_it_is_applied_to_its_photo_while_another_is_shown(self):
        w, p = self.w, self.p
        first, second = w.photos
        self.ask()
        count = len(w.undo_history)
        self.show(1)                                # settles: this photo's preview does not wait for the repair
        self.assertEqual(first.strokes, ())
        self.gate.set()
        self.wait(lambda: first.strokes, 'applied in the background')
        self.assertIs(w.current, second)
        self.assertEqual((len(first.strokes), first.strokes[0].selection.method, second.strokes), (1, 'lama', ()))
        self.assertEqual((len(w.undo_history), w.undo_history[-1].title), (count + 1, 'AI 移除與修復'))
        self.assertIn(first.path, w.pending_saves)
        self.assertEqual((p.detached, p.interrupted), ({}, None))
        self.assertIn('photo0.png', w.status.text())
        w._undo()
        self.app.processEvents()
        self.assertEqual(first.strokes, ())

    def test_it_is_applied_also_when_another_folder_is_open_by_then(self):
        w, p = self.w, self.p
        first = w.photos[0]
        other = self.root / 'other'
        other.mkdir()
        Image.fromarray(np.full((200, 300, 3), 90, np.uint8)).save(other / 'elsewhere.png')
        self.ask()
        w.browse_folder(other)
        self.wait(lambda: [shot.path.name for shot in w.photos] == ['elsewhere.png'], 'the other folder')
        self.gate.set()                             # (the folder opens in the grid: nothing to settle)
        self.wait(lambda: first.strokes, 'applied to its photo')
        self.assertEqual((len(first.strokes), w.current.strokes, p.interrupted), (1, (), None))
        self.assertIn('photo0.png', w.status.text())
        self.assertIn(first.path, w.pending_saves)
        w.browse_folder(self.root)
        self.wait(lambda: first in w.photos, 'back')
        self.assertIs(w.photo_index[first.path], first)
        self.assertEqual(len(first.strokes), 1)

    def test_it_is_not_applied_to_a_photo_that_was_deleted_meanwhile(self):
        w = self.w
        first = w.photos[0]
        self.ask()
        self.show(1)
        self.assertTrue(w._note_deleted([first.path], 1))
        self.gate.set()
        self.wait(lambda: self.p.interrupted is not None, 'ended')
        self.assertEqual(first.strokes, ())

    def test_left_and_shown_again_it_is_applied_as_ever(self):
        w, p = self.w, self.p
        first = w.photos[0]
        self.ask()
        self.show(1)
        self.show(0)                                # (the count of previews has moved on: "changed", up to 3.0)
        self.assertTrue(p.repairing)
        self.gate.set()
        self.wait(lambda: first.strokes and not p.repairing, 'applied')
        self.assertIn('可復原', p.message.text())
        self.assertEqual(self.alerts, [])

    def test_a_photo_edited_meanwhile_keeps_its_settings(self):
        w, p = self.w, self.p
        first = w.photos[0]
        self.ask()
        self.show(1)
        first.tone = first.tone - 10                # (settings pasted to it from here)
        self.gate.set()
        self.wait(lambda: p.interrupted is not None, 'not applied')
        self.assertEqual(first.strokes, ())
        self.assertIn('沒有套用', w.status.text())

    def test_closing_ends_a_repair_that_goes_on(self):
        self.ask()
        self.show(1)
        self.assertEqual(len(self.p.detached), 1)
        self.w._ask_repairs = lambda photos, exporting: 'stop'      # (3.2: it is asked about, test_closing_repairs32)


if __name__ == '__main__':
    unittest.main()
