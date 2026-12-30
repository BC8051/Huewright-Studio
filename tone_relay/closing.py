"""What a window that is to be closed still computes for the user.

3.2 (owner, 2026-12-30): a repair that was under way vanished when the window was closed: it was ended like a preview,
and nothing had said so. LaMa takes up to minutes, and since 3.0 a repair goes on after its photo was left, so that the
user may not even remember it. The window asks now. While it waits it is not closing yet (`MainWindow.closing`): what
ends is applied and stored as ever, and then the window is closed the usual way, which waits for the catalog and for the
files beside the photos."""
import logging
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from . import quit_reason
from .i18n import exec_localized, listed, localize, tr

_LOG = logging.getLogger(__name__)
SESSION = 60.           # s a shutdown is taken to be under way after the system announced it (one called off is not told)
SESSION_SAVE = 4000     # ms the catalog may take then (Windows calls a program that does not answer for 5 s hung)


def _named(paths, most=3):
    names = [Path(path).name for path in paths]
    return listed(names[:most]) + (' …' if len(names) > most else '')


class WorkAtClose:
    """For `MainWindow`: the question before a window with repairs under way is closed, and the wait for them."""

    def _start_closing(self):
        self.repairs = {}               # its Event -> the photo; every repair that was begun and has not ended
        self.close_waits = None         # the notice on screen while the window waits for them
        self.close_failed = []          # (name, why) of those that failed meanwhile
        self.close_answered = False     # 停止並關閉 was pressed there: nothing is asked again
        self.session_told = None        # when the system said that the session ends

    # ---- repairs ----
    def _repair_begun(self, shot, cancel, done):
        """`done(result, error)` ends the repair and returns why it was not applied; the callback for the job."""
        self.repairs[cancel] = shot

        def ended(result, error):
            self.repairs.pop(cancel, None)
            failed = done(result, error)
            if failed and self.close_waits is not None:
                self.close_failed.append((shot.title, failed))
        return ended

    def _repairs_under_way(self):
        self.repairs = {cancel: shot for cancel, shot in self.repairs.items() if not cancel.is_set()}
        return [shot.path for shot in self.repairs.values()]

    def _exporting(self):
        return self.batch_job is not None or self.export_job is not None

    # ---- the question ----
    def _may_close(self):
        """Before anything is ended. False: the window stays open, for good or until its work is done."""
        if self.close_answered or self._session_is_ending():
            self._stay_open()
            self._stop_exports()
            return True
        repairs = self._repairs_under_way()
        if self.close_waits is not None and (repairs or self._exporting() or self.card_import.under_way):
            self.close_waits.raise_()
            return False
        if self.card_import.under_way and self.isVisible():
            answer = self._ask_import()
            if answer != 'stop':
                if answer == 'wait':
                    self._wait_to_close()
                return False
            self.card_import.give_up()
        if not repairs or not self.isVisible():
            return not self._exporting() or self._stop_export_to_close()
        self.close_asking = True
        try:
            answer = self._ask_repairs(repairs, self._exporting())
        finally:
            self.close_asking = False
        if answer == 'wait':
            self._wait_to_close()
        elif answer == 'stop':
            self._stop_exports()
            return True
        return False

    def _ask_repairs(self, photos, exporting):
        """'wait', 'stop' (give them up) or 'stay'. (Tests answer here: a question nobody answers holds a run.)"""
        named = tr(f'還有 {len(photos)} 項修復正在計算，還沒有套用到照片（{_named(photos)}）。')
        if exporting:
            title = '匯出和修復仍在進行'
            text = named + '\n' + tr('匯出也還沒有完成。現在關閉，修復不會保留，正在處理的照片不會輸出；已匯出的檔案會保留。')
        else:
            title, text = '修復還在計算', named + '\n' + tr('現在關閉，這些修復不會保留。')
        box = QMessageBox(QMessageBox.Icon.Question, title, text, parent=self)
        wait = box.addButton('等完成後關閉', QMessageBox.ButtonRole.AcceptRole)
        stop = box.addButton('停止並關閉', QMessageBox.ButtonRole.DestructiveRole)
        stay = box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(wait)
        box.setEscapeButton(stay)
        exec_localized(box)
        return {wait: 'wait', stop: 'stop'}.get(box.clickedButton(), 'stay')

    def _ask_import(self):
        """As `_ask_repairs`, for photos that are being copied from a memory card (3.2, card_import.py)."""
        box = QMessageBox(QMessageBox.Icon.Question, '記憶卡匯入仍在進行',
                          tr('現在關閉會停止匯入。已匯入的檔案會保留；下次打開「從記憶卡匯入」，可以從中斷的地方接著。'), parent=self)
        wait = box.addButton('等完成後關閉', QMessageBox.ButtonRole.AcceptRole)
        stop = box.addButton('停止並關閉', QMessageBox.ButtonRole.DestructiveRole)
        stay = box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(wait)
        box.setEscapeButton(stay)
        self.close_asking = True
        try:
            exec_localized(box)
        finally:
            self.close_asking = False
        return {wait: 'wait', stop: 'stop'}.get(box.clickedButton(), 'stay')

    # ---- the wait ----
    def _wait_to_close(self):
        self.close_failed = []
        box = self.close_waits = QMessageBox(QMessageBox.Icon.Information, '完成後關閉', '', parent=self)
        self.close_stops = box.addButton('停止並關閉', QMessageBox.ButtonRole.DestructiveRole)
        stay = box.addButton('不關閉', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(stay)
        box.setEscapeButton(stay)
        box.finished.connect(lambda _: self._wait_answered(box))
        self._tell_wait()
        box.open()
        self._close_when_done()                 # (they may have ended while the question was on screen)

    def _tell_wait(self):
        repairs, exporting = self._repairs_under_way(), self._exporting()
        lines = [tr(f'還有 {len(repairs)} 項修復正在計算（{_named(repairs)}）。')] if repairs else []
        lines += [tr('匯出仍在進行。')] if exporting else []
        lines += [tr('記憶卡匯入仍在進行。')] if self.card_import.under_way else []
        self.close_waits.setText('\n'.join((*lines, tr('完成並存好之後，視窗會自動關閉。'))))
        localize(self.close_waits)

    def _wait_answered(self, box):
        if box is not self.close_waits:
            return                              # (put away by the window itself)
        stop = box.clickedButton() is self.close_stops
        self._stay_open()
        if stop:
            for cancel in self.repairs:
                cancel.set()
            self.close_answered = True
            try:
                self.close()
            finally:
                self.close_answered = False

    def _stay_open(self):
        """The window no longer waits to be closed."""
        box, self.close_waits = self.close_waits, None
        if box is not None:
            box.hide()
            box.deleteLater()

    def _close_when_done(self):
        """A job has ended while the window waits."""
        if self.close_waits is None:
            return
        if self._repairs_under_way() or self._exporting() or self.card_import.under_way:
            self._tell_wait()
            return
        box = self.close_waits
        QTimer.singleShot(0, self, lambda: self._close_now(box))

    def _close_now(self, box):
        if box is not self.close_waits or box is None:
            return
        front = QApplication.activeModalWidget()
        if front is not None and front is not box:      # (another question of this window: it is answered first)
            QTimer.singleShot(500, self, lambda: self._close_now(box))
            return
        self._stay_open()
        if self.close_failed:
            said = '\n'.join(tr(f'「{name}」的修復沒有套用：{why}') for name, why in self.close_failed)
            self._alert('修復沒有套用', tr('視窗沒有關閉，因為有修復沒有完成。回到照片可以再試一次。') + '\n' + said)
            return
        self.close()

    # ---- the end of the session ----
    def _session_ends(self, _manager=None):
        """`QGuiApplication.commitDataRequest`: the system shuts down or the user logs out, and waits for this answer.
        Nothing may be asked. On Windows the program is ended soon after it, whatever it does then: what has been
        edited is stored now, on the thread of the saves, which needs nothing from this one. A repair cannot be waited
        for; that it was given up is in the log. macOS sends it for every quit: one of the user's is asked about as ever."""
        if quit_reason.ordinary():
            self.session_told = None        # (a session that was to end goes on)
            return
        self.session_told = monotonic()
        if self.closed:
            return
        if self.repairs:
            _LOG.warning('The session ends with %d repair(s) under way', len(self._repairs_under_way()))
        self._finish_drag_edit()
        self._save_catalog()
        self.save_pool.waitForDone(SESSION_SAVE)

    def _session_is_ending(self):
        return (QApplication.instance().isSavingSession()
                or self.session_told is not None and monotonic() - self.session_told < SESSION)
