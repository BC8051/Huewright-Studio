"""Create SHA-256 manifest for local release files, without modifying the files."""
import argparse
import hashlib
import json
import pathlib


def digest(path):
    h = hashlib.sha256()
    n = 0
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024*1024), b''):
            h.update(chunk)
            n += len(chunk)
    return {'file': path.name, 'size_bytes': n, 'sha256': h.hexdigest()}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', required=True, type=pathlib.Path)
    p.add_argument('files', nargs='+', type=pathlib.Path)
    a = p.parse_args(argv)
    if len({f.name for f in a.files}) != len(a.files):
        p.error('Duplicate file names')
    if any(not f.is_file() for f in a.files):
        p.error('All inputs must be files')
    manifest = {'scope': 'local byte identity only', 'files': [digest(f) for f in a.files]}
    with a.output.open('x', encoding='utf-8') as out:
        out.write(json.dumps(manifest, indent=2) + '\n')
    print(a.output)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
