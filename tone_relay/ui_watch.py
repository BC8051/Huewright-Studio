"""Measure how long the interface thread could not run.

Owner hang report, 2026-12-20: a worker created an ONNX Runtime session with the Core ML provider; ONNX Runtime
keeps Python's global lock for the whole session initialisation, Core ML compiled the model for more than half a
minute, and the interface thread waited for the lock all that time (macOS reported a hang).

A timer on the interface thread notes when it last ran. A late tick means the thread was held: by its own work, or
by a worker that kept the global lock inside one native call. The stalls are kept for tests and package checks
and logged, with what the editor was doing, so the next report names the cause.

2.5: given the session's log file (`record`), a stall is also written there, and when the thread has not run for
DUMP seconds every thread's Python stack is written while the stall is still going on: the file is
~/Library/Logs/Huewright/crash-*.log (Windows: %LOCALAPPDATA%\\Huewright\\Logs; until 2.8 ToneRelay).

2.8 (owner hang report, 2026-12-24: back in the editor after a while in other applications, the beach ball for
good): until now the stacks were written by `faulthandler.dump_traceback_later`, re-armed from the timer. Its
watchdog thread reads the other threads' frames without Python's lock and with every signal blocked. In the
report it faults on one instruction of `dump_frame` (the load of `code->co_filename`, from a frame that was gone)
without end: on macOS a blocked SIGSEGV is never delivered, the instruction is simply run again. The interface
thread waits for that thread inside the next `dump_traceback_later`, which first joins it, with Python's lock
held. It happened in the background, minutes before the owner came back: App Nap delays the timer by more than
DUMP seconds, the watchdog fires, and the late ticks arrive in the same wake-up, so the interface thread runs
Python code while its own frames are being read. (CPython gh-116008, gh-140815: the watchdog is not synchronised
with running threads in any version.)
Nothing here calls `dump_traceback_later` any more. The stacks are written by `Watchdog`, a daemon thread of
Python's own that holds the lock while it reads them (so every frame it follows exists), that the interface
thread never waits for, and that leaves an idle or napping application alone. What it cannot do is run while a
worker keeps the lock inside one native call (the report of 2026-12-20): of such a stall the stacks are taken
when it ends (`Watchdog.late`). `faulthandler.enable` stays, for real crashes: it runs in the faulting thread,
with the signal unblocked, and a second fault ends the process instead of spinning.
"""
import json
import logging
import os
import sys
import threading
from time import monotonic, process_time

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtGui import QGuiApplication

_LOG = logging.getLogger(__name__)


def stacks(skip=(), interface=None):
    """Every thread's Python stack as text, in faulthandler's layout. The caller holds Python's lock (any Python
    code does), so every frame followed here exists; threads may be caught a few instructions apart."""
    names = {ident: thread.name for ident, thread in dict(getattr(threading, '_active', {})).items()}
    lines = []
    for ident, frame in sys._current_frames().items():
        if ident in skip:
            continue
        name = 'interface thread' if ident == interface else names.get(ident, '')
        lines.append(f'Thread 0x{ident:016x}{f" [{name}]" if name else ""} (most recent call first):')
        depth = 0
        while frame is not None and depth < 100:
            code = frame.f_code
            lines.append(f'  File "{code.co_filename}", line {frame.f_lineno or 0} in {code.co_name}')
            frame, depth = frame.f_back, depth + 1
        if frame is not None:
            lines.append('  ...')
        lines.append('')
    return '\n'.join(lines)


