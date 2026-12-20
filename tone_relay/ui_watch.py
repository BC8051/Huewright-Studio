"""Measure how long the interface thread could not run.

Owner hang report, 2026-12-20: a worker created an ONNX Runtime session with the Core ML provider; ONNX Runtime
keeps Python's global lock for the whole session initialisation, Core ML compiled the model for more than half a
minute, and the interface thread waited for the lock all that time (macOS reported a hang).

A timer on the interface thread notes when it last ran. A late tick means the thread was held: by its own work, or
by a worker that kept the global lock inside one native call. The stalls are kept for tests and package checks
and logged, with what the editor was doing, so the next report names the cause.
"""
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

    def __init__(self, describe=None, parent=None):
        """`describe()` returns a short text of what is running (called on the interface thread)."""
        super().__init__(parent)
        self.describe = describe
        self.stalls = []                # (seconds, activity before, activity after)
        self.longest = 0.
        self._activity = ''
        self._last = monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(int(self.INTERVAL * 1000))
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def _tick(self):
        now = monotonic()
        held = now - self._last - self.INTERVAL
        self._last = now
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
