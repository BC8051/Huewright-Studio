"""Lens profiles in Adobe's `.lcp` format, that the photographer brings along (3.2). None comes with the program: whether they may be
passed on is said nowhere.

A `.lcp` is an XMP packet with one description for each camera, focal length, focus distance and aperture that was measured. The
numbers are those of Adobe's camera model (also in Lensfun's documentation as `acm`): with r the radius on the sensor by the focal
length, a point of the corrected picture lies at r (1 + k1 r^2 + k2 r^4 + k3 r^6), and 1 + a1 r^2 + a2 r^4 + a3 r^6 of the light
arrives there. The parts that are not symmetrical (k4, k5, the centre) are left out, they move a point by a fraction of a pixel; so is
the lateral chromatic aberration, which the program measures on the frame. A fisheye lens has another model and is not read.
"""
from dataclasses import dataclass
from pathlib import Path
import re
from xml.etree import ElementTree as ET

import numpy as np

from .lens_curves import FULL_FRAME, between, plain

LARGEST = 32 << 20                  # bytes of a file: the largest seen, of a zoom on many cameras, have 3 MB
_RDF = '{http://www.w3.org/1999/02/22-rdf-syntax-ns#}'
_CAMERA = '{http://ns.adobe.com/photoshop/1.0/camera-profile}'


class NotUsable(ValueError):
    """Said to the photographer as it is."""


@dataclass(frozen=True)
class Entry:
    """One measurement. `crop`: the camera's; `scale`: mm on the sensor that are r = 1; `aperture`: f-number, 0: not said."""
    camera: str
    crop: float
    focal: float
    distance: float
    aperture: float
    scale: float
    bends: tuple
    light: tuple


@dataclass(frozen=True)
class Profile:
    title: str
    lenses: tuple                   # the names it is for
    entries: tuple

    def matches(self, lens):
        return bool(plain(lens)) and plain(lens) in {plain(name) for name in self.lenses}

    def _for(self, camera, crop):
        """The measurements to go by: those with this camera; else with the smallest sensor that is as large as the photo's; else
        with the largest there is."""
        named = [entry for entry in self.entries if plain(camera) and plain(entry.camera) == plain(camera)]
        if named:
            return named
        crops = sorted({entry.crop for entry in self.entries})
        chosen = max((value for value in crops if value <= crop * 1.05), default=crops[0])
        return [entry for entry in self.entries if entry.crop == chosen]

    def curves(self, setting, camera=''):
        """(factor, light) for `lens_curves.tables`."""
        entries = self._for(camera, setting.crop)

        def at(focal, wanted, value):
            """`value(entry, radii)` of the entries of one focal length: the farthest distance, between two apertures."""
            found = [entry for entry in entries if entry.focal == focal and wanted(entry)]
            far = max(entry.distance for entry in found)
            found = {entry.aperture: entry for entry in found if entry.distance == far}
            low, high, share = between(sorted(found), setting.aperture or max(found))
            return lambda radii: (1 - share) * value(found[low], radii) + share * value(found[high], radii)

        def curve(wanted, value):
            focals = sorted({entry.focal for entry in entries if wanted(entry)})
            if not focals:
                return None
            low, high, share = between(focals, setting.focal or focals[0])
            first, second = at(low, wanted, value), at(high, wanted, value)
            return lambda radii: (1 - share) * first(radii) + share * second(radii)

        def polynomial(numbers, entry, radii):
            square = np.square(radii * setting.half / entry.scale)
            return 1 + square * (numbers[0] + square * (numbers[1] + square * numbers[2]))
        return (curve(lambda entry: any(entry.bends), lambda entry, radii: polynomial(entry.bends, entry, radii)),
                curve(lambda entry: any(entry.light), lambda entry, radii: polynomial(entry.light, entry, radii)))


def _values(element):
    """{name: text} of a description: Adobe writes a value as an attribute or as an element, and nests a further description."""
    found, inside = {}, {}
    for node in (element, *element.findall(f'{_RDF}Description')):
        found.update({key[len(_CAMERA):]: value for key, value in node.attrib.items() if key.startswith(_CAMERA)})
        for child in node:
            if child.tag.startswith(_CAMERA):
                name = child.tag[len(_CAMERA):]
                if len(child) or child.attrib:
                    inside[name] = child
                elif child.text and child.text.strip():
                    found[name] = child.text.strip()
    return found, inside


