"""Audit committed P1 receipts offline (no images, models or fixtures needed)."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INDEX = Path(__file__).with_name('EXPERIMENTS_P1.json')


def audit():
    index = json.loads(INDEX.read_text())
    for exp in index['experiments']:
        for file, expected in exp['receipts'].items():
            got = hashlib.sha256((ROOT / file).read_bytes()).hexdigest()
            if got != expected:
                raise ValueError(f'{file}: {got} != {expected}')
    res = ROOT / 'benchmarks/results/color-match-p1'
    covered = {Path(f).name for e in index['experiments'] for f in e['receipts']}
    if covered != {p.name for p in res.glob('*.json')}:
        raise ValueError('receipt coverage')
    for split in ('dev', 'holdout'):
        r = json.loads((res / f'{split}.json').read_text())
        if not r['replay_exact']:
            raise ValueError(f'{split} replay')
        manifest = json.loads((Path(__file__).with_name(f'manifest_{split}.json')).read_text())
        if {c['scene'] for c in r['cases']} != {s['name'] for s in manifest['scenes']}:
            raise ValueError(f'{split} scenes')
    p0 = json.loads((res / 'p0_rerun.json').read_text())
    if not p0['numeric_match']:
        raise ValueError('P0 numeric reproduction')
    print(f"{sum(len(e['receipts']) for e in index['experiments'])} P1 receipts verified; replay exact; "
          'frozen manifests match; P0 B reproduced numerically.')


if __name__ == '__main__':
    audit()
