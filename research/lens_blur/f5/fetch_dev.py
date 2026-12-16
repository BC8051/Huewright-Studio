"""Fetch the registered *development* photographs only. Never the sealed H01-H30.

Each file is checked against its frozen SHA-256 before use. Failures are
reported, not substituted.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from benchmarks.lens_blur_photos import CASES
from scripts.fetch_raw_qa import FIXTURES, PEOPLE_FIXTURE
from ..photos import approved

DOC = Path(__file__).resolve().parents[1] / 'continuation'


def sources():
    urls = {}
    for name, url, *_ in CASES:
        urls[name] = url
    urls['people'] = PEOPLE_FIXTURE[1]
    for filename, number, quoted, *_ in FIXTURES:
        urls[filename.split('.')[0]] = f'https://raw.pixls.us/getfile.php/{number}/nice/{quoted}'
    for name, filename, sha, *_ in approved():
        yield name, filename, sha, urls[name]
    for v in json.loads((DOC / 'additional.json').read_text()):
        yield v['scene'], v['file'], v['sha256'], v['url']


def run(output):
    output.mkdir(parents=True, exist_ok=True)
    report = []
    for name, filename, expected, url in sources():
        path = output / filename
        status = 'present'
        if not path.exists() or sha256(path.read_bytes()).hexdigest() != expected:
            try:
                req = Request(url, headers={'User-Agent': 'ToneRelay-PhotoQA/1.0 (local research; contact via github.com/BC8051)'})
                for attempt in range(6):
                    try:
                        with urlopen(req, timeout=120) as r:
                            data = r.read()
                        break
                    except HTTPError as error:
                        # Respect upstream rate limiting with a slow back-off.
                        if error.code != 429 or attempt == 5:
                            raise
                        time.sleep(int(error.headers.get('Retry-After') or 0) or 30 * (attempt + 1))
                time.sleep(8)
                if sha256(data).hexdigest() != expected:
                    status = 'sha-mismatch'
                else:
                    path.write_bytes(data)
                    status = 'downloaded'
            except Exception as error:  # report, do not substitute
                status = f'failed: {type(error).__name__}: {error}'[:200]
        report.append(dict(scene=name, file=filename, sha256=expected, status=status))
        print(name, filename, status, flush=True)
    (output / 'fetch.json').write_text(json.dumps(report, indent=1) + '\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('output', type=Path)
    run(**vars(p.parse_args()))