class Watchdog:
    """Writes every thread's Python stack to the file descriptor `fd` when `beat()` has not been called for
    `after` seconds: once per silence, at most `limit` times. A daemon thread; nothing ever waits for it.

    `beat(awake, loop)`: `awake` False means the application is in the background (macOS delays its timers there:
    a late beat is no stall). `loop` is the frame that runs the event loop (the frame itself: a frame object's
    address is given to the next one as soon as it is gone): when the interface thread
    is in that frame it runs no Python code of its own, and if the process has used next to no processor time
    since the last beat as well, it is idle or napping (a display that sleeps naps a frontmost application too)
    and nothing is written. (Not seen either: an interface thread that waits in that frame for something
    which uses no processor.) A worker that keeps Python's lock inside one native call uses the processor, but
    this thread cannot run before it lets go: `late()` then writes the stacks from the interface thread."""
    IDLE = .1               # less than this share of one processor since the last beat: nothing is running

    def __init__(self, fd, after, limit=20):
        self.fd, self.after, self.limit = fd, after, limit
        self.dumps = 0
        self._interface = threading.get_ident()
        self._state = (monotonic(), process_time(), True, None)      # one object: read and replaced whole
        self._seen = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name='stall-watch', daemon=True)
        self._thread.start()

    def beat(self, awake=True, loop=None):
        self._state = (monotonic(), process_time(), awake, loop)

    def stop(self):
        self._stop.set()                # (not joined: the interface thread waits for nothing here)
        self._state = (monotonic(), process_time(), False, None)

    def _run(self):
        step = max(.02, self.after / 4)
        while not self._stop.wait(step):
            try:
                self._look()
            except Exception as error:  # a diagnostic must never take the editor down
                _LOG.warning('stall watch ended: %r', error)
                return

    def _look(self):
        state = self._state
        beat, used, awake, loop = state
        silent = monotonic() - beat
        if not awake or silent < self.after or state is self._seen or self.dumps >= self.limit:
            return
        frame = sys._current_frames().get(self._interface)
        if frame is None:
            return
        if frame is loop and process_time() - used < self.IDLE * silent:
            return                      # idle in the event loop and nothing is running: asleep, not held
        del frame
        self._write(state, f'The interface thread has not run for {silent:.1f} s.')

    def late(self, silent):
        """On the interface thread, at the first tick after `silent` seconds without one: if this thread could
        not write the stacks while that lasted (a worker kept Python's lock), they are written now, as they are
        just after it. Nothing for a process that was not running (asleep, or the machine was)."""
        state = self._state
        if (not state[2] or silent < self.after or state is self._seen or self.dumps >= self.limit
                or process_time() - state[1] < self.IDLE * silent):
            return
        self._write(state, f'The interface thread did not run for {silent:.1f} s; the stacks as it ended.')

    def _write(self, state, what):
        self._seen = state
        self.dumps += 1
        text = (f'Timeout ({int(self.after) // 3600}:{int(self.after) % 3600 // 60:02}:{self.after % 60:02.0f})! '
                f'{what}\n' + stacks(skip=(self._thread.ident,), interface=self._interface) + '\n')
        if self._stop.is_set():
            return
        try:
            os.write(self.fd, text.encode('utf-8', 'replace'))
        except OSError:
            self.dumps = self.limit     # the file is gone: no further attempts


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
        self.stalls = []                # (seconds, activity before, activity after)
        self.longest = 0.
        self._activity = ''
        # None until the event loop has called the timer once: until then the window is being built, which is no
        # stall (2.2 s on the owner's PC: the first entry and the first stack dump of every session's log).
        self._last = None
        # In the background macOS's App Nap delays this timer by seconds to minutes: a late tick there is no
        # stall, and the time counts again from the moment the application is back. Known from the signal only,
        # so a test without a window (the application is "inactive" then) measures as before.
        self._background = False
        self._loop = None
        self._dog = None
        if record is not None and os.environ.get('TONERELAY_STALL_STACKS', '1') != '0':
            try:
                self._dog = Watchdog(record.fileno(), self.DUMP, self.DUMPS)
                self._dog.beat(False)
            except (OSError, RuntimeError, ValueError):
                self._dog = None
        application = QGuiApplication.instance()
        if application is not None:
            application.applicationStateChanged.connect(self._state_changed)
        self._timer = QTimer(self)
        self._timer.setInterval(int(self.INTERVAL * 1000))
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def _state_changed(self, state):
        self._background = state != Qt.ApplicationState.ApplicationActive
        if self._last is None:
            return
        self._last = monotonic()
        if self._dog is not None:
            self._dog.beat(not self._background, self._loop)

    def _tick(self):
        now = monotonic()
        held = 0. if self._last is None else now - self._last - self.INTERVAL
        self._last = now
        if self._background:
            held = 0.
        if self._dog is not None:
            if held >= self.DUMP:
                self._dog.late(held)
            # The frame this was called from runs the event loop (main(), or whatever opened a dialog).
            self._loop = sys._getframe().f_back
            self._dog.beat(not self._background, self._loop)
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
        self._loop = None
        if self._dog is not None:
            self._dog.stop()
