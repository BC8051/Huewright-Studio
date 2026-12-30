"""Earlier published versions and the catalog of this one (docs/studio/CATALOG-3.2.md). Run from the root of the tree:

    python benchmarks/catalog32/earlier_versions.py <tree of v3.1.0> [<tree of v3.0.1> ...]

This version makes a catalog; each earlier one, a process of its own with its own code, opens a copy of it, reads all, stores an
edit and a rating, looks for renamed photos, makes a daily copy; then this version opens what it left."""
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
            store.make_prints({path: file_signature(path) for path in paths})
            before = tables(store.location)
            answer = subprocess.run([sys.executable, '-c', EARLIER, str(top), str(photos)], cwd=tree, capture_output=True, text=True,
                                    env={**os.environ, 'PYTHONPATH': tree, 'QT_QPA_PLATFORM': 'offscreen'})
            assert answer.returncode == 0, answer.stderr[-2000:]
            told = json.loads(answer.stdout.splitlines()[-1])
            assert Path(told['module']).is_relative_to(Path(tree).resolve()), told['module']
            print(told)
            assert told['edits'] == {f'{index}.raf': (index + 1) / 10 for index in range(8)}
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
            for index, path in enumerate(paths):
                path.rename(photos / f'new{(index * 3) % 8}.raf')
            now = sorted(photos.iterdir())
            found, unsure = EditStore(store.location).find_moved({path: file_signature(path) for path in now})
            assert (len(found), unsure) == (8, 0)
            for path, record in found.items():
                index = int(Path(record.old).stem)
                assert path.read_bytes() == np.random.default_rng(index).bytes(400_000)
            print('  opened again here: all edits there, its one read again, 8 of 8 renamed photos recognised')


if __name__ == '__main__':
    main()