def _numbers(values, name):
    return tuple(float(values.get(f'{name}{index}', 0) or 0) for index in (1, 2, 3))


def _f_number(value, all_values, lenses):
    """The files have APEX values (2.97 for f/2.8). Some makers' have f-numbers: told by the widest one, which the lens's name says."""
    widest = min(all_values)
    stated = [float(found) for name in lenses for found in re.findall(r'f\s*/?\s*(\d+(?:\.\d+)?)', name.lower())]
    wide = min(stated, default=0)
    plain_numbers = wide and abs(np.log2(max(widest, .01) / wide)) < .12 < abs(np.log2(2 ** (widest / 2) / wide))
    return value if plain_numbers else 2 ** (value / 2)


def read(data):
    """The `Profile` in these bytes; NotUsable with a reason otherwise."""
    if len(data) > LARGEST:
        raise NotUsable('這不是鏡頭設定檔（.lcp）。')
    if re.search(rb'<!\s*(DOCTYPE|ENTITY)', data.replace(b'\0', b''), re.IGNORECASE):       # (no profile has one: entities can blow up)
        raise NotUsable('這不是鏡頭設定檔（.lcp）。')
    try:
        root = ET.fromstring(data.strip(b'\x00 \t\r\n'))
    except ET.ParseError:
        raise NotUsable('這不是鏡頭設定檔（.lcp）。') from None
    found, lenses, title, fisheye = [], [], '', False
    for holder in (element for element in root.iter() if element.tag.endswith('}CameraProfiles')):
        for item in holder.iter(f'{_RDF}li'):
            values, inside = _values(item)
            if 'FocalLength' not in values:
                continue
            for name in ('Lens', 'LensPrettyName'):
                if values.get(name) and values[name] not in lenses:
                    lenses.append(values[name])
            for other in inside['AlternateLensNames'].iter(f'{_RDF}li') if 'AlternateLensNames' in inside else ():
                if other.text and other.text.strip() not in lenses:
                    lenses.append(other.text.strip())
            title = title or values.get('ProfileName') or values.get('LensPrettyName') or values.get('Lens') or ''
            if 'PerspectiveModel' not in inside:
                fisheye |= 'FisheyeModel' in inside
                continue
            model, further = _values(inside['PerspectiveModel'])
            light = _values(further['VignetteModel'])[0] if 'VignetteModel' in further else {}
            try:
                crop, focal = float(values.get('SensorFormatFactor') or 1), float(values['FocalLength'])
                sides = sorted(float(values.get(name) or 0) for name in ('ImageWidth', 'ImageLength'))
                aspect = sides[1] / sides[0] if sides[0] > 0 else 1.5
                long_side = FULL_FRAME / crop * aspect / float(np.hypot(aspect, 1))
                scale = float(model['FocalLengthX']) * long_side if float(model.get('FocalLengthX') or 0) > 0 else focal
                entry = (values.get('CameraRawProfile', 'True').lower() != 'false', values.get('ApertureValue'),
                         Entry(values.get('Model') or values.get('CameraPrettyName') or '', crop, focal,
                               float(values.get('FocusDistance') or 0), 0., scale, _numbers(model, 'RadialDistortParam'),
                               _numbers(light, 'VignetteModelParam')))
            except (ValueError, ZeroDivisionError):
                continue
            if np.all(np.isfinite((crop, focal, scale, *entry[2].bends, *entry[2].light))) and .1 < crop < 20 and focal > 0 and scale > 0:
                found.append(entry)
    raws = [entry for entry in found if entry[0]] or found      # (a profile for finished JPEGs only is better than none)
    if not raws:
        raise NotUsable('魚眼鏡頭的設定檔還不能使用。' if fisheye else '檔案裡沒有可以使用的鏡頭數值。')
    apertures = [float(value) for _, value, _ in raws if value]
    entries = []
    for _, value, entry in raws:
        number = _f_number(float(value), apertures, lenses) if value else 0.
        entries.append(Entry(entry.camera, entry.crop, entry.focal, entry.distance, round(float(number), 3), *(
            getattr(entry, name) for name in ('scale', 'bends', 'light'))))
    return Profile(title or 'LCP', tuple(lenses), tuple(entries))


def read_file(path):
    path = Path(path)
    with open(path, 'rb') as file:
        return read(file.read(LARGEST + 1))
