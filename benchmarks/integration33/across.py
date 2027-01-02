"""Records across 3.2.0 and 3.3, both ways. Nothing is drawn here (old32.py and one33.py draw).

    PYTHONPATH=. python benchmarks/integration33/across.py old <tree of 3.2.0> [how many=300]
    PYTHONPATH=. python benchmarks/integration33/across.py new <tree of 3.2.0> [how many=300]

old: random settings of every room made and stored by 3.2.0 (its `benchmarks/integration32/random_edits.py`), for a photo of
     every kind of file, as a record and as both kinds of `.xmp`: this tree reads them and writes them again. Bytes equal?
new: random settings with what 3.3 added to a mask (name, hidden, 總量, 白色, 黑色, 色相, turned round as a whole, a number,
     a person, a colour or an object as the mask, a component or the old operand), stored by this tree as record, catalog and
     `.xmp`, read by 3.2.0: does it read them, is everything else what it was, is the photo noted as edited by a newer version,
     and what is gone once 3.2.0 has written the record again."""
from base64 import b64decode, b64encode
from collections import Counter
from dataclasses import replace
import json
import re
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time_ns

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'integration32'))
import random_edits as made                                                                                   # noqa: E402
from tone_relay import colour_range, denoise_order, object_select, people_select, sidecar                                    # noqa: E402
from tone_relay.edit_state import CatalogMark, EditStore, decode_state, encode_state, file_signature          # noqa: E402
from tone_relay.imaging import MaskPart                                                                        # noqa: E402

NAMES = '.jpg', '.RAF', '.CR3', '.ORF', '.dng', '.ARW', '.tif', '.HIF'
ADDED = 'name', 'hidden', 'amount', 'whites', 'blacks', 'flipped', 'hue', 'number'

OLD = '''
import json, sys
from base64 import b64encode
from pathlib import Path
import numpy as np
sys.path.insert(0, 'benchmarks/integration32')
import random_edits as made
from tone_relay import sidecar
from tone_relay.edit_state import CatalogMark, decode_state, encode_state
text = lambda data: b64encode(data if isinstance(data, bytes) else data.encode()).decode()
count, names = int(sys.argv[1]), sys.argv[2:]
out = []
for index in range(count):
    path = Path('/nowhere') / f'{index:04}{names[index % len(names)]}'
    state = decode_state(encode_state(made.settings(np.random.default_rng(20_000 + index)), path=path), path=path)
    mark = CatalogMark(index % 6, f'標 {index}', index % 3 - 1)
    out.append([path.name, text(encode_state(state, path=path)), text(sidecar.packet_for(path, state, mark, adobe=True)), text(sidecar.packet_for(path, state, mark, adobe=False))])
print(json.dumps(out))
'''

NEW = '''
import json, sys
from base64 import b64decode, b64encode
from pathlib import Path
sys.path.insert(0, 'benchmarks/integration32')
import random_edits as made
from tone_relay import sidecar
from tone_relay.edit_state import EditStore, decode_state, encode_state
asked = json.loads(sys.stdin.read())
out = []
store = EditStore(Path(asked['catalog']))
paths = [Path(item[0]) for item in asked['records']]
read = store.read_many(paths)
for path, record, packet in asked['records']:
    path, notes, one = Path(path), {}, {}
    try:
        state = decode_state(b64decode(record), notes, path=path)
        one.update(notes=notes, flat=made.flat(state), masks=[[m.kind, m.operation, m.operand, [p.kind for p in m.parts]] for m in state.optics.masks],
                   again=b64encode(encode_state(state, path=path)).decode())
        kept = read.get(path)
        one['catalog'] = kept is not None and made.flat(kept) == one['flat']
        one['catalog newer'] = store.newer.get(path)
        contents = sidecar.read(b64decode(packet), path)
        one['xmp'] = contents.state is not None and made.flat(contents.state) == one['flat']
        one['xmp newer'] = contents.newer if isinstance(contents.newer, (dict, bool, type(None))) else str(contents.newer)
    except Exception as error:
        import traceback
        one['error'] = traceback.format_exc()[-1500:]
    out.append(one)
print(json.dumps(out, default=str))
'''


def ask(tree, script, *arguments, text=''):
    answer = subprocess.run([sys.executable, '-B', '-c', script, *map(str, arguments)], cwd=tree, input=text, capture_output=True, text=True,
                            env={'PYTHONPATH': str(tree), 'PATH': '', 'PYTHONUTF8': '1', 'QT_QPA_PLATFORM': 'offscreen'})
    assert answer.returncode == 0, answer.stderr[-3000:]
    return json.loads(answer.stdout)


