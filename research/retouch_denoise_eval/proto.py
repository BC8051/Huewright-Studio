"""Mechanism check on made-up scenes with known truth (not photographs): the V2 skin band step on cloth, a smooth-surface step on a backdrop."""
import sys, time; sys.path.insert(0, '/home/claude/repo/studio')
import numpy as np, cv2
from tone_relay.portrait_v2 import skin
rng = np.random.default_rng(3); H, W = 1400, 1400; yy, xx = np.mgrid[:H, :W].astype(np.float32)
B = lambda x, s: cv2.GaussianBlur(x.astype(np.float32), (0, 0), s)
proj = lambda out, ref, m: float((out[m]*ref[m]).sum() / (ref[m]**2).sum())
def creases(n, width, amp):
    z = np.zeros((H, W), np.float32)
    for _ in range(n):
        p = rng.uniform(0, W, 2); a = rng.uniform(0, np.pi); L = rng.uniform(150, 420); t = np.linspace(-1, 1, 40)
        q = np.stack([p[0]+t*L*np.cos(a)+30*np.sin(3*t), p[1]+t*L*np.sin(a)+30*np.cos(2*t)], 1).astype(np.int32)
        one = np.zeros_like(z); cv2.polylines(one, [q], False, 1., 3); one = B(one, width); one /= one.max(); z += rng.choice([-1, 1])*amp*(one - .6*np.roll(one, 9, 0))
    return z
# cloth
weave = .018*(np.sin(xx*2*np.pi/5)*np.sin(yy*2*np.pi/5)) + .008*rng.normal(size=(H, W))
body = .10*np.sin((xx+.3*yy)/W*np.pi*1.6)
seam = -.16*np.exp(-.5*((xx-900-.05*yy)/2.2)**2)
pleat = np.where((xx > 1050) & (xx < 1300), .10*np.sign(np.sin((xx-1050)/250*np.pi*8)), 0).astype(np.float32)
cr = creases(26, 7, .055); base = .52+body+weave+seam+pleat
rgb = lambda y: np.clip(np.stack([y*1.0, y*.93, y*.88], -1), 0, 1).astype(np.float32)
unit = 300.; w = np.ones((H, W), np.float32)
for amt, even in ((1., 0.), (1., 1.)):
    t = time.time(); d = skin.correction(rgb(base+cr), w, unit, amt, even)[..., 0]; dt = time.time()-t
    out = base+cr+d; plain = (xx < 850); hp = weave - B(weave, 3)
    print('cloth amount', amt, 'even', even, '| crease left %.2f' % proj(B(out-base, 2), B(cr, 2), plain & (np.abs(cr) > .01)), 'weave kept %.2f' % proj(out-B(out, 3), hp, plain),
          'seam kept %.2f' % proj(out-B(out, 12), seam-B(seam, 12), np.abs(xx-900-.05*yy) < 8), 'pleats kept %.2f' % proj(B(out-out[:, 1050:1300].mean(1, keepdims=True), 1), pleat, pleat != 0),
          'body shading kept %.2f' % proj(B(out, 60)-B(out, 60)[plain].mean(), B(base, 60)-B(base, 60)[plain].mean(), plain & (xx < 700)), '%.1fs' % dt)
# backdrop
truth = .62-.16*(((xx-600)/W)**2+((yy-500)/H)**2); grain = .010*rng.normal(size=(H, W)); folds = creases(9, 26, .05); dust = np.zeros((H, W), np.float32)
for _ in range(60): cv2.circle(dust, tuple(int(v) for v in rng.uniform(20, W-20, 2)), int(rng.integers(2, 5)), float(rng.choice([-.12, .10])), -1)
person = ((xx-700)/230)**2+((yy-1000)/480)**2 < 1; img = truth+grain+folds+B(dust, .8); img = np.where(person, .3+.2*np.sin(xx/40), img).astype(np.float32)
m = (cv2.dilate(person.astype(np.uint8), np.ones((25, 25), np.uint8)) == 0); t = time.time()
s = B(img, 2.); r = np.abs(s-cv2.medianBlur(s, 5)); k = 8; small = lambda a: cv2.resize(a.astype(np.float32), (W//k, H//k), interpolation=cv2.INTER_AREA)
v, u = np.mgrid[:H//k, :W//k]/np.array([H/k, W/k]).reshape(2, 1, 1); A = np.stack([u**i*v**j for i in range(5) for j in range(5-i)], -1); z = small(img); wt = (small(m) > .99).astype(float)
for _ in range(12):
    c = np.linalg.lstsq(A[wt > 0]*wt[wt > 0][:, None], z[wt > 0]*wt[wt > 0], rcond=None)[0]; e = z-A@c; wt = (small(m) > .99)/(1+(e/.012)**2)
fit = cv2.resize((A@c).astype(np.float32), (W, H), interpolation=cv2.INTER_CUBIC); lo = B(img*m, 4)/np.maximum(B(m, 4), 1e-3); hi = img-lo
spot = np.abs(hi) > 4*1.4826*np.median(np.abs(hi[m])); spot = cv2.dilate(spot.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
hi2 = np.where(spot, rng.permutation(hi[m & ~spot])[:1] * 0 + np.std(hi[m & ~spot])*rng.normal(size=hi.shape), hi); out = np.where(m, fit+hi2, img); dt = time.time()-t
rm = lambda a: float(np.sqrt((a[m]**2).mean()))
print('backdrop unevenness (wider than 6 px) %.4f -> %.4f' % (rm(B((img-truth)*m, 6)), rm(B((out-truth)*m, 6))), '| dust left %.2f' % proj(out-truth, B(dust, .8), m & (np.abs(dust) > .05)), 'grain %.4f -> %.4f' % (np.std((img-B(img, 2))[m & (dust == 0)]), np.std((out-B(out, 2))[m & (dust == 0)])), 'person changed', float(np.abs(out-img)[person].max()), '%.1fs' % dt)
g = lambda a: (np.clip(a, 0, 1)*255).astype(np.uint8)
cv2.imwrite('/home/claude/out/proto.png', np.hstack([g(base+cr), g(base+cr+skin.correction(rgb(base+cr), w, unit, 1., 0.)[..., 0]), g(img*1.2), g(out*1.2)])[::2, ::2])
