"""A photo's settings in a file beside it (3.1).

The owner, 2026-12-29: 「像 Lightroom 一樣，我去編輯一張照片，在那個照片的原資料夾裡面會有那個 XMP 的那種設定檔……圖的設定
是跟著檔案走的，而不是說跟著這個程式走的」. Every edit, rating, flag and label is written to an .xmp beside the photo a
moment after it is made. That file counts: a folder that was copied to another computer brings its edits along, and what
was changed there is there when the folder comes back. The catalog of the program is the copy that makes a folder open
quickly, and the one to fall back on where a folder cannot be written to.

Which file:
  * a camera RAW: `DSCF0001.xmp`, the name Lightroom and Camera Raw use and read;
  * everything else (JPEG, HEIF, TIFF, PNG, DNG): `DSCF0001.JPG.xmp`, so that a RAW and its JPEG do not share one. Also
    the second of two RAW files that differ only in their ending.

What is in it: our whole record (`tr:`), rating, label and flag where Lightroom has them (`xmp:Rating`, `xmp:Label`,
`xmpDM:pick` and `good`), and for a camera RAW the settings of Camera Raw that come closest (`crs:`). Everything else in a
file that is there already stays. The settings of Camera Raw stay too when another program made or changed them: the
edits somebody made in Lightroom are not replaced by a program that saves on its own. Only the command 「儲存選取 RAW 的
XMP」 does that.

This module reads and writes the files and keeps what was written (`Ledger`); beside.py is the part of the window."""
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field, replace
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import platform
from secrets import token_hex
import sqlite3
import tempfile
from threading import Lock
from time import monotonic
from xml.etree import ElementTree as ET

from .adobe import (EDITS, MAX_XMP, STATE_NS, UNREADABLE, _description, _gathered, _packet, adobe_look, editable_packet,
                    embedded_settings, is_camera_raw, move_new, read_description, xml_text)
from .edit_state import CatalogMark, EditSettings, _folded, encode_state, file_signature, same_file
from .lr_profile import CRS, RDF, XMP, _crs, ns
from .photo_copies import number_of

XAP, DM = 'http://ns.adobe.com/xap/1.0/', 'http://ns.adobe.com/xmp/1.0/DynamicMedia/'
ET.register_namespace('xmp', XAP)
ET.register_namespace('xmpDM', DM)
STATE, KIND = ns(STATE_NS, 'State'), ns(STATE_NS, 'Kind')
SUM = ns(STATE_NS, 'Adobe')         # what the Camera Raw settings we wrote, and our record, add up to: changed since?
PHOTO = ns(STATE_NS, 'Photo')       # the photo the file was written for (its name)
SAVED = ns(STATE_NS, 'Saved')       # which catalog wrote it, the revisions that has of it (Ledger.identity), and _check
RATING, LABEL, PICK, GOOD = ns(XAP, 'Rating'), ns(XAP, 'Label'), ns(DM, 'pick'), ns(DM, 'good')
RAW_NAME = _crs('RawFileName')      # Adobe's own note of the same
LATE = 2_000_000_000                # the clocks of file systems: a file is later from two seconds on


# ---- what is in a file ----------------------------------------------------------------------------------------------

