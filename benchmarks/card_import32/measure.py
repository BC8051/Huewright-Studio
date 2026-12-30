"""How long an import takes beside a plain copy, and how long the plan of a full card takes (3.2, orders 4-7).

    python benchmarks/card_import32/measure.py [folder to work in] [photos]

`photos` shots of 40 MB and a JPEG of 8 MB each are copied with shutil.copy2 (which checks nothing), then imported into one place and
into two. The "card" is a folder of the same disk; its files are thrown out of the system's memory before each run (POSIX)."""
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from test_card_import32 import photo, raw                                       # noqa: E402
from tone_relay import card_import                                              # noqa: E402
from tone_relay.card_import import Choice, make_plan, run, scan                 # noqa: E402
from tone_relay.card_journal import Journal                                     # noqa: E402


def forgotten(folder):
    for path in folder.rglob('*'):
        if path.is_file():
            with open(path, 'rb') as file:
                os.fsync(file.fileno())
                card_import._from_disk(file)


def main(work=None, shots=25):
    with TemporaryDirectory(dir=work) as folder:
        base = Path(folder)
        card = base / 'card'
        for number in range(1, shots + 1):
            raw(card / f'DCIM/A/DSCF{number:04}.RAF', number, 40_000_000)
            photo(card / f'DCIM/A/DSCF{number:04}.JPG', number, size=8_000_000)
        size = sum(path.stat().st_size for path in card.rglob('*') if path.is_file()) / 1e6
        plain = base / 'plain'
        plain.mkdir()
        forgotten(card)
        begun = perf_counter()
        for path in sorted((card / 'DCIM/A').iterdir()):
            shutil.copy2(path, plain)
        os.sync()
        took = perf_counter() - begun
        print(f'{size:.0f} MB. shutil.copy2, then sync: {took:.1f} s, {size / took:.0f} MB/s')
        for places in (1, 2):
            names = [base / f'{places}-{part}' for part in ('photos', 'backup')[:places]]
            for name in names:
                name.mkdir()
            forgotten(card)
            with Journal(base / f'{places}.sqlite3') as journal:
                begun = perf_counter()
                result = run(scan(card), Choice(card, *names, role='A'), journal)
                took = perf_counter() - begun
            assert not result.left
            print(f'import into {places} place(s), each read back: {took:.1f} s, {size / took:.0f} MB/s of the card')
            with Journal(base / f'{places}.sqlite3') as journal:
                begun = perf_counter()
                assert not make_plan(scan(card), Choice(card, *names, role='A'), journal).copied
                print(f'  the plan of the same card once more: {perf_counter() - begun:.2f} s')
            for name in names:
                shutil.rmtree(name)
        # A full card of small files: what the window waits for before it shows the names.
        many = base / 'many'
        for number in range(2500):
            photo(many / f'DCIM/{number // 999}/DSCF{number % 999 + 1:04}.JPG', number)
        target = base / 'target'
        target.mkdir()
        with Journal(base / 'many.sqlite3') as journal:
            choice = Choice(many, target, role='A', folders='YYYY-MM-DD')
            begun = perf_counter()
            found = scan(many)
            read = perf_counter()
            make_plan(found, choice, journal)
            made = perf_counter()
            result = run(found, choice, journal)
            done = perf_counter()
            again = make_plan(scan(many), choice, journal)
            print(f'2500 photos: read with their times {read - begun:.2f} s, planned {made - read:.2f} s, imported {done - made:.1f} s '
                  f'({result.copied} files of {found.size / 2500:.0f} bytes); the plan once more {perf_counter() - done:.2f} s '
                  f'({len(again.skipped)} skipped)')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else None, int(sys.argv[2]) if len(sys.argv) > 2 else 25)
