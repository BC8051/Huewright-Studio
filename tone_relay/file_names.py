"""File names made by a rule (3.2): for exports in several versions and for the import from a memory card.

Pure functions: nothing here looks at a disk, and nothing here knows Qt. They may be called from any thread; a `Taken` is
for one at a time.

    from tone_relay import file_names
    from tone_relay.file_names import NameRule, Part, Subject, Taken

    rule = NameRule((Part('date', form='YYYYMMDD'), Part('role'), Part('number', start=1, digits=3)))
    file_names.stem(rule, Subject(original='DSCF0278', taken=info.taken, role='初音'), index=0)     # '20261215_初音_001'

The parts of a rule, joined by `rule.separator`; one that has nothing to say leaves no separator behind:

    original    the photo's own name without its ending
    date, time  when it was taken, in a `form` of YYYY YY MM DD or HH MM SS FFF (MM: the month, or the minute)
    text        the words that stand in the rule (`text`)
    role        what the user typed for this run (`Subject.role`); the rule's `text` where he typed nothing
    number      `start` + index, with at least `digits` digits
    version     the name of the export version (`Subject.version`)

A photo without a date: with `rule.use_changed` the time its file was changed (`Subject.changed`: on a memory card, when
it was taken); otherwise, or without that too, `rule.undated` stands in the place of the date and the time is left out.

What comes out of `stem` can be a file or a folder on Windows, macOS and Linux: no character they refuse, no name of a
device (CON, NUL), no point or space at the end, at most `CHARACTERS` characters and `BYTES` bytes, composed accents. Too
long, the words are cut, the longest first and never within a character; date, time and number stay whole.
`exports.safe_stem` leaves such a name as it is.

Names that are taken. Several files of one shot keep one name, and no file is ever written over:

    taken = Taken(os.listdir(folder))                   # what lies there; later also what is given out here
    for index, family in enumerate(file_names.families(paths)):         # RAW + JPEG + .xmp of a shot are one family
        when = next(filter(None, (capture_info.cached(path).taken for path in family.paths)), None)      # (an .xmp has none)
        name = file_names.stem(rule, Subject(family.stem, when), index)
        name = file_names.claim(name, family.tails, taken)              # 'x', or 'x_02' where x is taken
        for path, new in family.renamed(name): ...                      # (DSCF0278.JPG.xmp, 'x.JPG.xmp')

    An export: claim(name, exports.planned_tails(formats), taken, whole=False). Its files may stand beside a photo of the
    same name (DSCF0278.jpg beside DSCF0278.RAF), which `whole=True`, the default, avoids: a copied RAW would look like
    the partner of a JPEG that was there before.

    `taken` knows what the folder held when it was listed. Another program may be faster: write with a call that fails
    when the name exists (`adobe.move_new`, open(path, 'xb')); if it does, `taken.add(its name)` and claim again.

A rule is kept as JSON: `rule.to_json()`, `NameRule.from_json(text)` (None: that is no rule), or `to_data` and `from_data`
inside of something larger. A part a later version added is kept, written back as it was, and says nothing in a name;
`rule.unknown` lists such parts, so that the window can tell.
"""
from dataclasses import dataclass, field
from datetime import datetime
import json
from pathlib import Path
import re
import unicodedata

from .imaging import PHOTO_EXTS

CHARACTERS, BYTES = 96, 200         # of a name without its ending (255 bytes are the limit; the endings need room)
KINDS = 'original', 'date', 'time', 'text', 'role', 'number', 'version'
DATE_FORMS = 'YYYYMMDD', 'YYYY-MM-DD', 'YYMMDD', 'YYYY-MM', 'MMDD'      # to choose from; any other of these letters will do
TIME_FORMS = 'HHMMSS', 'HHMM', 'HH-MM-SS', 'HHMMSSFFF'
SEPARATORS = '_', '-', ' ', ''
NO_DATE, NO_NAME = '無日期', 'photo'
MOST_DIGITS, LAST_NUMBER, MOST_PARTS = 9, 10 ** 9, 24
_WORDS = 'original', 'text', 'role', 'version', 'undated'               # what may be cut
_ROOM = 512                         # characters of one part that are looked at

