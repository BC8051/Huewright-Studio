"""Kill an import in the middle of a copy, again and again (3.2, orders 4-7).

    python benchmarks/card_import32/kill.py [kills] [folder to work in] [run | run-link | run-empty]

An import into a destination and a second place runs in a process of its own (tests/card_import_child32.py) and is ended with
SIGKILL after a random time. After every kill each file that has a proper name, in both places, is read and compared with the
photo it has to be. The next run goes on with what is left. When a card is through, the two places must hold exactly what a run
without a kill has made (names and content), no temporary file, and the card must be what it was; then a new round begins.

The last step of a file: 'run' as the system does it (a rename that fails where the name exists), 'run-link' as on a system without
that call (a hard link), 'run-empty' as on a disk that has neither: there an empty file holds the name for a moment. It is the one thing a kill
can leave under a proper name; it is counted by itself, and the next run removes it."""
from collections import Counter
import hashlib
import os
from pathlib import Path
import random
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import sleep

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from test_card_import32 import content, photo, raw, state, write                # noqa: E402
from tone_relay.card_journal import Journal                                     # noqa: E402

CHILD = ROOT / 'tests' / 'card_import_child32.py'


def child(places, step='run'):
    return subprocess.Popen([sys.executable, str(CHILD), step, *map(str, places)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def fresh(base, name):
    places = [base / name / part for part in ('photos', 'backup')]
    for place in places:
        place.mkdir(parents=True)
    return [*places, base / name / 'card-import.sqlite3']


def main(kills=60, work=None, step='run'):
    random.seed(32)
    with TemporaryDirectory(dir=work) as folder:
        base = Path(folder)
        card = base / 'card'
        for number in range(1, 41):
            raw(card / f'DCIM/100_FUJI/DSCF{number:04}.RAF', number, 6_000_000 + number * 1000)
            photo(card / f'DCIM/100_FUJI/DSCF{number:04}.JPG', number, size=1_500_000)
            if not number % 5:
                write(card / f'DCIM/100_FUJI/DSCF{number:04}.xmp', b'<x/>')
        before = state(card)
        straight = fresh(base, 'straight')
        done = child((card, *straight), step)
        out, err = done.communicate()
        assert done.returncode == 0, err
        wanted = content(straight[0])
        assert wanted == content(straight[1]) and len(wanted) == 88
        print(f'{len(wanted)} files, {sum(path.stat().st_size for path in straight[0].iterdir()) / 1e6:.0f} MB; without a kill: {out.strip()}')
        killed, rounds, found = 0, 0, Counter()
        while killed < kills:
            rounds += 1
            places = fresh(base, f'round{rounds}')
            while True:
                run = child((card, *places), step)
                until = random.uniform(.15, .75)
                try:
                    run.wait(until)
                except subprocess.TimeoutExpired:
                    run.send_signal(signal.SIGKILL)
                    run.wait()
                    killed += 1
                    named = 0
                    for place in places[:2]:
                        for path in place.iterdir():
                            if path.suffix == '.part':
                                size = path.stat().st_size
                                found['temporary files left behind'] += 1
                                found['of them cut in the middle'] += size not in (0, *{p.stat().st_size for p in straight[0].iterdir()})
                                continue
                            if step == 'run-empty' and not path.stat().st_size:
                                found['empty files that held a name'] += 1
                                continue
                            named += 1
                            digest = hashlib.sha256(path.read_bytes()).hexdigest()
                            if digest != wanted.get(path.name):
                                found['WRONG FILES UNDER A PROPER NAME'] += 1
                                print('wrong:', path, path.stat().st_size)
                    found['files with a proper name, read and right'] += named
                    if places[2].exists():
                        with Journal(places[2]) as journal:
                            open_ = journal.unfinished()
                            found['kills with a file under way'] += bool(open_)
                            found['kills between the check and the end of a file'] += any(copy.digest for copy in open_)
                    continue
                out, err = run.communicate()
                assert run.returncode == 0, err
                break
            for place in places[:2]:
                assert content(place) == wanted, sorted(set(content(place).items()) ^ set(wanted.items()))[:6]
        assert state(card) == before
        print(f'{step}: {killed} kills in {rounds} rounds; every round ended with the names and the content of the run without a kill')
        for text, count in found.items():
            print(f'  {text}: {count}')
        print('  wrong files under a proper name:', found['WRONG FILES UNDER A PROPER NAME'])
        print('  the card: unchanged')


if __name__ == '__main__':
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 60, *sys.argv[2:4])
