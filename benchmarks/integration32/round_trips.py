"""Random settings of every room through everything that keeps settings, for each kind of file. Nothing may be lost, none may become another photo's.

    PYTHONPATH=. python benchmarks/integration32/round_trips.py [how many=420] [tree of v3.1.0]

record, catalog, virtual copy, snapshot (of the photo and of the copy), .xmp of a camera RAW (`tr:State`) and of any other photo (`tr:Edits`), the same
read by the command 「讀取 XMP」, settings pasted by groups. With a tree of 3.1.0: the records of settings that version has must be its own, byte for byte."""
from collections import Counter
from dataclasses import fields, replace
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time_ns

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import random_edits as made                                                                                    # noqa: E402
from tone_relay import colour_mist, adobe, copy_settings, sidecar                                                           # noqa: E402
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, decode_state, encode_state, file_signature     # noqa: E402
from tone_relay.photo_copies import path_of                                                                    # noqa: E402
from tone_relay.retouch import EYE_LOOK                                                                        # noqa: E402
from tone_relay.same_scene import decode_digest                                                                # noqa: E402

NAMES = '.jpg', '.RAF', '.CR3', '.ORF', '.ori', '.dng', '.ARW'
EARLIER = '''
import json, sys
from base64 import b64decode, b64encode
from tone_relay.edit_state import decode_state, encode_state
print(json.dumps([b64encode(encode_state(decode_state(b64decode(line)))).decode() for line in sys.stdin]))
'''


def old(state):
    """The settings without what came after 3.1.0."""
    mine = state.portrait
    return replace(
        state, portrait=replace(mine, people=(), face_form=0., **EYE_LOOK, shape=replace(mine.shape, people=()), v2=replace(mine.v2, people=())),
        optics=replace(state.optics, sky=type(state.optics.sky)(), scene_effects=type(state.optics.scene_effects)(), denoise_order=1, diffusion_ring=0.,
                       diffusion_mode='black_mist' if state.optics.diffusion_mode in colour_mist.MODES else state.optics.diffusion_mode),
        raw=replace(state.raw, lens_profile='', lens_numbers='', vignetting=0., vignetting_midpoint=50., camera_colours=''),
        match_regions=tuple(part for part in state.match_regions if part[0] != '@'))


class Count(Counter):
    first = {}

    def same(self, where, wanted, found):
        self[where] += 1
        for name, one, other in made.differ(wanted, found):
            name = f'{where}: {re.sub(r"[0-9]+", "", name)}'
            self['WRONG ' + name] += 1
            self.first.setdefault(name, (one, other))

    def true(self, where, holds, say=''):
        self[where] += 1
        if not holds:
            self['WRONG ' + where] += 1
            self.first.setdefault(where, say)


def stores(folder, states, count):
    """Every state for a photo of every kind, for its copy another one; read again by new sessions."""
    store, ledger = EditStore(folder / 'data' / 'c.sqlite3'), sidecar.Ledger(folder / 'data' / 'l.sqlite3')
    kept = {}
    for number, state in enumerate(states):
        ending = NAMES[number % len(NAMES)]
        path = folder / f'{number:04}{ending}'
        path.write_bytes(path.name.encode() * 20)
        copy, now, mark = path_of(path, 1), file_signature(path), CatalogMark(number % 6, f'標 {number}', number % 3 - 1)
        other = states[(number * 7 + 1) % len(states)]
        at = time_ns()
        store.save_many([(path, now, at, state), (copy, now, at, other)], marks=[(path, now, at, mark), (copy, now, at, CatalogMark(5 - number % 6, 'c', 1))])
        shots = [store.add_snapshot(where, now, f'快照 {number}', which).made for where, which in ((path, other), (copy, state))]
        done = sidecar.write(sidecar.Record(path, state, mark, (at, at)), ledger)
        kept[path] = state, other, mark, shots, done.file
    again = EditStore(store.location)
    read, marks = again.read_many(list(kept)), again.read_marks(list(kept))
    for number, (path, (state, other, mark, shots, file)) in enumerate(kept.items()):
        mine, theirs, kind = made.flat(state), made.flat(other), path.suffix.lower()
        count.same(f'catalog {kind}', mine, made.flat(read[path]))
        copy, = again.copies[path]
        count.same(f'copy {kind}', theirs, made.flat(copy.state))
        count.true('marks', marks[path] == mark and copy.mark.rating == 5 - number % 6)
        for where, shot, wanted in ((path, shots[0], theirs), (path_of(path, 1), shots[1], mine)):
            found, newer = again.snapshot_state(where, shot)
            count.same(f'snapshot {kind}', wanted, made.flat(found))
            count.true('snapshot not called newer', not newer)
        contents = sidecar.find(path).contents
        # (which of the two records it is: the settings of Camera Raw stand beside `tr:State` only)
        count.true(f'xmp file {kind}', (file.name == path.stem + '.xmp') == (kind in ('.raf', '.cr3', '.orf', '.arw')) and (b'camera-raw' in file.read_bytes()) == (file.stem == path.stem), file.name)
        count.same(f'xmp {kind}', mine, made.flat(contents.state))
        count.true('xmp marks', contents.mark() == mark and not contents.newer and not contents.foreign and contents.says(state, mark), contents.mark())
        count.same(f'xmp by the command {kind}', mine, made.flat(adobe.read_photo_settings(path)))
        # what came back is stored once more: nothing changes any more
        payload = encode_state(read[path], path=path)
        count.true(f'stored again {kind}', encode_state(decode_state(payload, path=path), path=path) == payload)
    count.true('nothing unread, newer or changed', not (again.unread or again.newer or again.changed), (again.unread, again.newer, again.changed))


