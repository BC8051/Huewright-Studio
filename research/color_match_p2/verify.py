"""Audit committed P2 receipts offline."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def audit():
    idx = json.loads(Path(__file__).with_name('EXPERIMENTS_P2.json').read_text())
    n = 0
    for e in idx['experiments']:
        for f, sha in e['receipts'].items():
            if hashlib.sha256((ROOT / f).read_bytes()).hexdigest() != sha:
                raise ValueError(f)
            n += 1
    covered = {Path(f).name for e in idx['experiments'] for f in e['receipts']}
    if covered != {p.name for p in (ROOT / 'benchmarks/results/color-match-p2').glob('*.json')}:
        raise ValueError('coverage')
    rm = json.loads((ROOT / 'benchmarks/results/color-match-p2/repeat_matrix.json').read_text())
    if not rm['all_passed']:
        raise ValueError('repeat matrix')
    print(f'{n} P2 receipts verified; repeat matrix passed.')


if __name__ == '__main__':
    audit()
