"""A photo goes to Photoshop as a TIFF and comes back (3.2): where Photoshop is, how it is started, what the file is called, when it
was saved, and where it stands in the list. No Qt here; `photoshop_window` is the part of the window.

The file is an export like any other (`exports.export_targets`), 16 bits, beside the photo: `DSCF0278-編輯.tif`. Photoshop is never
asked anything: it is started with the file, and the file is looked at until it is another one. That is all that works with every
version of it, with any other program that the user chose, and on a network drive, which tells nobody of its changes.
"""
from dataclasses import dataclass, field
from logging import getLogger
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
from tempfile import TemporaryFile
from threading import Event, Lock, Thread
from time import monotonic

import tifffile

from . import file_names
from .file_names import NameRule, Part, Subject, Taken
from .imaging import PHOTO_EXTS

BUNDLE = 'com.adobe.Photoshop'                  # (Elements and Lightroom have others)
WORDS = {'zh-Hant': '編輯', 'zh-Hans': '编辑', 'en': 'Edit'}        # behind the photo's name; all three are known when it is read
_EDITED = re.compile(r'(?P<photo>.+)-(?:' + '|'.join(WORDS.values()) + r')(?P<more>(?:[ _-].*)?)', re.IGNORECASE | re.DOTALL)
NOT_OURS = '.psd', '.psb'
_LOG = getLogger(__name__)


# ---- where it is ---------------------------------------------------------------------------------------------------------

def _numbers(text):
    return tuple(map(int, re.findall(r'\d+', text or '')[:4]))


def _rank(name, version=''):
    """Which of several is taken: a finished version before a beta, then the newest."""
    year = re.search(r'\b(20\d\d)\b', name)
    return 'beta' not in name.casefold(), int(year[1]) if year else 0, _numbers(version)


def _mac_version(app):
    """The version of an application that is Photoshop; None for another."""
    try:
        with open(app / 'Contents' / 'Info.plist', 'rb') as file:
            about = plistlib.load(file)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    return str(about.get('CFBundleShortVersionString', '')) if about.get('CFBundleIdentifier') == BUNDLE else None


def _on_mac(roots, run):
    found = {app for root in roots for pattern in ('Adobe Photoshop*/Adobe Photoshop*.app', 'Adobe Photoshop*.app')
             for app in Path(root).expanduser().glob(pattern)}
    try:                                        # (what the system knows of applications, wherever they were put)
        listed = run(['/usr/bin/mdfind', f"kMDItemCFBundleIdentifier == '{BUNDLE}'"], capture_output=True, text=True, timeout=5).stdout
        found.update(Path(line) for line in listed.splitlines() if line.endswith('.app') and not any(part.startswith('.Trash') for part in Path(line).parts))
    except (OSError, subprocess.SubprocessError):
        pass
    versions = {app: _mac_version(app) for app in found}
    return [(_rank(f'{app.parent.name} {app.name}', version), app) for app, version in versions.items() if version is not None]