@dataclass(frozen=True, eq=False)
class Contents:
    """What an .xmp beside a photo says."""
    state: EditSettings | None = None       # our settings; None: it has none of ours
    rating: int | None = None               # None: it says nothing about it
    tag: str | None = None
    flag: int | None = None
    photo: str = ''                         # the name of the photo it was written for, when it says so
    ours: bool = False                      # this program wrote (into) it
    foreign: bool = False                   # it has Camera Raw settings of another program
    saved: tuple = ('', 0, 0)               # by which catalog, and its revisions of settings and mark
    newer: dict = field(default_factory=dict)       # what a newer version put into our settings (edit_state.FEATURES)
    damaged: bool = False
    unread: bool = False                    # it has settings of ours that this version cannot read
    # Its writer knows of rating and label: they are left out where a photo has none. (A file the command of 3.0.1 has made
    # has neither, and says nothing about them. Nor does any file say with a missing flag that there is none: Lightroom
    # knows the flags since 13.2.)
    tells: bool = False

    @property
    def marked(self):
        return (self.rating, self.tag, self.flag) != (None, None, None)

    def mark(self, base=CatalogMark()):
        """`base` with what the file says."""
        return replace(base, **{name: value for name in ('rating', 'tag', 'flag')
                                if (value := getattr(self, name)) is not None})

    def against(self, identity, stored):
        """This file against what the catalog `identity` has (`stored`: its revisions) when that catalog wrote it and nobody
        changed it since: -1 an earlier state of it, 1 a later one (the catalog was put back to an earlier day), else 0.
        The ledger does not know a file that was written in the moment the program was ended."""
        who, *then = self.saved
        if who != identity or not identity:
            return 0
        if all(mine <= now for mine, now in zip(then, stored)):
            return -1
        return 1 if all(mine >= now for mine, now in zip(then, stored)) else 0

    def says(self, state, mark):
        """Whether the file has these settings and this mark already (None: not asked for)."""
        return ((state is None or self.state is not None and state.says_the_same(self.state))
                and (mark is None or self.mark() == mark))


def joined(mine, contents, base, stored, written):
    """The mark of a photo that has one here (`mine`, stored at `stored`) and in its file (written at `written`): rating,
    label and flag each for itself. -> (the mark, 'here' or 'there' for the side of which a value had to give way, or '').

    `base`: what both said when they were last in step. A value that is still that one gives way to the other, also to
    none: the user has taken it away there. Where both were changed the later one counts, and the file's where the time
    of the change there is not known (Lightroom's file says when it was written, not when the stars were given).
    Without `base` (a file nobody here has looked at) nothing on one side is no answer to a value on the other: a flag set in
    3.0 said nothing about the stars in Lightroom's file, and put them back to 0 when its folder was opened."""
    theirs = contents.mark(mine if base is None or not contents.tells else replace(mine, rating=0, tag=''))
    later = (contents.saved[2] or written) > stored
    values, gone = {}, ''
    for name in ('rating', 'tag', 'flag'):
        here, there = getattr(mine, name), getattr(theirs, name)
        was = None if base is None else getattr(base, name)
        if base is None and not (here and there):
            values[name] = here or there
        elif was == there:
            values[name] = here
        elif was == here:
            values[name] = there
        else:
            values[name] = there if later else here
            if here and there and here != there:
                gone = 'here' if later else 'there'
    return CatalogMark(**values), gone


def _marks(desc):
    """Rating, label and flag as Adobe's programs store them. (Bridge writes a rejected photo as the rating -1.)"""
    rating = tag = flag = None
    try:
        number = int(float(desc.get(RATING, 'nan')))
        rating, flag = (0, -1) if number < 0 else (min(number, 5), None)
    except (ValueError, OverflowError):
        pass
    if LABEL in desc.attrib:
        tag = desc.get(LABEL).strip()[:80]
    pick = desc.get(PICK, '').strip()
    if pick in ('-1', '0', '1'):
        flag = int(pick)
    elif desc.get(GOOD, '').strip().lower() in ('true', 'false'):
        flag = 1 if desc.get(GOOD).strip().lower() == 'true' else -1
    return rating, tag, flag


def _develop_sum(desc):
    """The Camera Raw settings of a description as one number, whatever the order and the layout they are written in."""
    def shape(node):
        return node.tag, sorted(node.attrib.items()), (node.text or '').strip(), [shape(child) for child in node]
    prefix = f'{{{CRS}}}'
    whole = (sorted(item for item in desc.attrib.items() if item[0].startswith(prefix)),
             sorted((shape(child) for child in desc if child.tag.startswith(prefix)), key=repr))
    return sha256(repr(whole).encode('utf-8', 'backslashreplace')).hexdigest()[:24]


