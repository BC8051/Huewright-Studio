import numpy as np, cv2
for iso in (1250, 6400):
    z = np.load('/home/claude/out/crops_%d.npz' % iso); r = {}
    for k in ('2.5', 'luma50', 'nind85', 'nafnet', 'ref'):
        n = 0
        for c in ('roof', 'garden', 'trees', 'wall'):
            lab = cv2.cvtColor(z[f'{c}|{k}'].astype(np.float32)/255, cv2.COLOR_RGB2LAB); d = [lab[..., i]-cv2.medianBlur(lab[..., i], 5) for i in (1, 2)]
            n += int((np.hypot(*d) > 8).sum())
        r[k] = round(n / (4*1152*1152/1e6))
    print(iso, 'isolated colour dots per MP', r)
