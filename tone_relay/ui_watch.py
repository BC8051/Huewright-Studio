"""Measure how long the interface thread could not run.

Owner hang report, 2026-12-20: a worker created an ONNX Runtime session with the Core ML provider; ONNX Runtime
keeps Python's global lock for the whole session initialisation, Core ML compiled the model for more than half a
minute, and the interface thread waited for the lock all that time (macOS reported a hang).

A timer on the interface thread notes when it last ran. A late tick means the thread was held: by its own work, or
by a worker that kept the global lock inside one native call. The stalls are kept for tests and package checks
and logged, with what the editor was doing, so the next report names the cause.

2.5: given the session's log file (`record`), a stall is also written there, and when the thread has not run for
DUMP seconds every thread's Python stack is written while the stall is still going on (faulthandler's own
watchdog thread does that without Python's lock). A stall on the owner's Mac that the test machines do not
show (2026-12-21, "the whole application stops while a RAW decodes, then comes back") then names itself:
the file is ~/Library/Logs/ToneRelay/crash-*.log (Windows: %LOCALAPPDATA%\\ToneRelay\\Logs).
"""
import faulthandler
import json
import logging
import os
import sys
from time import monotonic

from PySide6.QtCore import QObject, QTimer

_LOG = logging.getLogger(__name__)


class StallWatch(QObject):
    INTERVAL = .05          # seconds between ticks
    REPORT = .75            # a later tick than this is recorded
    DUMP = 2.               # seconds without a tick before every thread's stack goes to `record`
    DUMPS = 20              # at most this many stack dumps per session

    def __init__(self, describe=None, parent=None, record=None):
        """`describe()` returns a short text of what is running (called on the interface thread).
        `record`: an open text file for stalls and the stacks of long ones, or None."""
        super().__init__(parent)
        self.describe = describe
        self.record = record
        self._ticks = 0
        self._dumps = 0
        self.stalls = []                # (seconds, activity before, activity after)
        self.longest = 0.
        self._activity = ''
        self._last = monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(int(self.INTERVAL * 1000))
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def _arm(self):
        """(Re)start the watchdog: unless this runs again within DUMP seconds, all stacks are written."""
        try:
            faulthandler.dump_traceback_later(self.DUMP, file=self.record)
        except (OSError, RuntimeError, ValueError):
            self.record = None

    def _tick(self):
        now = monotonic()
        held = now - self._last - self.INTERVAL
        self._last = now
        self._ticks += 1
        if self.record is not None and (self._ticks % 10 == 1 or held > self.REPORT):
            if held >= self.DUMP - .6:
                self._dumps += 1            # the watchdog has (very likely) written the stacks of this stall
            if self._dumps < self.DUMPS:
                self._arm()
            else:
                faulthandler.cancel_dump_traceback_later()
        activity = ''
        if self.describe is not None:
            try:
                activity = str(self.describe())
            except Exception:           # a diagnostic must never take the editor down
                activity = '?'
        if held > self.REPORT:
            self.longest = max(self.longest, held)
            self.stalls.append((round(held, 2), self._activity, activity))
            del self.stalls[:-200]
            _LOG.warning('interface thread held for %.1f s (before: %s; after: %s)', held, self._activity, activity)
            self._record(held, activity)
        self._activity = activity

    def _record(self, held, activity):
        """TONERELAY_UI_STALLS=<file>: one JSON line per stall (test runs and package checks collect them)."""
        if self.record is not None:
            try:
                self.record.write(f'interface thread held for {held:.1f} s (before: {self._activity}; '
                                  f'after: {activity})\n')
                self.record.flush()
            except (OSError, ValueError):
                self.record = None
        target = os.environ.get('TONERELAY_UI_STALLS')
        if not target:
            return
        try:
            with open(target, 'a', encoding='utf-8') as handle:
                handle.write(json.dumps({'seconds': round(held, 2), 'before': self._activity, 'after': activity,
                                         'script': os.path.basename(sys.argv[0]) if sys.argv else ''},
                                        ensure_ascii=False) + '\n')
        except OSError:
            pass

    def reset(self):
        self.stalls.clear()
        self.longest = 0.
        self._last = monotonic()

    def stop(self):
        self._timer.stop()
        if self.record is not None:
            faulthandler.cancel_dump_traceback_later()