def _registered():
    """(the program, its version) of what Windows has in its registry."""
    import winreg
    found = []
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root, r'SOFTWARE\Adobe\Photoshop', 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
                for index in range(winreg.QueryInfoKey(key)[0]):
                    version = winreg.EnumKey(key, index)
                    try:
                        with winreg.OpenKey(key, version) as one:
                            found.append((Path(winreg.QueryValueEx(one, 'ApplicationPath')[0]) / 'Photoshop.exe', version))
                    except OSError:
                        continue
        except OSError:
            pass
        try:
            found.append((Path(winreg.QueryValue(root, r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\Photoshop.exe').strip('"')), ''))
        except OSError:
            pass
    return found


def _on_windows(folders, registered):
    found = {}
    try:
        for program, version in registered():
            found[program] = version
    except (ImportError, OSError):
        pass
    for folder in filter(None, folders):
        for program in Path(folder).glob('Adobe/Adobe Photoshop*/Photoshop.exe'):
            found.setdefault(program, '')
    return [(_rank(program.parent.name, version), program) for program, version in found.items() if program.is_file()]


def find(system=None, *, roots=('/Applications', '~/Applications'), run=subprocess.run, folders=None, registered=_registered):
    """The newest Photoshop of this computer, or None. It may take a second or two: not on the interface thread."""
    system = sys.platform if system is None else system
    if system == 'darwin':
        found = _on_mac(roots, run)
    elif system == 'win32':
        folders = (os.environ.get('ProgramW6432'), os.environ.get('ProgramFiles')) if folders is None else folders
        found = _on_windows(folders, registered)
    else:                                       # (there is no Photoshop for Linux: another program can be chosen)
        return None
    return max(found, key=lambda one: (one[0], str(one[1])))[1] if found else None


def usable(program, system=None):
    """Whether this can be started with a file: an application of macOS, or a program. Never a script of the Windows command line:
    that is read by a shell, whatever starts it, and a photo may be called anything."""
    system = sys.platform if system is None else system
    program = Path(program)
    if system == 'win32':
        return program.suffix.lower() == '.exe' and program.is_file()
    return system == 'darwin' and program.suffix.lower() == '.app' and program.is_dir() or program.is_file() and os.access(program, os.X_OK)


def title(program):
    """What a program is called in the interface: 'Photoshop', 'Affinity Photo 2'."""
    name = Path(program).stem if program else 'Photoshop'
    return 'Photoshop' if 'photoshop' in name.casefold() else name


# ---- started ---------------------------------------------------------------------------------------------------------------

def command(program, files, system=None):
    """The arguments that open the files. Each file is one argument with its whole path, so that a space, a quote or a dash at the
    beginning of its name mean nothing; there is no shell."""
    system = sys.platform if system is None else system
    files = [str(Path(file).absolute()) for file in files]
    if system == 'darwin' and Path(program).suffix.lower() == '.app':
        return ['/usr/bin/open', '-a', str(program), *files]
    return [str(program), *files]


def _environment():
    """This program's surroundings without what is only for itself: its Qt and its Python are not those of the other one."""
    return {name: value for name, value in os.environ.items()
            if not name.startswith(('QT_', 'QML', 'PYTHON', 'DYLD_', 'LD_LIBRARY_PATH'))}


def launch(program, files):
    """Open the files in the program. A ValueError says why it could not be started."""
    arguments = command(program, files)
    more = {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == 'win32' else {'start_new_session': True}
    try:
        started = subprocess.Popen(arguments, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   env=_environment(), **more)
    except OSError as error:
        raise ValueError(f'無法啟動「{title(program)}」：{error.strerror or error}') from error
    if arguments[0] == '/usr/bin/open':         # (it only passes the files on, and says when it could not)
        try:
            if started.wait(20):
                raise ValueError(f'無法啟動「{title(program)}」：open {started.returncode}')
        except subprocess.TimeoutExpired:
            pass
    Thread(target=started.wait, name='other-program', daemon=True).start()          # (or it stays as a dead process on macOS and Linux)
    return started


# ---- the file ----------------------------------------------------------------------------------------------------------------

def writable(folder):
    try:
        with TemporaryFile(dir=folder, prefix='.tonerelay-'):
            return True
    except OSError:
        return False


def photo_of(stem):
    """The name of the photo an edited one was made of: 'DSCF0278' for 'DSCF0278-編輯_02'; None for the name of any other photo."""
    found = _EDITED.fullmatch(stem)
    return found['photo'] if found else None


def name_for(source, folder, language='zh-Hant'):
    """The name of the TIFF, without its ending, for a photo: never one that is there. An edited one that is edited again is another
    one of the same photo, not one of an edited one."""
    stem = Path(source).stem
    rule = NameRule((Part('original'), Part('text', WORDS.get(language, WORDS['en']))), '-')
    return file_names.claim(file_names.stem(rule, Subject(photo_of(stem) or stem)), ('.tif',), Taken(os.listdir(folder)), whole=False)


def beside(paths):
    """A list of photos with each edited one right behind the photo it was made of (a RAW and its JPEG stay together). By its name
    alone it would stand before it. The order of everything else is kept, and that of an edited one whose photo is not there."""
    paths = tuple(paths)
    last, edited = {}, {}
    for path in paths:
        photo = photo_of(path.stem)
        if photo is None:
            last[path.parent, file_names.folded(path.stem)] = path
        else:
            edited[path] = path.parent, file_names.folded(photo)
    behind = {}
    for path, key in edited.items():
        if key in last:
            behind.setdefault(last[key], []).append(path)
    moved = {path for group in behind.values() for path in group}
    return tuple(one for path in paths if path not in moved for one in (path, *behind.get(path, ())))


def whole(path):
    """Whether a TIFF is all there: its table can be read and what it names lies within the file. Of another file nothing is asked."""
    if Path(path).suffix.lower() not in ('.tif', '.tiff'):
        return True
    try:
        size = os.stat(path).st_size
        with tifffile.TiffFile(path) as file:
            page = file.pages[0]
            return bool(page.dataoffsets) and all(start + length <= size for start, length in zip(page.dataoffsets, page.databytecounts))
    except Exception:                           # noqa: BLE001 - half a file breaks its reader in every way there is
        return False


# ---- when it was saved ----------------------------------------------------------------------------------------------------------

def _listed(path):
    """Size and time of a file on Windows as its folder lists them, without opening it. `os.stat` opens it for some 40 µs, and as
    long as anybody has a file open nobody can put another one in its place: a program that saves that way is told 'access denied'
    (in 476 of 4,000 tries while this asked without a pause, and in none like this). None: ask `os.stat`."""
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.FindFirstFileW.argtypes = wintypes.LPCWSTR, ctypes.POINTER(wintypes.WIN32_FIND_DATAW)
    kernel.FindFirstFileW.restype = wintypes.HANDLE
    kernel.FindClose.argtypes = wintypes.HANDLE,
    data = wintypes.WIN32_FIND_DATAW()
    search = kernel.FindFirstFileW(str(path), ctypes.byref(data))
    if search in (None, wintypes.HANDLE(-1).value):
        return None
    kernel.FindClose(search)
    if data.dwFileAttributes & 0x400:           # (a link or a file of a cloud drive: the list speaks of the link)
        return None
    written = (data.ftLastWriteTime.dwHighDateTime << 32) + data.ftLastWriteTime.dwLowDateTime       # (100 ns since 1601)
    return (data.nFileSizeHigh << 32) + data.nFileSizeLow, (written - 116444736000000000) * 100


def _state(path):
    found = _listed(path) if os.name == 'nt' else None
    if found is not None:
        return found
    try:
        found = os.stat(path)
    except OSError:                             # (between the old file and the new one, or the drive is away)
        return None
    return found.st_size, found.st_mtime_ns


@dataclass
class _File:
    source: Path                                # the photo it was made of
    told: tuple | None = None                   # its state when it was last said to be saved
    seen: tuple | None = None                   # at the last look
    since: float = 0.                           # when it became what it was then


@dataclass
class _Folder:
    changed: int | None = None                  # the time of the folder's own last change
    names: frozenset = frozenset()


@dataclass
class Watch:
    """Looks at the files that were handed over, on a thread of its own that ends when there are none. `tell(what, path, source)`:

        'saved'     the file is another one than before, and all of it is there. Again with each time it is saved.
        'foreign'   it was saved under its name as something that cannot be opened (a PSD).

    Photoshop writes a file of its own and gives it the name at the end; other programs write into the file that is there. Both are
    waited for: a file has to stay the same from one look to the next and has to be whole. New files whose name begins with that of
    the one that was handed over ('DSCF0278-編輯 拷貝.tif') are taken for others of the same photo."""
    tell: object
    pause: float = 1.5                          # s between two looks
    patience: float = 60.                       # s after which a file that stays as it is, and is not whole, is told of all the same
    files: dict = field(default_factory=dict)
    folders: dict = field(default_factory=dict)
    ours: set = field(default_factory=set)      # files this program is about to write itself
    lock: Lock = field(default_factory=Lock)
    stopped: Event = field(default_factory=Event)
    running: bool = False

    def expect(self, path):
        """This program writes the file: it is not one that somebody saved."""
        with self.lock:
            self.ours.add(Path(path))

    def add(self, path, source):
        """The file as it is now was handed over."""
        path = Path(path)
        state = _state(path)
        names = self._names(path.parent)
        with self.lock:
            self.files[path] = _File(Path(source), state, state, monotonic())
            self.folders.setdefault(path.parent, _Folder(*names))
            if self.running or self.stopped.is_set():
                return
            self.running = True
        Thread(target=self._run, name='saved-elsewhere', daemon=True).start()

    def stop(self):
        self.stopped.set()

    def _run(self):
        while not self.stopped.wait(self.pause):
            for event in self.look():
                if self.stopped.is_set():
                    return
                self.tell(*event)

    @staticmethod
    def _names(folder):
        try:
            changed = os.stat(folder).st_mtime_ns
            return changed, frozenset(os.listdir(folder))
        except OSError:
            return None, frozenset()

    def look(self):
        """One look at everything: the events."""
        with self.lock:
            files, folders = dict(self.files), dict(self.folders)
        found = []
        for path, file in files.items():
            state = _state(path)
            if state is None or state != file.seen:
                file.seen, file.since = state, monotonic()
            elif state != file.told and state[0] and (whole(path) or monotonic() - file.since > self.patience):
                file.told = state
                found.append(('saved', path, file.source))
        for folder, known in folders.items():
            try:                                # (a list of three thousand names over a network, only where there is a new one)
                if os.stat(folder).st_mtime_ns == known.changed:
                    continue
            except OSError:
                continue
            changed, names = self._names(folder)
            if changed is None:
                continue
            for name in sorted(names - known.names):
                found += self._new(folder / name, files)
            known.changed, known.names = changed, names
        return found

    def _new(self, path, files):
        """A file that was not there before."""
        with self.lock:
            if path in self.files or path in self.ours:
                return []
        parent = next((file for other, file in files.items() if other.parent == path.parent and path.stem.startswith(other.stem)), None)
        if parent is None:
            return []
        if path.suffix.lower() in NOT_OURS:
            return [('foreign', path, parent.source)]
        if path.suffix.lower() in PHOTO_EXTS:
            with self.lock:
                self.files[path] = _File(parent.source)     # (told of when it is whole)
        return []