def _short(*values):
    return sha256(repr(values).encode('utf-8', 'backslashreplace')).hexdigest()[:12]


def _check(desc):
    """Our record, rating, label and flag as one number: whoever changes one of them, an earlier version of this program
    too, leaves the note of who has written the file (SAVED) as it is, which then holds no more."""
    return _short(*(desc.get(name) for name in (STATE, EDITS, RATING, LABEL, PICK, GOOD)))


def _foreign(desc):
    """Whether the Camera Raw settings in it are another program's, or were changed by one."""
    prefix = f'{{{CRS}}}'
    if not (any(name.startswith(prefix) and name != RAW_NAME for name in desc.attrib)
            or any(child.tag.startswith(prefix) for child in desc)):
        return False
    if desc.get(_crs('HasSettings'), '').strip().lower() == 'false':
        return False                        # (Lightroom, of a photo nobody has edited)
    develop, _, record = desc.get(SUM, '').partition('.')
    if develop and record in ('', _short(desc.get(STATE))):
        return develop != _develop_sum(desc)
    # Without the sum, or with the one of another record: up to 3.0.1 only the command wrote these files, with these two
    # versions (over one of ours too, whose sum it leaves in it).
    return not (desc.get(STATE) and (desc.get(_crs('Version')), desc.get(_crs('ProcessVersion'))) == ('15.0', '11.0'))


def read(packet, photo):
    """`packet` (bytes) as Contents."""
    try:
        desc = _gathered(ET.fromstring(packet.strip(b'\x00 \t\r\n')))
    except UNREADABLE:
        return Contents(damaged=True)
    newer, unread = {}, False
    try:
        state = read_description(desc, newer, own=True, source=photo)
    except UNREADABLE:
        state, unread = None, True          # (our record is damaged: what is left of the file still counts)
    rating, tag, flag = _marks(desc)
    basic = f'{{{XAP}}}'
    tells = bool(desc.get(PHOTO)) or any(name.startswith(basic) for name in (*desc.attrib, *(child.tag for child in desc)))
    made_for = desc.get(PHOTO) or desc.get(RAW_NAME) or ''
    foreign = _foreign(desc)
    saved = '', 0, 0
    try:
        who, edits, marks, *check = desc.get(SAVED, '').split(':')
        # (else another program has changed settings of ours, or an earlier version of this one has saved its own)
        if not (foreign and desc.get(STATE)) and check in ([], [_check(desc)]):
            saved = who, int(edits), int(marks)
    except ValueError:
        pass
    return Contents(state, rating, tag, flag, made_for, bool(state is not None or desc.get(PHOTO)), foreign, saved, newer,
                    unread=unread, tells=tells)


# ---- which file -----------------------------------------------------------------------------------------------------

@dataclass(frozen=True, eq=False)
class Opened:
    file: Path
    packet: bytes
    signature: tuple
    contents: Contents


def _anothers(contents, photo):
    """Whether the file was written for the other of two RAW files with one name (A.RAF and A.NEF)."""
    other = Path(contents.photo).name if contents.photo else ''
    return bool(other and other.casefold() != photo.name.casefold()
                and Path(other).stem.casefold() == photo.stem.casefold() and is_camera_raw(other)
                and os.path.exists(photo.with_name(other)))


def _full(photo):
    return photo.with_name(photo.name + '.xmp')


class Names(frozenset):
    """The names of the .xmp files of a folder. On Windows and macOS `a.jpg.xmp` is the file of `A.JPG` as well, and an
    accent written in another way (a folder that came through a cloud drive) is the same name: such a one is asked for."""

    def __new__(cls, names):
        made = super().__new__(cls, names)
        made.folded = {_folded(name) for name in made}
        return made

    def have(self, path):
        return path.name in self or _folded(path.name) in self.folded and os.path.isfile(path)


