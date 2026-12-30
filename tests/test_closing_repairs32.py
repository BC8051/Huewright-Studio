"""3.2 (1-6): a repair that was still being computed when the window was closed vanished without a word.

`closeEvent` stopped every repair, the one of the photo that is shown and those of photos that were left
(`RemovalPanel.detached`), as if they were previews. LaMa takes up to minutes, and nothing had said that closing
gives the result up. The window asks now: wait, give it up, or stay open. Waiting is for the result to be applied
AND stored, in the catalog and in the file beside the photo."""
from dataclasses import replace
import os
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QEvent, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import test_removal_resume30 as resume  # noqa: E402
from tone_relay import closing as closing_work, desktop, i18n, quit_reason, removal, sidecar  # noqa: E402
from tone_relay.edit_state import EditStore  # noqa: E402


class Window(resume.Base):
    """Only LaMa is replaced, by a render that waits for the test."""
    mocked = False

    def setUp(self):
        gate = self.gate = Event()
        self.fail_with = None
        real = desktop.PreviewRenderer
        self.addCleanup(gate.set)
        case = self

        class Slow:
            def render(self, *_, progress=None, **__):
                while not gate.wait(.02):
                    progress(SimpleNamespace(stage='LaMa', completed=0, total=0))
                if case.fail_with:
                    raise RuntimeError(case.fail_with)

        self.enterContext(patch.object(
            desktop, 'PreviewRenderer', lambda **options: Slow() if options == {'scopes': False} else real(**options)))
        # (and the preview of an applied repair: LaMa itself is not what is tested)
        self.enterContext(patch.object(removal, '_cached_fill', lambda region, alpha, *_: region[alpha > 0]))
        super().setUp()
        self.asked, self.answer = [], 'stay'

        def ask(photos, exporting):
            self.asked.append((sorted(path.name for path in photos), exporting))
            return self.answer
        self.w._ask_repairs = ask

    def close_window(self):
        self.answer = 'stop'
        self.w._stay_open()
        super().close_window()

    def closes(self):
        self.wait(lambda: self.w.closed and not self.w.isVisible(), 'closed')

    def in_catalog(self, name):
        return EditStore(self.root / 'photo-edits.sqlite3').read_many([self.root / name]).get(self.root / name)

    def stored(self, name):
        """The strokes of a photo, as a new session finds them: (in the catalog, in the file beside the photo)."""
        path = self.root / name
        state = self.in_catalog(name)
        beside = sidecar.find(path)
        return (len(state.strokes) if state is not None else 0,
                len(beside.contents.state.strokes) if beside is not None and beside.contents.state is not None else 0)

    def test_the_shown_photo_wait_and_the_repair_is_stored(self):
        self.ask()
        self.answer = 'wait'
        self.w.close()
        self.assertEqual(self.asked, [(['photo0.png'], False)])
        self.assertFalse(self.w.closing or self.w.closed)
        self.assertTrue(self.w.isVisible())
        self.w.close()                              # (once more: it waits already, nothing is asked again)
        self.assertEqual((len(self.asked), self.w.closing), (1, False))
        self.gate.set()
        self.closes()
        self.assertEqual(self.stored('photo0.png'), (1, 1))
        self.assertEqual(self.alerts, [])

    def test_the_next_session_has_it(self):
        self.ask()
        self.answer = 'wait'
        self.w.close()
        self.gate.set()
        self.closes()
        again = desktop.MainWindow(settings=self.w.settings, data_dir=self.root)
        self.addCleanup(self.w.deleteLater)
        self.w = again                              # (closed by the cleanup)
        again._ask_repairs = lambda photos, exporting: self.fail('nothing runs')
        again.show()
        again.add_files([str(self.root / 'photo0.png')])
        self.settle()
        self.assertEqual([stroke.selection.method for stroke in again.current.strokes], ['lama'])

    def test_a_repair_of_a_photo_that_was_left(self):
        self.ask()
        self.show(1)
        self.assertEqual(len(self.p.detached), 1)
        self.answer = 'wait'
        self.w.close()
        self.assertEqual(self.asked, [(['photo0.png'], False)])
        self.gate.set()
        self.closes()
        self.assertEqual((self.stored('photo0.png'), self.stored('photo1.png')), ((1, 1), (0, 0)))

    def test_it_waits_for_all_of_them(self):
        self.ask()
        self.show(1)
        self.ask()
        self.answer = 'wait'
        self.w.close()
        self.assertEqual(self.asked, [(['photo0.png', 'photo1.png'], False)])
        self.gate.set()
        self.closes()
        self.assertEqual((self.stored('photo0.png'), self.stored('photo1.png')), ((1, 1), (1, 1)))

    def test_staying_open_changes_nothing(self):
        first = self.w.photos[0]
        self.ask()
        self.w.close()
        self.assertEqual((len(self.asked), self.w.closing, self.w.isVisible(), self.p.repairing), (1, False, True, True))
        self.gate.set()
        self.wait(lambda: first.strokes and not self.p.repairing, 'applied as ever')
        self.assertTrue(self.w.isVisible())

    def test_giving_it_up(self):
        self.ask()
        self.show(1)
        self.answer = 'stop'
        self.w.close()
        self.closes()
        self.assertEqual((len(self.asked), self.stored('photo0.png')), (1, (0, 0)))

    def test_the_wait_can_be_ended(self):
        first = self.w.photos[0]
        self.ask()
        self.answer = 'wait'
        self.w.close()
        box = self.w.close_waits
        self.assertTrue(box.isVisible())
        self.assertIn('photo0.png', box.text())
        next(button for button in box.buttons() if button.text() == '不關閉').click()
        self.wait(lambda: self.w.close_waits is None, 'no longer waiting')
        self.gate.set()
        self.wait(lambda: first.strokes, 'applied')
        for _ in range(20):
            self.app.processEvents()
            sleep(.01)
        self.assertFalse(self.w.closing or self.w.closed)

    def test_the_wait_can_be_cut_short(self):
        self.ask()
        self.answer = 'wait'
        self.w.close()
        box = self.w.close_waits
        next(button for button in box.buttons() if button.text() == '停止並關閉').click()
        self.closes()
        self.assertEqual((len(self.asked), self.stored('photo0.png')), (1, (0, 0)))

    def test_a_repair_that_fails_keeps_the_window_open(self):
        """The strokes are still there to be used again; a window that closes anyway would lose them unseen."""
        self.ask()
        self.show(1)
        self.answer, self.fail_with = 'wait', 'the model'
        self.w.close()
        self.gate.set()
        self.wait(lambda: self.alerts, 'told')
        self.assertIn('photo0.png', self.alerts[0][1])
        self.assertFalse(self.w.closing or self.w.closed)
        self.assertIsNone(self.w.close_waits)
        self.show(0)
        self.assertFalse(self.p.resume.isHidden())

    def test_one_that_was_stopped_by_the_user_is_not_asked_about(self):
        self.ask()
        self.p._stop()
        self.w.close()
        self.closes()
        self.assertEqual(self.asked, [])

    def test_the_spot_tool_of_the_edit_page_too(self):
        w = self.w
        w.pending_spot = w.current, ((.5, .45),), .05, 1.
        w._run_spot()
        self.assertIsNotNone(w.spot_abort, w.spot_message)
        self.answer = 'wait'
        self.w.close()
        self.assertEqual(len(self.asked), 1)
        self.gate.set()
        self.closes()
        self.assertEqual(self.stored('photo0.png'), (1, 1))

    # ---- with an export ----
    def export(self):
        from tone_relay.exports import Formats
        out = self.root / 'out'
        out.mkdir()
        real, self.export_gate, began = desktop.process_batch, Event(), Event()
        self.addCleanup(self.export_gate.set)

        def slow(photos, *args, progress, **options):
            began.set()
            self.export_gate.wait(60)
            return real(photos, *args, progress=progress, **options)
        self.enterContext(patch.object(desktop, 'process_batch', slow))
        self.w._run_batch(self.w.photos, None, out, '_x', Formats(jpeg=True), None)
        self.wait(began.is_set, 'the export began')
        self.notices = []
        self.enterContext(patch.object(desktop, 'exec_localized', lambda box, *_: self.notices.append(box.text())))
        return out

    def test_an_export_and_a_repair_are_one_question(self):
        self.ask()
        out = self.export()
        self.answer = 'wait'
        self.w.close()
        self.assertEqual((self.asked, self.notices), ([(['photo0.png'], True)], []))
        self.gate.set()
        self.wait(lambda: self.w.photos[0].strokes, 'the repair')
        for _ in range(20):
            self.app.processEvents()
            sleep(.01)
        self.assertFalse(self.w.closing or self.w.closed)       # (the export is not done)
        self.export_gate.set()
        self.closes()
        self.assertEqual(sorted(path.name for path in out.iterdir()),
                         ['photo0_x_Rendered.jpg', 'photo1_x_Rendered.jpg'])
        self.assertEqual(self.stored('photo0.png'), (1, 1))
        self.assertEqual(self.notices, [])                      # (nobody is there to press 完成)

    def test_both_can_be_stopped(self):
        self.ask()
        out = self.export()
        self.answer = 'stop'
        self.w.close()
        self.assertEqual(len(self.asked), 1)
        self.assertTrue(self.w.batch_cancel is None or self.w.batch_cancel.is_set())
        self.export_gate.set()
        self.closes()
        self.assertEqual((list(out.iterdir()), self.stored('photo0.png')), ([], (0, 0)))

    def test_both_can_be_stopped_during_the_wait_without_a_second_question(self):
        self.ask()
        out = self.export()
        self.answer = 'wait'
        self.w.close()
        next(button for button in self.w.close_waits.buttons() if button.text() == '停止並關閉').click()
        self.app.processEvents()
        self.assertEqual((len(self.asked), self.notices, self.w.closing), (1, [], True))
        self.export_gate.set()
        self.closes()
        self.assertEqual((list(out.iterdir()), self.stored('photo0.png')), ([], (0, 0)))

    def test_an_export_of_one_photo_that_has_no_stop_of_its_own(self):
        """The same with 匯出 for one photo: it ends at its next step, once the window is closing."""
        from tone_relay.exports import Formats
        self.ask()
        out, asked = self.root / 'one', []
        out.mkdir()
        gate, began = Event(), Event()
        self.addCleanup(gate.set)

        def slow(photo, result, folder, stem, formats, cube, converter, report, state, **_):
            began.set()
            gate.wait(60)
            report('正在寫入')
            (folder / 'late.jpg').write_bytes(b'x')
        dialog = SimpleNamespace(folder=SimpleNamespace(text=lambda: str(out)), filename=SimpleNamespace(text=lambda: 'x'),
                                 workers=1, converter=None, formats=Formats(jpeg=True))
        self.w._ask_export = lambda *_, **__: dialog
        self.enterContext(patch.object(desktop, 'export_groups', slow))
        self.enterContext(patch.object(desktop, 'exec_localized', lambda box, *_: asked.append(box.text())))
        self.w._export()
        self.wait(began.is_set, 'the export began')
        self.answer = 'wait'
        self.w.close()
        self.assertEqual(self.asked, [(['photo0.png'], True)])
        next(button for button in self.w.close_waits.buttons() if button.text() == '停止並關閉').click()
        self.app.processEvents()
        self.assertEqual((len(self.asked), asked, self.w.closing), (1, [], True))
        gate.set()
        self.closes()
        self.assertEqual(list(out.iterdir()), [])

    def test_the_notice_of_an_export_with_failures_and_the_repair_ends_meanwhile(self):
        """The notice is a window in front of the one that waits: it is read first, and then the window closes."""
        self.notice(True)

    def test_the_notice_of_an_export_with_failures_and_the_repair_goes_on(self):
        self.notice(False)

    def notice(self, repair_first):
        from tone_relay.exports import Formats
        self.ask()
        out = self.root / 'out'
        out.mkdir()
        gate, began = Event(), Event()
        self.addCleanup(gate.set)
        real = desktop.process_batch

        def failing(photos, *args, progress, **options):
            began.set()
            gate.wait(60)
            results = real(photos, *args, progress=progress, **options)
            results[0].problems.append('the disk is full')
            return results
        with patch.object(desktop, 'process_batch', failing):
            self.w._run_batch(self.w.photos, None, out, '_x', Formats(jpeg=True), None)
            self.wait(began.is_set, 'the export began')
            self.answer = 'wait'
            self.w.close()
            waits = self.w.close_waits
            gate.set()
            seen = []

            def read():
                box = QApplication.activeModalWidget()
                if not isinstance(box, QMessageBox) or box is waits:
                    QTimer.singleShot(20, read)
                    return
                if repair_first and not self.w.photos[0].strokes:       # (it is read while the repair ends)
                    self.gate.set()
                    QTimer.singleShot(20, read)
                    return
                if not seen:
                    seen.append((box.text(), self.w.closing))
                    QTimer.singleShot(900, read)                        # (longer than the window looks again)
                    return
                seen.append(self.w.closing)
                next(button for button in box.buttons() if button.text() == '完成').click()
            QTimer.singleShot(0, read)
            self.wait(lambda: len(seen) == 2, 'read')
        self.assertIn('1 張有格式或處理錯誤', seen[0][0])
        self.assertEqual((seen[0][1], seen[1]), (False, False))         # (not closed under the notice)
        if not repair_first:
            self.app.processEvents()
            self.assertTrue(self.w.close_waits is waits and waits.isVisible() and waits.isEnabled())
            self.assertIs(QApplication.activeModalWidget(), waits)
            self.gate.set()
        self.closes()
        self.assertEqual(self.stored('photo0.png'), (1, 1))

    # ---- the end of the session ----
    def macos(self, code):
        """`code`: the reason in the Apple event that asks for the quit, None for Cmd+Q."""
        self.enterContext(patch.object(quit_reason, 'sys', SimpleNamespace(platform='darwin')))
        self.enterContext(patch.object(quit_reason, '_current', lambda: 'event'))
        self.enterContext(patch.object(quit_reason, '_code', lambda event: code))

    def session_ends(self):
        """The system says that it shuts down; on a Mac the event says so, too."""
        with patch.object(quit_reason, '_code', lambda event: int.from_bytes(b'shut', 'big')):
            self.w._session_ends()                              # QGuiApplication.commitDataRequest

    def quits(self, code):
        """What Qt does on macOS for every quit: commitDataRequest, then a Quit event, which closes the windows."""
        self.macos(code)
        self.w._session_ends()
        self.w.close()

    def test_cmd_q_on_macos_is_asked_about(self):
        """Qt sends commitDataRequest there for Cmd+Q too, which was taken for the end of the session."""
        self.ask()
        self.quits(None)
        self.assertEqual(len(self.asked), 1)
        self.assertFalse(self.w.closing or self.w.closed)
        self.assertEqual(len(self.w._repairs_under_way()), 1)

    def test_cmd_q_on_macos_during_an_export(self):
        asked = []
        with patch.object(self.w, '_exporting', lambda: True), \
                patch.object(self.w, '_stop_export_to_close', lambda: asked.append(1)):
            self.quits(None)
        self.assertEqual(asked, [1])
        self.assertFalse(self.w.closing or self.w.closed)

    def test_macos_logs_out(self):
        self.ask()
        self.quits(int.from_bytes(b'rlgo', 'big'))
        self.closes()
        self.assertEqual(self.asked, [])

    def test_macos_logs_out_during_the_wait(self):
        """And without commitDataRequest: a Qt that was built without it."""
        self.ask()
        self.answer = 'wait'
        self.w.close()
        self.macos(int.from_bytes(b'shut', 'big'))
        with patch.object(desktop.QApplication, 'topLevelWidgets', staticmethod(lambda: [self.w])):
            desktop.Application.event(self.app, QEvent(QEvent.Type.Quit))
        self.closes()
        self.assertEqual(len(self.asked), 1)

    def test_cmd_q_after_a_logout_that_was_called_off(self):
        self.ask()
        self.session_ends()
        self.quits(None)
        self.assertEqual(len(self.asked), 1)

    def test_the_system_shuts_down(self):
        """No question may hold it, and what has been edited is in the catalog before the answer to the system."""
        w = self.w
        self.ask()
        self.show(1)
        w._change_photo('x', grade=replace(w.current.grade, exposure=.7))
        self.assertTrue(w.pending_saves)
        self.session_ends()
        self.assertEqual(self.in_catalog('photo1.png').grade.exposure, .7)
        with patch.object(closing_work, 'exec_localized', lambda box: self.fail(box.text())):
            w.close()
            self.closes()
        self.assertEqual(self.asked, [])

    def test_a_shutdown_that_was_called_off_is_forgotten(self):
        self.session_ends()
        self.assertTrue(self.w._session_is_ending())
        with patch.object(closing_work, 'monotonic', lambda: monotonic() + 3600):
            self.assertFalse(self.w._session_is_ending())

    def test_a_shutdown_during_the_wait(self):
        self.ask()
        self.answer = 'wait'
        self.w.close()
        self.session_ends()
        self.w.close()
        self.closes()
        self.assertEqual(len(self.asked), 1)

    def test_quit_during_the_wait_goes_to_the_window(self):
        """Qt closes the open window first, which here means "do not close"."""
        self.ask()
        self.answer = 'wait'
        self.w.close()
        with patch.object(desktop.QApplication, 'topLevelWidgets', staticmethod(lambda: [self.w])):
            event = QEvent(QEvent.Type.Quit)
            desktop.Application.event(self.app, event)
        self.assertFalse(event.isAccepted())
        self.assertIsNotNone(self.w.close_waits)

    # ---- the question itself ----
    def test_the_question(self):
        """Three answers; the one that loses nothing is the default, Esc stays."""
        del self.w._ask_repairs
        said = []

        def respond(box):
            said.append((box.text(), [button.text() for button in box.buttons()],
                         box.defaultButton().text(), box.escapeButton().text()))
            box.escapeButton().click()
        photos = [Path(f'/x/{n}.raf') for n in 'abcd']
        with patch.object(closing_work, 'exec_localized', respond):
            for exporting in (False, True):
                self.assertEqual(self.w._ask_repairs(photos, exporting), 'stay')
            with patch.object(i18n, '_language', 'en'):
                self.w._ask_repairs(photos, False)
                self.w._ask_repairs(photos, True)
        (text, buttons, default, escape), (both, both_buttons, _, _), *english = said
        self.assertIn('4 項修復', text)
        self.assertIn('a.raf', text)
        self.assertEqual((sorted(buttons), default, escape),
                         (sorted(['等完成後關閉', '停止並關閉', '取消']), '等完成後關閉', '取消'))
        self.assertIn('匯出', both)
        self.assertEqual(sorted(both_buttons), sorted(buttons))
        for words, *_ in english:
            self.assertTrue(words.isascii() or not any('\u3400' <= letter <= '\u9fff' for letter in words), words)
        for language in ('en', 'zh-Hans'):
            for source in (*buttons, '不關閉', '修復還在計算', '匯出和修復仍在進行', '完成後關閉', '修復沒有套用'):
                self.assertIn(source, i18n._catalog()[language])


if __name__ == '__main__':
    unittest.main()
