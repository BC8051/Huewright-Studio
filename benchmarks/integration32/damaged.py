"""Damaged and foreign records, settings files and catalogs: nothing may end the program, and nothing of another photo may be lost.

    PYTHONPATH=. python benchmarks/integration32/damaged.py records [3200]    one record in a catalog of good ones: a photo's, a copy's, a snapshot's, a rule's gift
    PYTHONPATH=. python benchmarks/integration32/damaged.py files [3200]      the .xmp beside a photo
    PYTHONPATH=. python benchmarks/integration32/damaged.py catalogs [400]    the bytes of the catalog itself, with a daily copy beside it and without one"""
from collections import Counter
from contextlib import closing
import json
import logging
import os
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import time_ns
import traceback
import zlib

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import random_edits as made                                                                                     # noqa: E402
from tone_relay import adobe, copy_settings, frame_change, sidecar                                              # noqa: E402
from tone_relay.color import Color                                                                              # noqa: E402
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, decode_state, encode_state, file_signature, look_digest    # noqa: E402
from tone_relay.open_rules import Gift, Rule                                                                    # noqa: E402
from tone_relay.photo_copies import path_of                                                                     # noqa: E402
from tone_relay.xmp_history import XmpHistory                                                                   # noqa: E402

ODD = (None, True, False, -1, 0, 1, 2, 3, 99, 2**31, 2**63, 10**400, -10**400, 1e308, -1e308, float('nan'), float('inf'), float('-inf'), '', 'x', 'nan', '1e999',
       '\ud800', '\x00', 'a' * 5000, [], {}, [[]], [{}], {'x': 1}, [1, 2, 3], [None], [[None, None]], [['x', 'y']], [float('nan')] * 4, {'kind': 'brush'}, {'kind': []})


def _places(value, path=()):
    """Every place in a record."""
    yield path
    items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    for name, item in items:
        if not (isinstance(item, str) and len(item) > 400):
            yield from _places(item, (*path, name))
        else:
            yield (*path, name)


def _put(data, path, value, rng):
    at = data
    for name in path[:-1]:
        at = at[name]
    kind = rng.integers(8)
    if kind == 0 and isinstance(at, dict):
        del at[path[-1]]
    elif kind == 1 and isinstance(at, list):
        at.insert(path[-1], value)
    elif kind == 2 and isinstance(at[path[-1]], list):
        at[path[-1]] = at[path[-1]] * 40
    elif kind == 3 and isinstance(at, dict):
        at['unknown'] = value
    elif kind == 4 and isinstance(at[path[-1]], list):
        at[path[-1]] = at[path[-1]][:1]
    else:
        at[path[-1]] = value


def damage(payload, rng):
    """-> (how, a record that is no longer right)"""
    how = rng.integers(10)
    if how == 0:
        at = bytearray(payload)
        for _ in range(rng.integers(1, 4)):
            at[rng.integers(len(at))] ^= 1 << int(rng.integers(8))
        return 'bits', bytes(at)
    if how == 1:
        return 'cut', payload[:rng.integers(len(payload))] + (bytes(rng.integers(0, 60)) if rng.integers(2) else b'')
    if how == 2:
        return 'other', [b'', b'\0' * 200, bytes(rng.bytes(300)), 'text', 5, None, 1.5, zlib.compress(b'[]'), zlib.compress(b'null'), zlib.compress(b'{"version": 1}'),
                         zlib.compress(b'{"version":1,"settings":null}'), zlib.compress(b'{"version":1,"settings":[]}'), zlib.compress(b'{"version":1,"settings":' + b'[' * 200_000),
                         zlib.compress(b'{"version":1,"settings":{}}'), zlib.compress(b'\xff\xfe{'), zlib.compress(b' ' * 13_000_000), payload + b'more'][rng.integers(17)]
    whole = json.loads(zlib.decompress(payload))
    if how == 3:
        whole['version'] = [2, '1', None, 1.5, 99, True, 0][rng.integers(7)]
        return 'version', zlib.compress(json.dumps(whole).encode())
    data = whole['settings']
    if how == 4:
        data['features'] = [{'sky': 2}, {'clouds': 1}, {'lens': 10**30, 'people': 7}, {'x': 'y'}, [], 5, {'sky': True}][rng.integers(7)]
        data['frame'] = [4, 99, '3', None, -1, 2.5, 10**30][rng.integers(7)]
        data['clouds'] = {'height': 3}
        return 'feature', zlib.compress(json.dumps(data and whole).encode())
    places = [path for path in _places(data) if path]
    for _ in range(rng.integers(1, 4)):
        try:
            _put(data, places[rng.integers(len(places))], ODD[rng.integers(len(ODD))], rng)
        except (KeyError, IndexError, TypeError):       # (it is gone by now)
            pass
    return 'value', zlib.compress(json.dumps(whole).encode('utf-8', 'surrogatepass'))


