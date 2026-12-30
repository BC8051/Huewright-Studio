"""The versions a photo is exported in (3.2): named sets of what the export window offers, any number of them in one go.

A `Preset` is what the user made and keeps; the list is JSON in the settings. `ready` turns the ticked ones into `Version`s for
one export, with their folders and watermarks; `VersionNames` gives every photo of the run its files (`exports.Target`), and
`exports.export_targets` writes them all from one picture. No Qt here: a watermark is drawn by who calls.

What a later version of the program writes into a preset is kept and written back. A preset of a kind that is not known here stays
in the list and cannot be ticked. Text that is no list at all is put aside (`load`), never a reason not to start.
"""
from dataclasses import dataclass, field, replace
from datetime import datetime
import json
import os
from pathlib import Path
import re
from uuid import uuid4

from . import capture_info, file_names
from .batch import _claim_stem
from .colour_spaces import SPACES
from .exports import Formats, Target, photo_stem, planned_tails
from .file_names import NameRule, Part, Subject, Taken
from .output_finish import SHARPENING_MEDIA, EncodingOptions, Sharpening
from .social_layout import Frame

KINDS = 'jpeg', 'tiff', 'png', 'webp', 'psd', 'raw_dng'
LONGEST_EDGE, MOST, NAME = 20000, 60, 60
LIST, TICKED, ASIDE = 'export_versions/list', 'export_versions/ticked', 'export_versions/damaged'
LAYOUT = 1                      # of the stored list


def encoding_for(quality, metadata):
    """The encoder's settings for the one quality the simple window asks for. Full colour resolution for the high ones, as
    other editors do; half below, where the size matters."""
    return EncodingOptions(jpeg_quality=quality, jpeg_subsampling=0 if quality >= 90 else 2,
                           webp_lossless=quality >= 100, webp_quality=quality, preserve_metadata=bool(metadata))


@dataclass(frozen=True)
class Preset:
    """`key` stays when the name is changed. `folder`: '' is the folder of the export window, a relative one lies in it, an
    absolute one is itself. `rule`: how the files are called; None is the photo's own name, as in every export before 3.2.
    `watermark`: the settings of a watermark of its own (`output_dialog.OutputFinishControls`), or None."""
    key: str
    name: str
    kind: str = 'jpeg'
    long_edge: int = 0
    quality: int = 95
    metadata: bool = True
    sharpen: str = 'none'
    amount: int = 60
    watermark: dict | None = field(default=None, hash=False)
    folder: str = ''
    rule: NameRule | None = None
    more: dict = field(default_factory=dict, hash=False)
    frame: Frame | None = None      # a border or a wider sheet round the photo (`social_layout`)
    space: str = 'srgb'             # `colour_spaces`
    smooth: bool = False            # no steps in the gradients of a file of 8 bits

    @property
    def known(self):
        return self.kind in KINDS

    @property
    def flattened(self):
        return self.kind != 'raw_dng'

    def asks_role(self):
        return self.rule is not None and any(part.kind == 'role' for part in self.rule.parts)

    def formats(self, mark=None):
        if not self.flattened:
            return Formats(raw_dng=True)
        return Formats(**{self.kind: True}, long_edge=self.long_edge, watermark=mark,
                       sharpening=Sharpening(self.sharpen, self.amount / 100.), encoding=encoding_for(self.quality, self.metadata),
                       plain_names=True, frame=self.frame if self.frame is not None and self.frame.active else None,
                       space=self.space, smooth=self.smooth)

    def to_data(self):
        data = {'key': self.key, 'name': self.name, 'kind': self.kind, 'long_edge': self.long_edge, 'quality': self.quality,
                'metadata': self.metadata, 'sharpen': self.sharpen, 'amount': self.amount, 'folder': self.folder}
        if self.watermark is not None:
            data['watermark'] = self.watermark
        if self.rule is not None:
            data['rule'] = self.rule.to_data()
        if self.frame is not None:
            data['frame'] = self.frame.to_data()
        if self.space != 'srgb':
            data['space'] = self.space
        if self.smooth:
            data['smooth'] = True
        return {**data, **self.more}

    @classmethod
    def from_data(cls, data):
        """A preset, or None for what is none. A value that cannot be becomes the usual one."""
        if not isinstance(data, dict) or not isinstance(data.get('kind'), str):
            return None
        left = dict(data)

        def words(name, usual=''):
            value = left.pop(name, usual)
            return value if isinstance(value, str) else usual

        def number(name, low, high, usual):
            value = left.pop(name, usual)
            return min(high, max(low, value)) if isinstance(value, int) and not isinstance(value, bool) else usual
        rule, mark = NameRule.from_data(left.pop('rule', None)), left.pop('watermark', None)
        frame = Frame.from_data(left.pop('frame', None))
        # (a space of a later version stays in the preset, and the file is sRGB)
        space = left.pop('space') if isinstance(left.get('space'), str) and left['space'] in SPACES else 'srgb'
        edge, sharpen = number('long_edge', 0, LONGEST_EDGE, 0), words('sharpen', 'none')
        return cls(words('key') or uuid4().hex, words('name').strip()[:NAME] or '?', words('kind'), edge if edge >= 16 else 0,
                   number('quality', 10, 100, 95), left.pop('metadata', True) is not False,
                   sharpen if sharpen in SHARPENING_MEDIA else 'none', number('amount', 0, 100, 60),
                   mark if isinstance(mark, dict) else None, words('folder'), rule, left, frame, space, left.pop('smooth', False) is True)