def old(tree, number=300):
    count = Counter()
    first = {}

    def true(where, holds, say=''):
        count[where] += 1
        if not holds:
            count['WRONG ' + where] += 1
            first.setdefault(where, say)
    for name, record, xmp, edits in ask(tree, OLD, number, *NAMES):
        path, record, kind = Path('/nowhere') / name, b64decode(record), Path(name).suffix.lower()
        notes = {}
        state = decode_state(record, notes, path=path)
        true(f'record written again {kind}', encode_state(state, path=path) == record, name)
        true('nothing newer', not notes, notes)
        true('no mask has anything of 3.3', all(getattr(mask, field) == getattr(type(mask)('linear', (0, 0), (1, 1)), field) for mask in state.optics.masks for field in ADDED), name)
        for what, packet, adobe in (('xmp', xmp, True), ('xmp edits', edits, False)):
            packet = b64decode(packet)
            contents = sidecar.read(packet, path)
            again = sidecar.packet_for(path, contents.state, contents.mark(), adobe=adobe)
            again = again if isinstance(again, bytes) else again.encode()
            true(f'{what} written again {kind}', again == packet, name)
            over = sidecar.packet_for(path, contents.state, contents.mark(), old=packet, adobe=adobe)
            true(f'{what} written over itself {kind}', (over if isinstance(over, bytes) else over.encode()) == packet, name)
            true(f'{what} says the record', encode_state(contents.state, path=path) == record and not contents.newer, name)
    return report(count, first)


def new_kind(rng, fixed=False):
    place = lambda: tuple(float(v) for v in rng.random(2))     # noqa: E731
    which = int(rng.integers(4))
    if which == 0:
        parts = [part for part in people_select.PARTS if rng.random() < .3]
        return people_select.kind_of(place(), parts or ('whole',))
    if which == 1:
        return colour_range.kind_of(rng.random(3), float(rng.random()))
    if which == 2:
        return object_select.box_kind(place(), place())
    return object_select.stroke_kind([place() for _ in range(int(rng.integers(1, 14)))])


def new_mask(rng, mask):
    """A mask of 3.2 with what 3.3 added, each with some chance."""
    values = {}
    if rng.random() < .4:
        values['name'] = made._one(rng, ('天空', 'Sky "1"', '遮罩 7', 'a' * 60, '<&>', ' '))
    if rng.random() < .3:
        values['hidden'] = True
    if rng.random() < .4:
        values['amount'] = made._u(rng, 0, 2)
    for field, low, high in (('whites', -1, 1), ('blacks', -1, 1), ('hue', -1.8, 1.8)):
        if rng.random() < .3:
            values[field] = made._u(rng, low, high)
    if rng.random() < .25:
        values['flipped'] = True
    if rng.random() < .3:
        values['number'] = int(rng.integers(1, 40))
    if rng.random() < .35:
        values.update(kind=new_kind(rng), strokes=())
    if rng.random() < .3:
        parts = list(mask.parts)[:3] + [MaskPart(new_kind(rng), made._one(rng, ('add', 'subtract', 'intersect')), feather=made._u(rng))]
        values['parts'] = tuple(parts[i] for i in rng.permutation(len(parts)))
    if mask.operation != 'none' and rng.random() < .3:
        values['operand'] = new_kind(rng)
    return replace(mask, **values)


def is_new(kind):
    return people_select.is_kind(kind) or colour_range.is_kind(kind) or object_select.is_kind(kind)


def as_32_should(state):
    """The settings as 3.2.0 is expected to read them: masks and components of the new kinds are left out, such an operand is
    empty, and what 3.3 added to a mask is not there."""
    masks = []
    for mask in state.optics.masks:
        if is_new(mask.kind):
            continue
        plain = type(mask)('linear', (0, 0), (1, 1))
        masks.append(replace(mask, parts=tuple(part for part in mask.parts if not is_new(part.kind)), operand='' if is_new(mask.operand) else mask.operand,
                             **{field: getattr(plain, field) for field in ADDED}))
    optics = replace(state.optics, masks=tuple(masks))
    # (denoise_order.py, rule 1: without anything left that needs a selection the order of the noise reduction is the first again)
    return replace(state, optics=optics if denoise_order.mixes(optics) else replace(optics, denoise_order=1))


def without_added(flat):
    return {name: value for name, value in flat.items() if not re.fullmatch(r'\.optics\.masks\[\d+\]\.(' + '|'.join(ADDED) + ')', name)}


