"""Stage the CC0 RAW files of cameras newer than the decoder (3.0.1) by exact digest.

    python scripts/fetch_new_cameras.py ../new-cameras            # all of them: 47 files, 1.5 GB
    python scripts/fetch_new_cameras.py ../new-cameras A7V X-E5   # those with one of these in their name

The list is tests/fixtures/new_cameras301.json (raw.pixls.us, public domain). The files stay outside the repository;
tests/test_new_cameras301.py and tests/test_frame_change301.py use them when TR_RAW_NEW names the folder.
"""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from fetch_raw_qa import fetch

LIST = Path(__file__).resolve().parents[1] / 'tests' / 'fixtures' / 'new_cameras301.json'


def main():
    parser = ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('directory', type=Path)
    parser.add_argument('names', nargs='*', help='parts of file names (none: every file)')
    options = parser.parse_args()
    directory = options.directory.expanduser().resolve()
    if LIST.parents[2] in (directory, *directory.parents):
        parser.error('the files do not belong into the repository')
    directory.mkdir(parents=True, exist_ok=True)
    wanted = [entry for entry in json.loads(LIST.read_text(encoding='utf-8'))
              if not options.names or any(name.casefold() in entry['file'].casefold() for name in options.names)]
    if not wanted:
        parser.error('no file of the list has such a name')
    with ThreadPoolExecutor(3) as pool:
        for path in pool.map(lambda entry: fetch(directory, entry['file'], entry['url'], entry['bytes'], entry['sha256']),
                             wanted):
            print(path, flush=True)


if __name__ == '__main__':
    main()