def _there(photo, names):
    """The files that can be this photo's. `names`: of the .xmp files in its folder; None: they are asked for."""
    exists = os.path.isfile if names is None else names.have
    found = [_full(photo)] if exists(_full(photo)) else []
    if is_camera_raw(photo):
        for ending in ('.xmp', '.XMP'):
            if exists(photo.with_suffix(ending)):
                return [*found, photo.with_suffix(ending)]      # (one of them: some file systems have both names for it)
    return found


def _read_file(file, photo):
    signature = file_signature(file)
    if signature[0] > MAX_XMP:
        raise ValueError('既有 XMP 超出可合併的大小。')
    packet = file.read_bytes()
    return Opened(file, packet, signature, read(packet, photo))


def find(photo, names=None):
    """The file beside `photo` that has its settings, read; None when there is none. Raises OSError."""
    left = None
    for file in _there(photo, names):
        try:
            opened = _read_file(file, photo)
        except FileNotFoundError:
            continue
        if not is_camera_raw(photo):
            return opened
        if file == _full(photo):            # of a RAW: ours only where the short name was taken (darktable uses it too)
            if opened.contents.ours:
                return opened
            left = opened
        elif not _anothers(opened.contents, photo):
            return opened
        else:                               # the short name is taken
            return left
    return None


def new_place(photo):
    """Where the settings of a photo go that has no file yet."""
    if is_camera_raw(photo) and not any(photo.with_suffix(ending).exists() for ending in ('.xmp', '.XMP')):
        return photo.with_suffix('.xmp')
    return _full(photo)


def companions(photo):
    """The files beside a photo that go where it goes (to the trash): its settings, not another photo's."""
    photo = Path(photo)
    found = []
    try:
        for file in _there(photo, None):
            if file == _full(photo):
                if not is_camera_raw(photo) or _read_file(file, photo).contents.ours:
                    found.append(file)
                continue
            twin = any(other.name != photo.name and other.stem.casefold() == photo.stem.casefold() and is_camera_raw(other)
                       for other in photo.parent.iterdir())
            if not twin:
                found.append(file)
    except (OSError, ValueError):
        pass
    return found


# ---- writing --------------------------------------------------------------------------------------------------------

def _keep_prefixes(packet):
    """The names a file gives its namespaces stay (`photoshop:`, `lr:`): ElementTree calls those it does not know ns0,
    ns1 ..., which is the same to a program and unreadable to a person."""
    try:
        known = {**ET._namespace_map}
        for _, (prefix, uri) in ET.iterparse(BytesIO(packet.strip(b'\x00 \t\r\n')), events=('start-ns',)):
            if prefix and uri not in known and prefix not in known.values():
                known[uri] = prefix
                try:
                    ET.register_namespace(prefix, uri)
                except ValueError:          # (a reserved one)
                    pass
    except (ET.ParseError, AttributeError):
        pass


def _tree(packet):
    if not packet:
        root = ET.Element(ns(XMP, 'xmpmeta'))
        ET.SubElement(ET.SubElement(root, ns(RDF, 'RDF')), ns(RDF, 'Description'), {ns(RDF, 'about'): ''})
        return root
    root = ET.fromstring(packet.strip(b'\x00 \t\r\n'))
    if root.tag == ns(RDF, 'RDF'):
        whole = ET.Element(ns(XMP, 'xmpmeta'))
        whole.append(root)
        return whole
    return root


def _drop(root, *names):
    """Take these values out, wherever and however they are written."""
    for desc in root.iter(ns(RDF, 'Description')):
        for name in names:
            desc.attrib.pop(name, None)
            for child in desc.findall(name):
                desc.remove(child)


_looks = []             # the last few tables for Camera Raw: a paste onto a thousand photos makes one


