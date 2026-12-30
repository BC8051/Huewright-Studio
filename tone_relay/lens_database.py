"""The lens data of the Lensfun project (3.2): distortion and vignetting of some 1500 lenses, measured by photographers.

`assets/lensfun/lenses.json.gz` is made by scripts/build_lensfun_assets.py from data/db of https://github.com/lensfun/lensfun and is under
CC BY-SA 3.0 (SOURCE.txt and the licence lie beside it). It is data, kept apart from the program; Lensfun's library is not used. What
the numbers mean is in Lensfun's documentation; with r the radius of a point of the corrected picture and s the one on the sensor:

  distortion   r counts in half the short side of the sensor the lens was measured on.  ptlens: s = r (a r^3 + b r^2 + c r + 1 - a - b - c);
               poly3: s = r (1 - k + k r^2);  poly5: s = r (1 + k1 r^2 + k2 r^4)
  vignetting   s counts in half its diagonal:  1 + k1 s^2 + k2 s^4 + k3 s^6 of the light arrives

These are other copies of the lens than the photographer's, and nobody has laid them beside a camera's JPEG here: they are never
applied unasked (`lens_checked`), but for a lens on that list."""
from functools import lru_cache
import gzip
import json
from pathlib import Path
import re

import numpy as np

from .lens_curves import FULL_FRAME, between, plain

FILE = Path(__file__).with_name('assets') / 'lensfun' / 'lenses.json.gz'
SOURCE = 'Lensfun'
_SPEC = re.compile(r'(\d+(?:\.\d+)?)(?:-(\d+(?:\.\d+)?))?mmf(\d+(?:\.\d+)?)')
# Cameras the database does not know yet, by how the maker's sensors are.
_CROPS = (('olympus', 2.), ('omdigital', 2.), ('omsystem', 2.))

_ANYTHING = {'M42', 'M39/1', 'DKL', 'T2', 'Tamron Adaptall', 'Generic'}         # (said to fit nearly every mount)


class Lens:
    """One lens; the calibrations are of it on sensors of different size."""

    def __init__(self, maker, names, mounts, calibrations):
        self.maker, self.names, self.mounts, self.calibrations = maker, names, mounts, calibrations

    @property
    def title(self):
        name = self.names[0]
        return name if plain(name).startswith(plain(self.maker)) else f'{self.maker} {name}'

    @property
    def key(self):
        """For `RawOptions.lens_profile`."""
        return f'lensfun:{self.maker}|{self.names[0]}'

    def curves(self, setting, _camera=''):
        """(factor, light) for `lens_curves.tables`. The calibration on the smallest sensor that is as large as the photo's; without
        one, the largest there is."""
        crops = sorted({one['crop'] for one in self.calibrations})
        crop = max((value for value in crops if value <= setting.crop * 1.05), default=crops[0])
        bends = [row for one in self.calibrations if one['crop'] == crop for row in one['distortion']]
        light = [row for one in self.calibrations if one['crop'] == crop for row in one['vignetting']]
        aspect = next(one['aspect'] for one in self.calibrations if one['crop'] == crop)
        short = FULL_FRAME / crop / float(np.hypot(aspect, 1)) / 2
        far = FULL_FRAME / crop / 2

        def bend(row, radii):
            r, (_, model, *k) = radii * setting.half / short, row
            if model == 'ptlens':
                return k[0] * r ** 3 + k[1] * r ** 2 + k[2] * r + 1 - sum(k)
            return 1 - k[0] + k[0] * r ** 2 if model == 'poly3' else 1 + k[0] * r ** 2 + k[1] * r ** 4

        def fall(row, radii):
            square = np.square(radii * setting.half / far)
            return 1 + square * (row[2] + square * (row[3] + square * row[4]))

        def of_focal(rows, focal, value, by_aperture):
            rows = [row for row in rows if row[0] == focal]
            if not by_aperture:
                return lambda radii: value(rows[0], radii)
            stops = {float(np.log2(row[1])): row for row in rows if row[1] > 0}
            low, high, share = between(sorted(stops), float(np.log2(setting.aperture)) if setting.aperture else max(stops))
            return lambda radii: (1 - share) * value(stops[low], radii) + share * value(stops[high], radii)

        def curve(rows, value, by_aperture=False):
            focals = sorted({row[0] for row in rows})
            if not focals:
                return None
            low, high, share = between(focals, setting.focal or focals[0])
            first, second = of_focal(rows, low, value, by_aperture), of_focal(rows, high, value, by_aperture)
            return lambda radii: (1 - share) * first(radii) + share * second(radii)
        return curve(bends, bend), curve(light, fall, True)


