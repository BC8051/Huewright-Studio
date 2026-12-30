"""Colours for cameras that are newer than this Huewright, from a small data file the photographer downloads (3.2).

The file has numbers only: a colour matrix and, where the decoder reads it wrong, a black level, by camera. It never replaces what
is known: a camera LibRaw knows, or one whose colours in `assets/cameras.json` were tried on its files, is left out, and so is a matrix
that is further from the one the camera has now than any camera's was from its maker's mean (`FURTHEST`).

Nothing is asked for, downloaded or used unasked. The list of releases the update center reads anyway says what there is, how large it is
and its SHA-256 (`offered`); the photographer downloads it; what comes is held against both and read whole before it is kept (`install`).
It can be switched off, and the one before it can be taken back (`revert`).

An edited photo keeps its colours in any case: `RawOptions.camera_colours` has the numbers it was developed with, and an edited one
without them has those of the program itself (docs/studio/CAMERA-COLOURS-3.2.md)."""
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import re
import threading

import numpy as np

from . import cameras, raw_container
from .updates import REPOSITORIES

_LOG = logging.getLogger(__name__)
KIND, FORMAT = 'huewright-camera-colours', 1
FILE, TAG = 'camera-colours.json', 'camera-colours-'                # of the release that brings it
LARGEST, MOST = 256 * 1024, 500                                     # bytes; cameras
# How far the camera's colours may be from those it has now: the largest entry of (one to the other) - 1. The 26 matrices of
# cameras.json are at most .32 from their maker's mean and the mean of all; no matrix at all is above .5.
FURTHEST = .4
_VERSION = re.compile(r'20\d\d\.\d\d\.\d\d(?:\.\d{1,3})?')
_PACK = re.compile(r'1\|(-?\d{1,5}(?:,-?\d{1,5}){8})\|(\d{1,5}|-)\|([vu])\|(20\d\d\.\d\d\.\d\d(?:\.\d{1,3})?)')
_lock = threading.RLock()
_folder = _held = None


class NotUsable(ValueError):
    """Says why, in the photographer's language."""


@dataclass(frozen=True)
class Colours:
    """What a data file, or a photo's own record, says of one camera."""
    matrix: tuple                       # nine integers, as in cameras.json
    black: int | None
    tried: bool                         # on a file of the camera
    version: str                        # of the data file

    @property
    def text(self):
        """For `RawOptions.camera_colours`."""
        return f"1|{','.join(map(str, self.matrix))}|{'-' if self.black is None else self.black}|{'v' if self.tried else 'u'}|{self.version}"


def pack_is_known(text):
    return isinstance(text, str) and (not text or unpack(text) is not None)


@lru_cache(maxsize=64)
def unpack(text):
    """`Colours` of the text, or None."""
    found = _PACK.fullmatch(text or '')
    if found is None:
        return None
    matrix = tuple(map(int, found[1].split(',')))
    return Colours(matrix, None if found[2] == '-' else int(found[2]), found[3] == 'v', found[4]) if _usable(matrix) else None


def _usable(matrix):
    if max(map(abs, matrix)) > 30000:
        return False
    normal, sums = cameras._normalised(cameras._rows(matrix))
    return bool(sums.min() > .05 and np.isfinite(normal).all() and np.linalg.cond(normal) < 60)


# ---- a data file ---------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Data:
    version: str
    cameras: dict                       # {(maker, key of the model): Colours}
    names: tuple                        # of these cameras, to be shown
    left: tuple = ()                    # (name, reason) of what is not used


def read(data):
    """The `Data` of a file's bytes. NotUsable for anything that is not one; a camera that is not to be touched is only left out."""
    if len(data) > LARGEST:
        raise NotUsable('相機色彩的檔案過大。')
    try:
        stated = json.loads(data.decode('utf-8'))
        if stated['kind'] != KIND or not _VERSION.fullmatch(stated['version']):
            raise ValueError('kind or version')
        if stated['format'] != FORMAT:
            raise NotUsable('這份相機色彩要用較新的版本才能讀取。')
        listed = [(maker, entry) for maker, entries in stated['cameras'].items() for entry in entries]
        if not 0 < len(listed) <= MOST:
            raise ValueError('number of cameras')
        found, names, left = {}, [], []
        for maker, entry in listed:
            name, matrix, black = entry['name'], entry['matrix'], entry.get('black')
            if (not isinstance(name, str) or not 0 < len(name) <= 60 or not cameras.key(name) or not isinstance(matrix, list) or len(matrix) != 9
                    or any(type(number) is not int for number in matrix) or entry['level'] not in ('verified', 'usable')
                    or black is not None and (type(black) is not int or not 16 <= black <= 16383)):
                raise ValueError(f'entry of {maker}')
            reason = _refused(maker, name, matrix)
            if reason:
                left.append((f'{maker} {name}', reason))
                continue
            found[maker, cameras.key(name)] = Colours(tuple(matrix), black, entry['level'] == 'verified', stated['version'])
            names.append(f'{maker} {name}')
    except NotUsable:
        raise
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        raise NotUsable('讀不懂相機色彩的檔案。') from error
    return Data(stated['version'], found, tuple(names), tuple(left))


def _refused(maker, name, matrix):
    """Why a camera of the file keeps what it has, or ''."""
    if maker not in cameras.data()['known'] or cameras.known(maker, name):
        return 'known'
    entry = cameras.entry_of(maker, name)
    if entry is not None and entry.get('level') == 'verified':
        return 'verified'
    now = cameras.colours(maker, name)[0]
    if not _usable(matrix) or now is None:
        return 'unusable'
    apart = np.linalg.solve(cameras._normalised(cameras._rows(matrix))[0], cameras._normalised(now)[0]) - np.eye(3)
    return 'far' if np.abs(apart).max() > FURTHEST else ''