def pasted(states, count, rng):
    """`chosen` with a random choice of groups: those settings are the source's, all others stay, and what the photo has then is stored as it is."""
    # (settled by rules of their own: which version, which list, whose person)
    ruled = re.compile(r'\.(glow_model|denoise_order|lens_known|lens_settled|lens_kept|lens_correction|lens_profile|lens_numbers|method|match_regions.*|people.*|gaps.*|seed|camera_colours)$|\.people|\.gaps|\.match_regions')
    for number, source in enumerate(states):
        target = states[(number * 5 + 3) % len(states)]
        groups = [name for name in copy_settings.IDS if rng.random() < .4]
        state = replace(target, **copy_settings.chosen(source, target, groups))
        mine, was, brought = made.flat(state), made.flat(target), made.flat(source)
        taken = {f'.{part}.{name}' for part, _, table in copy_settings.PARTS for group in groups for name in table.get(group, ())}
        taken |= {f'.{name}' for group in groups for name in copy_settings.WHOLE.get(group, ())}
        for name in was.keys() | brought.keys() | mine.keys():
            if not ruled.search(name):
                here = any(name == one or name.startswith((one + '.', one + '[', one + '#')) for one in taken)
                wanted = (brought if here else was).get(name)
                if wanted != mine.get(name):
                    count.true(f'pasted {re.sub("[0-9]+", "", name)}', False, (wanted, mine.get(name), groups))
        count['pasted'] += 1
        count.same('pasted and stored', mine, made.flat(decode_state(encode_state(state))))
        for people in (state.portrait.people, state.portrait.shape.people, state.portrait.v2.people):
            count.true('no person of another photo', {place for place, _ in people} <= set(copy_settings.one_person.places(target.portrait)))


def earlier(tree, states, count):
    from base64 import b64decode, b64encode
    records = [encode_state(old(state)) for state in states] + [encode_state(EditSettings())]
    answer = subprocess.run([sys.executable, '-c', EARLIER], cwd=tree, input='\n'.join(b64encode(record).decode() for record in records), capture_output=True, text=True,
                            env={'PYTHONPATH': str(tree), 'PATH': '', 'PYTHONUTF8': '1'})
    assert answer.returncode == 0, answer.stderr[-3000:]
    for number, (record, text) in enumerate(zip(records, json.loads(answer.stdout))):
        theirs = b64decode(text)
        for ending in NAMES:
            path = Path(f'/nowhere/a{ending}')
            state = decode_state(theirs, path=path)
            again = encode_state(state, path=path)
            if ending.lower() in ('.cr3', '.orf', '.ori'):          # (marked as read by 3.2: `frame` alone may differ, or the lens kept off)
                a, b = (json.loads(__import__('zlib').decompress(one))['settings'] for one in (theirs, again))
                kept = b.pop('lens_kept', False) and not a.pop('lens_kept', False)
                count.true('3.1.0 record of a CR3/ORF: frame', (a.pop('frame'), b.pop('frame')) == (2, 3))
                if kept:
                    a['raw'].pop('lens_correction'), b['raw'].pop('lens_correction')
                    (a.get('match_p1') or {}).pop('decode', 0), (b.get('match_p1') or {}).pop('decode', 0)
                count.true('3.1.0 record of a CR3/ORF: the rest', a == b, [(name, a.get(name), b.get(name)) for name in a if a.get(name) != b.get(name)][:2])
            else:
                count.true('3.1.0 record written again byte for byte', again == theirs, number)
        count.true('its settings encoded here', encode_state(decode_state(record)) == theirs, number)


def main(number=420, tree=None):
    count, rng = Count(), np.random.default_rng(1)
    states = [made.settings(np.random.default_rng(10_000 + index)) for index in range(int(number))]
    print('never set by the generator:', made.untouched(states))
    for index, state in enumerate(states):
        back = decode_state(encode_state(state))
        if state.match_p1 is not None:          # (the digest is written as it is of the settings once they were read)
            count.true('a same-scene match holds', back.match_p1['decode'] == decode_digest(back.raw, back.negative))
            states[index] = replace(state, match_p1=back.match_p1)
        count.same('record', made.flat(states[index]), made.flat(back))
        plain = EditSettings()
        count.true('says the same', back.says_the_same(state) and not back.says_the_same(plain))
    with TemporaryDirectory() as folder:
        stores(Path(folder).resolve(), states, count)
    pasted(states, count, rng)
    if tree:
        earlier(Path(tree).resolve(), states, count)
    for name, times in sorted(count.items()):
        print(f'{times:6} {name}', count.first.get(name.removeprefix('WRONG '), '') if name.startswith('WRONG') else '')
    return sum(times for name, times in count.items() if name.startswith('WRONG'))


if __name__ == '__main__':
    assert len(fields(EditSettings)) == 19, 'a new setting: put it into random_edits.py'
    sys.exit(bool(main(*sys.argv[1:])))
