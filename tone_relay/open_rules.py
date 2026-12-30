"""Rules for photos that are opened for the first time (開檔自動套用規則, 3.2). What a rule is, what a photo gets from the rules, and
the tables in the catalog (no Qt). docs/studio/OPEN-RULES-3.2.md; the window: open_rules_dialog.py.

A photo is opened when its settings are needed for the first time: it is shown alone or side by side, exported, pasted onto. The rules are
asked then, once, and what they gave is kept (`opened_photos`), also when it is nothing: a rule that is changed, switched off or deleted
later changes no photo that was opened before. Without a rule nothing is asked and nothing is kept.

What a photo got is no edit of the user's. `edits` has no record of it, nor has the file beside the photo, until he changes
something; then all of it is stored, as any program that reads the record must show the same.

The rules go from top to bottom, and where two set the same thing the lower one counts: the general ones first, the special ones
under them."""
from dataclasses import asdict, dataclass, fields, replace
from hashlib import blake2b
import json
import logging
from pathlib import Path
import re
from time import time_ns
from typing import NamedTuple

from .followers import Following, _in_groups

TABLES = (('open_rules', 'id INTEGER PRIMARY KEY, place INTEGER, rule TEXT, revision INTEGER, deleted INTEGER'),
          # `state`: '' when the rules gave nothing, else the name of a row of opened_states. (A look with its table takes a
          # quarter of a megabyte; a thousand photos of one rule share it.) `rules`: the names of the rules that did it. `taken`:
          # when the photo was taken, as its file says.
          ('opened_photos', """path TEXT, number INTEGER, made INTEGER, state TEXT, rules TEXT, taken TEXT, size INTEGER, modified INTEGER,
                               revision INTEGER, deleted INTEGER, print TEXT, became TEXT, PRIMARY KEY (path, number, made, print)"""),
          ('opened_states', 'name TEXT PRIMARY KEY, state BLOB'))
ROWS = Following('opened_photos', 'made', 'number, made, state, rules, taken, size, modified, revision')
KINDS = 'any', 'raw', 'other'           # which files: all, camera RAW, all others
LENS_MODES = 'embedded', 'always', 'vignetting', 'off'          # raw_engine.RawOptions.lens_correction
MOST = 50                               # rules
_ADOBE_EDITS = re.compile(rb'HasSettings\s*(?:=\s*["\']|>\s*)True', re.IGNORECASE)
_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Rule:
    """Which photos (what is None or '' does not matter), and what they get (None: is left alone). Numbers in percent, as the sliders
    have them."""
    name: str = ''
    on: bool = True
    kind: str = 'any'
    camera: str = ''
    lens: str = ''
    iso_from: int | None = None
    iso_to: int | None = None
    focal_from: int | None = None
    focal_to: int | None = None
    preset: str | None = None           # FilmPreset.key
    preset_title: str = ''              # (to be named when the preset is gone)
    preset_amount: int = 100
    denoise: int | None = None          # AI 降噪
    ai_raw: int | None = None           # AI RAW 降噪, and the three below: of camera RAW only
    luma_noise: int | None = None
    colour_noise: int | None = None
    lens_correction: str | None = None

    @property
    def gives(self):
        return any(value is not None for value in (self.preset, self.denoise, self.ai_raw, self.luma_noise, self.colour_noise,
                                                   self.lens_correction))

    @property
    def sound(self):
        """It can be used: it sets something, and no range ends before it begins."""
        return self.gives and all(low is None or high is None or low <= high for low, high in (
            (self.iso_from, self.iso_to), (self.focal_from, self.focal_to)))

    def meets(self, facts, raw):
        """`facts`: photo_facts.Facts of the file. What the file does not say meets no condition about it."""
        if self.kind != 'any' and (self.kind == 'raw') != raw:
            return False
        if self.camera and facts.camera != self.camera or self.lens and facts.lens != self.lens:
            return False
        for value, low, high in ((facts.iso, self.iso_from, self.iso_to), (facts.focal, self.focal_from, self.focal_to)):
            if (low is not None or high is not None) and (value is None or low is not None and value < low
                                                          or high is not None and value > high):
                return False
        return True


def rule_text(rule):
    return json.dumps(asdict(rule), ensure_ascii=False, separators=(',', ':'))


