"""Denoisers on the known-truth X-T5 frames. Every candidate gets the same linear ProPhoto frame; every result is
compared with the ISO 125 frame after the same plain display curve."""
import sys, time, json; sys.path.insert(0, '/home/claude/repo/studio')
import numpy as np, cv2, onnxruntime as ort
from tone_relay import raw_clean
from tone_relay.raw_develop import PROPHOTO_LUMINANCE, PROPHOTO_TO_SRGB
P2S = PROPHOTO_TO_SRGB.astype(np.float64)
S2R = np.array([[.627404, .329283, .043313], [.069097, .919540, .011362], [.016391, .088013, .895595]])
P2R = (S2R @ P2S).astype(np.float32); R2P = np.linalg.inv(S2R @ P2S).astype(np.float32)
GAIN = 2.6      # the file is about 1.4 stops dark: the same lift for every picture
def disp(p):    # linear ProPhoto 0..1 -> sRGB display 0..1
    x = np.clip((p * GAIN) @ P2S.T.astype(np.float32), 0, None); x = x / (1 + .25 * x) * 1.0
    x = np.clip(x, 0, 1); return np.where(x <= .0031308, 12.92 * x, 1.055 * x ** (1 / 2.4) - .055).astype(np.float32)
def session(path):
    o = ort.SessionOptions(); o.intra_op_num_threads = 2
    return ort.InferenceSession(path, o, providers=['CPUExecutionProvider'])
def tiled(s, x, T, O=64):
    h, w, _ = x.shape; st = T - 2*O; out = np.empty_like(x); n = s.get_inputs()[0].name
    q = cv2.copyMakeBorder(x, O, T, O, T, cv2.BORDER_REFLECT_101); t = 0
    for y in range(0, h, st):
        for z in range(0, w, st):
            a = np.ascontiguousarray(q[y:y+T, z:z+T].transpose(2, 0, 1)[None]); t0 = time.time()
            r = s.run(None, {n: a})[0][0].transpose(1, 2, 0); t += time.time() - t0
            H, W = min(st, h-y), min(st, w-z); out[y:y+H, z:z+W] = r[O:O+H, O:O+W]
    return out, t
def srgb_lin(x): return np.where(x <= .04045, x/12.92, ((x+.055)/1.055)**2.4)
CROPS = {'roof': (1500, 4300), 'garden': (2900, 60), 'trees': (1700, 900), 'wall': (4000, 4300)}
N = 1152
def bands(x):
    g = cv2.cvtColor(x, cv2.COLOR_RGB2LAB)      # float sRGB 0..1 -> L 0..100
    L = g[..., 0]; b1 = L - cv2.GaussianBlur(L, (0, 0), 1.0); b2 = cv2.GaussianBlur(L, (0, 0), 1.0) - cv2.GaussianBlur(L, (0, 0), 2.5)
    return g, b1, b2
def score(out, ref, flat, tex):
    g, a1, a2 = bands(out); r, r1, r2 = bands(ref); o = {}
    for k, a, b in (('fine', a1, r1), ('mid', a2, r2)):
        s = float((a[tex]*b[tex]).sum() / (b[tex]**2).sum()); o['keep_'+k] = s
        o['err_'+k] = float(np.sqrt(((a[tex]-b[tex])**2).mean()) / np.sqrt((b[tex]**2).mean()))
    o['grain_flat'] = float(np.sqrt(np.mean((a1+a2)[flat]**2)))
    c = np.hypot(g[..., 1]-r[..., 1], g[..., 2]-r[..., 2]); o['chroma_err'] = float(np.sqrt((c**2).mean()))
    o['psnr'] = float(-10*np.log10(((out-ref)**2).mean()))
    from skimage.metrics import structural_similarity as ssim
    o['ssim'] = float(ssim(cv2.cvtColor(out, cv2.COLOR_RGB2GRAY), cv2.cvtColor(ref, cv2.COLOR_RGB2GRAY), data_range=1.))
    return o
if __name__ == '__main__':
    import gc
    iso = int(sys.argv[1]); C = {n: np.s_[y:y+N, x:x+N] for n, (y, x) in CROPS.items()}
    cut = lambda im: {n: im[c].astype(np.float32) / 65535 for n, c in C.items()}
    ref = cut(np.load('/home/claude/out/sim_125.npz', allow_pickle=True)['im']); gc.collect()
    d = np.load('/home/claude/out/sim_%d.npz' % iso, allow_pickle=True); im = d['im']; floor = d['floor'].item()
    frames = {}
    for tag, kw in (('none', dict(amount=0.)), ('2.5', dict(amount=.25)), ('luma25', dict(amount=.25, luminance=.25)),
                    ('luma50', dict(amount=.25, luminance=.5)), ('luma100', dict(amount=.25, luminance=1.))):
        t0 = time.time(); w = raw_clean.finish(im.copy(), floor, luma=PROPHOTO_LUMINANCE, **kw); frames[tag] = cut(w); del w; gc.collect()
    del im, d; gc.collect()
    nind = session('/home/claude/models/dt/nind/rawdenoise-nind/model_linear.onnx'); res = {}; keep = {}; secs = []
    for name in CROPS:
        R = disp(ref[name]); outs = {k: disp(v[name]) for k, v in frames.items()}; src = frames['none'][name]
        r = src @ P2R.T; o, sec = tiled(nind, r, 512); o *= r.mean() / o.mean(); p = o @ R2P.T; secs.append(sec)
        outs['nind'] = disp(p)
        for m in (.5, .7, .85): outs['nind%d' % (m*100)] = disp(p*m + frames['2.5'][name]*(1-m))
        # luminance of the model + part of the original grain, colour all from the model
        res[name] = outs; keep[name] = R
    del nind; gc.collect()
    naf = session('/home/claude/models/dt/nafnet/denoise-nafnet/model.onnx')
    for name in CROPS:
        o, sec = tiled(naf, res[name]['2.5'], 768); res[name]['nafnet'] = np.clip(o, 0, 1)
    table = {}
    for name in CROPS:
        R = keep[name]; Lr, b1, b2 = bands(R); act = cv2.GaussianBlur((b1+b2)**2, (0, 0), 8)
        flat = act < np.percentile(act, 15); tex = act > np.percentile(act, 60)
        table[name] = {k: score(v, R, flat, tex) for k, v in res[name].items()}
        table[name]['ref_grain'] = float(np.sqrt(np.mean((b1+b2)[flat]**2)))
    json.dump(table, open('/home/claude/out/bench_%d.json' % iso, 'w'), indent=1)
    np.savez('/home/claude/out/crops_%d.npz' % iso, **{f'{n}|{k}': (v*255+.5).clip(0, 255).astype(np.uint8) for n in CROPS for k, v in {**res[n], 'ref': keep[n]}.items()})
    cols = ['keep_fine', 'err_fine', 'keep_mid', 'err_mid', 'grain_flat', 'chroma_err', 'psnr', 'ssim']
    print('ISO', iso, 'nind s/MP', round(np.mean(secs) / (N*N/1e6), 2), 'ref grain', np.round([table[n]['ref_grain'] for n in CROPS], 2)); print('%-9s' % '', *('%10s' % q for q in cols))
    for k in res['roof']: print('%-9s' % k, *('%10.3f' % np.mean([table[n][k][q] for n in CROPS]) for q in cols))