def _look(state, title):
    """adobe.adobe_look, once for photos with the same settings (their looks differ in the name)."""
    key = sha256(encode_state(state)).digest()
    look = next((made for kept, made in _looks if kept == key), None)
    if look is None:
        look = adobe_look(state, title)
        _looks[:] = [(key, look), *_looks[:3]]
    if look.title == title:
        return look
    return replace(look, title=title,
                   uuid=sha256(f'{title}\n{look.fingerprint}'.encode('utf-8', 'backslashreplace')).hexdigest()[:32].upper())


def packet_for(photo, state, mark, old=None, adobe=True, saved=''):
    """The content of the file: `old` with these settings and this mark (None: what it says of it stays). `adobe`:
    also as settings of Camera Raw, in place of those that are there. `saved`: see SAVED."""
    if old:
        _keep_prefixes(old)
    root = _tree(old)
    if state is not None:
        if adobe:
            root = ET.fromstring(editable_packet(state, _look(state, xml_text(photo.stem)), old, path=photo))
            record = _description(root).get(STATE)
        else:
            record = b64encode(encode_state(state, path=photo)).decode('ascii')
        _drop(root, STATE, EDITS, KIND, SUM)
        desc = _description(root)
        desc.set(STATE if adobe else EDITS, record)
        if adobe:
            desc.set(KIND, 'editable')
            desc.set(SUM, f'{_develop_sum(_gathered(root))}.{_short(record)}')
    desc = _description(root)
    if mark is not None:
        had = _gathered(root)
        _drop(root, RATING, LABEL, GOOD, PICK)
        if mark.rating or had.get(RATING) is not None:
            desc.set(RATING, str(mark.rating))
        if xml_text(mark.tag):
            desc.set(LABEL, xml_text(mark.tag))
        if mark.flag or had.get(PICK) is not None:
            desc.set(PICK, str(mark.flag))
        if mark.flag:
            desc.set(GOOD, 'true' if mark.flag > 0 else 'false')
    _drop(root, PHOTO, SAVED)
    desc.set(PHOTO, xml_text(photo.name))
    if saved:
        desc.set(SAVED, f'{saved}:{_check(_gathered(root))}')
    return _packet(root)


def put(file, packet, old=None, like=None):
    """Write `packet` to `file` in one step. `old`: what it had when it was read (None: there was no file); a file that
    has changed since is left alone (ValueError). `like`: a file whose permissions a new one gets."""
    output = tempfile.NamedTemporaryFile(prefix='.tonerelay-', dir=file.parent, delete=False)
    stage = Path(output.name)
    try:                                    # (a full disk left its half-written file until 3.1)
        with output:
            output.write(packet)
            output.flush()
            os.fsync(output.fileno())
        if os.name != 'nt':
            # (A temporary file is for its user alone: on a shared drive nobody else could read the settings.)
            try:
                os.chmod(stage, (os.stat(like if old is None and like is not None else file).st_mode & 0o666) | 0o600)
            except OSError:
                pass
        if old is None:
            move_new(stage, file)
        else:
            if file.read_bytes() != old:
                raise ValueError('XMP 在儲存時已被其他程式更新。請重新讀取後再試。')
            os.replace(stage, file)
    finally:
        stage.unlink(missing_ok=True)


@dataclass(frozen=True, eq=False)
class Record:
    """What is to be written beside a photo."""
    photo: Path
    state: EditSettings | None = None       # None: only the mark
    mark: CatalogMark | None = None         # None: nobody has marked it here
    stored: tuple = (0, 0)                  # when the catalog stored settings and mark (its revisions)
    plain: bool = False                     # as a photo nobody has edited or marked: no reason for a file
    over: tuple | None = None               # the file as it was when it was decided that ours counts
    in_catalog: bool = True
    former: Path | None = None              # where the photo was before it was renamed or moved without its file


