"""Photos from a memory card into a folder, and into a second one as a backup (3.2, orders 4-7). No Qt here.

    found = scan(source)                                # what is on the card, by shot, in the order of taking
    choice = Choice(source, target, second, rule, role='初音', folders='YYYY-MM-DD')
    with Journal(data / 'card-import.sqlite3') as journal:
        plan = make_plan(found, choice, journal)        # the names to come, what is skipped and why
        result = run(found, choice, journal, stopped, report)

**The card is opened for reading only.** Nothing here creates, changes, renames or deletes a file below `Choice.source`, and
`refusal` says no to a destination that lies on the card.

One file: read from the card once, written under a temporary name into every place at the same time, flushed to the disk, read
back from there; only when what is read back has the SHA-256 of what came from the card does it get its name, in one step that
fails where the name exists. So a file with a proper name is whole, whenever the program, the card or the disk ends.
`card_journal.py` has the temporary name before the file exists: the next run removes what was left of the last one.

Known again by content. A photo that was imported before is not copied a second time, whatever it or its card is called now. Size and
both ends (64 KB each: the time, the serial number of the shot and the end of the packed picture) find it quickly; if its name and time are
those it had then too, that is enough, otherwise it is read in full and its SHA-256 decides. The same for a file that
lies in the destination without the journal knowing it (copied by hand). An .xmp goes with its photo: many have the same content.

**What was imported once and is not there any more is imported again** (`Choice.missing`). It may have been moved or deleted on
purpose; but it may as well exist nowhere but on the card, and the user empties the card after an import. A copy too many is deleted in
a moment, a photo too few is gone. `Row.there` and `Result.tally` say of every file in which places it lies, not that all is well."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import datetime
import errno
from functools import cached_property
import hashlib
import json
import logging
import mmap
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
from threading import Event
from time import monotonic, sleep
from uuid import uuid4

from . import capture_info, file_names
from .adobe import is_camera_raw, move_new
from .card_journal import Busy
from .failures import _NO_SPACE, _WINDOWS_FULL, describe
from .file_names import NameRule, Part, Subject, Taken, folded
from .imaging import PHOTO_EXTS

_LOG = logging.getLogger(__name__)
MAIN, SECOND = 0, 1                     # the places
CHUNK, ENDS = 4 << 20, 1 << 16          # bytes read at a time; bytes of each end that find a file again
SPARE = 64 << 20                        # bytes that stay free on a disk
TELL = .1                               # s between two reports of the progress
FOLDERS = '', 'YYYY-MM-DD', 'YYYYMMDD', 'YYYY/YYYY-MM-DD'       # the folders by date there are to choose from
SHAPES = 200                            # different names around the number for which the highest one is looked up
RULE = NameRule((Part('date', form='YYYYMMDD'), Part('role'), Part('number', start=1, digits=3)), use_changed=True)
_STAGE = re.compile(r'\.huewright-[0-9a-f]{32}\.part')
_SYSTEM = {'$recycle.bin', 'system volume information', 'recycler'}
# What cameras make at the top of a card. A disk on which one of the photographer's own folders is called DCIM has others beside it.
_CAMERA_FOLDERS = {'dcim', 'misc', 'private', 'clip', 'mp_root', 'avf_info', 'avchd', 'sony', 'nikon', 'canonmsc', 'eosmisc',
                   'pana_grp', 'ap_dl', 'm4root', 'xdroot', 'contents', 'photo', 'video', 'ricoh', 'leica', 'sigma', 'gopro', 'dji'}


class Stopped(Exception):
    """The user has cancelled, or the window closes."""


class CardGone(Exception):
    """The card cannot be read any more: pulled out, or its reader."""


class NoRoom(Exception):
    """`rooms`: the places (`Room`) that are too small."""

    def __init__(self, rooms):
        super().__init__('no room')
        self.rooms = rooms


class _Unread(Exception):
    """One file of the card could not be read to its end; `text` says why."""


def _never():
    return False


def _nothing(_event):
    pass


# ---- the cards that are there ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Card:
    path: Path
    name: str
    removable: bool | None      # None: the system does not say


def cards():
    """The volumes with a DCIM folder, the removable ones first. Asks the disks: not for the interface thread."""
    found = []
    for path, name, removable in _volumes():
        try:
            if os.path.isdir(path / 'DCIM'):
                found.append(Card(path, name or path.name or str(path), removable))
        except (OSError, ValueError):
            continue
    return sorted(found, key=lambda card: (card.removable is not True, str(card.path)))


def _volumes():
    if os.name == 'nt':
        yield from _windows_volumes()
    elif sys.platform == 'darwin':
        try:
            for name in sorted(os.listdir('/Volumes')):
                if not os.path.islink(f'/Volumes/{name}'):          # (the system's own disk is a link there)
                    yield Path('/Volumes', name), name, None
        except OSError:
            return
    else:
        try:
            lines = Path('/proc/self/mounts').read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError:
            return
        for line in lines:
            device, place = line.split(' ')[:2]
            place = re.sub(r'\\([0-7]{3})', lambda code: chr(int(code[1], 8)), place)
            if place.startswith(('/media/', '/run/media/', '/mnt/')):
                yield Path(place), Path(place).name, _linux_removable(device)


def _linux_removable(device):
    """Whether the medium comes out of its reader; the partition's disk knows."""
    entry = Path(os.path.realpath(f'/sys/class/block/{Path(device).name}'))
    for folder in (entry, entry.parent):
        try:
            return (folder / 'removable').read_text().strip() == '1'
        except OSError:
            continue
    return None


def _windows_volumes():
    import ctypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    before = ctypes.c_uint32()
    # An empty reader: no window of the system that asks for a disk (SEM_FAILCRITICALERRORS, for this thread only).
    kernel.SetThreadErrorMode(0x8001, ctypes.byref(before))
    try:
        drives = kernel.GetLogicalDrives()
        for number in range(26):
            root = f'{chr(65 + number)}:\\'
            if not drives >> number & 1:
                continue
            kind = kernel.GetDriveTypeW(ctypes.c_wchar_p(root))
            if kind not in (2, 3):                  # removable, fixed (some CFexpress readers): no network, no CD
                continue
            label = ctypes.create_unicode_buffer(261)
            kernel.GetVolumeInformationW(ctypes.c_wchar_p(root), label, 261, None, None, None, None, 0)
            yield Path(root), f'{label.value} ({root[:2]})' if label.value else root[:2], kind == 2
    finally:
        kernel.SetThreadErrorMode(before, None)


