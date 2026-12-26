"""One window of the program for a user's data, however often it is started.

3.0 (owner, 2026-12-26): on Windows two clicks on the icon were two programs with the same catalog, and of two
edits of one photo the one stored last replaced the other. The start that finds another one running asks that one
to come to the front (and to open the files it was given) and ends.

Who is first is decided by a lock file, which the system takes from a program that has ended, however it ended; the
message goes through a local socket (a named pipe on Windows) whose name comes from the data folder, so another
user's program, or one with another data folder, is not concerned. A program that holds the lock and does not
answer within a few seconds is taken for one that hangs: this start then goes on, so that the user is not locked
out by it."""
from hashlib import sha1
import json
import os
from pathlib import Path
from time import monotonic, sleep

from PySide6.QtCore import QLockFile, QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from . import former_name


def folder():
    """Where the lock lies: beside the data folder (which a first start may still be copying from the old name)."""
    from PySide6.QtCore import QStandardPaths
    return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)) / former_name.PRODUCT


class OneWindow(QObject):
    def __init__(self, place, parent=None):
        super().__init__(parent)
        place = Path(place)
        place.mkdir(parents=True, exist_ok=True)
        self.name = 'huewright-' + sha1(str(place.resolve()).encode('utf-8', 'surrogatepass')).hexdigest()[:24]
        self.lock = QLockFile(str(place / 'window.lock'))
        self.lock.setStaleLockTime(0)       # never by age: a session lasts as long as it lasts
        self.server = None
        self.receiver = None
        self.waiting = []                   # what was asked before the window was there

    def first(self):
        """Whether this start is the one that runs (it listens from now on)."""
        if not self.lock.tryLock(0):
            return False
        QLocalServer.removeServer(self.name)        # (the socket file of a start that ended without closing it)
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._connected)
        self.server.listen(self.name)
        return True

    def receive(self, receiver):
        """receiver(paths) is called for every later start, also for those that came before the window was up."""
        self.receiver = receiver
        waiting, self.waiting = self.waiting, []
        for paths in waiting:
            receiver(paths)

    def _connected(self):
        # (No function of Python's keeps a socket: each is the server's child and goes with it, on this thread.
        # Objects of Qt that only Python's collector lets go can be let go on whichever thread it runs.)
        while self.server is not None and self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            socket.readyRead.connect(self._read)
            socket.disconnected.connect(socket.deleteLater)
            if socket.canReadLine():
                self._asked(socket)

    def _read(self):
        socket = self.sender()
        if isinstance(socket, QLocalSocket):
            self._asked(socket)

    def _asked(self, socket):
        if not socket.canReadLine():
            return
        try:
            paths = [str(path) for path in json.loads(bytes(socket.readLine().data()).decode('utf-8'))['paths']][:500]
        except (KeyError, TypeError, ValueError):
            paths = []
        socket.write(b'ok\n')
        socket.flush()
        if self.receiver is None:
            self.waiting.append(paths)
        else:
            self.receiver(paths)

    def tell(self, paths=(), wait=5.):
        """From a later start: ask the one that runs to come forward with `paths`. False when it does not answer."""
        if os.name == 'nt':                 # (Windows lets a program come to the front only if it is allowed to)
            try:
                import ctypes
                held, pid, *_ = self.lock.getLockInfo()
                if held and pid:
                    ctypes.windll.user32.AllowSetForegroundWindow(int(pid))
            except Exception:               # noqa: BLE001 - a courtesy: the message goes out whatever happens here
                pass
        message = json.dumps({'paths': [str(path) for path in paths]}).encode('utf-8') + b'\n'
        end = monotonic() + wait
        while True:
            socket = QLocalSocket()
            socket.connectToServer(self.name)
            if socket.waitForConnected(500):
                socket.write(message)
                socket.flush()
                socket.waitForBytesWritten(1000)        # (False when flush has sent it all already)
                answered = socket.canReadLine() or socket.waitForReadyRead(2000)
                socket.disconnectFromServer()
                if answered:
                    return True
            if monotonic() >= end:
                return False
            sleep(.2)                       # (it may be starting: the lock is taken before it listens)

    def release(self):
        if self.server is not None:
            self.server.close()
            self.server.deleteLater()
            self.server = None
        self.receiver = None
        self.lock.unlock()


def come_forward(window, paths=()):
    """The window a later start asked for: shown, in front, with the files that start was given."""
    from PySide6.QtCore import Qt
    if window.closing or window.closed:
        return
    window.setWindowState((window.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive)
    window.show()
    window.raise_()
    window.activateWindow()
    files = [path for path in paths if os.path.isfile(path)]
    if files and window.isEnabled() and window.batch_job is None and window.export_job is None:
        window.add_files(files)
