"""Reconstruct a tested ToneRelay desktop ZIP from its original 1.8.1 ZIP."""
from argparse import ArgumentParser
from hashlib import file_digest, sha256
import json
from pathlib import Path, PurePosixPath
import shutil
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo


def checksum(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def apply(seed, delta, output):
    with ZipFile(delta) as patch:
        manifest = json.loads(patch.read('manifest.json'))
        if seed.stat().st_size != manifest['seed_size'] or checksum(seed) != manifest['seed_sha256']:
            raise ValueError('來源 ZIP 的 SHA-256 與 1.8.1 發行包不符。')
        release = Path(manifest['output']).name
        destination = output / release
        if destination.exists():
            raise FileExistsError(destination)
        output.mkdir(parents=True, exist_ok=True)
        temp = destination.with_suffix('.partial')
        if temp.exists():
            raise FileExistsError(temp)
        try:
            with ZipFile(seed) as old, ZipFile(temp, mode='x', compression=ZIP_DEFLATED, compresslevel=3) as result:
                seen = set()
                for entry in manifest['entries']:
                    name, date, mode, method, attributes, crc, size, payload_hash = entry
                    path = PurePosixPath(name)
                    if (path.is_absolute() or '..' in path.parts or '\\' in name or name in seen
                            or method not in (ZIP_DEFLATED, ZIP_STORED)):
                        raise ValueError(f'更新包內有無效條目 {name}')
                    seen.add(name)
                    info = ZipInfo(name, tuple(date))
                    info.external_attr = mode
                    info.compress_type = method
                    info.create_system = attributes
                    archive = patch if payload_hash else old
                    key = f'payload/{name}' if payload_hash else name
                    # Pinned source or independently hashed changed content.
                    check = archive.getinfo(key)
                    if check.CRC != crc or check.file_size != size:
                        raise ValueError(f'更新條目大小或 CRC 不符 {name}')
                    with archive.open(key) as source, result.open(info, 'w') as target:
                        if payload_hash:
                            digest = sha256()
                            while block := source.read(1024 * 1024):
                                digest.update(block)
                                target.write(block)
                            if digest.hexdigest() != payload_hash:
                                raise ValueError(f'更新條目的 SHA-256 不符 {name}')
                        else:
                            shutil.copyfileobj(source, target)
            with ZipFile(temp) as zipped:
                if (broken := zipped.testzip()) is not None:
                    raise ValueError(f'新 ZIP 完整性測試失敗 {broken}')
            temp.rename(destination)
        finally:
            temp.unlink(missing_ok=True)
    return destination


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('seed', type=Path, help='The original ToneRelay 1.8.1 ZIP')
    parser.add_argument('--out', type=Path, default=Path.cwd())
    args = parser.parse_args()
    stem = args.seed.stem
    target = stem.removeprefix('ToneRelay_1.8.1_')
    if target not in ('Mac_AppleSilicon', 'Mac_Intel', 'Windows_x64'):
        parser.error('請選擇原始檔名的 ToneRelay 1.8.1 ZIP。')
    delta = Path(__file__).resolve().with_name(f'{target}.delta.zip')
    if not delta.is_file():
        parser.error(f'同一個資料夾內需要 {delta.name}。')
    print(apply(args.seed, delta, args.out))


if __name__ == '__main__':
    main()