def read_rule(text):
    """A stored rule. What a later version put into it is left out; one that makes no sense is switched off."""
    try:
        data, plain = json.loads(text), Rule()
        values = {}
        for item in fields(Rule):
            value, standard = data.get(item.name, getattr(plain, item.name)), getattr(plain, item.name)
            if isinstance(standard, bool):
                value = bool(value)
            elif isinstance(standard, str):
                value = str(value)[:200]
            elif item.name in ('iso_from', 'iso_to', 'focal_from', 'focal_to'):
                value = None if value is None else round(min(max(0, value), 10_000_000))
            elif item.name in ('denoise', 'ai_raw', 'luma_noise', 'colour_noise', 'preset_amount'):
                value = None if value is None else min(max(0, round(value)), 100)
            elif item.name == 'lens_correction':
                value = value if value in LENS_MODES else None
            else:
                value = None if value is None else str(value)[:200]
            values[item.name] = value
        rule = Rule(**values)
        return replace(rule, kind=rule.kind if rule.kind in KINDS else 'any', preset_amount=100 if rule.preset_amount is None
                       else rule.preset_amount, on=rule.on and rule.kind in KINDS and rule.sound)
    except (ValueError, TypeError, AttributeError) as error:
        _LOG.warning('A rule cannot be read: %s', error)
        return Rule(name='?', on=False)


def is_raw(path):
    from .imaging import RAW_EXTS
    return Path(path).suffix.lower() in RAW_EXTS


class Gift(NamedTuple):
    """What a photo gets: its settings (EditSettings, None: nothing), the names of the rules, and the presets that are not there.
    `packed`: (the state's name, the state) as they are stored, when they are known already (`pack`)."""
    state: object
    rules: tuple
    lost: tuple = ()
    packed: tuple = ()


def pack(state):
    """-> (its name, the record), for Gift.packed."""
    from .edit_state import encode_state
    if state is None:
        return '', ''
    payload = encode_state(state)
    return blake2b(payload, digest_size=20).hexdigest(), payload


def fitting(rules, facts, raw):
    """Those of the rules that are for a photo, in their order."""
    return tuple(rule for rule in rules if rule.on and rule.sound and rule.meets(facts, raw))


def outcome(rules, raw, preset_of):
    """What `rules` (`fitting`) give a photo. `preset_of(key)` -> FilmPreset or None."""
    from . import denoise_order, glow2
    from .edit_state import EditSettings
    from .film import Film
    from .imaging import Optics
    given, names, lost = {}, [], []
    for rule in rules:
        gives = {name: getattr(rule, name) for name in ('denoise', *(('ai_raw', 'luma_noise', 'colour_noise', 'lens_correction') if raw else ()))
                 if getattr(rule, name) is not None}
        if rule.preset is not None:
            preset = preset_of(rule.preset)
            if preset is None:
                lost.append(rule.preset_title or rule.preset)
            else:
                gives['film'] = replace(Film.for_preset(preset), amount=rule.preset_amount / 100)
        if gives:
            given.update(gives)
            names.append(rule.name)
    if not given:
        return Gift(None, (), tuple(lost))
    plain = EditSettings()
    film = given.get('film', plain.film)
    # (As the window makes them: the version of glow goes with a film look, that of the selections with the noise reduction.)
    optics = replace(plain.optics, denoise=given.get('denoise', 0) / 100)
    optics = denoise_order.settled(glow2.settled(optics, film, Optics(), plain.film), Optics())
    develop = {field: given[name] / 100 for name, field in (('ai_raw', 'ai_denoise'), ('luma_noise', 'luma_noise'),
                                                            ('colour_noise', 'colour_noise')) if name in given}
    if 'lens_correction' in given:
        develop['lens_correction'] = given['lens_correction']
    return Gift(replace(plain, film=film, optics=optics, raw=replace(plain.raw, **develop)), tuple(names), tuple(lost))


def settings_beside(path):
    """Whether the .xmp beside a photo has develop settings of an Adobe program, also such as this one cannot show: somebody has
    worked on the photo."""
    from .adobe import UNREADABLE, is_camera_raw
    from .sidecar import find
    if not is_camera_raw(path):             # (in all others these settings are inside, and were asked for)
        return False
    try:
        there = find(Path(path))
        packet = there.packet if there is not None else None
    except UNREADABLE:
        return False
    if packet is None:
        return False
    return _ADOBE_EDITS.search(packet.encode('utf-8', 'replace') if isinstance(packet, str) else bytes(packet)) is not None


@dataclass(frozen=True)
class Given:
    """What a photo got when it was opened first, as the catalog has it."""
    signature: tuple
    name: str                   # of the state; '': nothing
    rules: tuple = ()
    taken: str = ''


