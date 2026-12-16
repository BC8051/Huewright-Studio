"""Isolated WCT2 inference worker (research only).

Imports only the reviewed MIT model definition (model.py, NAVER). Weights come from safetensors
produced with torch.load(weights_only=True). The whitening/colouring transform is implemented here
from the published equations (Li et al., NeurIPS 2017); the CC BY-NC-SA utils/ files are not used.
Protocol: one line per job on stdin, 'content.npy|style1.npy,style2.npy|out.npy', replies 'ok' or 'error ...'.
Multiple style images: their features are pooled before the colouring statistics are computed.
"""
import sys
from pathlib import Path
SRC, WEIGHTS = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(SRC))
import numpy as np
import torch
from safetensors.torch import load_file
from model import WaveEncoder, WaveDecoder

torch.set_num_threads(int(sys.argv[3]) if len(sys.argv) > 3 else 2)
enc, dec = WaveEncoder('cat5').eval(), WaveDecoder('cat5').eval()
for net, name in ((enc, 'wave_encoder_cat5_l4'), (dec, 'wave_decoder_cat5_l4')):
    state = load_file(WEIGHTS / f'{name}.safetensors')
    own = net.state_dict()
    # Fixed Haar filters are built by model.py (expanded, shared memory): check, do not copy.
    fixed = [k for k in state if any(t in k for t in ('.LL.', '.LH.', '.HL.', '.HH.'))]
    assert all(torch.allclose(state[k], own[k]) for k in fixed), 'checkpoint Haar filters differ'
    missing, unexpected = net.load_state_dict({k: v for k, v in state.items() if k not in fixed}, strict=False)
    assert not unexpected and set(missing) == set(fixed), (missing, unexpected)


def wct(content, styles, eps=1e-5):
    """content: 1xCxHxW; styles: list of 1xCxhxw. Returns 1xCxHxW."""
    c = content.squeeze(0).reshape(content.shape[1], -1).double()
    s = torch.cat([x.squeeze(0).reshape(x.shape[1], -1) for x in styles], 1).double()
    cmin, cmax = c.min(), c.max()
    cm, sm = c.mean(1, keepdim=True), s.mean(1, keepdim=True)
    cc, sc = c - cm, s - sm
    eye = torch.eye(c.shape[0], dtype=torch.float64)
    ce, cv = torch.linalg.eigh(cc @ cc.T / max(cc.shape[1] - 1, 1) + eye)
    se, sv = torch.linalg.eigh(sc @ sc.T / max(sc.shape[1] - 1, 1) + eye)
    ce, se = ce.clamp_min(eps), se.clamp_min(eps)
    whitened = cv @ torch.diag(ce.rsqrt()) @ cv.T @ cc
    coloured = sv @ torch.diag(se.sqrt()) @ sv.T @ whitened + sm
    return coloured.clamp(cmin, cmax).float().reshape(content.shape)


def features(x):
    skips, feats = {}, {'encoder': {}, 'decoder': {}}
    for level in (1, 2, 3, 4):
        x = enc.encode(x, skips, level)
        feats['encoder'][level] = x
    for level in (4, 3, 2):
        x = dec.decode(x, skips, level)
        feats['decoder'][level - 1] = x
    return feats, skips


@torch.no_grad()
def transfer(content, styles):
    style = [features(s) for s in styles]
    x, skips = content, {}
    for level in (1, 2, 3, 4):
        x = enc.encode(x, skips, level)
        x = wct(x, [f['encoder'][level] for f, _ in style])
    for key in ('pool1', 'pool2', 'pool3'):
        for comp in (0, 1, 2):
            skips[key][comp] = wct(skips[key][comp], [sk[key][comp] for _, sk in style])
    for level in (4, 3, 2, 1):
        if level in style[0][0]['decoder']:
            x = wct(x, [f['decoder'][level] for f, _ in style])
        x = dec.decode(x, skips, level)
    return x


def tensor(path):
    a = np.load(path).astype(np.float32) / 65535
    h, w = a.shape[:2]
    a = np.pad(a, ((0, -h % 16), (0, -w % 16), (0, 0)), mode='reflect')    # three wavelet poolings
    return torch.from_numpy(np.ascontiguousarray(a)).permute(2, 0, 1)[None]


for line in sys.stdin:
    try:
        c, s, o = line.strip().split('|')
        out = transfer(tensor(c), [tensor(p) for p in s.split(',')])
        img = out[0].permute(1, 2, 0).clamp(0, 1).numpy()
        h, w = np.load(c, mmap_mode='r').shape[:2]
        np.save(o, np.rint(img[:h, :w] * 65535).astype(np.uint16))
        print('ok', flush=True)
    except Exception as error:  # report, never crash the protocol
        print('error', repr(error)[:300], flush=True)
