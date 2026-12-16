"""P3 frozen test data: new seeds, new looks (two with a spatial vignette), multi-reference pools.

    python -m research.color_match_p3.data freeze OUT_DIR     # writes manifest_p3dev.json, manifest_p3blind.json

p3dev   seeds 130000+, P1 development looks (+ a vignetted dev look)  -> method development
p3blind seeds 131000+, five looks never used in P0-P2                  -> frozen, evaluated once

Every target has a pool of seven references rendered from other scenes:
  r0..r3 same camera, same look           (k = 1, 2, 3 use r0.., k = 5 uses r0..r4)
  r4     another camera, same look
  r5     same camera, ungraded             (contamination)
  r6     same camera, a different look     (contamination)
The ground truth is the target rendered through the same look.
"""
from __future__ import annotations

from hashlib import sha256
import json
import sys
from pathlib import Path

import numpy as np

from research.color_match_p1 import synth as S
from research.color_match_p2 import bench2  # noqa: F401  registers the P2 blind looks in S.LOOKS

HERE = Path(__file__).resolve().parent
SIZE = (360, 270)
CAMERAS = ('nikon', 'sigma', 'gauss')


def vignette(x, amount, start=.35, stop=1.15):
    """Display-referred radial darkening (a local, not a global, operation)."""
    h, w = x.shape[:2]
    yy, xx = np.mgrid[:h, :w].astype(np.float32)
    rho = np.hypot((xx + .5) / w * 2 - 1, (yy + .5) / h * 2 - 1) / np.sqrt(2) * 1.414
    t = np.clip((rho - start) / (stop - start), 0, 1)
    f = 1 - amount * t * t * (3 - 2 * t)
    return x * f[..., None]


def _register():
    L, curve, sat, split = S.LOOKS, S._curve, S._sat, S._split
    gains = lambda r, g, b: np.array([r, g, b], np.float32)
    new = {
        # P3 blind looks: defined here, never used for development
        'tobacco': lambda x: sat(split(curve(x, [(0, .05), (.5, .5), (1, .95)]), (.03, .012, -.02), (.04, .02, -.035)), .8),
        'nordic': lambda x: sat(split(curve(x, [(0, .04), (.5, .5), (1, .93)]), (-.02, .01, .03), (-.01, .005, .02)), .82),
        'magenta_dusk': lambda x: split(curve(x, [(0, 0), (.3, .26), (.7, .74), (1, .98)]), (-.01, -.015, .04), (.045, -.02, .01)),
        'punchy_warm_vig': lambda x: vignette(sat(curve(x, [(0, 0), (.25, .19), (.75, .83), (1, 1)]), 1.2) * gains(1.05, 1., .92), .32),
        'faded_teal_vig': lambda x: vignette(split(curve(x, [(0, .08), (.5, .5), (1, .94)]), (-.03, .02, .02), (.02, .01, -.01)), .25),
        # dev-only vignette variant (for developing the local estimator)
        'warm_fade_vig': lambda x: vignette(L['warm_fade'](x), .3),
    }
    for k, v in new.items():
        L.setdefault(k, v)


_register()
P3_BLIND_LOOKS = ('tobacco', 'nordic', 'magenta_dusk', 'punchy_warm_vig', 'faded_teal_vig')
P3_DEV_LOOKS = S.DEV_LOOKS + ('warm_fade_vig',)
VIGNETTED = {'punchy_warm_vig': .32, 'faded_teal_vig': .25, 'warm_fade_vig': .3}
BANK = P3_BLIND_LOOKS + P3_DEV_LOOKS + S.HOLD_LOOKS + bench2.P2_BLIND_LOOKS + ('identity',)


def specs(split):
    rng = np.random.default_rng({'p3dev': 1301, 'p3blind': 1311}[split])
    n, s0 = {'p3dev': (12, 130000), 'p3blind': (14, 131000)}[split]
    out = []
    for i in range(n):
        out.append(S.SceneSpec(s0 + i, float(rng.choice([0., .4, .8, 1.2, 1.55])), str(rng.choice(list(S.WIGS))),
                               str(rng.choice(['black', 'white', 'red', 'navy', 'grey', 'green', 'yellow'])),
                               str(rng.choice(['outdoor', 'indoor', 'backlit', 'mixed'])),
                               str(rng.choice(CAMERAS)), str(rng.choice(['D50', 'D65', 'D75', 'A', 'K3200', 'K4300'])),
                               float(rng.choice([0, 0, 25, -25])), SIZE))
    return out


def pool(spec):
    rng = np.random.default_rng(spec.seed * 5 + 3)
    other_cam = str(rng.choice([c for c in CAMERAS if c != spec.camera]))
    out = []
    for i in range(7):
        out.append(S.SceneSpec(spec.seed * 17 + 211 + i, float(rng.choice([0., .4, .8, 1.2, 1.55])),
                               str(rng.choice(list(S.WIGS))),
                               str(rng.choice(['black', 'white', 'red', 'green', 'navy', 'grey', 'yellow'])),
                               str(rng.choice(['outdoor', 'indoor', 'backlit', 'mixed'])),
                               other_cam if i == 4 else spec.camera,
                               str(rng.choice(['D50', 'D65', 'D75', 'A', 'K3200', 'K4300'])), 0., SIZE))
    return out


def looks(split):
    return P3_DEV_LOOKS if split == 'p3dev' else P3_BLIND_LOOKS


def other_look(look, split):
    choices = [x for x in looks(split) if x != look]
    return choices[sum(map(ord, look)) % len(choices)]


CASES = (('k1', (0,)), ('k2', (0, 1)), ('k3', (0, 1, 2)), ('k5', (0, 1, 2, 3, 4)),
         ('xcam1', (4,)), ('contaminated', (0, 1, 2, 5, 6)))


def ref_look(index, look, split):
    return 'identity' if index == 5 else other_look(look, split) if index == 6 else look


def digest(image):
    return sha256(np.ascontiguousarray(image).tobytes()).hexdigest()


def manifest(split):
    rows = []
    for spec in specs(split):
        target = S.render(spec)
        refs = [S.render(r) for r in pool(spec)]
        rows.append(dict(scene=spec.seed, camera=spec.camera, key=spec.key, setting=spec.setting,
                         skin_tone=spec.skin_tone, sha=digest(target.image), refs=[digest(r.image) for r in refs],
                         ref_cameras=[r.spec.camera for r in refs]))
    return dict(split=split, size=list(SIZE), looks=list(looks(split)), cases=[c for c, _ in CASES],
                contamination={'r5': 'ungraded', 'r6': 'different look'}, scenes=rows)


def check(split, folder=HERE):
    """Recompute and compare against the frozen manifest (fails loudly on drift)."""
    frozen = json.loads((Path(folder) / f'manifest_{split}.json').read_text())
    now = manifest(split)
    if frozen['scenes'] != now['scenes']:
        raise RuntimeError(f'{split}: rendered data differ from the frozen manifest')
    return frozen


if __name__ == '__main__':
    if sys.argv[1] == 'freeze':
        out = Path(sys.argv[2])
        for split in ('p3dev', 'p3blind'):
            path = out / f'manifest_{split}.json'
            if path.exists():
                raise SystemExit(f'{path} exists: a frozen manifest is never overwritten')
            path.write_text(json.dumps(manifest(split), indent=1) + '\n')
            print('froze', path)