class Report(Counter):
    def __init__(self):
        super().__init__()
        self.first = {}

    def check(self, name, holds, say=''):
        self[name if holds else f'WRONG {name}'] += 1
        if not holds:
            self.first.setdefault(name, say)

    def crash(self, where, how, say=''):
        last = traceback.extract_tb(sys.exc_info()[2])[-1]
        name = f'{where}: {how}: {sys.exc_info()[0].__name__} {Path(last.filename).name}:{last.lineno}'
        self['WRONG ' + name] += 1
        self.first.setdefault(name, f'{str(sys.exc_info()[1])[:150]} {say}')

    def tell(self):
        for name, times in sorted(self.items()):
            print(f'{times:6} {name}', str(self.first.get(name.removeprefix('WRONG '), ''))[:300] if name.startswith('WRONG') else '')
        return any(name.startswith('WRONG') for name in self)


def use(state, path, report, how):
    """What the window does with settings it has read: they have to be ones that can be stored, named and written beside the photo."""
    for what, work in (('stored', lambda: decode_state(encode_state(state, path=path), path=path)), ('named', lambda: look_digest(state, path)), ('groups', lambda: copy_settings.modified(state)),
                       ('placed', lambda: frame_change.placed(state)), ('pasted', lambda: copy_settings.chosen(state, EditSettings(), copy_settings.IDS)),
                       ('beside', lambda: sidecar.packet_for(path, state, CatalogMark(3), adobe=False))):
        try:
            work()
        except Exception:                       # noqa: BLE001
            report.crash(f'read, but not {what}', how)


