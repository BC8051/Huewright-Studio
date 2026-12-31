"""What the catalog sees when two frames of a burst exchange names (the body of test_qa32_records.Whose...stays_given_up, with words)."""
import os, sys, tempfile, time
from pathlib import Path
import test_qa32_records as T
from tone_relay.edit_state import file_signature, EditStore
from tone_relay import photo_prints
from tone_relay.moved_search import Search

def show(store, label, *paths):
    print('--', label, 'time_ns', time.time_ns(), flush=True)
    for p in paths:
        st = p.stat(); s = file_signature(p)
        print('  ', p.name, 'ino', st.st_ino, 'ctime', st.st_ctime_ns, 'birth', getattr(st, 'st_birthtime_ns', None), 'mtime', st.st_mtime_ns, 'node', s.node)
    keys = [str(p) for p in paths]
    held = store._run(lambda db: photo_prints.kept(db, keys), 15.)
    for k, row in held.items():
        print('   print of', Path(k).name, 'revision', row.revision, 'node', row.node, 'text', row.text[:12])

for round_ in range(3):
    case = T.Whose('test_a_place_that_was_given_up_under_another_name_stays_given_up'); case.setUp()
    try:
        a, b = case.frame('a.raf', 1), case.frame('b.raf', 2)
        album, now = case.store.add_album('A'), file_signature(a)
        for path in (a, b):
            now = file_signature(path) if os.environ.get('OWN') else now
            case.save(path, .1); case.store.put_in_album(album.id, [(path, now)]); case.store.make_prints({path: now})
        show(case.store, 'stored', a, b)
        if round_ == 2:
            time.sleep(1.2)
        T.moved.change_names({a: b, b: a})
        show(case.store, 'exchanged', a, b)
        store = EditStore(case.store.location)
        paths = (a, b); sig = {p: file_signature(p) for p in paths}; stored = store.read_many(paths)
        others = {p for p in paths if p not in stored and store.of_another(p, sig[p])}
        have = {p for p in paths if p in stored or p in store.with_snapshots or p in store.with_albums or store.copies.get(p)} - others
        print('   stored', [p.name for p in stored], 'others', [p.name for p in others], 'have', [p.name for p in have])
        print('   doubtful', {p.name: (r.node, r.revision) for p, r in store.doubtful({p: sig[p] for p in have}).items()})
        s = Search(store, {p: sig[p] for p in paths if p not in have}, {p: sig[p] for p in have}, lambda: False, None, others=others)
        found, unsure = s.run(15.)
        print('   RESULT round', round_, {p.name: r.old for p, r in found.items()}, 'unsure', unsure, 'looked', {p.name: (t or '')[:12] for p, t in s.looked.items()},
              'strangers', [p.name for p in s.strangers], 'fresh', list(s.fresh), 'nodes', s.nodes, flush=True)
    finally:
        case.tearDown()
