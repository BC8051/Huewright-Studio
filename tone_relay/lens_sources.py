"""Where the numbers for a photo's lens come from, and which are used (3.2).

In this order: what the photographer said this lens is to use from now on (`remember`); the camera's own numbers in the file, where
they were checked (`lens_makers`, `lens_checked`); a `.lcp` file the photographer brought along that is for this lens; numbers in the
file that nobody has checked; Lensfun's (`lens_database`). The last two are named and not used unasked, but for a lens that is on
the list of checked ones. Nor is anything used that the camera had switched off.

A photo can name its source itself (`RawOptions.lens_profile`): 'file', 'lcp:<name>', 'lensfun:<maker>|<lens>'. Whoever chooses one wants it, checked or not. With
'' the order above decides, but only for a photo nobody has edited (`RawOptions.lens_settled` False): an edited one keeps its picture
whatever is brought along or remembered later. When the window has developed a photo it notes what the order gave, with a '~' before
the name, and the numbers (`RawOptions.lens_numbers`, for the photo's focal length and aperture). Nobody chose that, so it does not
make the photo an edited one; the first edit stores it.

The brought files lie in a folder of the program's data (`configure`), under the hash of their content."""
from collections import OrderedDict
from dataclasses import dataclass, replace
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
from threading import RLock

import numpy as np

from . import capture_info, lens_checked, lens_curves, lens_database, lens_lcp, lens_makers, lens_profile

_LOG = logging.getLogger(__name__)
CHOICES = 'choices.json'
_folder, _lock = None, RLock()
_profiles, _choices, _seen = {}, None, OrderedDict()
PARTS = 'distortion', 'vignetting'
KEPT = 64                       # photos whose answer is kept: the window asks for the numbers and for what to say


@dataclass(frozen=True)
class Asked:
    """The part of a photo's RawOptions that this is about."""
    mode: str = 'embedded'
    known: int = lens_checked.NOW
    profile: str = ''
    numbers: str = ''
    settled: bool = False

    @classmethod
    def of(cls, raw):
        return cls(raw.lens_correction, raw.lens_known, raw.lens_profile, raw.lens_numbers, raw.lens_settled)


# ---- the photographer's files and choices --------------------------------------------------------------------------------

def configure(folder):
    """The folder for the brought `.lcp` files and the choices (None: none are kept). For the process, as the model store's."""
    global _folder, _choices
    with _lock:
        _folder, _choices = None if folder is None else Path(folder), None
        _profiles.clear()
        _seen.clear()


def bring(path):
    """Take a `.lcp` file in: (its name for `RawOptions.lens_profile`, the `lens_lcp.Profile`). NotUsable says why not."""
    with open(path, 'rb') as file:
        data = file.read(lens_lcp.LARGEST + 1)
    profile = lens_lcp.read(data)
    name = sha256(data).hexdigest()[:16]
    with _lock:
        if _folder is None:
            raise lens_lcp.NotUsable('沒有可以存放設定檔的資料夾。')
        _folder.mkdir(parents=True, exist_ok=True)
        target = _folder / f'{name}.lcp'
        if not target.exists():
            part = target.with_suffix('.part')
            part.write_bytes(data)
            os.replace(part, target)
        _profiles[name] = profile
        _seen.clear()
    return f'lcp:{name}', profile


def brought():
    """{name for `RawOptions.lens_profile`: Profile} of the files that were taken in."""
    with _lock:
        for path in sorted(_folder.glob('*.lcp')) if _folder is not None and _folder.is_dir() else ():
            if path.stem not in _profiles:
                try:
                    _profiles[path.stem] = lens_lcp.read_file(path)
                except (OSError, ValueError) as error:
                    _LOG.warning('%s: %s', path.name, error)
                    _profiles[path.stem] = None
        return known()


def known():
    """What `brought` said last, without a look at the disk: for the interface thread. Every photo that is developed brings it up to
    date."""
    with _lock:
        return {f'lcp:{name}': profile for name, profile in _profiles.items() if profile is not None}


def _key(taken):
    """What a choice is remembered for: the lens; for one that tells the camera nothing, the camera."""
    return f'lens {lens_curves.plain(taken.lens)}' if lens_curves.plain(taken.lens) else f'camera {lens_curves.plain(taken.camera)}'


def _read_choices():
    global _choices
    if _choices is None:
        _choices = {}
        try:
            stored = json.loads((_folder / CHOICES).read_text(encoding='utf-8')) if _folder is not None else {}
            _choices = {key: value for key, value in stored.items() if isinstance(value, str)}
        except (OSError, ValueError, AttributeError):
            pass
    return _choices


