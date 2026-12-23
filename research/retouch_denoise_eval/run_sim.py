import sys; sys.path[:0] = ['/home/claude/tools', '/home/claude/repo/studio']
import numpy as np, simulate as S
K = 1.46
for iso in (125, 1250, 6400):
    im, floor = S.develop(iso, K)
    np.savez('/home/claude/out/sim_%d.npz' % iso, im=im, floor=np.array(floor if floor is not None else np.nan, dtype=object), allow_pickle=True)
