"""Earlier published versions and the catalog of this one (docs/studio/CATALOG-3.2.md). Run from the root of the tree:

    python benchmarks/catalog32/earlier_versions.py <tree of v3.1.0> [<tree of v3.0.1> ...]

This version makes a catalog, with virtual copies of an edited and of an unedited photo, with named snapshots, with an album, and with
photos that were opened under a rule, also of photos that have nothing else; each earlier one, a process of its own with
its own code, opens it, reads all, stores an edit and a rating, looks for renamed photos, makes a daily copy; then this version opens
what it left. After that all photos are renamed, and the earlier one is asked for them first (it must know nothing of the copies, the snapshots and the album)."""
from contextlib import closing
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time_ns

ROOT = Path(__file__).resolve().parents[2]
EARLIER = '''
import json, sys
from dataclasses import replace
from pathlib import Path
from time import time_ns
from tone_relay import edit_state, __version__
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, file_signature
folder, photos = Path(sys.argv[1]), Path(sys.argv[2])
store = EditStore(folder / 'photo-edits.sqlite3')
paths = sorted(photos.glob('*.raf'))
states, marks = store.read_many(paths), store.read_marks(paths)
found = store.find_moved({p: file_signature(p) for p in paths if p not in states})
if len(sys.argv) > 3:           # (renamed photos only: what it finds it stores under the new name, as its window does)
    if found[0]:
        store.save_many([(p, file_signature(p), time_ns(), r.state) for p, r in found[0].items()])
        store.note_moved({r.old: p for p, r in found[0].items()})
    print(json.dumps({'moved': {p.name: Path(r.old).name for p, r in found[0].items()}, 'unsure': found[1]}))
    sys.exit()
first = paths[0]
state = replace(states[first], grade=replace(states[first].grade, exposure=.77))
store.save_many([(first, file_signature(first), time_ns(), state)], marks=[(first, file_signature(first), time_ns(), CatalogMark(5, 'old', 1))])
made = store.backup('2026-12-31')
print(json.dumps({'version': __version__, 'module': edit_state.__file__, 'edits': {p.name: round(s.grade.exposure, 2) for p, s in states.items()},
                  'marks': len(marks), 'moved': len(found[0]), 'unsure': found[1], 'copy': made is not None, 'recovered': store.recovered is not None}))
'''