@lru_cache(maxsize=1)
def _read():
    """(lenses by key, {plain name: lenses}, {(plain maker, plain model): (mount, crop)}, {mount: the others
    whose lenses fit it}); read once, on the thread that asks first."""
    data = json.loads(gzip.decompress(FILE.read_bytes()))
    found = {}
    for one in data['lenses']:
        kept = found.setdefault((one['maker'], one['names'][0]), Lens(one['maker'], tuple(one['names']), [], []))
        kept.calibrations.append(one)
        kept.mounts.extend(mount for mount in one['mounts'] if mount not in kept.mounts)
    lenses, named = {}, {}
    for lens in found.values():
        lenses[lens.key] = lens
        for name in lens.names:
            whole, maker = plain(name), plain(lens.maker)
            for form in {whole, whole.removeprefix(maker), maker + whole.removeprefix(maker)}:
                if form and lens not in named.setdefault(form, []):
                    named[form].append(lens)
    cameras = {}
    for makers, models, mount, crop in data['cameras']:
        for maker in makers:
            for model in models:
                cameras.setdefault((plain(maker), plain(model)), (mount, crop))
    return lenses, named, cameras, {mount: {mount, *others} - _ANYTHING for mount, others in data['mounts'].items()}


def lens_of(key):
    """The `Lens` with this name (`Lens.key`), or None."""
    return _read()[0].get(key)


def everything():
    """All lenses, by maker and name."""
    return sorted(_read()[0].values(), key=lambda lens: (lens.maker.casefold(), lens.title.casefold()))


def fits(lens, mount):
    """Whether a camera with this mount takes the lens: its own mount, or an older one of the maker."""
    return not _read()[3].get(mount, {mount}).isdisjoint(lens.mounts)


def camera_of(make, model):
    """(the mount, the crop factor) of a camera, ('', None) for one that is not listed."""
    make, model = plain(make), plain(model)
    cameras = _read()[2]
    for name in (model, model.removeprefix(make.split('corporation')[0]), make + model):
        for (maker, listed), found in ((key, cameras[key]) for key in ((make, name), (make.split('corporation')[0], name)) if key in cameras):
            return found
    found = next((value for (maker, listed), value in cameras.items() if listed == model and (make.startswith(maker) or maker.startswith(make))), None)
    return found or ('', next((crop for start, crop in _CROPS if make.startswith(start)), None))


def find(lens, make='', model=''):
    """The `Lens` whose name the camera wrote, or None. Its name as it is; else the only one of the camera's maker with these focal
    lengths and this speed, when what is written before and after them begins the lens's own name in these places (Olympus writes
    'OLYMPUS M.17mm F1.2' for the M.Zuiko Digital ED 17mm f/1.2 Pro). '50mm F1.4' alone can be anybody's."""
    named = _read()[1]
    wanted = plain(lens)
    if not wanted:
        mount = camera_of(make, model)[0]
        fixed = [one for one in _read()[0].values() if mount and mount[:1].islower() and mount in one.mounts]      # (a camera with its own lens)
        return fixed[0] if len(fixed) == 1 else None
    mount = camera_of(make, model)[0]
    found = named.get(wanted, [])
    if _SPEC.fullmatch(wanted):                     # (focal length and speed alone: only what the camera itself can carry)
        found = [one for one in found if fits(one, mount)]
        return found[0] if len(found) == 1 else None
    if len(found) > 1:
        found = [one for one in found if mount in one.mounts] or [one for one in found if fits(one, mount)] or found[:1]
    if found:
        return found[0]

    def parts(name, maker):
        name = plain(name).removeprefix(maker)
        spec = _SPEC.search(name)
        return (name[:spec.start()], spec.groups(), name[spec.end():]) if spec else ('', None, '')

    def begins(one):
        maker = plain(one.maker)
        before, spec, after = parts(lens, maker)
        if spec is None or not before + after or not (wanted.startswith(maker) or plain(make).startswith(maker)):
            return False
        return any(spec == its_spec and its_before.startswith(before) and its_after.startswith(after)
                   for its_before, its_spec, its_after in (parts(name, maker) for name in one.names))
    alike = [one for one in _read()[0].values() if (not mount or fits(one, mount)) and begins(one)]
    return alike[0] if len(alike) == 1 else None