def records(number=3200, group=80):
    report = Report()
    payloads = [encode_state(made.settings(np.random.default_rng(50_000 + index))) for index in range(60)]
    good = EditSettings(grade=Color(exposure=.7))
    wanted = made.flat(good)
    with TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        for start in range(0, int(number), group):
            store = EditStore(root / f'{start}.sqlite3')
            rng, bad, near = np.random.default_rng(start), {}, []
            for index in range(group):
                ending = ('.jpg', '.CR3', '.orf', '.RAF')[index % 4]
                path, beside = root / f'{start}-{index}{ending}', root / f'{start}-{index}-good{ending}'
                for file in (path, beside):
                    file.write_bytes(file.name.encode() * 9)
                near.append(beside)
                now = file_signature(path)
                store.save_many([(path, now, 5, good), (path_of(path, 1), now, 5, good), (path_of(path, 2), now, 5, good), (beside, file_signature(beside), 5, good)],
                                marks=[(path, now, 5, CatalogMark(4, 'a', 1)), (path_of(path, 1), now, 5, CatalogMark(2))])
                shots = [store.add_snapshot(path, now, name, good).made for name in ('one', 'two')]
                how, payload = damage(payloads[rng.integers(len(payloads))], rng)
                bad[path] = how, payload, ('photo', 'copy', 'snapshot', 'gift')[index % 4 if index % 8 < 4 else 0], shots
            store.save_rules([(None, Rule('r', denoise=20))])
            opened = [path for path, (_, _, where, _) in bad.items() if where == 'gift']
            store.keep_given([store.give(path, file_signature(path), Gift(EditSettings(grade=Color(exposure=index / 100)), ('r',))) for index, path in enumerate(opened)])
            with closing(sqlite3.connect(store.location)) as db, db:
                for path, (_, payload, where, shots) in bad.items():
                    if where == 'photo':
                        db.execute('UPDATE edits SET state = ? WHERE path = ?', (payload, str(path)))
                    elif where == 'copy':
                        db.execute('UPDATE photo_copies SET state = ? WHERE path = ? AND number = 1', (payload, str(path)))
                    elif where == 'snapshot':
                        db.execute('UPDATE photo_snapshots SET state = ? WHERE path = ? AND made = ?', (payload, str(path), shots[0]))
                    else:
                        name, = db.execute('SELECT state FROM opened_photos WHERE path = ?', (str(path),)).fetchone()
                        db.execute('UPDATE opened_states SET state = ? WHERE name = ?', (payload, name))
            again = EditStore(store.location)
            try:
                states, marks = again.read_many([*bad, *near]), again.read_marks([*bad, *near])
            except Exception:                   # noqa: BLE001
                report.crash('the folder', 'read_many')
                continue
            report.check('good photos beside it', all(made.flat(states.get(path)) == wanted for path in near))
            edits = []
            for path, (how, payload, where, shots) in bad.items():
                report[f'{where}: {how}'] += 1
                report.check('rating of the photo', marks.get(path) == CatalogMark(4, 'a', 1), marks.get(path))
                report.check('its other copy', [made.flat(copy.state) == wanted for copy in again.copies[path] if copy.number == 2] == [True])
                report.check('its other snapshot', made.flat(again.snapshot_state(path, shots[1])[0]) == wanted)
                state = states.get(path)
                name = str(path if where == 'photo' else path_of(path, 1))
                if where == 'photo':
                    report.check('unread is said', (state is None) == (name in again.unread) or payload is None, how)
                elif where == 'copy':
                    held = next((copy for copy in again.copies[path] if copy.number == 1), None)
                    report.check('the copy is still there with its rating', held is not None and (name in again.unread or held.mark == CatalogMark(2)), how)
                    state = held.state if held is not None and name not in again.unread else None
                elif where == 'snapshot':
                    try:
                        state = again.snapshot_state(path, shots[0])[0]
                    except Exception:           # noqa: BLE001 - (it says so: `snapshot_state`)
                        state = None
                else:
                    given = again.given.get(path)
                    state = again.states.get(given.name) if given is not None else None
                if state is not None:
                    use(state, path, report, how)
                    report['read'] += 1
                elif where in ('photo', 'copy') and isinstance(payload, bytes):
                    edits.append((path if where == 'photo' else path_of(path, 1), payload))
            # The photos are edited all the same: what could not be read is kept.
            for path, _ in edits:
                again.save_many([(path, file_signature(path), time_ns(), good)])
            with closing(sqlite3.connect(store.location)) as db:
                kept = dict(db.execute('SELECT path, state FROM unread_edits'))
            for path, payload in edits:
                report.check('an unread record is kept when the photo is edited', kept.get(str(path)) == payload, path)
    return report