def remember(path, profile):
    """From now on, photos with the lens of this one use `profile` ('' forgets that)."""
    taken = capture_info.cached(path)
    with _lock:
        choices = dict(_read_choices())
        choices.pop(_key(taken), None)
        if profile:
            choices[_key(taken)] = profile
        if _folder is None:
            return
        _folder.mkdir(parents=True, exist_ok=True)
        part = _folder / (CHOICES + '.part')
        part.write_text(json.dumps(choices, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(part, _folder / CHOICES)
        global _choices
        _choices = choices
        _seen.clear()


def remembered(path):
    """What `remember` was told for the lens of this photo, or ''. Asks nothing of the disk: for the interface thread."""
    taken = capture_info.remembered(path) if path is not None else None
    with _lock:
        return (_choices or {}).get(_key(taken), '') if taken is not None else ''


# ---- the numbers for a photo ---------------------------------------------------------------------------------------------

def _crop_of(path, taken):
    """The crop factor of the picture: that of the camera; a smaller part of its sensor is seen from how many pixels it has to the
    millimetre. For a camera nobody listed that, or the focal length it states for 35 mm film. None where nothing says it."""
    listed = lens_database.camera_of(taken.make, taken.model)[1]
    width, height, density, unit, full = capture_info.sensor(path)
    seen = None
    if width and height and density and unit in (2, 3, 4):
        millimetres = max(width, height) / density * {2: 25.4, 3: 10., 4: 1.}[unit]
        seen = lens_curves.FULL_FRAME / (millimetres * float(np.hypot(3, 2)) / 3)
    elif full and taken.focal:
        seen = full / taken.focal
    if seen is None or not .3 < seen < 12:
        return listed
    return listed if listed and seen < listed * 1.2 else float(seen)


def setting_of(path):
    taken = capture_info.cached(path)
    crop = _crop_of(path, taken) or 1.
    return lens_curves.Setting(round(crop, 3), taken.focal or 0., taken.aperture or 0.), taken


def _profile(name):
    """The `lens_lcp.Profile` or `lens_database.Lens` with this name (without '~'), or None."""
    return lens_database.lens_of(name) if name.startswith('lensfun:') else known().get(name)


def _has(own):
    return own is not None and (own.distortion or own.vignetting)


def _automatic(path, own):
    """(name, whether the photographer wants it for this lens) of what the order in the module's text gives; '' for the file's own
    numbers, and where there are none."""
    taken = capture_info.cached(path)
    with _lock:
        wanted = _read_choices().get(_key(taken), '')
    if wanted:
        return wanted, True
    if _has(own) and {part for part in PARTS if getattr(own, part)} - set(own.unchecked):
        return '', False
    brought_one = next((name for name, profile in known().items() if profile.matches(taken.lens)), '')
    if brought_one or _has(own):
        return brought_one, False
    found = lens_database.find(taken.lens or '', taken.make or '', taken.model or '')
    return found.key if found is not None else '', False


def look(path, asked):
    """(`lens_profile.LensTables` or None, `lens_makers.LensInfo` or None) of the RAW file at `path`. For a worker."""
    try:
        state = os.stat(path)
    except OSError:
        return None, None
    key = os.fspath(path), state.st_size, state.st_mtime_ns, state.st_ino, asked
    with _lock:
        if key in _seen:
            _seen.move_to_end(key)
            return _seen[key]
    found = _look(path, asked)
    with _lock:
        _seen[key] = found
        while len(_seen) > KEPT:
            _seen.popitem(last=False)
    return found


def _look(path, asked):
    brought()
    dng = os.fspath(path).lower().endswith('.dng')          # (its own numbers are other ones, and are not read)
    own = None if dng else lens_makers.info(path, asked.known)
    chosen = bool(asked.profile) and not asked.profile.startswith('~')
    name, wanted, hint = asked.profile.lstrip('~'), chosen, False
    if not name:
        name, wanted = _automatic(path, own)
        # (an edited photo keeps its picture: what there is for its lens is only named)
        hint = asked.settled and bool(name)
        if hint and _has(own):
            name = ''
    if name in ('', 'file'):
        # (the photographer who names the file's own numbers has them all, as with 'always')
        mode = 'always' if chosen and asked.mode == 'embedded' else asked.mode
        tables = None if dng else lens_profile.read(path, mode, asked.known)
        return tables, None if own is None else replace(own, chosen=chosen, applied=tables is not None)
    profile, taken = _profile(name), capture_info.cached(path)
    if asked.numbers and asked.profile:
        text = asked.numbers
    else:
        setting, _ = setting_of(path)
        text = '' if profile is None else lens_curves.tables(*profile.curves(setting, taken.camera))
    whole = lens_curves.unpack(text, _fringes(own) and asked.mode in ('embedded', 'always') and lens_profile.fringes_enabled())
    there = tuple(part for part in PARTS if whole and getattr(whole, part))
    off = () if wanted or own is None else tuple(part for part in own.off if part in there)
    checked = PARTS if wanted or asked.numbers or not name.startswith('lensfun:') else lens_checked.parts('lensfun', taken.model, taken.lens, asked.known)
    unchecked = tuple(part for part in there if part not in checked)
    # (只修暗角 is what was said about the file's own numbers: only 全部套用, or naming the source, asks for unchecked ones)
    left = off + unchecked if asked.mode == 'embedded' else unchecked if asked.mode == 'vignetting' else ()
    tables = None
    if not hint and asked.mode != 'off' and lens_profile.enabled():
        tables = lens_curves.only(whole, asked.mode != 'vignetting' and 'distortion' not in left, 'vignetting' not in left)
    return tables, lens_makers.LensInfo(own.maker if own is not None else '', taken.lens or '', 'distortion' in there, 'vignetting' in there, off, unchecked,
                                        profile=name if chosen else f'~{name}', title='' if profile is None else profile.title, numbers=text,
                                        chosen=wanted, applied=tables is not None)


def _fringes(own):
    return own is not None and own.maker in (*lens_makers.FRINGES, 'Fujifilm')


def for_choice(path):
    """What the photographer chooses a lens of Lensfun from: ([(key, title, whether it fits the camera's mount), ...], the key of the
    one the file names or '', the name in the file)."""
    taken = capture_info.cached(path)
    mount = lens_database.camera_of(taken.make, taken.model)[0]
    found = lens_database.find(taken.lens or '', taken.make or '', taken.model or '')
    return [(lens.key, lens.title, lens_database.fits(lens, mount)) for lens in lens_database.everything()], found.key if found else '', taken.lens or ''
