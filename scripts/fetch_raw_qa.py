"""Stage the CC0 RAW and upstream HEIF regression fixtures by exact digest."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest
from http.client import HTTPException
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

NO_ANSWER = 75          # the exit code when nothing is wrong but the server (EX_TEMPFAIL): qa-28.yml asks for it
ORIGIN = 'https://raw.pixls.us/'
# The fifteen files that the hosted tests and the packages need, all CC0, from the branch qa/raw-samples of this repository.
# Asked only when raw.pixls.us does not answer (it was silent from 2026-12-29 on, and for months in 2024). The size and the
# SHA-256 are the same. Without the branch everything is as before.
MIRROR = 'https://raw.githubusercontent.com/BC8051/Huewright-Studio/7319c5e2c8f9fe75223b615492157a7dbb0ce71a/'

FIXTURES = (
    ('X-T5.RAF', 6122, 'Fujifilm%20-%20X-T5%20-%2014bit%2014bit%20compressed%20%283%3A2%29.RAF',
     43113376, 'b2a067e7fda16338f15c2532caa12b238b2415dc1c75a96a6d24d3445cfd0ae3'),
    ('a7RV-lossless-large.ARW', 6232, 'Sony%20-%20ILCE-7RM5%20-%2014bit%20%284%3A3%29.ARW',
     85950464, 'c294c388ad9bccbee169f87b9ceb661001515fb039d63f587dcabba76df5636d'),
    ('70D-full.CR2', 784, 'Canon%20-%20EOS%2070D%20-%20RAW.CR2',
     24646050, '00e42517013bd043b7145001399bbc320a8ff235a6dcd16033580d8a130bee1e'),
)
# 3.0.1: what LibRaw 0.22.2 does not unpack and the helper of tone_relay/raw_unpack.py does.
PACKED_FIXTURES = (
    ('A7V-APSC-HQ.ARW', 8849, 'Sony%20-%20ILCE-7M5%20-%2014bit%20%283:2%29.ARW',
     11481088, 'c16cae99d26a2f8ad183d31a23823310a994aa058d55cfe56e4f82ba56865f57'),
    ('Z6III-HE.NEF', 7810, 'Nikon%20-%20Z6_3%20-%208bit%20compressed%20%283:2%29.NEF',
     6520320, 'a8fa2cacadcf9dc85475ebcf37fcc32614072bc155e39d01491cb9e293c1343d'),
)
HEIF_FIXTURES = (
    ('cat.hif', 'heif_other/cat.hif', 2641920,
     '3a396202a8bb50c5cccbfd89d3cf6ef0a0fa47794afd785693d882edc2eb30b7'),
    ('RGB_12__128x128.heif', 'heif/RGB_12__128x128.heif', 18468,
     '92c048d4bead7eebd3e0da5cb13a2e286cccbde3acb23580ee9c5f6b4cfde812'),
)
# COCO validation image 872 is listed under CC BY 2.0 (license ID 4).
# This fixture is used by native Qt tests and stays outside the application ZIP.
PEOPLE_FIXTURE = (
    '000000000872.jpg',
    'https://huggingface.co/datasets/merve/coco/resolve/9e50abcdc1361852f34841af4939cbcd2d37c92f/val2017/000000000872.jpg',
    317669, 'c2aa138ee3a59b057a7ba6fc5a6a18e62af531aa7dab78a7bfd33c1cd7e55eb6',
)


def sha(path):
    with path.open('rb') as data:
        return file_digest(data, 'sha256').hexdigest()


def unanswered(error):
    """Whether a file is missing because its server did not give it (no answer, cut off, busy, out of order). Not so: a
    file that is gone, or another one than the list says. Those are for somebody to look at, however often they are tried."""
    if isinstance(error, HTTPError):
        return error.code >= 500 or error.code in (408, 425, 429)
    return isinstance(error, (URLError, HTTPException, TimeoutError, ConnectionError))


def or_no_answer(work):
    """`work()`, for a command line: ends with `NO_ANSWER` and a line that says so when only the server is at fault."""
    try:
        work()
    except Exception as error:
        if not unanswered(error):
            raise
        print(f'The server of the sample files did not answer: {error!r}. This says nothing about the program.', file=sys.stderr)
        raise SystemExit(NO_ANSWER) from None


def fetch(directory, name, url, size, digest):
    try:
        return _fetch(directory, name, url, size, digest)
    except Exception as error:
        if not (url.startswith(ORIGIN) and unanswered(error)):
            raise
        try:
            path = _fetch(directory, name, MIRROR + name, size, digest)
        except (URLError, HTTPException, TimeoutError, ConnectionError):
            raise error from None       # (not there either: the server's silence is what is told)
        print(f'{name}: {ORIGIN} did not answer; the same file from the branch qa/raw-samples', flush=True)
        return path


def _fetch(directory, name, url, size, digest):
    path = directory / name
    if path.is_file() and path.stat().st_size == size and sha(path) == digest:
        return path
    request = Request(url,
                      headers={'User-Agent': 'Huewright-Studio-RAW-QA/2.2', 'Accept-Encoding': 'identity'})
    with NamedTemporaryFile(dir=directory, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            with urlopen(request, timeout=45) as response:
                total, announced = 0, response.headers.get('Content-Length')
                while block := response.read(1 << 20):
                    total += len(block)
                    if total > size:
                        raise ValueError(f'Unexpected image fixture size for {name}')
                    stream.write(block)
            stream.close()
            if total < size and announced == str(size):
                raise ConnectionError(f'{name} was cut off after {total} of {size} bytes')
            if total != size or sha(temporary) != digest:
                raise ValueError(f'Unexpected image fixture digest for {name}')
            temporary.replace(path)
        except HTTPError as error:
            error.close()
            raise
        finally:
            stream.close()
            temporary.unlink(missing_ok=True)
    return path


def fetch_all(directory, records):
    """All of `records` (as `fetch` takes them), whatever happens to one of them; then the first error, one that is not
    the server's before one that is: that a file is another one must not lie hidden behind a server that is slow."""
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [pool.submit(fetch, directory, *record) for record in records]
    for job in jobs:
        if job.exception() is None:
            print(f'{job.result().name}: verified image fixture', flush=True)
    errors = [job.exception() for job in jobs if job.exception() is not None]
    if errors:
        print(f'{len(jobs) - len(errors)} of {len(jobs)} files are there.', flush=True)
        raise min(errors, key=unanswered)


def stage(directory):
    directory.mkdir(parents=True, exist_ok=True)
    raw = [(name, f'https://raw.pixls.us/getfile.php/{identifier}/nice/{original}', size, digest)
           for name, identifier, original, size, digest in FIXTURES + PACKED_FIXTURES]
    upstream = 'https://raw.githubusercontent.com/bigcat88/pillow_heif/v1.9.0/tests/images/'
    heif = [(name, upstream + original, size, digest) for name, original, size, digest in HEIF_FIXTURES]
    fetch_all(directory, raw + heif + [PEOPLE_FIXTURE])


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    options = parser.parse_args()
    or_no_answer(lambda: stage(options.directory))