_REFUSED = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]')
# Marks that are not seen and turn the text round them about ('gpj.exe' read backwards), or have no width.
_UNSEEN = re.compile('[\u200b\u200e\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]')
_DEVICE = re.compile(r'(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(COM|LPT)[0-9¹²³]) *(\..*)?', re.IGNORECASE | re.DOTALL)
_DATE = re.compile(r'(?:YYYY|YY|MM|DD|[-_. ])+')
_TIME = re.compile(r'(?:HH|MM|SS|FFF|[-_. ])+')


# ---- characters and lengths ----------------------------------------------------------------------------------------------

def clean(text):
    """The text without what a file system refuses; accents composed, as Windows writes them (macOS hands them out
    decomposed). Points and spaces at the ends stay: they matter only at the ends of a whole name."""
    text = _UNSEEN.sub('', str(text)[:_ROOM])
    return _REFUSED.sub('_', unicodedata.normalize('NFC', text))


def _joins(character):
    """Whether this character belongs to the one before it: an accent, a joiner, a colour of skin."""
    return bool(unicodedata.combining(character)) or character in '\u200d\u20e3' or '\ufe00' <= character <= '\ufe0f' \
        or '\U0001f3fb' <= character <= '\U0001f3ff' or unicodedata.category(character) in ('Mn', 'Me', 'Mc')


def cut(text, characters=CHARACTERS, size=BYTES):
    """The beginning of the text that is no longer than that, in whole characters."""
    kept, used = 0, 0
    for character in text[:characters]:
        used += len(character.encode('utf-8', 'replace'))
        if used > size:
            break
        kept += 1
    while 0 < kept < len(text) and (_joins(text[kept]) or text[kept - 1] == '\u200d'):
        kept -= 1
    return text[:kept]


def _fits(text):
    return len(text) <= CHARACTERS and len(text.encode('utf-8', 'replace')) <= BYTES


def _trimmed(text):
    return re.sub(r'^[\s.]+|[\s.]+$', '', text)


def _finished(text):
    """A whole name: nothing Windows drops at its end, nothing that hides it, no device."""
    text = _trimmed(cut(_trimmed(text)))
    return _trimmed(cut('_' + text)) if _DEVICE.fullmatch(text) else text


def folded(name):
    """What two names have in common that are one name to Windows or macOS: large and small letters, and accents
    written as one character or as two."""
    name = unicodedata.normalize('NFD', str(name)).casefold()
    return unicodedata.normalize('NFC', unicodedata.normalize('NFD', name))


# ---- the rule --------------------------------------------------------------------------------------------------------------

def _whole(value, low, high, default):
    return min(high, max(low, value)) if isinstance(value, int) and not isinstance(value, bool) else default


@dataclass(frozen=True)
class Part:
    """One part of a name; which fields count depends on the kind. `more`: what a later version wrote, untouched."""
    kind: str
    text: str = ''
    form: str = ''
    start: int = 1
    digits: int = 3
    more: dict = field(default_factory=dict, hash=False)

    def to_data(self):
        fields = {'text': ('text',), 'role': ('text',), 'date': ('form',), 'time': ('form',), 'number': ('start', 'digits')}
        return {'kind': self.kind, **{name: getattr(self, name) for name in fields.get(self.kind, ())}, **self.more}

    @classmethod
    def from_data(cls, data):
        """A part, or None where that is none at all. Wrong values become the usual ones."""
        if not isinstance(data, dict) or not isinstance(data.get('kind'), str) or not data['kind']:
            return None
        kind, words = data['kind'], {name: value for name, value in data.items() if name != 'kind'}
        if kind not in KINDS:
            return cls(kind, more=words)
        text, form = words.pop('text', ''), words.pop('form', '')
        return cls(kind, text if isinstance(text, str) else '', form if isinstance(form, str) else '',
                   _whole(words.pop('start', 1), 0, LAST_NUMBER, 1), _whole(words.pop('digits', 3), 1, MOST_DIGITS, 3), words)


