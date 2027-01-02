"""What 3.3 added to a record, damaged: the new fields of a mask and the kinds that carry a place, a colour or a thing.

    PYTHONPATH=. python benchmarks/integration33/damaged33.py records [2400]    a record in a catalog of good ones
    PYTHONPATH=. python benchmarks/integration33/damaged33.py files [1200]      the same inside the .xmp beside a photo

`benchmarks/integration32/damaged.py` damages any place of a record; here the damage goes where 3.3 wrote: name, hidden, amount,
whites, blacks, flipped, hue, number, and kind / operand / a component's kind as person@…, colour@…, object@… with nonsense in
them. Nothing may end the program; the photo beside it, the rest of the same photo (every setting outside the masks; the masks
that were not damaged) must be what they were; what was read must be drawn, stored, named, placed and pasted without an error."""
from base64 import b64decode, b64encode
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import zlib

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'integration32'))
import across                                                                                                  # noqa: E402
import damaged as before                                                                                       # noqa: E402
import random_edits as made                                                                                    # noqa: E402
from tone_relay import ai_masks, colour_range, frame_change, mask_numbers, object_select, people_select, sidecar     # noqa: E402
from tone_relay.color import Color, build_cube                                                                 # noqa: E402
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, decode_state, encode_state, feature_levels, file_signature      # noqa: E402
from tone_relay.imaging import Optics, render_color, render_mask_requests                                      # noqa: E402

FIELDS = across.ADDED
KINDS = (
    'person@', 'person@/', 'person@,/whole', 'person@nan,nan/whole', 'person@inf,0.5/whole', 'person@0.5,0.5/', 'person@0.5,0.5/whole+whole', 'person@0.5,0.5/nose',
    'person@1e400,0.5/hair', 'person@-0.1,0.5/hair', 'person@0.5/hair', 'person@0.5,0.5,0.5/hair', 'person@0.5,0.5/' + '+'.join(people_select.PARTS) * 3,
    'person@0.5,0.5/whole\x00', 'person@\ud800,0.5/whole', 'person@0.5,0.5/hair+', 'person@ 0.5 , 0.5 /hair', 'person@0_5,0.5/hair', 'person@٠.٥,0.5/whole', 'PERSON@0.5,0.5/whole',
    'person@0.50000,0.50000/whole', 'person@0.5,0.5/clothes+hair', 'person@1,1/teeth', 'person@0,0/whole',
    'colour@', 'colour@/', 'colour@1,1,1', 'colour@nan,0,0/0.3', 'colour@0,0,0/nan', 'colour@0,0,0/2', 'colour@0,0/0.5', 'colour@0,0,0,0/0.5', 'colour@a,b,c/d', 'colour@0,0,0/0.5/0.5',
    'colour@0.5000,0.5000,0.5000/0.35', 'colour@1,0,0/0', 'colour@1,0,0/1', 'colour@' + '0.1,' * 30,
    'object@', 'object@box:', 'object@box:0,0,1', 'object@box:0.9,0.9,0.1,0.1', 'object@box:nan,0,1,1', 'object@box:0,0,1,1,1', 'object@pts:', 'object@pts:;;', 'object@pts:0.5',
    'object@pts:0.5,0.5;' * 40, 'object@pts:' + ';'.join(f'{i / 5000:.4f},0.5' for i in range(5000)), 'object@pts:0.5,0.5;0.5,0.5', 'object@circle:0.5,0.5', 'object@box:0,0,0,0',
    'object@box:0.1000,0.2000,0.6000,0.7000', 'object@pts:0.2000,0.3000;0.4000,0.5000', 'object@pts:1e-400,0.5', 'object@pts:inf,0.5',
    'subject', 'linear', 'brush', 'nothing', '', None, 5, 1.5, True, [], {}, ['person@0.5,0.5/whole'], {'kind': 'person@0.5,0.5/whole'}, 'a' * 5000, '\x00')
VALUES = (*before.ODD, -0., 1e-320, 2.0000001, -2, 200, '1', '0.5', [1.], {'amount': 1}, 'true', 'False', 0.1 + 0.2, 10 ** 18, -10 ** 18, 9999, 10000, 9999.0, 3.7)