# ---- what is kept on this computer ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class _Held:
    data: Data | None = None            # the file in use, or the one that would be
    former: str = ''                    # version of the one before it
    on: bool = True


def configure(folder):
    """The folder of the downloaded files (None: there are none). For the process, as `lens_sources.configure`."""
    global _folder, _held
    with _lock:
        _folder, _held = None if folder is None else Path(folder), None


def _state():
    try:
        state = json.loads((_folder / 'state.json').read_text(encoding='utf-8'))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def _kept(name, digest):
    """The `Data` of a file in the folder: the bytes that were installed, or None."""
    try:
        with open(_folder / name, 'rb') as file:
            content = file.read(LARGEST + 1)
        if sha256(content).hexdigest() != digest:
            raise NotUsable('not the file that was installed')
        return read(content)
    except (OSError, NotUsable) as error:
        if digest:
            _LOG.warning('camera colours %s: %s', name, error)
        return None


def held():
    """What is there (`_Held`). Reads the files once: the program does it at its start (`configure`), before a photo is opened."""
    global _held
    with _lock:
        if _held is None:
            state = _state() if _folder is not None else {}
            former = _kept('former.json', state.get('former')) if state.get('former') else None
            _held = _Held(_kept('current.json', state['current']) if state.get('current') else None, former.version if former else '',
                          state.get('on') is not False)
        return _held


def _write(name, content):
    part = _folder / (name + '.part')
    part.write_bytes(content)
    os.replace(part, _folder / name)


def _store(**state):
    global _held
    _write('state.json', json.dumps({**_state(), **state}).encode())
    _held = None


def install(content, size, digest):
    """Keep a downloaded file and use it: its `Data`. `size`, `digest`: what the list of releases says of it."""
    if len(content) != size or sha256(content).hexdigest() != digest:
        raise NotUsable('下載的檔案和公布的 SHA-256 不符，沒有使用。')
    data = read(content)
    if not data.cameras:
        raise NotUsable('這份檔案沒有這個版本可以用的相機色彩。')
    with _lock:
        if _folder is None:
            raise NotUsable('沒有可以存放相機色彩的資料夾。')
        now = held().data
        if now is not None and _order(data.version) <= _order(now.version):
            raise NotUsable('這份相機色彩沒有比目前的新。')
        _folder.mkdir(parents=True, exist_ok=True)
        state = {}
        if now is not None:
            _write('former.json', (_folder / 'current.json').read_bytes())
            state['former'] = _state()['current']
        _write('current.json', content)
        _store(current=digest, on=True, **state)
        return data


def revert():
    """Go back to the file before this one; without one, to the program's own colours."""
    with _lock:
        state, before = _state(), held()
        if before.former:
            _write('current.json', (_folder / 'former.json').read_bytes())
            _store(current=state['former'], former='')
        elif before.data is not None:
            _store(current='', former='')


def use(on):
    with _lock:
        if _folder is not None and held().on != bool(on):
            _folder.mkdir(parents=True, exist_ok=True)
            _store(on=bool(on))


def _order(version):
    return tuple(map(int, version.split('.')))


# ---- for the develop -----------------------------------------------------------------------------------------------------

def for_photo(path, options=None):
    """The `Colours` this photo is developed with instead of the program's own, or None. `options`: its RawOptions."""
    if options is not None and options.camera_colours:
        return unpack(options.camera_colours)
    if options is not None and options.lens_settled:
        return None                     # (edited with the program's own)
    now = held()
    if now.data is None or not now.on or Path(path).suffix.lower() == '.dng':
        return None
    make, model = raw_container.identity(path)
    return now.data.cameras.get((cameras.maker_of(make), cameras.key(model, make)))


def named(path, options=None):
    """What `cameras.renewed` adds to the name of a kept picture for the colours that were downloaded, or ''."""
    if options is not None and options.camera_colours:
        return ''                       # (they are in the settings, and so in the name)
    found = for_photo(path, options)
    return f' colours {found.text}' if found is not None else ''


# ---- what the list of releases offers ------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Offer:
    version: str
    url: str
    size: int
    sha256: str


def offered(entries):
    """The newest `Offer` in a list of releases as GitHub gives it, or None."""
    found = []
    for entry in entries if isinstance(entries, list) else ():
        tag = entry.get('tag_name') if isinstance(entry, dict) else None
        if not isinstance(tag, str) or not tag.startswith(TAG) or not _VERSION.fullmatch(tag[len(TAG):]) or entry.get('draft') is not False:
            continue
        for base in REPOSITORIES:
            if entry.get('html_url') != f'{base}/tag/{tag}' or not isinstance(entry.get('assets'), list):
                continue
            files = [one for one in entry['assets'] if isinstance(one, dict) and one.get('name') == FILE]
            url = f'{base}/download/{tag}/{FILE}'
            if (len(files) == 1 and files[0].get('state') == 'uploaded' and files[0].get('browser_download_url') == url
                    and type(files[0].get('size')) is int and 0 < files[0]['size'] <= LARGEST
                    and re.fullmatch('sha256:[0-9a-f]{64}', str(files[0].get('digest')))):
                found.append(Offer(tag[len(TAG):], url, files[0]['size'], files[0]['digest'][7:]))
    return max(found, key=lambda offer: _order(offer.version), default=None)


def newer(offer):
    """The offer when it is newer than what is here, else None."""
    now = held().data
    return offer if offer is not None and (now is None or _order(offer.version) > _order(now.version)) else None
