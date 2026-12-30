"""Where the numbers for a photo's lens come from, and which are used (3.2).

In this order: what the photographer said this lens is to use from now on (`remember`); the camera's own numbers in the file, where
they were checked (`lens_makers`, `lens_checked`); a `.lcp` file the photographer brought along that is for this lens; numbers in the
file that nobody has checked. The last are not used unasked. Nor is anything that the camera had switched off.

A photo can name its source itself (`RawOptions.lens_profile`): 'file', 'lcp:<name>'. Whoever chooses one wants it, checked or not. With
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

from . import capture_info, lens_checked, lens_curves, lens_lcp, lens_makers, lens_profile

_LOG = logging.getLogger(__name__)
CHOICES = 'choices.json'
_folder, _lock = None, RLock()
_profiles, _choices, _seen = {}, None, OrderedDict()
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
    """The crop factor of the picture: from how many pixels the camera has to the millimetre, else from the focal length it states
    for 35 mm film; None where neither is said."""
    width, height, density, unit, full = capture_info.sensor(path)
    if width and height and density and unit in (2, 3, 4):
        millimetres = max(width, height) / density * {2: 25.4, 3: 10., 4: 1.}[unit]
        crop = lens_curves.FULL_FRAME / (millimetres * float(np.hypot(3, 2)) / 3)
        if .3 < crop < 12:
            return float(crop)
    return full / taken.focal if full and taken.focal else None


def setting_of(path):
    taken = capture_info.cached(path)
    crop = _crop_of(path, taken) or 1.
    return lens_curves.Setting(round(crop, 3), taken.focal or 0., taken.aperture or 0.), taken


def _text(name, path):
    """(`lens_curves` text, title) of a named profile for this photo; ('', '') where it is not there."""
    kind, _, _ = name.lstrip('~').partition(':')
    setting, taken = setting_of(path)
    if kind == 'lcp':
        profile = brought().get(name.lstrip('~'))
        if profile is not None:
            return lens_curves.tables(*profile.curves(setting, taken.camera)), profile.title
    return '', ''


def _automatic(path, own):
    """The name of what the order in the module's text gives where the file's own numbers are not checked, or ''."""
    taken = capture_info.cached(path)
    with _lock:
        chosen = _read_choices().get(_key(taken), '')
    if chosen:
        return chosen
    if own is not None and {name for name in ('distortion', 'vignetting') if getattr(own, name)} - set(own.unchecked):
        return ''
    return next((name for name, profile in brought().items() if profile.matches(taken.lens)), '')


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
    files = brought()
    dng = os.fspath(path).lower().endswith('.dng')          # (its own numbers are other ones, and are not read)
    own = None if dng else lens_makers.info(path, asked.known)
    name, chosen = asked.profile, bool(asked.profile) and not asked.profile.startswith('~')
    if not name and not asked.settled:
        name = _automatic(path, own)
        name = f'~{name}' if name else ''
    if name in ('', 'file'):
        # (the photographer who names the file's own numbers has them all, as with 'always')
        mode = 'always' if chosen and asked.mode == 'embedded' else asked.mode
        return None if dng else lens_profile.read(path, mode, asked.known), None if own is None else replace(own, chosen=chosen)
    if asked.numbers and asked.profile:
        text, title = asked.numbers, ''
    else:
        text, title = _text(name, path)
    if not title:
        profile = files.get(name.lstrip('~'))
        title = profile.title if profile is not None else ''
    whole = lens_curves.unpack(text, _fringes(own, path) and asked.mode in ('embedded', 'always') and lens_profile.fringes_enabled())
    off = () if chosen or own is None else own.off
    info = lens_makers.LensInfo(own.maker if own is not None else '', capture_info.cached(path).lens or '', bool(whole and whole.distortion),
                                bool(whole and whole.vignetting), tuple(part for part in off if whole and getattr(whole, part)),
                                profile=name, title=title, numbers=text, chosen=chosen)
    left = info.off if asked.mode == 'embedded' else ()
    if asked.mode == 'off' or not lens_profile.enabled():
        return None, info
    return lens_curves.only(whole, asked.mode != 'vignetting' and 'distortion' not in left, 'vignetting' not in left), info


def _fringes(own, path):
    return own is not None and own.maker in (*lens_makers.FRINGES, 'Fujifilm')