@dataclass(frozen=True, eq=False)
class Written:
    photo: Path
    file: Path | None = None                # None: nothing had to be written
    signature: tuple | None = None
    created: bool = False
    differs: Contents | None = None         # not written: the file was changed elsewhere and says something else
    row: 'Row | None' = None                # with it: what the ledger has of the photo
    error: BaseException | None = None
    mark: CatalogMark | None = None         # what the file says of the photo's rating, label and flag now


def _bring(former, photo):
    """The file a photo left behind when it was renamed or moved goes after it, with what other programs have in it. A file
    without a photo would be taken for that of the next photo to get the name."""
    try:
        left = None if os.path.lexists(former) else find(former)
        if left is None or left.contents.damaged or left.file not in companions(former):
            return None
        place = new_place(photo)
        move_new(left.file, place)
        return _read_file(place, photo)
    except (OSError, ValueError):           # (another disk: a new one is written)
        return None


def unseen(photo, opened, mark, stored, ledger, over=None):
    """Whether the file beside a photo was changed since anybody here has looked at it, and what its mark and `mark` are
    together. -> (whether, the ledger's row, `joined`)"""
    if (any(same_file(signature, opened.signature) for signature in (ledger.last(photo), over) if signature is not None)
            or opened.contents.against(ledger.identity, stored) < 0):
        return False, None, mark
    row = ledger.rows([photo]).get(photo)
    mine = CatalogMark() if mark is None else mark
    base = None if row is None else row.base(mine, stored)
    return True, row, joined(mine, opened.contents, base, stored[1], opened.signature[1])[0]


def write(record, ledger, history=None):
    """Write one record beside its photo. The file is not touched when it was changed elsewhere since it was last read
    or written here and says something else (`Written.differs`); that is the user's to decide."""
    photo = record.photo
    if number_of(photo):                    # (nobody asks for it: beside._may_have_file)
        raise ValueError('A virtual copy has no settings file.')
    opened, brought = find(photo), False
    if opened is None and record.former is not None:
        opened = _bring(record.former, photo)
        brought = opened is not None
    contents = opened.contents if opened is not None else None
    if opened is None:
        if record.plain and embedded_settings(photo) is None or not os.path.lexists(photo):     # (or it is gone itself)
            return Written(photo)
        file, old = new_place(photo), None
    else:
        file, old = opened.file, opened.packet
        if contents.damaged:
            raise ValueError(f'「{file.name}」已損壞，無法合併，所以沒有覆寫。請把它移走或刪除，再儲存一次。')
        if not brought and contents.says(record.state, record.mark) and (contents.ours or record.state is None):
            return Written(photo, file, opened.signature, mark=contents.mark())
        new, row, mark = unseen(photo, opened, record.mark, record.stored, ledger, record.over)
        if new and not brought and (
                contents.state is not None and (record.state is None or not record.state.says_the_same(contents.state))
                or mark != (record.mark or CatalogMark())):
            return Written(photo, file, opened.signature, differs=contents, row=row)
    state = record.state
    if state is not None and contents is not None and contents.state is not None and state.says_the_same(contents.state):
        state = None                        # (only the mark is new: the rest stays as it is, byte for byte)
    adobe = is_camera_raw(photo) and file.name != _full(photo).name and not (contents is not None and contents.foreign)
    packet = packet_for(photo, state, record.mark, old, adobe, ':'.join(map(str, (ledger.identity, *record.stored))))
    if contents is not None and contents.state is not None and history is not None and not ledger.wrote(photo):
        try:                                # one version for a session, not one for every slider; and ours alone, a few
            history.add(file, packet_for(photo, contents.state, contents.mark(), adobe=False),     # KB instead of 250
                        opened.signature[1])
        except (OSError, ValueError, sqlite3.Error):
            pass
    if contents is not None and contents.unread and state is not None and history is not None:
        history.add(file, old, opened.signature[1])     # (damaged, or a later version's: as it is, or it is not replaced)
    put(file, packet, old, like=photo)
    signature = file_signature(file)
    ledger.remember(photo, signature)
    mark = record.mark if record.mark is not None else contents.mark() if contents is not None else CatalogMark()
    return Written(photo, file, signature, created=old is None, mark=mark)