def _volume(path):
    """The top of the disk a path is on; the path need not exist yet."""
    path = Path(os.path.realpath(path))
    while path != path.parent and not os.path.ismount(path):
        path = path.parent
    return path


def _is_card(volume):
    """Whether this disk is a memory card: a DCIM folder at its top, and it comes out, or cameras have made all there is."""
    if not os.path.isdir(volume / 'DCIM'):
        return False
    if any(path == volume and removable for path, _, removable in _volumes()):
        return True
    names = [name for name in os.listdir(volume) if not name.startswith('.') and name.casefold() not in _SYSTEM]
    return all(name.casefold() in _CAMERA_FOLDERS for name in names if os.path.isdir(volume / name))


def _same_or_below(path, folder):
    path, folder = (Path(os.path.normcase(os.path.realpath(each))) for each in (path, folder))
    return path == folder or folder in path.parents


def refusal(choice):
    """Why these places cannot be: '' (they can), 'source', 'target', 'second' (nothing chosen), 'missing' (a place is not
    there: a drive that is not connected; it is not made, or it would be made on the disk of the system), 'inside' (the destination
    is in the folder the photos come from), 'card' (it is on the memory card), 'same' (twice the same folder)."""
    if not choice.source or not os.path.isdir(choice.source):
        return 'source'
    if not choice.target:
        return 'target'
    if choice.second is not None and not str(choice.second).strip():
        return 'second'
    places = [place for place in (choice.target, choice.second) if place]
    if not all(os.path.isdir(place) for place in places):
        return 'missing'
    if any(_same_or_below(place, choice.source) for place in places):
        return 'inside'
    volume = _volume(choice.source)
    try:
        if any(_volume(place) == volume for place in places) and _is_card(volume):
            return 'card'
    except OSError:
        return 'source'
    if len(places) == 2 and os.path.samefile(*places):
        return 'same'
    return ''


def same_disk(choice):
    """Whether the backup is on the disk of the photos, and would go with it."""
    return bool(choice.second) and _device(choice.target) == _device(choice.second)


# ---- what the user has chosen ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Choice:
    source: Path
    target: Path
    second: Path | None = None
    rule: NameRule = RULE
    role: str = ''
    folders: str = ''               # the form of the folder by date, one of FOLDERS
    go_on: bool = True              # the numbers go on behind those that are there
    missing: bool = True            # once more what was imported before and is not where it was put any more
    again: bool = False             # everything once more

    def to_json(self):
        return json.dumps({'target': str(self.target), 'second': str(self.second or ''), 'rule': self.rule.to_data(),
                           'role': self.role, 'folders': self.folders, 'go_on': self.go_on, 'missing': self.missing,
                           'again': self.again})

    @classmethod
    def from_json(cls, text, source):
        """The choice, or None where that is none."""
        try:
            data = json.loads(text)
            rule = NameRule.from_data(data['rule'])
            if rule is None or not data['target'] or data['folders'] not in FOLDERS:
                return None
            return cls(Path(source), Path(data['target']), Path(data['second']) if data['second'] else None, rule,
                       str(data['role']), data['folders'], data['go_on'] is True, data['missing'] is True, data['again'] is True)
        except (KeyError, TypeError, ValueError, RecursionError):
            return None


# ---- what is on the card ----------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Item:
    path: Path
    size: int
    changed: int                    # ns


@dataclass(frozen=True)
class Shot:
    """The files of one shot. `taken`: what the photo says; `changed`: when its file was written, on a card the same."""
    family: file_names.Family
    taken: datetime | None
    changed: datetime | None


@dataclass(frozen=True)
class Found:
    source: Path
    items: dict                     # path -> Item
    shots: tuple
    others: Counter                 # '.MOV' -> how many: what an import leaves on the card
    unread: tuple                   # (folder, why)
    ends: dict = field(default_factory=dict)        # (path, size, changed) -> its two ends, once they were read

    @cached_property
    def size(self):
        return sum(item.size for item in self.items.values())


def _hidden(name):
    """macOS keeps a file `._DSCF0001.JPG` beside every photo it copies to a card: the ending is that of a photo."""
    return name.startswith('.') or name.casefold() in _SYSTEM


def _moment(ns):
    try:
        return datetime.fromtimestamp(ns / 1e9)
    except (OSError, OverflowError, ValueError):
        return None


def scan(source, stopped=_never, report=_nothing):
    """The photos below a folder, by shot. Raises OSError where the folder itself cannot be read; one inside of it that cannot
    is named in `Found.unread`."""
    source = Path(source)
    items, others, unread, folders = {}, Counter(), [], [source]
    while folders:
        folder = folders.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if stopped():
                        raise Stopped
                    if _hidden(entry.name):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        folders.append(Path(entry.path))
                    elif entry.is_file():
                        ending = Path(entry.name).suffix.lower()
                        if ending in PHOTO_EXTS or ending == '.xmp':
                            state = entry.stat()
                            items[Path(entry.path)] = Item(Path(entry.path), state.st_size, state.st_mtime_ns)
                            if not len(items) % 50:
                                report(('files', len(items)))
                        else:
                            others[ending.upper() or '?'] += 1
        except OSError as error:
            if folder == source:
                raise
            unread.append((folder, describe(error, folder)))
    families = []
    for family in file_names.families(sorted(items, key=lambda path: (str(path.parent).casefold(), path.name.casefold(), path.name))):
        if all(path.suffix.lower() == '.xmp' for path in family.paths):
            for path in family.paths:
                del items[path]
            others['.XMP'] += len(family.paths)
        else:
            families.append(family)
    shots = _dated(families, items, stopped, report)
    return Found(source, items, shots, others, tuple(unread))


def _dated(families, items, stopped, report):
    """The shots in the order in which they were taken."""
    def taken(family):
        if stopped():
            return None
        photos = [path for path in family.paths if path.suffix.lower() != '.xmp']
        return next(filter(None, (capture_info.cached(path).taken for path in photos)), None)

    shots = []
    with ThreadPoolExecutor(4, 'card-dates') as pool:
        for family, moment in zip(families, pool.map(taken, families)):
            if stopped():
                raise Stopped
            changed = min(items[path].changed for path in family.paths if path.suffix.lower() != '.xmp')
            shots.append(Shot(family, moment, _moment(changed)))
            if not len(shots) % 20:
                report(('dates', len(shots), len(families)))
    # (Two cameras or two folders of a card are one series; the counter of a camera starts again at 0001.)
    return tuple(sorted(shots, key=lambda shot: (shot.taken or shot.changed or datetime.min, str(shot.family.paths[0].parent).casefold(),
                                                 shot.family.stem.casefold(), str(shot.family.paths[0]))))


