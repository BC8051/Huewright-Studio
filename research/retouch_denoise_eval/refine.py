import sys, json, gc, time; sys.path[:0] = ['/home/claude/tools', '/home/claude/repo/studio']
import numpy as np, cv2, rawpy
from bench import *
from tone_relay import raw_develop as rd
def sharpen(img, amount, radius=1.25):      # the app's own capture sharpening, on the finished 16-bit frame
    a = np.ascontiguousarray((np.clip(img, 0, 1)*65535+.5).astype(np.uint16)); noise = rd._detail_noise(a, radius); src = a.copy(); reach = rd._blur_reach(radius)
    for s in range(0, len(a), 192):
        e = min(s+192, len(a)); rd._sharpen_stripe(a, (s, e), (src[max(s-reach, 0):s].copy(), src[e:e+reach].copy()), amount*rd.SHARPEN_GAIN, radius, noise)
    return a.astype(np.float32)/65535
lp = lambda x, s=24: cv2.GaussianBlur(x, (0, 0), s)
nind = session('/home/claude/models/dt/nind/rawdenoise-nind/model_linear.onnx')
def model(src):
    r = src @ P2R.T; o, _ = tiled(nind, r, 512); return (o * (r.mean()/o.mean())) @ R2P.T
def anchored(p, src): return p + lp(src) - lp(p)          # large areas keep the develop's own light and colour
if __name__ == '__main__':
    C = {n: np.s_[y:y+N, x:x+N] for n, (y, x) in CROPS.items()}; cut = lambda im: {n: im[c].astype(np.float32)/65535 for n, c in C.items()}
    ref = cut(np.load('/home/claude/out/sim_125.npz', allow_pickle=True)['im']); gc.collect()
    cols = ['keep_fine', 'err_fine', 'keep_mid', 'err_mid', 'grain_flat', 'chroma_err', 'psnr', 'ssim']; sheets = {}
    for iso in (1250, 6400):
        d = np.load('/home/claude/out/sim_%d.npz' % iso, allow_pickle=True); im = d['im']; fl = d['floor'].item(); del d
        fr = {}
        for t, kw in (('none', dict(amount=0.)), ('2.5', dict(amount=.25)), ('luma50', dict(amount=.25, luminance=.5))):
            w = raw_clean.finish(im.copy(), fl, luma=PROPHOTO_LUMINANCE, **kw); fr[t] = cut(w); del w; gc.collect()
        del im; gc.collect(); tab = {}; bias = {}
        for n in CROPS:
            R = disp(ref[n]); p = model(fr['none'][n]); q = anchored(p, fr['none'][n]); b = fr['2.5'][n]
            o = {'2.5+s40': sharpen(disp(b), .4), 'luma50+s40': sharpen(disp(fr['luma50'][n]), .4), 'nind': disp(p), 'nind_anchor': disp(q)}
            m = q*.85 + b*.15; o['anch85'] = disp(m); o['anch85+s40'] = sharpen(disp(m), .4); o['anch85+s80'] = sharpen(disp(m), .8)
            Rs = sharpen(R, .4)
            _, b1, b2 = bands(R); act = cv2.GaussianBlur((b1+b2)**2, (0, 0), 8); flat = act < np.percentile(act, 15); tex = act > np.percentile(act, 60)
            tab[n] = {k: score(v, Rs if '+s' in k else R, flat, tex) for k, v in o.items()}
            lab = lambda x: lp(cv2.cvtColor(x, cv2.COLOR_RGB2LAB), 20)
            bias[n] = {k: np.round(np.abs(lab(o[k])-lab(R)).mean((0, 1)), 2).tolist() for k in ('nind', 'nind_anchor')}
            for k in ('2.5+s40', 'luma50+s40', 'anch85+s40'): sheets[f'{iso}|{n}|{k}'] = o[k]
            sheets[f'{iso}|{n}|ref'] = Rs
        print('ISO', iso, 'large-area |L a b| error', json.dumps(bias)); print('%-12s' % '', *('%10s' % c for c in cols))
        for k in o: print('%-12s' % k, *('%10.3f' % np.mean([tab[n][k][c] for n in CROPS]) for c in cols))
        json.dump(tab, open('/home/claude/out/refine_%d.json' % iso, 'w'))
    np.savez('/home/claude/out/sheets.npz', **{k: (v*255+.5).clip(0, 255).astype(np.uint8) for k, v in sheets.items()})