class RuleStore:
    """Part of edit_state.EditStore. `given`: {path: Given} of the photos read last; `states`: {name: EditSettings}, each read
    once and the same object for all photos that have it."""

    def _start_rules(self):
        self.given, self.states = {}, {'': None}

    def rules(self, wait=5.):
        """[(id, Rule)] in their order."""
        def read(db):
            return db.execute('SELECT id, rule FROM open_rules WHERE deleted = 0 ORDER BY place, id').fetchall()
        return [(key, read_rule(text)) for key, text in self._run(read, wait)] if self.has_prints else []

    def save_rules(self, rules, wait=1.):
        """`rules`: [(id or None for a new one, Rule)], all of them. -> as `rules()`"""
        def save(db):
            now, kept = time_ns(), []
            there = dict(db.execute('SELECT id, rule FROM open_rules WHERE deleted = 0'))
            for place, (key, rule) in enumerate(rules[:MOST]):
                key = now + place if key is None else key
                kept.append(key)
                # (One that was not changed keeps its text: a later version may have written more into it.)
                text = there[key] if key in there and read_rule(there[key]) == rule else rule_text(rule)
                db.execute('INSERT OR REPLACE INTO open_rules VALUES (?, ?, ?, ?, 0)', (key, place, text, now))
            for key in there:
                if key not in kept:
                    db.execute('UPDATE open_rules SET deleted = ?, revision = ? WHERE id = ?', (now, now, key))
        self._run(save, wait)
        return self.rules(wait)

    def _read_given(self, db, keys):
        """Of the photos that are read (`keys`: name -> path)."""
        for path in keys.values():
            self.given.pop(path, None)
        if db.execute('SELECT 1 FROM opened_photos LIMIT 1').fetchone() is None:
            return
        found = {}
        for places, group in _in_groups(keys):          # (the first time counts, should a photo have been opened at two paths)
            for name, size, modified, state, rules, taken in db.execute(
                    f"""SELECT path, size, modified, state, rules, taken FROM opened_photos WHERE {ROWS.here} AND number = 0
                        AND path IN ({places}) ORDER BY made DESC""", group):
                found[keys[name]] = Given((size, modified), state, tuple(filter(None, (rules or '').split('\n'))), taken or '')
        self._read_states(db, {given.name for given in found.values()})
        self.given.update((path, given) for path, given in found.items() if given.name in self.states)

    def _read_states(self, db, names):
        from .edit_state import decode_state
        for places, group in _in_groups(names - self.states.keys()):
            for name, payload in db.execute(f'SELECT name, state FROM opened_states WHERE name IN ({places})', group).fetchall():
                try:
                    self.states[name] = decode_state(payload)
                except Exception as error:      # noqa: BLE001 - one nobody can read: the photo is asked about anew
                    _LOG.warning('What the rules gave a photo cannot be read: %s', error)

    def state_named(self, name, wait=1.):
        if name not in self.states:
            self._run(lambda db: self._read_states(db, {name}), wait)
        return self.states.get(name)

    def give(self, path, signature, gift, taken=''):
        """Note what a photo got. -> the row to be kept (`keep_given`). The settings are the ones a later reading gives."""
        from .edit_state import decode_state
        name, payload = gift.packed or pack(gift.state)
        if name not in self.states:
            self.states[name] = decode_state(payload)
        self.given[path] = Given(tuple(signature), name, gift.rules, taken or '')
        return path, tuple(signature), name, payload, '\n'.join(gift.rules), taken or ''

    def keep_given(self, rows):
        from . import photo_prints          # (that module is built on this one)

        def keep(db):
            now = time_ns()
            names = {self._version(path)[0] for path, *_ in rows}
            for name in names - photo_prints.kept(db, names).keys():
                photo_prints.drop(db, name)             # (of a photo that had this name: void as it is)
            for path, signature, name, payload, rules, taken in rows:
                file, _ = self._version(path)
                if name:
                    db.execute('INSERT OR IGNORE INTO opened_states VALUES (?, ?)', (name, payload))
                db.execute(f'UPDATE opened_photos SET deleted = ? WHERE path = ? AND number = 0 AND {ROWS.here}', (now, file))
                db.execute("INSERT OR REPLACE INTO opened_photos VALUES (?, 0, ?, ?, ?, ?, ?, ?, ?, 0, '', '')",
                           (file, now, name, rules, taken, *signature, now))
        self._run(keep)

    def forget_given(self, paths, wait=1.):
        """These photos are asked about anew when they are opened next: the user wants it."""
        def forget(db):
            now = time_ns()
            db.executemany(f'UPDATE opened_photos SET deleted = ?, revision = ? WHERE path = ? AND number = 0 AND {ROWS.here}',
                           [(now, now, self._version(path)[0]) for path in paths])
        self._run(forget, wait)
        for path in paths:
            self.given.pop(path, None)