def files(number=3200):
    report, plain = Report(), EditSettings(grade=Color(exposure=.7))
    foreign = b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:Rating="3"/></rdf:RDF></x:xmpmeta>'
    with TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        (root / 'p').mkdir()
        ledger, history = sidecar.Ledger(root / 'l.sqlite3'), XmpHistory(root / 'h.sqlite3')
        packets = {'.RAF': [], '.jpg': []}
        for index in range(24):
            ending = ('.jpg', '.jpg', '.RAF')[index % 3]
            packets[ending].append(sidecar.packet_for(root / f'a{ending}', made.settings(np.random.default_rng(60_000 + index)), CatalogMark(index % 6, 'x', index % 3 - 1), adobe=ending == '.RAF'))
        for index in range(int(number)):
            rng, ending = np.random.default_rng(index), ('.jpg', '.RAF')[index % 2]
            photo = root / 'p' / f'{index}{ending}'
            photo.write_bytes(b'photo')
            packet = packets[ending][rng.integers(len(packets[ending]))]
            how = ('bits', 'cut', 'record', 'text', 'attribute', 'other')[rng.integers(6)]
            marks = [name for name in (b'tr:State="', b'tr:Edits="') if name in packet]
            if how == 'bits':
                packet = bytearray(packet)
                for _ in range(rng.integers(1, 6)):
                    packet[rng.integers(len(packet))] ^= 1 << int(rng.integers(8))
                packet = bytes(packet)
            elif how == 'cut':
                packet = packet[:rng.integers(len(packet))]
            elif how == 'record':               # (our record in it, damaged in the ways of `records`)
                from base64 import b64decode, b64encode
                start = packet.index(marks[0]) + len(marks[0])
                stop = packet.index(b'"', start)
                payload = damage(b64decode(packet[start:stop]), rng)[1]
                packet = packet[:start] + (b64encode(payload) if isinstance(payload, bytes) else b'!!') + packet[stop:]
            elif how == 'text':
                at = rng.integers(len(packet))
                packet = packet[:at] + rng.choice([b'<', b'&', b'"', b'\0', b'\xff\xfe', b'</rdf:RDF>', b'<!ENTITY a "b">', b'<rdf:li>' * 5000]) + packet[at:]
            elif how == 'attribute':
                packet = foreign.replace(b'Rating="3"', b'Rating="' + rng.choice([b'nan', b'inf', b'-1', b'1e400', b'', b'9', b'x', b'-inf']) + b'" xmp:Label="' + b'L' * int(rng.integers(200)) + b'"')
            else:
                packet = [b'', b' ', b'\0' * 100, b'\xef\xbb\xbf', bytes(rng.bytes(500)), foreign.decode().encode('utf-16'), b'<a/>', foreign[:-20] + b'<b/>'][rng.integers(8)]
            file = sidecar.new_place(photo)
            file.write_bytes(packet)
            report[f'{ending}: {how}'] += 1
            for name, work in (('look', lambda: sidecar.look(ledger, {photo: (0, 0)})), ('command', lambda: adobe.read_photo_settings(photo)), ('find', lambda: sidecar.find(photo))):
                try:
                    found = work()
                except (ValueError, OSError):
                    found = None
                    report.check(f'only {name} by the command may refuse', name == 'command', how)
                except Exception:               # noqa: BLE001
                    found = None
                    report.crash(name, how)
            if found is None:
                continue
            if found.contents.state is not None:
                use(found.contents.state, photo, report, how)
            # Now the photo is edited here: the file is written, or left alone as it is and that is said; nothing half way.
            # (`over`: he was asked, and wants what is here.)
            for over in (None, found.signature):
                try:
                    done = sidecar.write(sidecar.Record(photo, plain, CatalogMark(2, 'y', 1), (7, 7), over=over), ledger, history)
                except ValueError as error:
                    report.check('refused: the file is as it was', file.read_bytes() == packet, str(error))
                    report.check('only a damaged file is refused', found.contents.damaged, str(error))
                    break
                except Exception:               # noqa: BLE001
                    report.crash('write', how)
                    report.check('after an error: the file is as it was', file.read_bytes() == packet)
                    break
                if done.differs is not None:
                    report.check('asked: the file is as it was', file.read_bytes() == packet and over is None)
                    continue
                back = sidecar.find(photo).contents
                report.check('written: it can be read', back.state is not None and back.says(plain, CatalogMark(2, 'y', 1)), how)
                if found.contents.unread:
                    report.check('settings nobody could read are kept', any(packet == history.packet(file, one.saved) for one in history.versions(file)), how)
                elif found.contents.state is not None:
                    report.check('settings that were replaced are kept', bool(history.versions(file)), how)
                break
            report.check('no file of ours is left over', not list(root.glob('p/.tonerelay-*')))
            report.check('the photo itself', photo.read_bytes() == b'photo')
            for left in (photo, file, sidecar._full(photo)):
                left.unlink(missing_ok=True)
    return report


