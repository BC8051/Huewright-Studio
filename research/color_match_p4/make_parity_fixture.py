import sys, numpy as np, json
sys.path.insert(0, '/home/claude/wt-p4')
from research.color_match_p4 import p4 as R
fr = json.load(open('/home/claude/wt-p4/research/color_match_p4/p4_frozen.json'))
def T(d): return R.Tuning(**{k: tuple(v) if isinstance(v, list) else v for k, v in d.items()})
def img(seed, cast):
    rng = np.random.default_rng(seed)
    base = rng.uniform(0, 1, (6, 8, 3))
    import cv2
    x = cv2.resize(base.astype(np.float32), (48, 36), interpolation=cv2.INTER_CUBIC)
    x = np.clip(x * np.array(cast), 0, 1)
    return np.rint(x * 65535).astype(np.uint16)
origs = [img(i, (1, 1, 1)) for i in range(5)]
refs = [np.rint(np.clip((o / 65535.) ** .8 * np.array([1.05, 1., .9]), 0, 1) * 65535).astype(np.uint16) for o in origs]
target = img(99, (1, .95, 1.05))
out = {}
for mode, originals, tun in (('paired', origs, fr['variants']['p4p']['tuning']), ('unpaired', None, fr['variants']['p4u']['tuning'])):
    for k in (1, 3, 5):
        st = R.estimate(refs[:k], None if originals is None else originals[:k], tuning=T(tun))
        y, _ = R.render(target, st, R.Controls(), None, T(tun))
        out[f'{mode}_{k}'] = y
np.savez_compressed(sys.argv[1], target=target, refs=np.stack(refs), origs=np.stack(origs), **out)
print({k: v.mean() for k, v in out.items()})
