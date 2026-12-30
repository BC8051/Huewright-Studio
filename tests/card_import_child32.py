"""An import that is ended with SIGKILL at one step of its second photo, or that runs until it is killed from outside
('run'; 'run-link' without the system's call that renames without overwriting, 'run-empty' without hard links too). Used by
test_card_import32.py and benchmarks/card_import32/kill.py, in a process of its own:

    card_import_child32.py <step> <card> <destination> <second place> <journal>"""
import os
from pathlib import Path
import signal
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tone_relay import adobe, card_import                                       # noqa: E402
from tone_relay.card_journal import Journal                                     # noqa: E402

step, card, target, second, data = sys.argv[1:]
seen = {}


def at(name, count=2):
    """The end, when this step is reached for the `count`th time."""
    seen[name] = seen.get(name, 0) + 1
    if step == name and seen[name] == count:
        os.kill(os.getpid(), signal.SIGTERM if os.name == 'nt' else signal.SIGKILL)       # (there it is TerminateProcess)


def after(owner, function, name, count=2):
    former = getattr(owner, function)

    def called(*args, **more):
        result = former(*args, **more)
        at(name, count)
        return result
    setattr(owner, function, called)


def refused(*_):
    raise OSError('no hard links')


if step in ('linked', 'empty', 'run-link', 'run-empty'):
    card_import._renamed_new = lambda *_: False             # (a system or a disk without that call)
    if step in ('empty', 'run-empty'):
        os.link = refused                                   # (exFAT)
if not step.startswith('run'):
    card_import.CHUNK = 1 << 17
    after(Journal, 'under_way', 'stage', 3)
    after(card_import._Out, 'write', 'chunk', 5)
    after(card_import._Run, '_poured', 'flushed')
    after(card_import, 'digest_of', 'read back', 3)
    after(Journal, 'verified', 'verified', 3)
    after(card_import, 'into_place', 'named', 3)
    after(Journal, 'done', 'done', 3)
    after(card_import._Run, '_finish', 'moved both', 4)
    if step == 'linked':
        after(os, 'link', 'linked', 3)
    if step == 'empty':
        former = os.replace

        def replaced(*args):
            at('empty', 3)
            former(*args)
        adobe.os.replace = replaced

with Journal(Path(data)) as journal:
    choice = card_import.Choice(Path(card), Path(target), Path(second), role='初音')
    result = card_import.run(card_import.scan(card), choice, journal)
print(result.copied, result.left)