def new(tree, number=300):
    count, first, lost = Counter(), {}, Counter()

    def true(where, holds, say=''):
        count[where] += 1
        if not holds:
            count['WRONG ' + where] += 1
            first.setdefault(where, say)
    with TemporaryDirectory() as folder:
        folder = Path(folder).resolve()
        store = EditStore(folder / 'data' / 'c.sqlite3')
        states, asked = [], []
        for index in range(int(number)):
            rng = np.random.default_rng(30_000 + index)
            state = made.settings(rng)
            masks = tuple(new_mask(rng, mask) for mask in state.optics.masks)
            path = folder / f'{index:04}{NAMES[index % len(NAMES)]}'
            path.write_bytes(path.name.encode() * 20)
            state = decode_state(encode_state(replace(state, optics=replace(state.optics, masks=masks)), path=path), path=path)
            true('3.3 reads what it wrote', made.flat(decode_state(encode_state(state, path=path), path=path)) == made.flat(state))
            at = time_ns()
            store.save_many([(path, file_signature(path), at, state)], marks=[(path, file_signature(path), at, CatalogMark(3, '標', 1))])
            packet = sidecar.packet_for(path, state, CatalogMark(3, '標', 1), adobe=index % 2 == 0)
            states.append((path, state))
            asked.append([str(path), b64encode(encode_state(state, path=path)).decode(), b64encode(packet if isinstance(packet, bytes) else packet.encode()).decode()])
        del store
        answers = ask(tree, NEW, text=json.dumps({'catalog': str(folder / 'data' / 'c.sqlite3'), 'records': asked}))
    for (path, state), answer in zip(states, answers):
        if 'error' in answer:
            true('3.2.0 reads the record', False, answer['error'])
            continue
        true('3.2.0 reads the record', True)
        masks = state.optics.masks
        drawn = any((mask.hidden or mask.flipped or mask.amount != 1. or mask.whites or mask.blacks or mask.hue) for mask in masks)
        kinds = any(is_new(kind) for mask in masks for kind in (mask.kind, mask.operand, *(part.kind for part in mask.parts)))
        only_words = not drawn and not kinds and any(mask.name or mask.number for mask in masks)
        count['records with something of 3.3 that is drawn'] += drawn or kinds
        count['records with a name or a number only'] += only_words
        if drawn or kinds:
            true('3.2.0 notes a newer edit (record, catalog, xmp)', answer['notes'].get('masks') == 4 and (answer['catalog newer'] or {}).get('masks') == 4 and bool(answer['xmp newer']),
                 (answer['notes'], answer['catalog newer'], answer['xmp newer']))
        else:
            true('3.2.0 notes nothing for a record that draws the same', not answer['notes'] and not answer['catalog newer'] and not answer['xmp newer'], answer['notes'])
        wanted = made.flat(as_32_should(state))
        theirs = {name: tuple(value) if isinstance(value, list) else value for name, value in answer['flat'].items()}
        other = [(name, a, b) for name, a, b in made.differ(without_added(wanted), theirs)
                 if not (isinstance(a, tuple) and isinstance(b, tuple) and json.loads(json.dumps(a)) == json.loads(json.dumps(b)))]
        true('3.2.0 has every other setting as it was', not other, other[:3])
        true('3.2.0 reads the same from the catalog and the .xmp', answer['catalog'] and answer['xmp'], (answer['catalog'], answer['xmp']))
        # what is gone when 3.2.0 has saved the photo
        back = decode_state(b64decode(answer['again']), path=path)
        true('written by 3.2.0, read here: what 3.2.0 had', made.flat(back) == wanted, made.differ(made.flat(back), wanted)[:3])
        for mask in masks:
            lost['masks'] += 1
            if is_new(mask.kind):
                lost['mask of a person, colour or object: gone with its adjustments'] += 1
                continue
            lost['component of a new kind: gone'] += sum(is_new(part.kind) for part in mask.parts)
            lost['operand of a new kind: empty, the mask selects more or less than it did'] += is_new(mask.operand)
            for field in ADDED:
                plain = getattr(type(mask)('linear', (0, 0), (1, 1)), field)
                lost[f'{field}: back to {plain!r}'] += getattr(mask, field) != plain
    print('what a save by 3.2.0 loses, of', lost.pop('masks'), 'masks:')
    for name, times in sorted(lost.items()):
        print(f'{times:6} {name}')
    return report(count, first)


def report(count, first):
    for name, times in sorted(count.items()):
        print(f'{times:6} {name}', first.get(name.removeprefix('WRONG '), '') if name.startswith('WRONG') else '')
    return sum(times for name, times in count.items() if name.startswith('WRONG'))


def stores(number=240):
    """`benchmarks/integration32/round_trips.py` with the masks of 3.3 in its settings: record, catalog, virtual copy,
    snapshots, both .xmp, the command 讀取 XMP, settings pasted by groups."""
    import round_trips
    plain = made.settings

    def settings(rng):
        state = plain(rng)
        return replace(state, optics=replace(state.optics, masks=tuple(new_mask(rng, mask) for mask in state.optics.masks)))
    made.settings = settings
    return round_trips.main(number)


if __name__ == '__main__':
    if sys.argv[1] == 'stores':
        sys.exit(bool(stores(*map(int, sys.argv[2:3]))))
    sys.exit(bool({'old': old, 'new': new}[sys.argv[1]](Path(sys.argv[2]).resolve(), *map(int, sys.argv[3:4]))))