@dataclass(frozen=True)
class NameRule:
    parts: tuple = (Part('original'),)
    separator: str = '_'
    undated: str = NO_DATE          # what stands for the date of a photo that has none
    use_changed: bool = False       # the time of the file's last change first
    more: dict = field(default_factory=dict, hash=False)

    @property
    def unknown(self):
        """The kinds of the parts this version does not know."""
        return tuple(part.kind for part in self.parts if part.kind not in KINDS)

    def to_data(self):
        return {'parts': [part.to_data() for part in self.parts], 'separator': self.separator, 'undated': self.undated,
                'use_changed': self.use_changed, **self.more}

    def to_json(self):
        return json.dumps(self.to_data(), ensure_ascii=False)

    @classmethod
    def from_data(cls, data):
        """The rule, or None where that is none: no parts, or parts of which not one can be understood as a part."""
        if not isinstance(data, dict) or not isinstance(data.get('parts'), (list, tuple)):
            return None
        parts = tuple(part for part in map(Part.from_data, data['parts'][:MOST_PARTS]) if part is not None)
        if not parts:
            return None
        words = lambda name, usual: data[name] if isinstance(data.get(name), str) else usual
        known = 'parts', 'separator', 'undated', 'use_changed'
        return cls(parts, words('separator', '_'), words('undated', NO_DATE), data.get('use_changed') is True,
                   {name: value for name, value in data.items() if name not in known})

    @classmethod
    def from_json(cls, text):
        try:
            return cls.from_data(json.loads(text))
        except (TypeError, ValueError, RecursionError):
            return None


# ---- the name of one photo -----------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Subject:
    """What a rule can ask about a photo. `original`: its name without the ending (`Family.stem`)."""
    original: str = ''
    taken: datetime | None = None
    changed: datetime | None = None
    role: str = ''
    version: str = ''


def when(rule, subject):
    """The moment the rule uses for this photo, or None: then `rule.undated` stands in the name."""
    return subject.taken or (subject.changed if rule.use_changed else None)


def _dated(moment, form, known, usual):
    form = form if form and known.fullmatch(form) else usual
    values = {'YYYY': f'{moment.year:04}', 'YY': f'{moment.year % 100:02}', 'DD': f'{moment.day:02}', 'HH': f'{moment.hour:02}',
              'MM': f'{(moment.month if known is _DATE else moment.minute):02}', 'SS': f'{moment.second:02}',
              'FFF': f'{moment.microsecond // 1000:03}'}
    return re.sub('YYYY|YY|MM|DD|HH|SS|FFF', lambda found: values[found[0]], form)


def _said(part, rule, subject, index):
    """(what kind of text, the text) of one part."""
    moment = when(rule, subject)
    if part.kind == 'original':
        return part.kind, subject.original
    if part.kind == 'date':
        return (part.kind, _dated(moment, part.form, _DATE, DATE_FORMS[0])) if moment else ('undated', rule.undated)
    if part.kind == 'time':
        return part.kind, _dated(moment, part.form, _TIME, TIME_FORMS[0]) if moment else ''
    if part.kind == 'text':
        return part.kind, part.text
    if part.kind == 'role':
        return part.kind, subject.role if subject.role.strip() else part.text
    if part.kind == 'number':
        return part.kind, f'{part.start + index:0{_whole(part.digits, 1, MOST_DIGITS, 3)}}'
    if part.kind == 'version':
        return part.kind, subject.version
    return part.kind, ''


def stem(rule, subject, index=0):
    """The name of a photo without its ending. Never empty: where the rule says nothing about a photo it keeps its own
    name. `index`: the place of the shot in the run, from 0."""
    separator = clean(rule.separator)[:8]
    kinds, texts = [], []
    for part in rule.parts:
        kind, text = _said(part, rule, subject, index)
        text = clean(text).strip()
        if _trimmed(text):
            kinds.append(kind)
            texts.append(text)
    joined = lambda: separator.join(text for text in texts if text)
    while not _fits(joined()):
        words = [at for at, kind in enumerate(kinds) if kind in _WORDS and texts[at]]
        if not words:
            break
        longest = max(words, key=lambda at: len(texts[at].encode('utf-8')))
        texts[longest] = cut(texts[longest], len(texts[longest]) - 1, _ROOM * 4).rstrip()
    return _finished(joined()) or _finished(clean(subject.original)) or NO_NAME