# ---- what was written -----------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Row:
    """The file beside a photo as it was when the catalog and it last said the same."""
    file: str               # its name (as `_key` writes it)
    signature: tuple
    stored: tuple           # the revisions of the catalog's settings and mark at that time
    mark: CatalogMark | None = None     # the mark both had then

    def base(self, mine, stored):
        """The mark both sides had when they were last in step (`mine`: the one here now, of the revisions `stored`)."""
        return mine if self.stored[1] == stored[1] else self.mark


def _key(path):
    return str(path).encode('utf-8', 'backslashreplace').decode('utf-8')


class Ledger:
    """Which file belongs to which photo and when the two were in step, in a small database of its own in the data
    folder. It can be lost: every file is read once more then. A damaged one is thrown away."""

    def __init__(self, location):
        self.location = Path(location)
        self._lock = Lock()
        self._identity = ''
        self._seen = {}                 # photo -> signature of its file as read or written in this session
        self._wrote = set()             # the photos whose file was written in this session

    @property
    def identity(self):
        """A name for the catalog this ledger belongs to, on this computer (a data folder that was copied to another one is
        another catalog from then on). Not the computer's own name: the files go to other people."""
        if not self._identity:
            def work(db):
                db.execute('CREATE TABLE IF NOT EXISTS catalog (name TEXT)')
                kept = db.execute('SELECT name FROM catalog').fetchone()
                if kept is None:
                    kept = token_hex(8),
                    db.execute('INSERT INTO catalog VALUES (?)', kept)
                return kept[0]
            name = self._run(work) or token_hex(8)
            self._identity = sha256(f'{name}\n{platform.node()}'.encode('utf-8', 'backslashreplace')).hexdigest()[:12]
        return self._identity

    def last(self, photo):
        """The signature of the file as this program last wrote or read it, or None."""
        if photo in self._seen:
            return self._seen[photo]
        row = self.rows([photo]).get(photo)
        return None if row is None else row.signature

    def wrote(self, photo):
        return photo in self._wrote

    def remember(self, photo, signature, written=True):
        self._seen[photo] = signature
        if written:
            self._wrote.add(photo)

    def _run(self, work):
        for attempt in range(2):
            try:
                self.location.parent.mkdir(parents=True, exist_ok=True)
                with self._lock, closing(sqlite3.connect(self.location, timeout=5.)) as db, db:
                    db.execute('CREATE TABLE IF NOT EXISTS beside (path TEXT PRIMARY KEY, file TEXT, size INTEGER, '
                               'modified INTEGER, edits INTEGER, marks INTEGER)')
                    db.execute('CREATE TABLE IF NOT EXISTS marks (path TEXT PRIMARY KEY, rating INTEGER, tag TEXT, flag INTEGER)')
                    return work(db)
            except sqlite3.OperationalError:            # (locked, or a folder that cannot be written to)
                return None
            except sqlite3.DatabaseError:
                if attempt:
                    return None
                try:
                    self.location.unlink(missing_ok=True)
                except OSError:
                    return None
            except OSError:
                return None

    def rows(self, photos):
        keys = {_key(photo): photo for photo in photos}
        names = tuple(keys)

        def work(db):
            found = {}
            for start in range(0, len(names), 400):
                group = names[start:start + 400]
                for name, file, size, modified, edits, marks, *mark in db.execute(
                        'SELECT path, file, size, modified, edits, marks, rating, tag, flag FROM beside '
                        f'LEFT JOIN marks USING (path) WHERE path IN ({",".join("?" * len(group))})', group):
                    found[keys[name]] = Row(file, (size, modified), (edits, marks), None if None in mark else CatalogMark(*mark))
            return found
        return self._run(work) or {}

    def note(self, rows):
        """`rows`: {photo: Row}, or None for a photo that has no file any more."""
        def work(db):
            db.executemany('INSERT OR REPLACE INTO beside VALUES (?, ?, ?, ?, ?, ?)', [
                (_key(photo), _key(row.file), *row.signature, *row.stored) for photo, row in rows.items() if row is not None])
            db.executemany('DELETE FROM beside WHERE path = ?',
                           [(_key(photo),) for photo, row in rows.items() if row is None])
            db.executemany('DELETE FROM marks WHERE path = ?',
                           [(_key(photo),) for photo, row in rows.items() if row is None or row.mark is None])
            db.executemany('INSERT OR REPLACE INTO marks VALUES (?, ?, ?, ?)', [
                (_key(photo), row.mark.rating, xml_text(row.mark.tag), row.mark.flag)
                for photo, row in rows.items() if row is not None and row.mark is not None])
        if rows:
            self._run(work)