# ---- content ----------------------------------------------------------------------------------------------------------------

def _from_disk(file):
    """What is read next comes from the disk, not from the memory of the system, where it allows that (Windows: `_unbuffered`)."""
    try:
        if hasattr(os, 'posix_fadvise'):
            os.posix_fadvise(file.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        elif sys.platform == 'darwin':
            import fcntl
            fcntl.fcntl(file.fileno(), 48, 1)               # F_NOCACHE
    except OSError:
        pass


def digest_of(path, stopped=_never, tell=None):
    """The SHA-256 of a file, read from the disk as far as the system lets one. `tell(bytes)` hears of every piece."""
    if os.name == 'nt':
        try:
            with _unbuffered(path) as file, closing(mmap.mmap(-1, CHUNK)) as pages:
                return _digest(file, pages, stopped, tell, True)
        except OSError as error:            # (some drives refuse it: then it may come from the memory of the system)
            _LOG.info('%s is read the usual way: %s', path, error)
    with open(path, 'rb', buffering=0) as file:
        _from_disk(file)
        return _digest(file, bytearray(CHUNK), stopped, tell)


def _digest(file, buffer, stopped, tell, once=False):
    """`once`: a short piece is the last one. Windows does not read on from there without its buffer."""
    digest = hashlib.sha256()
    with memoryview(buffer) as view:
        while count := file.readinto(view):
            digest.update(view[:count])
            if stopped():
                raise Stopped
            if tell is not None:
                tell(count)
            if once and count < len(view):
                break
    return digest.hexdigest()


def _unbuffered(path):
    """Windows: a file whose content does not come from the memory of the system (FILE_FLAG_NO_BUFFERING). It is read in whole
    sectors into memory that begins at one, which the pages of an `mmap` do."""
    import ctypes
    from ctypes import wintypes
    import msvcrt
    create = ctypes.WinDLL('kernel32', use_last_error=True).CreateFileW
    create.restype = wintypes.HANDLE
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    handle = create(str(path), 0x80000000, 7, None, 3, 0x20000000 | 0x08000000, None)       # read, shared, existing, sequential
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    return open(msvcrt.open_osfhandle(handle, os.O_RDONLY), 'rb', buffering=0)


def ends_of(path, size):
    """What finds a file again without reading all of it: a digest of its first and its last bytes."""
    digest = hashlib.sha256()
    with open(path, 'rb', buffering=0) as file:
        digest.update(file.read(ENDS))
        if size > ENDS:
            file.seek(max(ENDS, size - ENDS))
            digest.update(file.read(ENDS))
    return digest.hexdigest()[:32]


# ---- the plan ---------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Known:
    """A photo that is there already. `sure`: as good as read in full (see the module's text)."""
    path: Path
    rel: str
    digest: str
    sure: bool
    made: float | None = None       # when it was imported; None: not by the program
    stands: str = ''                # '' (it lies there), 'missing' (not any more), 'away' (its drive is not connected)


@dataclass(frozen=True)
class Row:
    """One file of the card and what becomes of it."""
    item: Item
    shot: int
    name: str = ''                  # its new name below the places, with '/'; '' for one that is skipped
    places: tuple = ()              # where it is to be copied to
    there: tuple = ()               # where it lies already
    # Why it is skipped: 'imported', 'there' (the same photo lies there, not imported by the program), 'settings' (an .xmp whose photo is
    # there already, and other settings with it or none), 'twice' (the card has it twice). Skipped, or copied once more: 'missing' (it was
    # imported and is not where it was put any more), 'away' (the drive it was put on is not connected).
    why: str = ''
    was: str = ''                   # the file `why` is about
    made: float | None = None       # when it was imported
    check: bool = False             # it looks like one that is there: read in full before it is skipped


@dataclass(frozen=True)
class Plan:
    choice: Choice
    rows: tuple
    spans: tuple                    # of each shot its rows: (first, behind the last)
    first: int | None               # the number of the first name where the numbers go on behind others
    need: dict                      # place -> bytes

    @property
    def copied(self):
        return [row for row in self.rows if row.places]

    @property
    def skipped(self):
        return [row for row in self.rows if not row.places]


@dataclass(frozen=True)
class Room:
    """One disk: the places on it, what they need and what it has."""
    places: tuple
    need: int
    free: int | None                # None: the system does not say

    @property
    def enough(self):
        return self.free is None or not self.need or self.need + SPARE <= self.free


def _standing(path):
    """The nearest folder above that exists."""
    path = Path(os.path.realpath(path))
    while path != path.parent and not path.is_dir():
        path = path.parent
    return path


def _disk(path):
    """The number of the disk a folder is on. A drive that was pulled out can leave its folder behind, on the disk of the system."""
    return os.stat(path).st_dev


def _device(path):
    try:
        return _disk(_standing(path))
    except OSError:
        return None


def rooms(choice, need):
    """The disks of the places. Two places on one disk need room for both."""
    disks = {}
    for place, root in _roots(choice).items():
        disks.setdefault(_device(root), []).append((place, root))
    found = []
    for together in disks.values():
        try:
            free = shutil.disk_usage(_standing(together[0][1])).free
        except OSError:
            free = None
        found.append(Room(tuple(place for place, _ in together), sum(need.get(place, 0) for place, _ in together), free))
    return found


def _roots(choice):
    return {MAIN: Path(choice.target), **({SECOND: Path(choice.second)} if choice.second else {})}


def _is_note(path):
    return path.suffix.lower() == '.xmp'


def _note_photo(path, photos):
    """The photo of a shot an .xmp belongs to: DSCF0278.JPG.xmp names it, DSCF0278.xmp is that of the RAW."""
    of = path.name[:-4].casefold()
    return next((each for each in photos if each.name.casefold() == of), None) or next(filter(is_camera_raw, photos), photos[0])


class _Planner:
    """Decides shot by shot; `make_plan` for all of them before the start, the run once more for those that had to be read."""

    def __init__(self, found, choice, journal, stopped):
        self.found, self.choice, self.journal, self.stopped = found, choice, journal, stopped
        self.roots = _roots(choice)
        self.taken = {}             # folder -> the names of all places together
        self.lying = {}             # (place, folder) -> those of one place
        self.files = {}             # (place, folder) -> size -> the photos lying there
        self.index, self.first = 0, None
        self.seen = None            # told of a photo that lies in a place without the journal knowing it, once it was read
        self.sizes = set() if choice.again else journal.sizes()
        self.connected = {}         # root of an earlier import -> whether it is there

    # ---- the places ----
    def _listed(self, place, folder):
        if (place, folder) not in self.lying:
            names, sizes = [], {}
            try:
                with os.scandir(self.roots[place] / folder) as entries:
                    for entry in entries:
                        names.append(entry.name)
                        if not self.choice.again and Path(entry.name).suffix.lower() in PHOTO_EXTS and entry.is_file():
                            sizes.setdefault(entry.stat().st_size, []).append(Path(entry.path))
            except (FileNotFoundError, NotADirectoryError):
                pass
            self.lying[place, folder], self.files[place, folder] = Taken(names), sizes
        return self.lying[place, folder]

    def _together(self, folder):
        if folder not in self.taken:
            self.taken[folder] = together = Taken()
            for place in self.roots:
                there = self._listed(place, folder)
                together.names |= there.names
                together.stems |= there.stems
        return self.taken[folder]

    def forget(self):
        """The places are looked at again: something else has written there."""
        self.taken, self.lying, self.files = {}, {}, {}

    def folder(self, shot):
        """The folder of a shot below the places, '' for none."""
        subject = Subject(shot.family.stem, shot.taken, shot.changed)
        return '/'.join(file_names.stem(NameRule((Part('date', form=form),), undated=self.choice.rule.undated, use_changed=True), subject)
                        for form in self.choice.folders.split('/') if form)

    # ---- what is there already ----
    def _ends(self, item):
        key = item.path, item.size, item.changed
        if key not in self.found.ends:
            self.found.ends[key] = ends_of(item.path, item.size)
        return self.found.ends[key]

    def _known(self, item, folder, digest):
        """place -> `Known` of one photo; None -> a copy that lies somewhere else. With its `digest` only what has the same one."""
        if self.choice.again:
            return {}
        known = {}
        try:
            copies = self.journal.alike(item.size, self._ends(item)) if item.size in self.sizes else ()
        except OSError as error:                            # (it cannot be read: copying it will fail, and say so)
            _LOG.warning('Import: %s cannot be read: %s', item.path.name, error)
            return {}
        # (Of several copies the one below the place chosen now: the rest of its shot is put beside it.)
        # One that lies there counts before one that did, whatever place that was.
        found = [(self._stands(copy), copy) for copy in copies if digest in (None, copy.digest)]
        for stands, copy in sorted(found, key=lambda pair: (bool(pair[0]), Path(pair[1].root) != self.roots.get(pair[1].place))):
            sure = digest is not None or (copy.name, copy.changed) == (item.path.name, item.changed)
            place = copy.place if copy.place in self.roots else None
            if place not in known:
                known[place] = Known(copy.path, copy.rel, copy.digest, sure, copy.made, stands)
        for place in self.roots:
            if place in known and not known[place].stands:
                continue
            self._listed(place, folder)
            for path in self.files[place, folder].get(item.size, ()):
                try:
                    state = os.stat(path)
                    same = self._ends(Item(path, state.st_size, state.st_mtime_ns)) == self._ends(item) \
                        and (digest is None or digest_of(path, self.stopped) == digest)
                except OSError:
                    continue
                if same:
                    rel = PurePosixPath(folder, path.name).as_posix()
                    known[place] = Known(path, rel, digest or '', digest is not None)
                    if digest and self.seen is not None:
                        self.seen(item, place, digest, rel)
                    break
        return known

    def _stands(self, copy):
        """'' where the file of an earlier import still lies (by its size), 'missing' or 'away' where it does not."""
        if copy.root not in self.connected:
            self.connected[copy.root] = os.path.isdir(copy.root)
        if not self.connected[copy.root]:
            return 'away'
        try:
            return '' if os.stat(copy.path).st_size == copy.size else 'missing'
        except OSError:
            return 'missing'

    # ---- one shot ----
    def decide(self, number, digests=None):
        """(its rows without their names, whether a new name is needed). `digests`: path -> SHA-256 of what was read in full."""
        shot, digests = self.found.shots[number], digests or {}
        folder = self.folder(shot)
        photos = [path for path in shot.family.paths if not _is_note(path)]
        known = {path: self._known(self.found.items[path], folder, digests.get(path)) for path in photos}
        made = {path: self._photo(number, path, known[path]) for path in photos}
        rows, brothers = [], []
        for path, tail in zip(shot.family.paths, shot.family.tails):
            if _is_note(path):
                photo = _note_photo(path, photos)
                rows.append(self._note(number, path, tail, photo, made[photo], known[photo]))
            else:
                rows.append(made[path])
                brothers += [copy.rel[:-len(tail)] for copy in known[path].values()
                             if tail and not copy.stands and folded(copy.rel).endswith(folded(tail))]
        # The rest of a shot whose RAW, say, is there already gets the name that one has.
        waiting = [(row, tail) for row, tail in zip(rows, shot.family.tails) if row.places and not row.name]
        for stem in dict.fromkeys(brothers):
            if waiting and all(self._is_free(stem + tail, row.places) for row, tail in waiting):
                return self._named(rows, shot, stem), False
        return rows, bool(waiting)

    def _photo(self, number, path, known):
        """The row of a photo."""
        item, lying = self.found.items[path], [place for place, copy in known.items() if not copy.stands]
        # What was put into a place and is not there now: a backup is made again. In the destination a photo is missing because it was
        # sorted out, as long as it lies anywhere else; when it does not, it may be on the card only (see the module's text).
        todo = tuple(place for place in self.roots if place not in lying and
                     (place not in known or self.choice.missing and (place == SECOND or not lying)))
        if not known:
            return Row(item, number, places=todo)
        copy = known[lying[0]] if lying else next(iter(known.values()))
        why = copy.stands or ('imported' if copy.made else 'there')
        return Row(item, number, places=todo, there=tuple(place for place in self.roots if place in lying),
                   why=why if copy.stands or not todo else '', was=str(copy.path), made=copy.made,
                   check=any(not copy.sure for copy in known.values()) and not (todo and not lying))

    def _note(self, number, path, tail, photo, row, known):
        """The row of an .xmp: it goes where its photo goes."""
        item, lying = self.found.items[path], next((copy for copy in known.values() if not copy.stands), None)
        if lying is None:
            return replace(row, item=item, check=False)
        # Its photo was imported earlier: then the .xmp was too, or the program ended between the two, or it has changed since.
        try:
            digest = digest_of(path, self.stopped)
        except OSError:
            digest = ''
        there = {note.place for note in self.journal.notes_of(lying.digest) if note.digest == digest and not self._stands(note)}
        name = lying.rel[:-len(photo.suffix)] if folded(lying.rel).endswith(folded(photo.suffix)) else ''
        beside = tuple(place for place in row.there if place not in there and name and self._is_free(name + tail, (place,))
                       and known[place].path == self.roots[place] / lying.rel)
        with_photo = tuple(place for place in row.places if place not in there)
        todo = tuple(sorted({*beside, *with_photo}))
        if not self._is_free(name + tail, todo):
            beside, todo = (), with_photo
        made = Row(item, number, places=todo, there=tuple(place for place in self.roots if place in there), was=str(lying.path),
                   made=lying.made, why='' if todo else 'imported' if there else 'settings')
        return self._claimed(made, name + tail) if beside else made

    def _is_free(self, name, places):
        folder, _, last = name.rpartition('/')
        return all(last not in self._listed(place, folder) for place in places)

    def _claimed(self, row, name):
        folder, _, last = name.rpartition('/')
        self._together(folder).add(last)
        for place in row.places:
            self._listed(place, folder).add(last)
        return replace(row, name=name)

    def _named(self, rows, shot, stem):
        return [self._claimed(row, stem + tail) if row.places and not row.name else row for row, tail in zip(rows, shot.family.tails)]

    def new_name(self, rows, number):
        """The rows with the next name of the rule, all files of the shot the same one."""
        shot = self.found.shots[number]
        folder = self.folder(shot)
        name = file_names.stem(self.choice.rule, self._subject(shot), self.index)
        self.index += 1
        tails = [tail for row, tail in zip(rows, shot.family.tails) if row.places and not row.name]
        name = file_names.claim(name, tails, self._together(folder))
        return self._named(rows, shot, f'{folder}/{name}' if folder else name)

    def _subject(self, shot):
        return Subject(shot.family.stem, shot.taken, shot.changed, self.choice.role)

    def go_on(self, numbers):
        """Set the first number behind the highest one that these shots would find: a second card, or the rest of the first."""
        part = next((part for part in self.choice.rule.parts if part.kind == 'number'), None)
        if part is None or not self.choice.go_on:
            return
        shapes = set()
        for number in numbers:
            subject, folder = self._subject(self.found.shots[number]), self.folder(self.found.shots[number])
            one, other = (file_names.stem(self.choice.rule, subject, value - part.start) for value in (111_111_111, 222_222_222))
            before = os.path.commonprefix((one, other))
            behind = os.path.commonprefix((one[::-1], other[::-1]))[::-1]
            shapes.add((folder, folded(before), folded(behind)))
            if len(shapes) > SHAPES:                # (the photos' own names are part of the rule: each has a series of its own)
                return
        highest = part.start - 1
        for folder, before, behind in shapes:
            for stem in self._together(folder).stems:
                digits = stem[len(before):len(stem) - len(behind)] if len(stem) > len(before) + len(behind) else ''
                if stem.startswith(before) and stem.endswith(behind) and digits.isascii() and digits.isdigit() and len(digits) < 10:
                    highest = max(highest, int(digits))
        if highest >= part.start:
            self.index, self.first = highest + 1 - part.start, highest + 1

    def plan(self):
        decided, new = [], []
        for number in range(len(self.found.shots)):
            if self.stopped():
                raise Stopped
            rows, nameless = self.decide(number)
            decided.append(rows)
            if nameless:
                new.append(number)
        self.go_on(new)
        for number in new:
            decided[number] = self.new_name(decided[number], number)
        rows, spans = [], []
        for of_shot in decided:
            spans.append((len(rows), len(rows) + len(of_shot)))
            rows += of_shot
        need = {place: sum(row.item.size for row in rows if place in row.places) for place in self.roots}
        return Plan(self.choice, tuple(rows), tuple(spans), self.first, need)


def make_plan(found, choice, journal, stopped=_never):
    """What an import would do now. Reads the folders of the places and, of the photos that look like one imported before, both ends."""
    return _Planner(found, choice, journal, stopped).plan()


# ---- the last step of a file --------------------------------------------------------------------------------------------------

def _renamed_new(stage, target):
    """A rename that fails where the name exists, by the system's own call. False: this disk or system has none."""
    import ctypes
    source, name = os.fsencode(stage), os.fsencode(target)
    try:
        library = ctypes.CDLL(None, use_errno=True)
        if sys.platform == 'darwin':
            failed = library.renamex_np(source, name, ctypes.c_uint(4))                             # RENAME_EXCL
        else:
            failed = library.renameat2(-100, source, -100, name, ctypes.c_uint(1))                  # RENAME_NOREPLACE
    except (AttributeError, OSError):
        return False
    if not failed:
        return True
    if ctypes.get_errno() == errno.EEXIST:
        raise FileExistsError(errno.EEXIST, 'File exists', str(target))
    return False


def into_place(stage, target):
    """The finished file gets its name in one step, never over another file (FileExistsError).

    `adobe.move_new` does it with a hard link; on a disk that has none (exFAT: most drives that go between a Mac and Windows) it
    makes an empty file first and puts the finished one over it, and a program ended in between would leave the empty one under the
    proper name. The systems have a call without that gap. Where it is refused too, `recover` removes the empty file."""
    for attempt in range(20):
        try:
            if os.name == 'nt' or not _renamed_new(stage, target):
                move_new(Path(stage), Path(target))
            return
        except FileExistsError:
            raise
        except PermissionError:                             # Windows: a virus scanner has the new file open for a moment
            if os.name != 'nt' or attempt == 19:
                raise
            sleep(.1)


def _folder_synced(folder):
    """The name is on the disk too, not only the file (POSIX; Windows has no such call)."""
    if os.name == 'nt':
        return
    try:
        handle = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(handle)
        finally:
            os.close(handle)
    except OSError:
        pass


def _removed(path):
    for attempt in range(10):
        try:
            Path(path).unlink(missing_ok=True)
            return
        except OSError as error:
            if os.name != 'nt' or attempt == 9:
                _LOG.warning('A temporary file of the import could not be removed: %s (%s)', path, error)
                return
            sleep(.1)


def recover(journal):
    """Clean up behind an import that was ended in the middle: its temporary files go; a file that had got its name before the
    journal could say so is taken in, once it was read and is the right one. A disk that is not there now is left for later."""
    for copy in journal.unfinished():
        stage, path = Path(copy.stage), copy.path
        if not os.path.isdir(stage.parent):
            continue
        if _STAGE.fullmatch(stage.name) and stage.parent == path.parent:
            _removed(stage)
        try:
            state = os.stat(path) if copy.digest else None
        except OSError:
            state = None
        if state is not None and state.st_size == copy.size and digest_of(path) == copy.digest:
            journal.done(copy.id)
            continue
        if state is not None and not state.st_size and copy.size:
            _removed(path)                                  # (the empty file of `move_new`, see `into_place`)
        journal.dropped(copy.id)


def tidy(journal):
    """`recover` when the window for an import opens, not only when the next one begins. Nothing while another one runs."""
    if journal.unfinished():
        try:
            with journal.alone():
                recover(journal)
        except Busy:
            pass


# ---- the run ------------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Progress:
    files: int
    all_files: int
    bytes: int
    all_bytes: int
    speed: float                    # bytes a second, of the last seconds; 0: not known yet
    name: str


@dataclass
class Result:
    plan: Plan
    # row -> {place: 'copied', or why not: 'full', 'gone' (the place), 'different' (what was read back), 'short' (the file on the
    # card ended early), 'photo' (an .xmp whose photo failed), or a sentence of failures.describe}; none: not reached
    states: dict = field(default_factory=dict)
    cancelled: bool = False
    card_gone: bool = False
    given_up: dict = field(default_factory=dict)        # place -> 'full', 'gone'
    seconds: float = 0.
    lost: str = ''                                      # a damaged journal was put there

    def _count(self, wanted):
        return sum(any(wanted(state) for state in states.values()) for states in self.states.values())

    @property
    def copied(self):
        return self._count(lambda state: state == 'copied')

    @property
    def failed(self):
        """[(row, place, why)]"""
        return [(self.plan.rows[row], place, state) for row, states in sorted(self.states.items())
                for place, state in sorted(states.items()) if state != 'copied']

    @property
    def left(self):
        """How many files are not in every place they were to go to."""
        return sum(any(self.states.get(number, {}).get(place) != 'copied' for place in row.places)
                   for number, row in enumerate(self.plan.rows))

    @property
    def skipped(self):
        return self.plan.skipped

    @property
    def tally(self):
        """Of all files of the plan, how many lie in which places now: {(MAIN, SECOND): 80, (MAIN,): 3, (): 1}. What this import has
        copied was read back; what lay there before was read back when it was imported."""
        count = Counter()
        for number, row in enumerate(self.plan.rows):
            copied = {place for place, state in self.states.get(number, {}).items() if state == 'copied'}
            count[tuple(sorted(copied | set(row.there)))] += 1
        return count

    @property
    def folders(self):
        """The folders below the destination that photos were copied into, by name."""
        return sorted({str(PurePosixPath(self.plan.rows[row].name).parent) for row, states in self.states.items()
                       if states.get(MAIN) == 'copied'})


class _Pace:
    """Bytes a second over the last few seconds."""
    SPAN = 6.

    def __init__(self):
        self.points = [(monotonic(), 0)]

    def __call__(self, total):
        now = monotonic()
        if now - self.points[-1][0] >= .25:
            self.points.append((now, total))
            while len(self.points) > 2 and now - self.points[1][0] > self.SPAN:
                self.points.pop(0)
        begun, first = self.points[0]
        return (total - first) / (now - begun) if now - begun > .5 else 0.


class _Ahead:
    """Reads the next file of the card into the system's memory while the last one is flushed and read back: a card is the slowest
    of the disks and would do nothing meanwhile. What it reads is thrown away here; the copy reads it once more, from there."""

    def __init__(self):
        self.pool, self.stop = ThreadPoolExecutor(1, 'card-ahead'), Event()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.pool.shutdown()

    def begin(self, path):
        self.stop = stop = Event()
        self.pool.submit(self._read, path, stop)

    def end(self):
        """The copy has come to this file: it reads on by itself."""
        self.stop.set()

    @staticmethod
    def _read(path, stop):
        try:
            with open(path, 'rb', buffering=0) as file:
                buffer = bytearray(CHUNK >> 2)
                while not stop.is_set() and file.readinto(buffer):
                    pass
        except OSError:
            pass                        # (the copy will meet the same error, and say it)


class _Out:
    """The temporary file of one place while it is written."""

    def __init__(self, place, stage, copy):
        self.place, self.stage, self.copy, self.file, self.error = place, stage, copy, None, None

    def write(self, view):
        try:
            while len(view):
                view = view[self.file.write(view):]
        except OSError as error:
            self.fail(error)

    def fail(self, error):
        self.error = error
        self.close()

    def close(self):
        file, self.file = self.file, None
        if file is not None:
            try:
                file.close()
            except OSError as error:
                self.error = self.error or error


def _is_full(error):
    return error.errno in _NO_SPACE or getattr(error, 'winerror', None) in _WINDOWS_FULL


class _Run:
    def __init__(self, found, choice, journal, stopped, report):
        self.found, self.choice, self.journal, self.report = found, choice, journal, report
        self.stopped = stopped
        self.planner = _Planner(found, choice, journal, stopped)
        self.plan = self.planner.plan()
        self.rows, self.spans = list(self.plan.rows), list(self.plan.spans)
        self.states, self.given_up = {}, {}
        self.digests = {}               # path on the card -> its SHA-256
        self.done_files, self.done_bytes, self.told = 0, 0, 0.
        self.pace = _Pace()
        self.whole = Result(self.plan, self.states, given_up=self.given_up, lost=journal.lost)
        self.planner.seen = lambda item, place, digest, rel: journal.done(self._noted(item, place, digest, rel))

    def _noted(self, item, place, digest, rel, owner='', stage=''):
        """The journal's row of one file in one place, before anything is made there."""
        ends = '' if _is_note(item.path) else self.planner._ends(item)
        copy = self.journal.under_way(self.run, place, item.path.name, item.size, item.changed, ends, owner,
                                      self.planner.roots[place], rel, stage)
        if digest:
            self.journal.verified(copy, digest, rel)
        return copy

    # ---- telling ----
    def _tell(self, name, now=False):
        if now or monotonic() - self.told >= TELL:
            self.told = monotonic()
            work = [row for row in self.rows if row.places or row.check]
            self.report(Progress(self.done_files, len(work), self.done_bytes, sum(row.item.size for row in work),
                                 self.pace(self.done_bytes), name))

    def _check(self):
        if self.stopped():
            raise Stopped

    def _state(self, number, place, state):
        self.states.setdefault(number, {})[place] = state
        self.report(('state', number, place, state))

    # ---- all of it ----
    def go(self):
        lacking = [room for room in rooms(self.choice, self.plan.need) if not room.enough]
        if lacking:
            raise NoRoom(lacking)
        begun = monotonic()
        self.source_disk = _disk(self.found.source)
        self.disks = {place: _disk(root) for place, root in self.planner.roots.items()}
        self.report(('plan', self.plan))
        run = self.journal.begin(self.found.source, self.choice.to_json())
        self.run = run
        order = [self.rows[at].item.path for span in self.spans for at in self._in_order(*span) if self.rows[at].places]
        self.next = dict(zip(order, order[1:]))                         # path -> the one after it, for `_Ahead`
        with _Ahead() as self.ahead:
            self._all()
        self.whole.plan = replace(self.plan, rows=tuple(self.rows))
        self.whole.seconds = monotonic() - begun
        finished = not self.whole.left and not self.whole.cancelled and not self.whole.card_gone
        self.journal.end(run, finished)
        if finished:
            names = [(item.path.name, item.size, item.changed) for item in self.found.items.values()]
            while (older := self.journal.left_open(names)) is not None:
                self.journal.close_run(older[0])
        self._tell('', now=True)
        return self.whole

    def _all(self):
        try:
            # First what is new; what only has to be read again, to be sure that it is there, comes last: the photos are safe
            # by then, and who has no time for the rest can stop it.
            checked = [any(row.check for row in self.rows[first:last]) for first, last in self.spans]
            for late in (False, True):
                for number, check in enumerate(checked):
                    if check == late:
                        self._shot(number, check)
        except _AllGivenUp:
            pass                        # (`given_up` says it)
        except Stopped:
            self.whole.cancelled = True
        except CardGone:
            self.whole.card_gone = True

    def _shot(self, number, check):
        first, last = self.spans[number]
        if check:
            for row in self.rows[first:last]:
                if row.check:
                    self._check()
                    self.digests[row.item.path] = self._read(row)
            rows, nameless = self.planner.decide(number, self.digests)
            if nameless and not self.planner.index:
                self.planner.go_on((number,))
            rows = self.planner.new_name(rows, number) if nameless else rows
            # (What was read to be compared has been counted; what must be copied now is counted on top of it.)
            self.done_files += sum(row.check and not row_now.places for row, row_now in zip(self.rows[first:last], rows))
            self.done_bytes -= sum(row.item.size for row, row_now in zip(self.rows[first:last], rows) if row.check and row_now.places)
            self.rows[first:last] = [replace(row_now, check=row.check and not row_now.places)
                                     for row, row_now in zip(self.rows[first:last], rows)]
            for at in range(first, last):
                self.report(('row', at, self.rows[at]))
        elif any(row.places and any(os.path.lexists(self.planner.roots[place] / row.name) for place in row.places)
                 for row in self.rows[first:last]):
            # Another program has put a file there since the plan was made: the whole shot gets another name.
            self.planner.forget()
            rows = [replace(row, name='') if row.places else row for row in self.rows[first:last]]
            self.rows[first:last] = self.planner.new_name(rows, number)
            for at in range(first, last):
                self.report(('row', at, self.rows[at]))
        for at in self._in_order(first, last):
            self._check()
            if self.rows[at].places and _is_note(self.rows[at].item.path):
                self._without_photo(at)
            if self.rows[at].places:
                self._copy(at)
                self.done_files += 1
                self._tell(self.rows[at].item.path.name)

    def _in_order(self, first, last):
        """The files of a shot, the photos first: an .xmp is noted with the content of its photo."""
        return sorted(range(first, last), key=lambda at: _is_note(self.rows[at].item.path))

    def _photo_of(self, row):
        """The place in `rows` of the photo an .xmp belongs to."""
        first, last = self.spans[row.shot]
        photos = [at for at in range(first, last) if not _is_note(self.rows[at].item.path)]
        name = _note_photo(row.item.path, [self.rows[at].item.path for at in photos])
        return next(at for at in photos if self.rows[at].item.path == name)

    def _without_photo(self, at):
        """An .xmp does not go where its photo has not gone: it would be the settings of nothing, or later of another photo."""
        row, of = self.rows[at], self._photo_of(self.rows[at])
        if self.rows[of].why == 'twice' and not self.rows[of].places:
            self.rows[at] = replace(row, places=(), name='', there=(), why='settings', was=self.rows[of].was, made=self.rows[of].made)
            self.report(('row', at, self.rows[at]))
            return
        without = [place for place in row.places if self.states.get(of, {}).get(place, 'copied') != 'copied']
        for place in without:
            self._state(at, place, self.given_up.get(place, 'photo'))

    def _read(self, row):
        def tell(count):
            self.done_bytes += count
            self._tell(row.item.path.name)
        try:
            return digest_of(row.item.path, self.stopped, tell)
        except OSError as error:
            if self._card_is_gone(row):
                raise CardGone from error
            return ''                   # (it cannot be read: then it is copied, which fails and is reported)

    # ---- one file ----
    def _copy(self, at):
        row = self.rows[at]
        before = self.done_bytes
        for attempt in (0, 1):
            row = self.rows[at]
            wanted = tuple(place for place in row.places
                           if place not in self.given_up and self.states.get(at, {}).get(place) not in ('copied', 'photo'))
            for place in row.places:
                if place in self.given_up:
                    self._state(at, place, self.given_up[place])
            if not wanted:
                break
            self.done_bytes = before
            try:
                again = self._attempt(at, row, wanted, attempt)
            except _Unread as error:
                if self._card_is_gone(row):
                    raise CardGone from error
                for place in wanted:
                    self._state(at, place, str(error))
                break
            if not again:
                break
        self.done_bytes = before + row.item.size
        if not self.given_up.keys() < self.planner.roots.keys():
            raise _AllGivenUp

    def _attempt(self, at, row, wanted, attempt):
        """Copy one file into these places. True: what was read back in one of them was not the photo; try once more."""
        outs, again = [], False
        try:
            self._open(row, wanted, outs, at)
            if any(out.file for out in outs):
                digest, state = self._poured(row, outs)
                self.digests[row.item.path] = digest
            for out in outs:
                if out.error is None:
                    try:
                        again |= not self._finish(at, row, out, digest, state, attempt)
                    except OSError as error:
                        out.error = error
                if out.error is not None:
                    self._place_failed(at, out)
            return again
        finally:
            for out in outs:
                out.close()
                if out.stage is not None:
                    _removed(out.stage)
                    self.journal.dropped(out.copy)

    def _open(self, row, wanted, outs, at):
        owner = self._owner(row) if _is_note(row.item.path) else ''
        try:
            if not _is_note(row.item.path):
                self.planner._ends(row.item)
        except OSError as error:
            raise _Unread(describe(error, row.item.path)) from error
        for place in wanted:
            root = self.planner.roots[place]
            if self._place_is_gone(place):
                self.given_up[place] = 'gone'
                self._state(at, place, 'gone')
                continue
            folder = (root / row.name).parent
            stage = folder / f'.huewright-{uuid4().hex}.part'
            out = _Out(place, None, None)
            outs.append(out)
            try:
                folder.mkdir(parents=True, exist_ok=True)
                out.copy = self._noted(row.item, place, '', row.name, owner, stage)
                out.stage = stage
                out.file = open(stage, 'xb', buffering=0)
            except OSError as error:
                out.fail(error)

    def _owner(self, row):
        """The SHA-256 of the photo an .xmp belongs to: copied a moment ago, or known from an earlier import."""
        photo = self.rows[self._photo_of(row)]
        if photo.item.path not in self.digests:
            known = self.planner._known(photo.item, self.planner.folder(self.found.shots[row.shot]), None)
            self.digests[photo.item.path] = next((copy.digest for copy in known.values()), '')
        return self.digests[photo.item.path]

    def _poured(self, row, outs):
        """Read the file from the card once, into every place. (its SHA-256, its state)"""
        digest, buffer, total = hashlib.sha256(), memoryview(bytearray(CHUNK)), 0
        self.ahead.end()
        try:
            with open(row.item.path, 'rb', buffering=0) as file:
                state = os.fstat(file.fileno())
                while count := file.readinto(buffer):
                    view = buffer[:count]
                    digest.update(view)
                    for out in outs:
                        if out.file is not None:
                            out.write(view)
                    total += count
                    self.done_bytes += count
                    self._tell(row.item.path.name)
                    self._check()
        except OSError as error:
            raise _Unread(describe(error, row.item.path)) from error
        if total != state.st_size:
            raise _Unread('short')
        if row.item.path in self.next:
            self.ahead.begin(self.next[row.item.path])
        for out in outs:
            if out.file is not None:
                try:
                    os.fsync(out.file.fileno())
                except OSError as error:
                    out.fail(error)
                out.close()
        return digest.hexdigest(), state

    def _finish(self, at, row, out, digest, state, attempt):
        """What was written is read back; if it is the photo it gets its name. False: it was not, and may be tried again."""
        note = _is_note(row.item.path)
        twins = () if note or self.choice.again else self.journal.have(digest, state.st_size, out.place)
        twin = next((copy for copy in twins if not self.planner._stands(copy)), None)
        if twin is not None:
            # (The card has the same photo twice: it was copied a moment ago under another name.)
            self._skip(at, out.place, twin)
            return True
        if digest_of(out.stage, self.stopped) != digest:
            _LOG.error('What was read back of %s in place %d was not what was written', row.item.path.name, out.place)
            if attempt:
                self._state(at, out.place, 'different')
            return False
        os.utime(out.stage, ns=(state.st_atime_ns, state.st_mtime_ns))
        name = self._place(row, out, digest)
        out.stage = None                # (from here on it is a photo, not a temporary file, whatever happens)
        self.journal.done(out.copy)
        if name != row.name:
            row = self.rows[at] = replace(row, name=name)
            self.report(('row', at, row))
        self._state(at, out.place, 'copied')
        return True

    def _place(self, row, out, digest):
        """Give the file its name; the name it got (somebody may have been faster by the time of one copy)."""
        name, root = row.name, self.planner.roots[out.place]
        while True:
            self.journal.verified(out.copy, digest, name)
            try:
                into_place(out.stage, root / name)
            except FileExistsError:
                folder = PurePosixPath(name).parent
                taken = Taken(os.listdir(root / folder))
                tail = file_names._tail(PurePosixPath(row.name).name)
                stem = PurePosixPath(row.name).name[:-len(tail)] if tail else PurePosixPath(row.name).name
                name = (folder / (file_names.claim(stem, (tail,), taken) + tail)).as_posix()
                continue
            _folder_synced((root / name).parent)
            return name

    def _skip(self, at, place, twin):
        row = self.rows[at]
        places = tuple(each for each in row.places if each != place)
        self.rows[at] = replace(row, places=places, there=(*row.there, place), why='twice', was=str(twin.path), made=twin.made, name=row.name if places else '')
        self.report(('row', at, self.rows[at]))

    # ---- what can be lost on the way ----
    def _place_failed(self, at, out):
        """Writing has failed in one place: this file only, or the place is full or gone, and the other one goes on alone."""
        why = 'full' if _is_full(out.error) else 'gone' if self._place_is_gone(out.place) else ''
        if why:
            self.given_up[out.place] = why
            _LOG.warning('Import: place %d is given up, %s: %s', out.place, why, out.error)
        self._state(at, out.place, why or describe(out.error))

    def _place_is_gone(self, place):
        """A drive that was pulled out. Its folder may still stand, on the disk of the system: nothing is to be written there."""
        try:
            return _disk(self.planner.roots[place]) != self.disks[place]
        except OSError:
            return True

    def _card_is_gone(self, row):
        """Whether it is the card, not one bad file: its folder cannot be read, or files that were not touched yet cannot."""
        try:
            if _disk(self.found.source) != self.source_disk:
                return True
            os.listdir(self.found.source)
        except OSError:
            return True
        others = [item.path for item in self.found.items.values() if item.path != row.item.path and item.size]
        for path in others[::max(1, len(others) // 3)][-3:]:
            try:
                with open(path, 'rb', buffering=0) as file:
                    _from_disk(file)
                    if file.read(ENDS):
                        return False
            except OSError:
                continue
        return bool(others)


class _AllGivenUp(Stopped):
    """No place is left to write to."""


def run(found, choice, journal, stopped=_never, report=_nothing):
    """The import. `report` hears ('plan', Plan), ('row', number, Row), ('state', number, place, text) and `Progress`, on this thread.
    Raises `card_journal.Busy`, `NoRoom`, and OSError where a place cannot be made or read at all."""
    with journal.alone():
        recover(journal)
        return _Run(found, choice, journal, stopped, report).go()