def damage(payload, rng):
    """-> (what was damaged: [(mask, where)], a record with something of 3.3 that is no longer right)"""
    whole = json.loads(zlib.decompress(payload))
    masks = whole['settings'].setdefault('optics', {}).setdefault('masks', [])
    if not masks:
        masks.append({'kind': 'linear', 'start': [.2, .2], 'end': [.8, .8], 'exposure': .5, 'feather': .5, 'inverted': False})
    touched = []
    for _ in range(rng.integers(1, 4)):
        row = int(rng.integers(len(masks)))
        mask, how = masks[row], int(rng.integers(6))
        if not isinstance(mask, dict):
            continue
        if how == 0:
            field = FIELDS[rng.integers(len(FIELDS))]
            mask[field] = VALUES[rng.integers(len(VALUES))]
            touched.append((row, field))
        elif how == 1:
            mask['kind'] = KINDS[rng.integers(len(KINDS))]
            touched.append((row, 'kind'))
        elif how == 2:
            mask['operation'] = ('union', 'intersection', 'subtract')[rng.integers(3)]
            mask['operand'] = KINDS[rng.integers(len(KINDS))]
            touched.append((row, 'operand'))
        elif how == 3:
            parts = mask.get('parts') if isinstance(mask.get('parts'), list) else []
            part = {'kind': KINDS[rng.integers(len(KINDS))], 'mode': ('add', 'subtract', 'intersect', 'x', None)[rng.integers(5)]}
            if rng.integers(2):
                part.update(start=VALUES[rng.integers(len(VALUES))], feather=VALUES[rng.integers(len(VALUES))])
            mask['parts'] = [*parts, part] * int(rng.choice([1, 1, 1, 30]))
            touched.append((row, 'parts'))
        elif how == 4:
            mask['parts'] = [[], None, [None], [[]], {}, 'x', [{}], [{'kind': None}], [{'kind': 'person@0.5,0.5/whole', 'strokes': 5}], 7][rng.integers(10)]
            touched.append((row, 'parts'))
        else:                   # (all of 3.3 at once, and many masks)
            for field in FIELDS:
                mask[field] = VALUES[rng.integers(len(VALUES))]
            whole['settings']['optics']['masks'] = masks = (masks * 9)[:int(rng.choice([len(masks), 13, 40]))]
            touched.append((None, 'all'))
    how = '+'.join(sorted({where for _, where in touched})) or 'nothing'
    return how, touched, zlib.compress(json.dumps(whole).encode('utf-8', 'surrogatepass'))


PICTURE = (np.random.default_rng(1).random((40, 60, 3)) * 65535).astype(np.uint16)


def draw(state):
    """The masks of what was read, drawn on a small picture with made-up selections: numbers that are not finite, or far off, show."""
    optics = Optics(masks=state.optics.masks)
    asked = render_mask_requests(optics)
    mattes = {kind: np.linspace(0, 1, 60 * 40, dtype=np.float32).reshape(40, 60) for mask in asked for kind in (mask.kind,) if kind in ai_masks.AI_MASK_LABELS}
    pixels = render_color(PICTURE, build_cube(None, 1., 1., 0., Color()), optics, use_gpu=False, ai_mattes=mattes)
    assert pixels.shape == PICTURE.shape and np.isfinite(pixels.astype(np.float64)).all()


def use(state, path, report, how):
    before.use(state, path, report, how)
    masks = state.optics.masks
    for what, work in (('drawn', lambda: draw(state)), ('levels', lambda: feature_levels(state)),
                       ('numbered', lambda: mask_numbers.settled(masks[::-1], masks)),
                       ('named', lambda: [ai_masks.AI_MASK_LABELS.get(kind) for mask in masks for kind in (mask.kind, mask.operand, *(part.kind for part in mask.parts))]),
                       ('moved', lambda: frame_change.placed(state)),
                       ('titled', lambda: [people_select.title(mask.kind) for mask in masks])):
        try:
            work()
        except Exception:                       # noqa: BLE001
            report.crash(f'read, but not {what}', how)
    sound = True
    for mask in masks:
        for kind in (mask.kind, *(part.kind for part in mask.parts)):
            sound &= isinstance(kind, str) and (kind in ('linear', 'radial', 'brush') or kind in ai_masks.AI_MASK_LABELS)
        sound &= mask.operand == '' or (isinstance(mask.operand, str) and mask.operand in ai_masks.AI_MASK_LABELS)
        for kind in (mask.kind, mask.operand, *(part.kind for part in mask.parts)):
            for module in (people_select, colour_range, object_select):
                if isinstance(kind, str) and kind.startswith(module.PREFIX):
                    sound &= module.clean(kind) == kind         # (as this version writes it: written again it is the same kind)
        sound &= (isinstance(mask.name, str) and len(mask.name) <= 60 and type(mask.hidden) is bool and type(mask.flipped) is bool and 0 <= mask.amount <= 2
                  and -1 <= mask.whites <= 1 and -1 <= mask.blacks <= 1 and -1.8 <= mask.hue <= 1.8 and type(mask.number) is int and 0 <= mask.number <= 9999)
    report.check('every mask that was read makes sense', sound and len(masks) <= 12, how)


def base(count=60):
    states = []
    for index in range(count):
        rng = np.random.default_rng(70_000 + index)
        state = made.settings(rng)
        state = across.replace(state, optics=across.replace(state.optics, masks=tuple(across.new_mask(rng, mask) for mask in state.optics.masks)))
        states.append(decode_state(encode_state(state)))
    return states


def rest(flat):
    return {name: value for name, value in flat.items() if not name.startswith('.optics.masks') and name != '.optics.denoise_order'}