# ---- names that are taken --------------------------------------------------------------------------------------------------

def _without_ending(name):
    """'a' for 'a.jpg' and for 'a.jpg.xmp' (or .pp3, .dop: what other programs keep beside a photo); 'my.photo' for
    'my.photo.xmp', where the point belongs to the name. A name that is all ending ('.jpg') stays."""
    first, ending = Path(name).stem, Path(name).suffix.lower()
    return Path(first).stem if ending not in PHOTO_EXTS and Path(first).suffix.lower() in PHOTO_EXTS else first


class Taken:
    """The names one folder has, as Windows and macOS tell names apart (that is: hardly)."""

    def __init__(self, names=()):
        self.names, self.stems, self.serials = set(), set(), {}
        for name in names:
            self.add(name)

    def add(self, name):
        self.names.add(folded(name))
        self.stems.update((folded(Path(name).stem), folded(_without_ending(name))))

    def __contains__(self, name):
        return folded(name) in self.names

    def has(self, stem, tails=(), whole=True):
        """Whether a file of this name with one of the endings is there; with `whole`, one with any ending."""
        return (whole and (folded(stem) in self.stems or stem in self)) or any(stem + tail in self for tail in tails)


def claim(stem, tails, taken, whole=True):
    """`stem`, or with '_02', '_03' ... behind it where it is taken, and from now on taken itself. The endings
    (`tails`: '.RAF', '.JPG.xmp', '_Rendered.tif') are tried together: all files of a photo get the same name."""
    tails, first = tuple(tails), folded(stem)
    key = first, None if whole else tails
    name, serial = stem, taken.serials.get(key, 2)
    if serial > 2 or taken.has(name, tails, whole):
        while True:
            behind = f'_{serial:02d}'
            name = _trimmed(cut(stem, CHARACTERS - len(behind), BYTES - len(behind))) + behind
            serial += 1
            if not taken.has(name, tails, whole):
                break
        taken.serials[key] = serial         # (the next one of this name begins behind it, not at 02 again)
    for tail in tails:
        taken.add(name + tail)
    if whole:
        taken.stems.add(folded(name))
    return name


# ---- the files of one shot ------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Family:
    """The files of one shot: `paths`, and the ending of each behind the name they share (`stem`)."""
    stem: str
    paths: tuple
    tails: tuple

    def renamed(self, name):
        """[(path, its new file name), ...]"""
        return [(path, name + tail) for path, tail in zip(self.paths, self.tails)]


def _tail(name):
    """The ending of a file, both of them where it is the .xmp of a file with one ('DSCF0278.JPG.xmp')."""
    return name[len(_without_ending(name)):]


def families(paths):
    """The files by shot, in the order in which each shot first appears: the same folder and the same name, whatever the
    ending. DSCF0278.RAF, .JPG, .xmp and .JPG.xmp are one; so are IMG_1.CR3 and img_1.jpg. Two files that would then
    end up under one name (A.JPG and a.JPG on Linux) are shots of their own."""
    found = {}
    for path in map(Path, paths):
        found.setdefault((path.parent, folded(_without_ending(path.name))), []).append(path)
    made = []
    for together in found.values():
        endings = [folded(_tail(path.name)) for path in together]
        if len(set(endings)) == len(endings):
            groups = [together]
        else:
            by_name = {}
            for path in together:
                by_name.setdefault(_without_ending(path.name), []).append(path)
            groups = by_name.values()
        for group in groups:
            tails = tuple(re.sub(r'[\s.]+$', '', clean(_tail(path.name))) for path in group)
            made.append(Family(_without_ending(group[0].name), tuple(group), tails))
    return made


DEFAULT = NameRule()                # the photo's own name, as every export before 3.2

