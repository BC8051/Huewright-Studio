"""P4 splits: fixed by the SHA-256 of each FiveK file name, decided before any P4 candidate exists.

    python -m research.color_match_p4.splits freeze DATA_DIR       # writes manifest_fivek.json (refuses to overwrite)
    python -m research.color_match_p4.splits check DATA_DIR

dev 40 % (development), val 30 % (selection and freezing of hyper-parameters), holdout 30 %
(scored once, after candidates and thresholds are frozen). References for a target always come
from the target's own split and the same expert, never the target itself.
"""
from __future__ import annotations

from hashlib import sha256
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
EXPERTS = ('a', 'c', 'e')
KS = (1, 3, 5, 10, 15, 20)


def split_of(name):
    v = int(sha256(name.encode()).hexdigest()[:8], 16) % 10
    return 'dev' if v < 4 else 'val' if v < 7 else 'holdout'


def names(index, split):
    return sorted(n for n, it in index.items() if split_of(n) == split
                  and all(it['experts'].get(e, {}).get('sha_expert') for e in EXPERTS))


def references(target, pool, k, salt=''):
    """Deterministic k references from the pool (target excluded)."""
    others = [n for n in pool if n != target]
    rng = np.random.default_rng(int(sha256((target + salt).encode()).hexdigest()[:8], 16))
    return [others[i] for i in rng.permutation(len(others))[:k]]


def freeze(data, out=HERE / 'manifest_fivek.json'):
    if out.exists():
        raise SystemExit(f'{out} exists: a frozen manifest is never overwritten')
    index = json.loads((Path(data) / 'fivek_index.json').read_text())
    manifest = dict(rule='sha256(name)[:8] % 10: 0-3 dev, 4-6 val, 7-9 holdout', experts=EXPERTS, ks=KS,
                    splits={s: {n: {'license': index[n]['license'], 'subject': index[n]['subject'],
                                    'location': index[n]['location'], 'light': index[n]['light'], 'time': index[n]['time'],
                                    'sha_orig': index[n]['experts']['c']['sha_orig'],
                                    **{f'sha_{e}': index[n]['experts'][e]['sha_expert'] for e in EXPERTS}}
                                for n in names(index, s)} for s in ('dev', 'val', 'holdout')})
    out.write_text(json.dumps(manifest, indent=1) + '\n')
    print({s: len(v) for s, v in manifest['splits'].items()})


def check(data, path=HERE / 'manifest_fivek.json'):
    """Verify the stored images still match the frozen hashes (fails loudly)."""
    from PIL import Image
    manifest = json.loads(path.read_text())
    bad = 0
    for split, items in manifest['splits'].items():
        for n, it in items.items():
            for key, suffix in [('sha_orig', 'orig')] + [(f'sha_{e}', e) for e in EXPERTS]:
                img = np.asarray(Image.open(Path(data) / 'img' / f'{n}_{suffix}.png'))
                bad += sha256(img.tobytes()).hexdigest() != it[key]
    if bad:
        raise RuntimeError(f'{bad} images differ from the frozen manifest')
    return manifest


if __name__ == '__main__':
    {'freeze': freeze, 'check': check}[sys.argv[1]](sys.argv[2])
