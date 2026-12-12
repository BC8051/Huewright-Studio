"""Check that the draft contains the exact ZIPs produced by the native builders."""
from hashlib import file_digest
import json
from pathlib import Path
import sys


def verify(draft, evidence, commit):
    release = json.loads(draft.read_text(encoding='utf-8'))
    if not release['draft'] or release['target_commitish'] != commit:
        raise ValueError('Draft release does not target the tested commit')
    assets = {item['name']: item for item in release['assets']}
    checksums = []
    for target in ('Mac_AppleSilicon', 'Mac_Intel', 'Windows_x64'):
        manifest_path = evidence / f'{target}.json'
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        record, = manifest['files']
        expected = f'ToneRelay_2.1.0_{target}.zip'
        asset = assets[expected]
        if (record['file'] != expected or asset['state'] != 'uploaded'
                or asset['size'] != record['size_bytes'] or asset['digest'] != f"sha256:{record['sha256']}"):
            raise ValueError(f'Uploaded asset does not match build output: {expected}')
        with manifest_path.open('rb') as read:
            manifest_digest = file_digest(read, 'sha256').hexdigest()
        if assets[manifest_path.name]['digest'] != f'sha256:{manifest_digest}':
            raise ValueError(f'Uploaded manifest does not match: {manifest_path.name}')
        if assets[f'{target}-test.txt']['size'] == 0:
            raise ValueError(f'Missing runtime test evidence: {target}')
        checksums.append(f"{record['sha256']}  {expected}")
    (evidence / 'SHA256SUMS.txt').write_text('\n'.join(checksums) + '\n', encoding='ascii')


if __name__ == '__main__':
    verify(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
