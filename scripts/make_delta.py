"""Build the three small offline updates for the original release seeds."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from apply_update import checksum
from build_desktop import LOCK, ROOT, VERSION, write_archive


def delta(seed, new, target, out):
    lock = LOCK[target]
    if seed.stat().st_size != lock['size'] or checksum(seed) != lock['sha256']:
        raise ValueError(f'Wrong seed {seed}')
    with ZipFile(seed) as a, ZipFile(new) as b, ZipFile(out, 'w', ZIP_DEFLATED, compresslevel=5) as update:
        old = {entry.filename: (entry.file_size, entry.CRC) for entry in a.infolist() if not entry.is_dir()}
        items = []
        for entry in b.infolist():
            path = entry.filename
            payload = None
            if old.get(path) != (entry.file_size, entry.CRC):
                data = b.read(entry)
                payload = sha256(data).hexdigest()
                update.writestr('payload/' + path, data)
            items.append((path, entry.date_time, entry.external_attr, entry.compress_type, entry.create_system,
                          entry.CRC, entry.file_size, payload))
        manifest = {'seed_size': lock['size'], 'seed_sha256': lock['sha256'], 'output': new.name, 'entries': items}
        update.writestr('manifest.json', json.dumps(manifest, separators=(',', ':')))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--seeds', type=Path, required=True)
    parser.add_argument('--release', type=Path, required=True)
    args = parser.parse_args()
    release = args.release.resolve()
    with TemporaryDirectory(prefix='tonerelay-delta-', dir=release) as folder:
        workspace = Path(folder)
        shutil.copy2(ROOT / 'scripts/apply_update.py', workspace)
        shutil.copy2(ROOT / 'docs/OFFLINE_UPDATE.md', workspace)
        for target, record in LOCK.items():
            delta(args.seeds / record['archive'], release / f'Huewright_{VERSION}_{target}.zip',
                  target, workspace / f'{target}.delta.zip')
        write_archive(workspace, release / f'Huewright_{VERSION}_Offline_Updates.zip')


if __name__ == '__main__':
    main()