def tables(location):
    with closing(sqlite3.connect(location)) as db:
        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        names = [name for name, in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        return {name: db.execute(f'SELECT * FROM {name} ORDER BY 1, 2').fetchall() for name in names}


def main():
    sys.path.insert(0, str(ROOT))
    import numpy as np
    from tone_relay.color import Color
    from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, file_signature
    from tone_relay.open_rules import Gift, Rule
    from tone_relay.photo_copies import path_of

    def ask(tree, *arguments):
        answer = subprocess.run([sys.executable, '-c', EARLIER, *map(str, arguments)], cwd=tree, capture_output=True, text=True,
                                env={**os.environ, 'PYTHONPATH': tree, 'QT_QPA_PLATFORM': 'offscreen'})
        assert answer.returncode == 0, answer.stderr[-2000:]
        return json.loads(answer.stdout.splitlines()[-1])

    for tree in sys.argv[1:]:
        with TemporaryDirectory() as folder:
            top = Path(folder).resolve()
            photos = top / 'photos'
            photos.mkdir()
            store = EditStore(top / 'photo-edits.sqlite3')
            paths = []
            for index in range(8):
                path = photos / f'{index}.raf'
                path.write_bytes(np.random.default_rng(index).bytes(400_000))
                os.utime(path, ns=(10**18, 10**18))
                paths.append(path)
                now = file_signature(path)
                store.save_many([(path, now, time_ns(), EditSettings(grade=Color(exposure=(index + 1) / 10)))],
                                marks=[(path, now, time_ns(), CatalogMark(index % 6, 'tag', 0))])
            plain = photos / 'plain.raf'            # never edited, with a time of its own, and with a copy
            plain.write_bytes(np.random.default_rng(99).bytes(400_000))
            solo = photos / 'solo.raf'              # edited, with a time of its own: an earlier version knows it after a rename
            solo.write_bytes(np.random.default_rng(98).bytes(300_000))
            store.save_many([(solo, file_signature(solo), time_ns(), EditSettings(grade=Color(exposure=.9)))])
            for file, number, value in ((paths[2], 1, 2.1), (paths[2], 2, 2.2), (plain, 1, 4.1), (solo, 1, 3.1)):
                now = file_signature(file)
                store.save_many([(path_of(file, number), now, time_ns(), EditSettings(grade=Color(exposure=value)))],
                                marks=[(path_of(file, number), now, time_ns(), CatalogMark(number, 'copy', 1))])
            bare = photos / 'bare.raf'              # nothing but snapshots
            bare.write_bytes(np.random.default_rng(97).bytes(200_000))
            for path, name, value in ((paths[4], 'burst', 5.1), (path_of(paths[2], 1), 'of the copy', 5.2), (solo, 'solo', 5.3),
                                      (bare, 'first', 5.4), (bare, 'second', 5.5)):
                file = paths[2] if name == 'of the copy' else path
                store.add_snapshot(path, file_signature(file), name, EditSettings(grade=Color(exposure=value)))
            member = photos / 'member.raf'          # nothing but a place in an album
            member.write_bytes(np.random.default_rng(96).bytes(250_000))
            album = store.add_album('album')
            inside = [paths[5], path_of(paths[2], 1), solo, member]
            store.put_in_album(album.id, [(path, file_signature(paths[2] if path == inside[1] else path)) for path in inside])
            opened = photos / 'opened.raf'          # opened under a rule and never edited
            opened.write_bytes(np.random.default_rng(95).bytes(260_000))
            store.save_rules([(None, Rule('rule', denoise=40))])
            store.keep_given([store.give(path, file_signature(path), Gift(EditSettings(grade=Color(exposure=.33)), ('rule',)))
                              for path in (opened, bare)])
            store.make_prints({path: file_signature(path) for path in (*paths, bare, member, opened)})
            before = tables(store.location)
            told = ask(tree, top, photos)
            assert Path(told['module']).is_relative_to(Path(tree).resolve()), told['module']
            print(told)
            assert told['edits'] == {**{f'{index}.raf': (index + 1) / 10 for index in range(8)}, 'solo.raf': .9}
            assert (told['marks'], told['moved'], told['unsure'], told['copy'], told['recovered']) == (8, 0, 0, True, False)
            after = tables(store.location)
            for name in set(before) - {'edits', 'photo_marks', 'photo_flags'}:
                assert after[name] == before[name], name
            again = EditStore(store.location)
            states = again.read_many(paths)
            assert round(states[paths[0]].grade.exposure, 2) == .77 and len(states) == 8
            signatures = {path: file_signature(path) for path in paths}
            assert again.unprinted(signatures) == [paths[0]]        # (stored by the earlier one: read again)
            again.make_prints(signatures)
            assert [(copy.number, round(copy.state.grade.exposure, 1), copy.mark) for copy in again.copies[paths[2]]] == [
                (1, 2.1, CatalogMark(1, 'copy', 1)), (2, 2.2, CatalogMark(2, 'copy', 1))]
            assert [one.name for one in again.snapshots(bare)] == ['second', 'first']
            assert [place.path for place in again.album_photos(album.id)[0]] == inside and [one.count for one in again.albums()] == [4]
            again.read_many([opened, bare])
            assert [again.states[again.given[path].name].grade.exposure for path in (opened, bare)] == [.33, .33]
            assert [rule.name for _, rule in again.rules()] == ['rule']
            for index, path in enumerate(paths):
                path.rename(photos / f'new{(index * 3) % 8}.raf')
            plain.rename(photos / 'newplain.raf')
            solo.rename(photos / 'newsolo.raf')
            bare.rename(photos / 'newbare.raf')
            member.rename(photos / 'newmember.raf')
            opened.rename(photos / 'newopened.raf')
            told = ask(tree, top, photos, 'renamed')
            assert told == {'moved': {'newsolo.raf': 'solo.raf'}, 'unsure': 8}, told    # (the burst, as it always was)
            now, fresh = sorted(photos.iterdir()), EditStore(store.location)
            have = fresh.read_many(now)
            assert [path.name for path in have] == ['newsolo.raf']  # (stored by the earlier one, which left the copy behind)
            found, unsure = fresh.find_moved({path: file_signature(path) for path in now if path not in have},
                                             back={path: file_signature(path) for path in have})
            assert (len(found), unsure) == (13, 0)
            assert len(found.pop(photos / 'newopened.raf').opened) == 1 == len(found[photos / 'newbare.raf'].opened)
            for path, record in found.items():      # (as the window does)
                if record.albums:
                    fresh.bring_rows({path: (file_signature(path), record)})
            assert [place.path.name for place in fresh.album_photos(album.id)[0]] == ['new7.raf', 'new6.raf', 'newsolo.raf', 'newmember.raf']
            found.pop(photos / 'newmember.raf')
            solo = found.pop(photos / 'newsolo.raf')
            assert [row[2] for row in solo.snapshots] == ['solo']
            bare = found.pop(photos / 'newbare.raf')
            assert (bare.state, [row[2] for row in bare.snapshots]) == (None, ['first', 'second'])
            assert sorted((Path(record.old).name, row[0], row[2]) for record in found.values() for row in record.snapshots) == [
                ('2.raf', 1, 'of the copy'), ('4.raf', 0, 'burst')]
            assert (solo.state, solo.mark, [round(copy.state.grade.exposure, 1) for copy in solo.copies]) == (None, None, [3.1])
            assert [copy.number for copy in found.pop(photos / 'newplain.raf').copies] == [1]
            assert sorted(len(record.copies) for record in found.values()) == [0] * 7 + [2]
            for path, record in found.items():
                index = int(Path(record.old).stem)
                assert path.read_bytes() == np.random.default_rng(index).bytes(400_000)
            print('  opened again here: all edits, the 4 copies, the 5 snapshots, the album, the rule and what it gave there; 13 of 13 renamed photos recognised with '
                  'theirs, also the one the earlier version had stored under its new name')


if __name__ == '__main__':
    main()
