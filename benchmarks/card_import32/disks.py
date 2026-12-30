"""The import with disks that are really small, really gone, and a card that can really not be written to (3.2, orders 4-7).

    python benchmarks/card_import32/disks.py            # Linux, as root: it mounts folders of its own in memory

The tests do the same without a mount, with a disk that is only said to be full or gone; this shows that the system's own errors are
taken for what they are."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from test_card_import32 import content, raw, state                              # noqa: E402
from tone_relay import card_import                                              # noqa: E402
from tone_relay.card_import import Choice, NoRoom, run, scan                    # noqa: E402
from tone_relay.card_journal import Journal                                     # noqa: E402


def mounted(place, *options, kind=('-t', 'tmpfs', 'tmpfs')):
    place.mkdir(exist_ok=True)
    subprocess.run(['mount', *options, *kind, str(place)], check=True)


def main():
    with TemporaryDirectory() as folder:
        base = Path(folder)
        card, small, target = base / 'card', base / 'small', base / 'photos'
        target.mkdir()
        mounted(card)
        for number in range(1, 7):
            raw(card / f'DCIM/A/DSCF{number:04}.RAF', number)
        subprocess.run(['mount', '-o', 'remount,ro', str(card)], check=True)
        mounted(small, '-o', 'size=1000k')
        before = state(card)
        try:
            with Journal(base / 'journal.sqlite3') as journal:
                choice = Choice(card, target, small, role='A')
                print('refusal of a place on the card:', card_import.refusal(Choice(card / 'DCIM/A', card, role='A')))
                try:
                    run(scan(card), choice, journal)
                except NoRoom as error:
                    print('too small, said before the start:', error.rooms)
                assert not list(target.iterdir()) and not list(small.iterdir())
                rooms, card_import.rooms = card_import.rooms, lambda *_: []     # (something else fills it meanwhile)
                result = run(scan(card), choice, journal)
                print('becomes full:', result.given_up, dict(result.tally), 'temporary files', len(list(small.glob('.*'))))
                assert all(content(target)[name] == digest for name, digest in content(small).items())
                subprocess.run(['umount', str(small)], check=True)
                mounted(small)
                copied = []

                def report(event):
                    if isinstance(event, tuple) and event[0] == 'state' and event[2:] == (1, 'copied'):
                        copied.append(event)
                        if len(copied) == 2:
                            subprocess.run(['umount', '-l', str(small)], check=True)
                result = run(scan(card), choice, journal, report=report)
                print('is pulled out:', result.given_up, dict(result.tally), 'written into the folder it left:', len(list(small.iterdir())))
                card_import.rooms = rooms
        finally:
            assert state(card) == before
            print('the card: unchanged')
            for place in (card, small):
                subprocess.run(['umount', '-l', str(place)], capture_output=True)


if __name__ == '__main__':
    main()