def _named(words):
    return NameRule((Part('original'), Part('text', words)))


BUILT_IN = (Preset('full-tiff', '原尺寸 TIFF', 'tiff'),
            Preset('social-2048', '社群 JPEG 2048', 'jpeg', 2048, 90, False, 'screen', 60, rule=_named('web')),
            Preset('client-small', '客戶小圖', 'jpeg', 1600, 80, True, 'screen', 60, rule=_named('small')))


def new_key():
    return uuid4().hex


def copy_of(preset, name):
    return replace(preset, key=new_key(), name=name[:NAME])


# ---- the stored list ---------------------------------------------------------------------------------------------------------

def to_json(presets):
    return json.dumps({'layout': LAYOUT, 'presets': [preset.to_data() for preset in presets]}, ensure_ascii=False)


def from_json(text):
    """The presets in a stored list, or None where it is none."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get('presets'), list):
        return None
    found, keys = [], set()
    for preset in map(Preset.from_data, data['presets'][:MOST]):
        if preset is not None:
            found.append(preset if preset.key not in keys else replace(preset, key=new_key()))
            keys.add(found[-1].key)
    return tuple(found)


def _text(settings, key):
    value = settings.value(key, '')
    return value if isinstance(value, str) else ''


def load(settings):
    """(the presets, the keys of the ticked ones). The three examples where there is no list yet; an empty list stays empty."""
    text = _text(settings, LIST)
    presets = from_json(text)
    if presets is None:
        if text:                            # (kept for whoever wants to look into it)
            settings.setValue(ASIDE, text)
        presets = BUILT_IN
    try:
        ticked = json.loads(_text(settings, TICKED) or '[]')
    except (ValueError, RecursionError):
        ticked = []
    ticked = {key for key in ticked if isinstance(key, str)} if isinstance(ticked, list) else set()
    return tuple(presets), {preset.key for preset in presets if preset.known and preset.key in ticked}


def store(settings, presets):
    settings.setValue(LIST, to_json(presets))


def store_ticked(settings, keys):
    settings.setValue(TICKED, json.dumps(sorted(keys)))


# ---- one export --------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Version:
    """A ticked preset, ready for every photo of one export."""
    name: str
    formats: Formats
    folder: Path
    rule: NameRule | None = None
    made: bool = False              # the folder lies in the one of the window and is made when it is not there


def place(main, folder):
    """(the folder a preset writes to, whether it is made): '' the main one, a relative one inside of it, else itself."""
    if not folder.strip():
        return Path(main), False
    path = Path(folder).expanduser()
    if path.is_absolute():
        return path, False
    inside = Path(main)
    for name in re.split(r'[\\/]+', folder):
        if name.strip('. '):                # (never upwards)
            inside /= file_names.stem(NameRule((Part('text', name),)), Subject('versions'))
    return inside, inside != Path(main)


def ready(preset, main, name, mark=None):
    folder, made = place(main, preset.folder)
    return Version(name, preset.formats(mark), folder, preset.rule, made)


def example(preset, source, taken=None, role=''):
    """The name of the photo's file, as long as nothing is in its way."""
    tail = planned_tails(preset.formats())[0]
    if preset.rule is None:
        return photo_stem(source) + tail
    return file_names.stem(preset.rule, Subject(Path(source).stem, taken, taken, role, preset.name)) + tail


class VersionNames:
    """The files of one export. Every version gets its name before the photo is computed, on the thread that hands out the photos;
    a name that is there, or was given out in this run, to whatever version, gets a number behind it."""

    def __init__(self, versions, role=''):
        self.versions, self.role, self.taken = tuple(versions), role, {}
        for version in self.versions:
            if version.made:
                try:
                    version.folder.mkdir(parents=True, exist_ok=True)
                except OSError:             # (the export says which folder is missing)
                    pass

    def _in(self, folder):
        """The names in a folder, in the two ways they are kept. Two spellings of one folder are one."""
        try:
            state = os.stat(folder)
            key = state.st_dev, state.st_ino
        except OSError:
            key = str(folder)
        if key not in self.taken:
            try:
                names = os.listdir(folder)
            except OSError:
                names = []
            self.taken[key] = {name.casefold() for name in names}, Taken(names)
        return self.taken[key]

    def targets(self, source, index):
        """An `exports.Target` for each version of the photo; `index`: its place in the run, from 0."""
        made, source = [], Path(source)
        for version in self.versions:
            plain, taken = self._in(version.folder)
            tails = planned_tails(version.formats)
            if version.rule is None:        # the way of every export before: the same name, byte for byte
                name = _claim_stem(_Photo(source), '', plain, tails)
            else:
                name = file_names.stem(version.rule, self._subject(source, version), index)
                name = file_names.claim(name, tails, taken, whole=False)
            for tail in tails:
                plain.add((name + tail).casefold())
                taken.add(name + tail)
            made.append(Target(version.folder, name, version.formats, version.name))
        return tuple(made)

    def _subject(self, source, version):
        kinds = {part.kind for part in version.rule.parts}
        taken = changed = None
        if kinds & {'date', 'time'}:
            taken = capture_info.cached(source).taken
            if taken is None and version.rule.use_changed:
                try:
                    changed = datetime.fromtimestamp(os.stat(source).st_mtime)
                except (OSError, OverflowError, ValueError):
                    pass
        return Subject(source.stem, taken, changed, self.role, version.name)


@dataclass(frozen=True)
class _Photo:
    source: Path