def catalogs(number=400):
    """The file of the catalog, with 60 photos, copies, snapshots and an album in it, is damaged. What stands on other pages must be there again; with a daily copy, all of it."""
    report = Report()
    with TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        whole = root / 'whole'
        whole.mkdir()
        store = EditStore(whole / 'c.sqlite3')
        photos = []
        states = [EditSettings(grade=Color(exposure=index / 20 - 1)) for index in range(60)]
        for index, state in enumerate(states):
            path = root / f'{index}.jpg'
            path.write_bytes(path.name.encode() * (9 + index))
            photos.append(path)
            now = file_signature(path)
            store.save_many([(path, now, 5, state), (path_of(path, 1), now, 5, state)], marks=[(path, now, 5, CatalogMark(index % 5 + 1, 't', 1)), (path_of(path, 1), now, 5, CatalogMark(5))])
            store.add_snapshot(path, now, f's{index}', state)
        album = store.add_album('A')
        store.put_in_album(album.id, [(path, file_signature(path)) for path in photos])
        copy = store.backup()
        good = store.location.read_bytes()
        assert copy is not None
        for index in range(int(number)):
            rng, place = np.random.default_rng(index), root / 'now'
            shutil.rmtree(place, ignore_errors=True)
            place.mkdir()
            with_copy = index % 4 != 3
            if with_copy:
                (place / 'catalog-backups').mkdir()
                shutil.copyfile(copy, place / 'catalog-backups' / copy.name)
            data, how = bytearray(good), ('page', 'bits', 'cut', 'head', 'empty', 'zeros')[rng.integers(6)]
            if how == 'page':
                at = int(rng.integers(1, len(data) // 4096)) * 4096
                data[at:at + 4096] = rng.bytes(4096)
            elif how == 'bits':
                for _ in range(rng.integers(1, 200)):
                    data[rng.integers(100, len(data))] ^= 1 << int(rng.integers(8))
            elif how == 'cut':
                data = data[:rng.integers(1, len(data))]
            elif how == 'head':
                data[:100] = rng.bytes(100)
            elif how == 'empty':
                data = b''
            else:
                at = int(rng.integers(len(data)))
                data[at:at + 20_000] = bytes(len(data[at:at + 20_000]))
            (place / 'c.sqlite3').write_bytes(data)
            report[f'{how}{"" if with_copy else ", no daily copy"}'] += 1
            try:
                again = EditStore(place / 'c.sqlite3')
                read, marks = again.read_many(photos), again.read_marks(photos)
                again.save_many([(photos[0], file_signature(photos[0]), time_ns(), states[5])])
                again.read_many(photos)
                shots = {path: again.snapshots(path) for path in photos}
                places = again.album_photos(again.albums()[0].id)[0] if again.albums() else ()
            except Exception:                   # noqa: BLE001
                report.crash('catalog', how, f'seed {index}')
                continue
            # (what a flipped bit made of a number inside a row nobody can know: counted, not called wrong)
            report.check('no edits of another photo', all(any(made.flat(state) == made.flat(states[photos.index(path)]) for _ in '1') for path, state in read.items()), f'{how} {index}')
            copies = sum(len(found) for found in again.copies.values())
            have = len(read), len(marks), copies, sum(map(len, shots.values())), len(places)
            if with_copy and how in ('page', 'cut', 'head', 'empty'):
                report.check('with a daily copy: everything is there', have == (60, 60, 60, 60, 60), f'{how} {index} {have} recovered {again.recovered is not None}')
            elif with_copy:
                report[f'with a daily copy, {how}: ' + ('everything' if have == (60,) * 5 else 'not everything')] += 1
                if have != (60,) * 5:
                    report.first.setdefault('x', (have, index))
                    print('   ', how, index, have, 'recovered', again.recovered is not None)
            # (Damage on a page nobody has asked for yet is not known yet. All that is there has to be read all the same.)
            try:
                with closing(sqlite3.connect(again.location)) as db:
                    sound = db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            except sqlite3.DatabaseError:
                sound = False
            report[f'{how}: ' + ('sound afterwards' if sound else 'damage not met yet' if again.recovered is None else 'WRONG: not sound after the repair')] += 1
    return report


if __name__ == '__main__':
    logging.disable(logging.CRITICAL)
    work = {'records': records, 'files': files, 'catalogs': catalogs}[sys.argv[1]](*sys.argv[2:3])
    failed = work.tell()
    sys.stdout.flush()
    os._exit(failed)
