"""Known-truth test for denoisers on an X-T5 mosaic: the CC0 ISO 125 file, and the same mosaic with the photon and
read noise of a higher ISO put in before the interpolation."""
import sys, time
sys.path.insert(0, '/home/claude/repo/studio')
import numpy as np, rawpy, cv2
F = '/home/claude/raw/X-T5.RAF'
XTRANS = np.array([[1,1,0,1,1,2],[1,1,2,1,1,0],[2,0,1,0,2,1],[1,1,2,1,1,0],[1,1,0,1,1,2],[0,2,1,2,0,1]])

def photon_transfer():
    raw = rawpy.imread(F); m = raw.raw_image_visible.astype(np.float32) - 1020
    # same-colour pairs two rows... X-Trans repeats every 6 px: difference between a site and the one 6 px right,
    # flat tiles only
    pts = []
    h, w = m.shape
    d = (m[:, 6:] - m[:, :-6]) / np.sqrt(2); a = (m[:, 6:] + m[:, :-6]) / 2
    # remove the local gradient with the second difference instead
    d2 = (m[:, :-12] - 2*m[:, 6:-6] + m[:, 12:]) / np.sqrt(6)
    for y in range(0, h-48, 48):
        for x in range(0, w-64, 48):
            for c in (0, 1, 2):
                pass
            t = d2[y:y+48, x:x+48]; g = m[y:y+48, x+6:x+54]
            k = np.zeros((48, 48), bool); ys = (np.arange(48)+y) % 6; xs = (np.arange(48)+x+6) % 6
            k = XTRANS[np.ix_(ys, xs)] == 1
            v = t[k]; pts.append((g[k].mean(), np.median(np.abs(v))**2 * 2.198))
    p = np.array(pts); out = []
    for lo, hi in zip(np.geomspace(60, 9000, 16)[:-1], np.geomspace(60, 9000, 16)[1:]):
        s = p[(p[:, 0] >= lo) & (p[:, 0] < hi)]
        if len(s) > 60: out.append((np.median(s[:, 0]), np.percentile(s[:, 1], 8), len(s)))
    out = np.array(out); A = np.stack([out[:, 0], np.ones(len(out))], 1); W = 1/out[:, 1]
    a, b = np.linalg.lstsq(A*W[:, None], out[:, 1]*W, rcond=None)[0]
    print(np.round(out, 1)); print('var = %.3f x + %.1f  -> %.2f e/DN' % (a, b, 1/a)); return a

def develop(iso, K, seed=7):
    from tone_relay.raw_develop import demosaic_options
    from tone_relay import raw_clean
    raw = rawpy.imread(F); view = raw.raw_image_visible
    if iso > 125:
        gain = iso / 125.; rng = np.random.default_rng(seed)
        e = np.maximum(view.astype(np.float32) - 1020, 0) * K / gain
        n = rng.poisson(e).astype(np.float32) + rng.normal(0, 2.0, e.shape).astype(np.float32)   # 2 e- read noise
        view[:] = np.clip(np.rint(n * gain / K + 1020), 0, 16383).astype(np.uint16)
    from tone_relay.raw_develop import SRGB_TO_PROPHOTO
    raw_clean.repair_outliers(raw, .25); floor = raw_clean.lift_darks(raw, None, SRGB_TO_PROPHOTO)
    t = time.time()
    im = raw.postprocess(no_auto_bright=True, use_camera_wb=True, highlight_mode=rawpy.HighlightMode.Blend, output_bps=16,
                         gamma=(1., 1.), user_flip=0, output_color=rawpy.ColorSpace.ProPhoto, **demosaic_options(raw))
    print(iso, 'demosaic', round(time.time()-t, 1), im.shape, 'floor', floor); return im, floor
if __name__ == '__main__':
    a = photon_transfer(); K = 1/a
    np.save('/home/claude/out/K.npy', K)
