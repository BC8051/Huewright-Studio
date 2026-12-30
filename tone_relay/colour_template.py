"""角色色彩範本 (3.2): the colours of a character - the wig, the costume, the skin - taken from one finished photo, kept under a
name, and laid on other photos.

What is kept
------------
For each part of the person (`match_region.PARTS`) the `color.Colours`: how light its pixels are at eleven steps, and for five
of them, from dark to light, the middle colour and how far the colours vary round it. 31 numbers. No pixel, no place, nothing of
the photo, its name or its settings: the photo cannot be made from it again, so the file can be given to anybody.

They are measured on the FINISHED picture, with the photo's own grade, film look and match: that is what the user has worked on.
Where the parts are is found on the picture the preview, the view at 100 % and the file share (`match_region.on_photo`).

How it is laid on a photo
-------------------------
As a match on parts (`Match.parts`, `EditSettings.match_regions`): the photo's record holds the finished fit, not the template,
so a template can be changed or removed and no photo changes. The match enters the colour pipeline before the photo's own grade. A
photo with a warm film look would therefore get the template's colours and the look on top of them: `fit` looks at what the
grade makes of the part and asks for so much more or less, until the finished colours are those of the template at full strength.
The strength sliders say how far of that way the photo goes.

The light of the place is not asked for. The colours of a template are what the wig is to look like, in every hall: with the
white balance of the photo taken into account a wig would stay as different as the lamps are. See
docs/studio/COLOUR-TEMPLATES-3.2.md.

A file from somebody else is untrusted: `read` takes numbers within their limits and a short plain name, and nothing else.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import json
import logging
from math import isfinite
import os
from pathlib import Path
import tempfile
import unicodedata
from uuid import uuid4

import cv2
import numpy as np

from .color import QUANTILES, TONES, Colours, Match, apply_cube, as_float, build_cube, fit_match, lab_to_rgb, rgb_to_lab
from .imaging import resize_photo
from .match_region import PARTS, REACH, PartFit, _still_skin

_LOG = logging.getLogger(__name__)
SUFFIX = '.hwcolor'
KIND, VERSION = 'huewright character colours', 1
MOST_BYTES = 64 * 1024      # of a file; one with three parts has about 2 KB
NAME = 60                   # characters of a name
MOST = 500                  # templates in the folder that are read
SAMPLES = 6000              # pixels of a part the grade is tried on
STEPS = 4                   # how often `fit` looks at what the grade makes of it


class TemplateError(ValueError):
    """Why a file is not taken, as a sentence for the user."""


@dataclass(frozen=True, eq=False)
class Template:
    name: str
    parts: dict             # {part: Colours}
    id: str = field(default_factory=lambda: uuid4().hex)        # the name of its file

    def swatches(self):
        """{part: (r, g, b)}: the middle colour of each part, 0..255."""
        return {part: swatch(self.parts[part]) for part in PARTS if part in self.parts}


def swatch(colours):
    middle = len(colours.centres) // 2
    lab = np.array([[colours.light[len(colours.light) // 2], *colours.centres[middle]]], np.float32)
    return tuple(int(v) for v in np.rint(np.clip(lab_to_rgb(lab)[0], 0, 1) * 255))


# --- measured ------------------------------------------------------------------------------------------------------------

def measure(found, finished):
    """{part: Colours} of the parts of a photo (`match_region.Parts`, of one person or of everybody) in its finished picture
    (uint16 RGB of any size, not turned or cropped yet)."""
    h, w = found.picture.shape[:2]
    small = finished if finished.shape[:2] == (h, w) else cv2.resize(finished, (w, h), interpolation=cv2.INTER_AREA)
    parts = {}
    for part in PARTS:
        own = found.core(part)
        if own is not None:
            parts[part] = _kept(Colours.of(rgb_to_lab(as_float(small[own]))))
    return parts


# --- laid on a photo ------------------------------------------------------------------------------------------------------

def _shown(pixels, match, grade, film):
    """The `Colours` of the pixels in the finished picture, with this match at full strength."""
    return Colours.of(rgb_to_lab(np.clip(apply_cube(pixels, build_cube(match, 1., 1., 0., grade, film=film)), 0, 1)[:, 0]))


def fit(template, photo, grade=None, film=None):
    """The Match that gives the parts of `photo` (match_region.Parts) the colours of the template in the finished picture."""
    fits = []
    for part, target in template.parts.items():
        own = photo.core(part)
        if own is None:
            continue
        places = np.flatnonzero(own)
        pixels = photo.picture.reshape(-1, 3)[places[::max(1, len(places) // SAMPLES)]][:, None]
        wanted, best = target, None
        for step in range(STEPS):
            made = fit_match(photo.picture, wanted, 'distribution', (own, None), REACH[part])
            if part == 'skin':
                made = _still_skin(made)
            got = _shown(pixels, made, grade, film)
            off = _apart(got, target)
            if best is None or off < best[0]:
                best = off, made
            wanted = Colours(np.maximum.accumulate(np.clip(wanted.light + target.light - got.light, 0, 1)),
                             np.clip(wanted.centres + target.centres - got.centres, -.4, .4), target.spreads)
        fits.append(PartFit(part, best[1]))
    return replace(nothing(photo.picture), parts=tuple(sorted(fits, key=lambda item: PARTS.index(item.part))))


def _apart(first, second):
    """How far two `Colours` are from each other (OKLab)."""
    return float(np.abs(first.light - second.light)[2:-2].mean() + np.linalg.norm(first.centres - second.centres, axis=1).mean())


def nothing(picture):
    """The match of the whole photo beside those of the parts: none. (A version without parts reads the record as this.)"""
    middle = float(np.median(rgb_to_lab(as_float(picture[::8, ::8]))[..., 0]))
    return Match(luminance=np.array([[0., 1.], [0., 1.]]), chroma=np.array([[middle, *([0.] * 8)]]))


# --- as a file ------------------------------------------------------------------------------------------------------------

def _kept(colours):
    """The numbers as they are written (so that a template is the same before and after it was stored)."""
    return Colours(np.round(np.asarray(colours.light, np.float64), 5), np.round(np.asarray(colours.centres, np.float64), 5),
                   np.round(np.asarray(colours.spreads, np.float64), 8))


def clean_name(name):
    """A name for the list: one line, no control characters, at most `NAME` long; '' when nothing is left."""
    if not isinstance(name, str):
        return ''
    name = ''.join(' ' if char.isspace() else char for char in unicodedata.normalize('NFC', name[:4 * NAME])
                   if char.isspace() or unicodedata.category(char)[0] != 'C')
    return ' '.join(name.split())[:NAME].strip()


def write(template):
    parts = {part: {'light': colours.light.tolist(), 'centres': colours.centres.tolist(),
                    'spreads': [[row[0][0], row[0][1], row[1][1]] for row in colours.spreads.tolist()]}
             for part, colours in template.parts.items()}
    return json.dumps({'kind': KIND, 'version': VERSION, 'name': template.name, 'parts': parts}, ensure_ascii=False, indent=1,
                      allow_nan=False).encode('utf-8')


def _numbers(value, shape, low, high):
    """An array of plain numbers of exactly this shape and range out of a file, or an error."""
    def taken(item, sizes):
        if sizes:
            if not isinstance(item, list) or len(item) != sizes[0]:
                raise ValueError('shape')
            return [taken(one, sizes[1:]) for one in item]
        if isinstance(item, bool) or not isinstance(item, (int, float)) or not low <= item <= high:       # (NaN fails too)
            raise ValueError('number')
        return float(item)
    return np.array(taken(value, shape), np.float64)


def _colours(data):
    light = _numbers(data['light'], (len(QUANTILES),), 0., 1.)
    if np.any(np.diff(light) < 0):
        raise ValueError('order')
    centres = _numbers(data['centres'], (len(TONES), 2), -.5, .5)
    flat = _numbers(data['spreads'], (len(TONES), 3), -.25, .25)
    if flat[:, (0, 2)].min() <= 0 or np.any(flat[:, 1] ** 2 > flat[:, 0] * flat[:, 2] * (1 + 1e-9)):
        raise ValueError('spread')
    return Colours(light, centres, flat[:, (0, 1, 1, 2)].reshape(-1, 2, 2))


def read(data, id=None):
    """The Template in the bytes of a file. Raises TemplateError with the reason."""
    if len(data) > MOST_BYTES:
        raise TemplateError('檔案太大，不是角色色彩範本。')
    def refused(_):
        raise ValueError('number')
    try:
        content = json.loads(data.decode('utf-8'), parse_constant=refused)
        if not isinstance(content, dict) or content.get('kind') != KIND:
            raise ValueError('kind')
    except (ValueError, RecursionError):
        raise TemplateError('這不是角色色彩範本的檔案，或檔案已損壞。') from None
    version = content.get('version')
    if type(version) is not int or version < 1:
        raise TemplateError('這不是角色色彩範本的檔案，或檔案已損壞。')
    if version > VERSION:
        raise TemplateError('這個範本來自較新版本的 Huewright，請更新後再匯入。')
    name, parts = clean_name(content.get('name')), content.get('parts')
    if not name:
        raise TemplateError('範本沒有可用的名稱。')
    try:
        found = {part: _colours(parts[part]) for part in PARTS if part in parts}
    except (ValueError, TypeError, KeyError, OverflowError):
        found = {}
    if not found:
        raise TemplateError('範本裡的顏色數值不正確。')
    return Template(name, found, **({'id': id} if id else {}))


def read_file(path, id=None):
    with Path(path).open('rb') as file:
        return read(file.read(MOST_BYTES + 1), id)


def write_file(path, template):
    """Whole or not at all: a crash or a full disk leaves the file that was there."""
    path = Path(path)
    handle, temporary = tempfile.mkstemp(prefix='.writing-', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(handle, 'wb') as file:
            file.write(write(template))
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


class Templates:
    """The user's templates: a folder with one file for each."""

    def __init__(self, folder):
        self.folder = Path(folder)

    def _file(self, template):
        return self.folder / (template.id + SUFFIX)

    def all(self):
        """([Template] by name, [(file name, why it was left out)])."""
        found, problems = [], []
        try:
            files = sorted(self.folder.glob('*' + SUFFIX))[:MOST]
        except OSError as error:
            return [], [(self.folder.name, str(error))]
        for path in files:
            try:
                found.append(read_file(path, path.stem))
            except (TemplateError, OSError) as error:
                _LOG.warning('colour template %s left out: %s', path.name, error)
                problems.append((path.name, str(error)))
        return sorted(found, key=lambda item: (item.name.casefold(), item.id)), problems

    def free_name(self, name, but=None):
        """The name, with a number behind it when another template has it."""
        taken = {item.name.casefold() for item in self.all()[0] if item.id != but}
        name = clean_name(name)
        if name.casefold() not in taken:
            return name
        for number in range(2, MOST + 3):
            tail = f' {number}'
            if (other := name[:NAME - len(tail)] + tail).casefold() not in taken:
                return other
        raise TemplateError('範本太多，請先刪除不用的。')

    def save(self, template):
        self.folder.mkdir(parents=True, exist_ok=True)
        write_file(self._file(template), template)
        return template

    def remove(self, template):
        self._file(template).unlink(missing_ok=True)

    def take_in(self, path):
        """A template from a file of somebody else, under a name and a file of its own."""
        template = read_file(path)
        return self.save(replace(template, name=self.free_name(template.name), id=uuid4().hex))