# ---- a folder that is opened ----------------------------------------------------------------------------------------

@dataclass(frozen=True, eq=False)
class Found:
    """A photo whose file and catalog have to be compared."""
    photo: Path
    stored: tuple                           # the catalog's revisions when it was looked at
    row: Row | None = None
    file: Path | None = None                # None: there is no file
    signature: tuple | None = None
    contents: Contents | None = None        # None: the file is as it was, the catalog is not
    record: Record | None = None            # what was to be written when it was found; None: when the folder was opened


def names_in(folder):
    """The names of the .xmp files in a folder. Raises OSError."""
    with os.scandir(folder) as entries:
        return Names(entry.name for entry in entries if entry.name[-4:].lower() == '.xmp')


def _look_at(photo, stored, row, names):
    try:
        there = _there(photo, names)
        if not there:
            return Found(photo, stored, row) if row is not None or stored != (0, 0) else None
        file = next((file for file in there if row is not None and _key(file.name) == row.file), None)
        if file is not None:
            signature = file_signature(file)
            # (To the nanosecond, unlike the photo itself: a rating changed elsewhere leaves the size as it is, and on a
            # card with times of two seconds a quarter of an hour later or earlier is met by chance. Read once more: no harm.)
            if row.signature == signature:
                if row.stored == stored:
                    return None
                if all(now >= then for now, then in zip(stored, row.stored)):
                    return Found(photo, stored, row, file, signature)
        opened = find(photo, names)
        if opened is None:                  # (another photo's)
            return Found(photo, stored, row) if row is not None or stored != (0, 0) else None
        return Found(photo, stored, row, opened.file, opened.signature, opened.contents)
    except Exception:       # noqa: BLE001 - one odd file must not keep those of the whole folder from being read
        return None                         # (looked at again when the photo is opened)


def look(ledger, photos, names=None, until=None):
    """Compare the files beside `photos` ({path: revisions of the catalog, (0, 0) for none}) with the catalog: the ones
    that need anything as Found, and the photos there was no time for (`until`, on the clock of time.monotonic).

    A file that is as it was when it was last written or read here is not opened: of a folder with three thousand
    photos only the names and times are asked for."""
    rows = ledger.rows(photos)
    names = dict(names or {})
    folders = {}
    for photo in photos:
        folders[photo.parent] = folders.get(photo.parent, 0) + 1
    for folder, count in folders.items():
        if folder not in names and count > 8:
            try:
                names[folder] = names_in(folder)
            except OSError:
                names[folder] = None
    found, left = [], list(photos)
    pool = ThreadPoolExecutor(6) if len(left) > 24 else None       # (network drives: many small files at once)
    try:
        while left and (until is None or monotonic() < until):
            group, left = left[:48], left[48:]
            work = [(photo, photos[photo], rows.get(photo), names.get(photo.parent)) for photo in group]
            found += filter(None, pool.map(lambda one: _look_at(*one), work) if pool else (_look_at(*one) for one in work))
    finally:
        if pool:
            pool.shutdown()
    return found, left