def mask_flat(state, row):
    return {name: value for name, value in made.flat(state).items() if name.startswith(f'.optics.masks[{row}]')}


def records(number=2400, group=60):
    report = before.Report()
    states = base()
    good = EditSettings(grade=Color(exposure=.7))
    wanted = made.flat(good)
    with TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        for start in range(0, int(number), group):
            store = EditStore(root / f'{start}.sqlite3')
            rng, bad, near = np.random.default_rng(start), {}, []
            for index in range(group):
                path, beside = root / f'{start}-{index}.jpg', root / f'{start}-{index}-good.jpg'
                for file in (path, beside):
                    file.write_bytes(file.name.encode() * 9)
                near.append(beside)
                source = states[rng.integers(len(states))]
                how, touched, payload = damage(encode_state(source, path=path), rng)
                store.save_many([(path, file_signature(path), 5, good), (beside, file_signature(beside), 5, good)], marks=[(path, file_signature(path), 5, CatalogMark(4, 'a', 1))])
                bad[path] = how, touched, payload, source
            with closing(sqlite3.connect(store.location)) as db, db:
                for path, (_, _, payload, _) in bad.items():
                    db.execute('UPDATE edits SET state = ? WHERE path = ?', (payload, str(path)))
            again = EditStore(store.location)
            try:
                read, marks = again.read_many([*bad, *near]), again.read_marks([*bad, *near])
            except Exception:                   # noqa: BLE001
                report.crash('the folder', 'read_many')
                continue
            report.check('good photos beside it', all(made.flat(read.get(path)) == wanted for path in near))
            for path, (how, touched, payload, source) in bad.items():
                report[f'damaged: {how}'] += 1
                report.check('rating of the photo', marks.get(path) == CatalogMark(4, 'a', 1))
                state = read.get(path)
                try:
                    direct = decode_state(payload, path=path)
                except Exception:               # noqa: BLE001 - (the catalog keeps such a record and says that it is not read)
                    direct = None
                    if all(where in (*FIELDS, 'kind', 'operand') for _, where in touched):
                        report.crash('only a value of 3.3 is damaged, and the whole photo is not read', how)
                report.check('the catalog reads what decode_state reads', (state is None) == (direct is None), how)
                if state is None:
                    report.check('a record that is not read is said and kept', str(path) in again.unread, how)
                    report[f'not read: {how}'] += 1
                    continue
                report['read'] += 1
                use(state, path, report, how)
                report.check('the rest of the photo is what it was', rest(made.flat(state)) == rest(made.flat(source)),
                             (how, made.differ(rest(made.flat(state)), rest(made.flat(source)))[:2]))
                rows = {row for row, _ in touched}
                if None not in rows and all(where != 'kind' for _, where in touched) and len(state.optics.masks) == len(source.optics.masks):
                    same = all(mask_flat(state, row) == mask_flat(source, row) for row in range(len(source.optics.masks)) if row not in rows)
                    report.check('the masks that were not damaged are what they were', same, how)
    return report


def files(number=1200):
    report = before.Report()
    states = base(24)
    with TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        (root / 'p').mkdir()
        ledger = sidecar.Ledger(root / 'l.sqlite3')
        for index in range(int(number)):
            rng, ending = np.random.default_rng(index), ('.jpg', '.RAF')[index % 2]
            photo = root / 'p' / f'{index}{ending}'
            photo.write_bytes(b'photo')
            source = states[rng.integers(len(states))]
            packet = sidecar.packet_for(photo, source, CatalogMark(3, 'x', 1), adobe=ending == '.RAF')
            mark = b'tr:State="' if b'tr:State="' in packet else b'tr:Edits="'
            start = packet.index(mark) + len(mark)
            stop = packet.index(b'"', start)
            how, _, payload = damage(b64decode(packet[start:stop]), rng)
            sidecar.new_place(photo).write_bytes(packet[:start] + b64encode(payload) + packet[stop:])
            report[f'{ending}: {how}'] += 1
            for name, work in (('look', lambda: sidecar.look(ledger, {photo: (0, 0)})), ('find', lambda: sidecar.find(photo))):
                try:
                    found = work()
                except Exception:               # noqa: BLE001
                    report.crash(name, how)
                    continue
                if name == 'find' and found is not None and found.contents is not None:
                    contents = found.contents
                    report.check('the rating beside a damaged record', contents.mark() == CatalogMark(3, 'x', 1), contents.mark())
                    if contents.state is not None:
                        report['read'] += 1
                        use(contents.state, photo, report, how)
                        report.check('the rest of the photo is what it was', rest(made.flat(contents.state)) == rest(made.flat(source)), how)
                    else:
                        report[f'not read: {how}'] += 1
    return report


if __name__ == '__main__':
    sys.exit(int({'records': records, 'files': files}[sys.argv[1]](*map(int, sys.argv[2:3])).tell()))
