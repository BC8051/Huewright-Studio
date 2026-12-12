"""Restore historical desktop assets from an authenticated ToneRelay 1.8.1 ZIP."""
from argparse import ArgumentParser
from hashlib import file_digest, sha256
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZipFile

PROJECT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((PROJECT / 'SOURCE_MANIFEST.json').read_text(encoding='utf-8'))


def sha(path):
    with path.open('rb') as source:
        return file_digest(source, 'sha256').hexdigest()


def restore(archive):
    size = archive.stat().st_size
    match = next(((target, entry) for target, entry in MANIFEST['archives'].items()
                  if entry['size'] == size), None)
    if match is None or sha(archive) != match[1]['sha256']:
        raise ValueError('Use either original ToneRelay 1.8.1 archive listed in SOURCE_MANIFEST.json.')
    target, identity = match
    asset_root = PROJECT / 'tone_relay/assets'
    if asset_root.resolve() != asset_root:
        raise ValueError('The ToneRelay asset directory must not be a symbolic link.')
    with ZipFile(archive) as source:
        for name, entry in MANIFEST['external_assets'].items():
            if target not in entry['platforms']:
                continue
            path = PROJECT / name
            if not path.resolve().is_relative_to(asset_root) or path.is_symlink():
                raise ValueError(f'Unexpected asset path: {name}')
            if path.exists():
                if not path.is_file() or sha(path) != entry['sha256']:
                    raise ValueError(f'Back up the changed asset first: {name}')
                continue
            data = source.read(identity['resources_prefix'] + name)
            if len(data) != entry['bytes'] or sha256(data).hexdigest() != entry['sha256']:
                raise ValueError(f'Asset checksum mismatch: {name}')
            path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=path.parent, delete=False) as output:
                temporary = Path(output.name)
                try:
                    output.write(data)
                    output.close()
                    temporary.chmod(entry['mode'])
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
    print(f'ToneRelay 1.8.1 assets verified and restored from {target}')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    restore(parser.parse_args().archive)
