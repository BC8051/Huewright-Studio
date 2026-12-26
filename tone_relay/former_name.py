"""Where Huewright keeps the user's settings, edits, models and logs, and how it takes over those of ToneRelay.

The product was called ToneRelay until 2.4 and kept its folders and settings under that name until 2.8 (owner
2026-12-25: "many files and folders still have the old name"). The first start under the new name copies them:

- settings: every value of QSettings('ToneRelay', 'ToneRelay');
- the catalog of edits through SQLite's own backup, so that it is whole also while an earlier version runs;
- film presets and every other file of the folder;
- models and caches as hard links where the disk can (no second copy of a gigabyte), models copied otherwise.

It is all or nothing: the copy is made beside its place and renamed when it is complete. If it cannot be made (disk
full), this session goes on in the old folder and the next start tries again; it never starts with an empty catalog
beside a full one. The old folder is left as it is, for going back to an earlier version; edits made after this are
in the new one only."""
from contextlib import closing
import logging
import os
from pathlib import Path
import shutil
import sqlite3
import sys

FORMER, FORMER_APP = 'ToneRelay', '拾色 RAW · ToneRelay'
PRODUCT = 'Huewright'
CATALOG = 'photo-edits.sqlite3'
CACHES = ('thumbnails', 'lens-analysis', 'raw-denoise')     # made again when they are missing
_LOG = logging.getLogger(__name__)


def log_folders(windows=os.name == 'nt'):
    """(the folder of the session logs, the one an earlier version wrote to)."""
    if sys.platform == 'darwin':
        base = Path.home() / 'Library' / 'Logs'
        return base / PRODUCT, base / FORMER
    base = Path(os.environ.get('LOCALAPPDATA') or Path.home()) if windows else \
        Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state')
    return base / PRODUCT / 'Logs', base / FORMER / 'Logs'


def settings():
    """The settings of this user, with those of the earlier name read in once."""
    from PySide6.QtCore import QSettings
    current = QSettings(PRODUCT, PRODUCT)
    return take_settings(current, QSettings(FORMER, FORMER))


def take_settings(current, former):
    for store in (current, former):
        store.setFallbacksEnabled(False)            # (macOS: not the system's own values)
    if current.value('former_name/settings') is None:
        if not current.allKeys():
            for key in former.allKeys():
                current.setValue(key, former.value(key))
        current.setValue('former_name/settings', 'read')
        current.sync()
    return current


def data_folder():
    from PySide6.QtCore import QStandardPaths
    base = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation))
    return take_data(base / PRODUCT / 'Data', base / FORMER / FORMER_APP)


def _copy_catalog(source, target):
    with closing(sqlite3.connect(source.absolute().as_uri() + '?mode=ro', uri=True, timeout=5)) as old, \
            closing(sqlite3.connect(target)) as new:
        old.backup(new)
        if new.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise sqlite3.DatabaseError('the copy of the catalog is damaged')


def _place(source, target, needed=True):
    """`target` is `source` under another name (a hard link), or a copy of it when `needed`."""
    try:
        os.link(source, target)
    except OSError:
        if needed:
            shutil.copy2(source, target)


def take_data(current, former):
    """The data folder to use: `current`, filled from `former` when it is new; `former` when that fails."""
    if current.is_dir() or not (former / CATALOG).is_file():
        return current
    work = current.with_name(f'{current.name}.{os.getpid()}.partial')
    try:
        for left in current.parent.glob(f'{current.name}.*.partial'):      # a start that was interrupted
            shutil.rmtree(left, ignore_errors=True)
        work.mkdir(parents=True)
        for folder, names, files in os.walk(former):
            here = Path(folder)
            inside = here.relative_to(former)
            (work / inside).mkdir(exist_ok=True)
            top = inside.parts[0] if inside.parts else ''
            for name in names:
                # 3.0: a folder that is a link (the models kept on another drive) is the same link in the new
                # place. It was not walked into, and the new folder came up without the models.
                if (here / name).is_symlink() and (here / name).is_dir():
                    try:
                        os.symlink(os.path.realpath(here / name), work / inside / name, target_is_directory=True)
                    except OSError as error:
                        _LOG.warning('The linked folder %s was not taken over: %r', name, error)
            for name in files:
                if not top and name.startswith(CATALOG):
                    continue                            # (the catalog and its journal files: below)
                if (here / name).is_symlink() and not (here / name).exists():
                    # 3.0: a link to a file that is gone is left behind. It failed the whole takeover, at every
                    # start, and the program stayed in the folder of the former name for good.
                    _LOG.warning('The broken link %s was not taken over', name)
                    continue
                if top == 'models' and not name.endswith(('.json', '.lock')):
                    _place(here / name, work / inside / name)
                elif top in CACHES:
                    _place(here / name, work / inside / name, needed=False)
                else:
                    shutil.copy2(here / name, work / inside / name)
        _copy_catalog(former / CATALOG, work / CATALOG)
        os.rename(work, current)
    except (OSError, sqlite3.Error) as error:
        shutil.rmtree(work, ignore_errors=True)
        if current.is_dir():                            # another window of ours was faster
            return current
        _LOG.warning('The data of %s could not be taken over: %r', FORMER, error)
        return former
    return current
