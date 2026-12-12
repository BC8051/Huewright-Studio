"""Recover the baseline's large bundled assets from the hash-pinned source archive."""
from argparse import ArgumentParser
from hashlib import file_digest
import json
from pathlib import Path, PurePosixPath
import shutil
from tempfile import NamedTemporaryFile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
LOCK = json.loads((ROOT / 'SOURCE_ASSETS.json').read_text(encoding='utf-8'))


def sha(path):
    with path.open('rb') as source:
        return file_digest(source, 'sha256').hexdigest()


def _path(root, name):
    canonical = PurePosixPath(name)
    if (canonical.is_absolute() or '..' in canonical.parts or '\\' in name
            or canonical.parts[:2] != ('tone_relay', 'assets')):
        raise ValueError(f'Invalid asset path: {name}')
    path = root.joinpath(*canonical.parts)
    if path.is_symlink() or not path.resolve().is_relative_to(root):
        raise ValueError(f'Unexpected link: {name}')
    return path


def assert_assets(root=ROOT):
    root = root.resolve()
    for name, record in LOCK['files'].items():
        path = _path(root, name)
        if not path.is_file() or path.stat().st_size != record['size'] or sha(path) != record['sha256']:
            raise ValueError(f'Missing or changed asset: {name}. Run scripts/materialize_assets.py with the baseline archive.')


def materialize(archive, root=ROOT):
    root = root.resolve()
    if archive.stat().st_size != LOCK['archive']['size'] or sha(archive) != LOCK['archive']['sha256']:
        raise ValueError('Baseline source archive does not match SOURCE_ASSETS.json')
    with ZipFile(archive) as source:
        for name, record in LOCK['files'].items():
            path = _path(root, name)
            if path.exists():
                if not path.is_file() or path.stat().st_size != record['size'] or sha(path) != record['sha256']:
                    raise FileExistsError(f'Back up the modified asset before restoring it: {name}')
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            with source.open(f'ToneRelay/{name}') as stream, NamedTemporaryFile(dir=path.parent, delete=False) as temp:
                tmp = Path(temp.name)
                try:
                    shutil.copyfileobj(stream, temp)
                    temp.close()
                    if tmp.stat().st_size != record['size'] or sha(tmp) != record['sha256']:
                        raise ValueError(f'Unexpected asset content: {name}')
                    tmp.chmod(record['mode'] or 0o644)
                    tmp.replace(path)
                finally:
                    tmp.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    args = parser.parse_args()
    materialize(args.archive)
    print(f'Verified {len(LOCK["files"])} bundled assets')
