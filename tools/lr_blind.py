"""Task B step 3: offline blind A/B page, Lightroom vs ToneRelay (v2 focus at the matched Amount).

One self-contained HTML file (images embedded) for the owner only; never published.
Per photo: the whole frame and four 100 % crops (face, subject edge, background next to the subject,
far background), chosen automatically from ToneRelay's analysis planes. A/B sides are random per pair.
"""
import base64
import io
import json
import random
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageCms

root, work, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
variant = sys.argv[4] if len(sys.argv) > 4 else 'tr-eq'
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lr_render import PHOTOS  # noqa: E402

SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB'))
CROP = 560
rng = random.Random(20261218)


def load(path):
    with Image.open(path) as im:
        icc = im.info.get('icc_profile')
        im = im.convert('RGB')
        if icc and b'sRGB' not in icc[:200]:
            im = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(icc)), SRGB)
        return np.asarray(im)


def b64(rgb, quality=86):
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, 'JPEG', quality=quality)
    return 'data:image/jpeg;base64,' + base64.b64encode(buf.getvalue()).decode()


def crop(img, cx, cy):
    h, w = img.shape[:2]
    x = int(np.clip(cx - CROP // 2, 0, w - CROP))
    y = int(np.clip(cy - CROP // 2, 0, h - CROP))
    return img[y:y + CROP, x:x + CROP]


def points(pid, shape):
    """Crop centres in full-resolution pixels."""
    h, w = shape
    p = np.load(work / pid / 'planes.npz')
    sub = cv2.resize(p['subject'], (w // 8, h // 8))
    mask = (sub > .5).astype(np.uint8)
    out = []
    faces = p['faces']
    if len(faces):
        x, y, bw, bh = faces[0]
        out.append(('臉部', (x + bw / 2) * w, (y + bh / 2) * h))
    ys, xs = np.nonzero(mask)
    top = ys.min() if ys.size else h // 16
    # Subject edge: boundary pixel in the upper half of the subject (hair, shoulders) with most texture.
    edge = (cv2.dilate(mask, np.ones((3, 3), np.uint8)) - mask) > 0
    small = cv2.resize(cv2.cvtColor(load(work / pid / 'original.jpg'), cv2.COLOR_RGB2GRAY), (w // 8, h // 8)).astype(np.float32)
    energy = np.abs(cv2.Laplacian(small, cv2.CV_32F))
    band = edge & (np.arange(h // 8)[:, None] < top + (ys.max() - top) * .5 if ys.size else edge)
    if band.any():
        e = np.where(band, cv2.GaussianBlur(energy, (0, 0), 3), -1)
        yy, xx = np.unravel_index(np.argmax(e), e.shape)
        out.append(('主體邊緣（髮絲／輪廓）', xx * 8, yy * 8))
    # Background next to the subject: just outside the mask at mid height.
    near = (cv2.dilate(mask, np.ones((25, 25), np.uint8)) - cv2.dilate(mask, np.ones((9, 9), np.uint8))) > 0
    if near.any():
        yy, xx = np.nonzero(near)
        mid = np.argmin(np.abs(yy - (top + (ys.max() - top) * .6 if ys.size else h // 16)))
        out.append(('主體旁的背景（過渡）', xx[mid] * 8, yy[mid] * 8))
    # Far background: lowest subject probability far from the mask, upper part of the frame.
    far = cv2.distanceTransform((1 - mask).astype(np.uint8), cv2.DIST_L2, 5)
    far[h // 16:] *= .6
    yy, xx = np.unravel_index(np.argmax(far), far.shape)
    out.append(('遠背景（散景）', xx * 8, yy * 8))
    return out


items = []
for pid, (original, lr_name, _) in PHOTOS.items():
    tr_path = work / pid / f'{variant}.jpg'
    if not tr_path.is_file():
        continue
    lr = load(root / 'Lightroom' / lr_name)
    tr = load(tr_path)
    if tr.shape != lr.shape:
        tr = cv2.resize(tr, (lr.shape[1], lr.shape[0]), interpolation=cv2.INTER_AREA)
    h, w = lr.shape[:2]
    f = 1100 / max(h, w)
    small = lambda a: cv2.resize(a, (round(w * f), round(h * f)), interpolation=cv2.INTER_AREA)   # noqa: E731
    pairs = [('整張', small(lr), small(tr))]
    for label, cx, cy in points(pid, (h, w)):
        pairs.append((label, crop(lr, cx, cy), crop(tr, cx, cy)))
    for label, a_lr, b_tr in pairs:
        lr_is_a = rng.random() < .5
        a, b = (a_lr, b_tr) if lr_is_a else (b_tr, a_lr)
        items.append(dict(photo=pid, label=label, a=b64(a), b=b64(b), key=1 if lr_is_a else 0))
    print(pid, len(pairs), 'pairs', flush=True)

rng.shuffle(items)
keys = ''.join(str(i['key'] ^ (n % 2)) for n, i in enumerate(items))   # lightly hidden answer key
for i in items:
    del i['key']

html = """<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>鏡頭模糊盲測 · Lightroom vs ToneRelay（私人）</title>
<style>
:root{--bg:#16171a;--panel:#202227;--line:#33363d;--text:#e8e6e1;--dim:#9a9890;--acc:#e0a050}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.6 -apple-system,"PingFang TC","Noto Sans TC","Microsoft JhengHei",sans-serif}
header{position:sticky;top:0;z-index:5;background:rgba(22,23,26,.96);border-bottom:1px solid var(--line);padding:12px 20px;display:flex;gap:16px;align-items:center;flex-wrap:wrap}
header h1{font-size:16px;margin:0;font-weight:600}.dim{color:var(--dim)}
.bar{flex:1;min-width:160px;height:6px;background:var(--line);border-radius:3px;overflow:hidden}.bar i{display:block;height:100%;background:var(--acc);width:0}
main{max-width:1240px;margin:0 auto;padding:20px}
.intro{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:16px 20px;margin-bottom:20px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:16px;margin-bottom:18px}
.card h2{font-size:15px;margin:0 0 10px;font-weight:600}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.pair figure{margin:0;position:relative}.pair img{width:100%;display:block;border-radius:6px;background:#000;cursor:zoom-in}
.pair figcaption{position:absolute;left:8px;top:8px;background:rgba(0,0,0,.65);padding:2px 10px;border-radius:5px;font-weight:600}
.choices{display:flex;gap:8px;margin-top:12px;flex-wrap:wrap}
button{background:#2b2e35;color:var(--text);border:1px solid var(--line);border-radius:7px;padding:8px 16px;font:inherit;cursor:pointer}
button:hover{border-color:var(--acc)}button.on{background:var(--acc);border-color:var(--acc);color:#1a1a1a;font-weight:600}
input.note{flex:1;min-width:200px;background:#17181b;border:1px solid var(--line);border-radius:7px;color:var(--text);padding:8px 10px;font:inherit}
.reveal{display:none;margin-top:10px;color:var(--acc)}.done .reveal{display:block}
.actions{display:flex;gap:10px;flex-wrap:wrap;margin:24px 0}
table{border-collapse:collapse;width:100%;margin-top:10px}td,th{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left}
#zoom{position:fixed;inset:0;background:rgba(0,0,0,.92);display:none;align-items:center;justify-content:center;z-index:10;cursor:zoom-out}#zoom img{max-width:96vw;max-height:96vh}
</style></head><body>
<header><h1>鏡頭模糊盲測</h1><span class="dim" id="count"></span><div class="bar"><i id="prog"></i></div>
<button id="revealBtn">揭曉答案</button><button id="exportBtn">匯出結果 JSON</button></header>
<main>
<div class="intro"><b>怎麼做：</b>每一組 A、B 一個是 Lightroom 鏡頭模糊（主體自動、模糊 65），一個是 ToneRelay（自動對焦 v2，模糊量已盡量對齊 Lightroom 的強度）。左右是隨機的。
選你覺得<b>看起來比較自然、比較像真實鏡頭</b>的那一張；看不出差別就選「差不多」。可以點圖片放大。全部選完再按「揭曉答案」。
<br><span class="dim">私人檔案：照片內嵌在這個 HTML 裡，請不要上傳或分享。部分照片 ToneRelay 開到最大模糊量（1.0）仍比 Lightroom 弱，那幾組的強度不完全相同。</span></div>
<div id="list"></div>
<div class="actions"><button id="revealBtn2">揭曉答案</button><button id="exportBtn2">匯出結果 JSON</button></div>
<div id="summary"></div>
</main><div id="zoom"><img alt=""></div>
<script>
const ITEMS=__ITEMS__;const K="__KEYS__";
const lrIsA=i=>((+K[i])^(i%2))===1;
const votes=ITEMS.map(()=>({pick:null,note:''}));
const list=document.getElementById('list');
ITEMS.forEach((it,i)=>{const c=document.createElement('div');c.className='card';
c.innerHTML=`<h2>${i+1}. ${it.label} <span class="dim">· ${it.photo}</span></h2>
<div class="pair"><figure><img src="${it.a}" alt="A"><figcaption>A</figcaption></figure><figure><img src="${it.b}" alt="B"><figcaption>B</figcaption></figure></div>
<div class="choices"><button data-v="A">A 比較好</button><button data-v="=">差不多</button><button data-v="B">B 比較好</button>
<input class="note" placeholder="（選填）哪裡不自然？例如髮絲、邊緣光暈、過渡太硬"></div><div class="reveal"></div>`;
c.querySelectorAll('button').forEach(b=>b.onclick=()=>{votes[i].pick=b.dataset.v;c.querySelectorAll('button').forEach(x=>x.classList.toggle('on',x===b));update()});
c.querySelector('input').oninput=e=>votes[i].note=e.target.value;
c.querySelectorAll('img').forEach(im=>im.onclick=()=>{const z=document.getElementById('zoom');z.firstChild.src=im.src;z.style.display='flex'});
list.appendChild(c)});
document.getElementById('zoom').onclick=e=>e.currentTarget.style.display='none';
function update(){const n=votes.filter(v=>v.pick).length;document.getElementById('count').textContent=`已選 ${n} / ${ITEMS.length}`;document.getElementById('prog').style.width=(100*n/ITEMS.length)+'%'}
function verdict(i){const v=votes[i].pick;if(!v)return null;if(v==='=')return 'tie';return (v==='A')===lrIsA(i)?'lightroom':'tonerelay'}
function reveal(){const n=votes.filter(v=>v.pick).length;if(n<ITEMS.length&&!confirm(`還有 ${ITEMS.length-n} 組沒選，確定要揭曉嗎？`))return;
const cards=list.children;const tally={lightroom:0,tonerelay:0,tie:0};const by={};
ITEMS.forEach((it,i)=>{cards[i].classList.add('done');const lr=lrIsA(i)?'A':'B';const w=verdict(i);
cards[i].querySelector('.reveal').textContent=`Lightroom 是 ${lr}，ToneRelay 是 ${lr==='A'?'B':'A'}`+(w?` · 你選了${w==='tie'?'差不多':w==='lightroom'?' Lightroom':' ToneRelay'}`:'');
if(w){tally[w]++;by[it.label]=by[it.label]||{lightroom:0,tonerelay:0,tie:0};by[it.label][w]++}});
let rows=Object.entries(by).map(([k,v])=>`<tr><td>${k}</td><td>${v.lightroom}</td><td>${v.tonerelay}</td><td>${v.tie}</td></tr>`).join('');
document.getElementById('summary').innerHTML=`<div class="card"><h2>結果</h2>Lightroom 較好 ${tally.lightroom} · ToneRelay 較好 ${tally.tonerelay} · 差不多 ${tally.tie}
<table><tr><th>位置</th><th>Lightroom 較好</th><th>ToneRelay 較好</th><th>差不多</th></tr>${rows}</table>
<p class="dim">按「匯出結果 JSON」把檔案傳回來，我會依位置找出最需要改的地方。</p></div>`;
document.getElementById('summary').scrollIntoView({behavior:'smooth'})}
function exportJSON(){const data=ITEMS.map((it,i)=>({photo:it.photo,label:it.label,pick:votes[i].pick,lightroom_side:lrIsA(i)?'A':'B',winner:verdict(i),note:votes[i].note}));
const blob=new Blob([JSON.stringify({kind:'lens-blur-blind-ab',variant:'__VARIANT__',answers:data},null,1)],{type:'application/json'});
const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='lens-blur-blind-results.json';a.click()}
['revealBtn','revealBtn2'].forEach(id=>document.getElementById(id).onclick=reveal);
['exportBtn','exportBtn2'].forEach(id=>document.getElementById(id).onclick=exportJSON);update();
</script></body></html>"""
html = html.replace('__ITEMS__', json.dumps(items)).replace('__KEYS__', keys).replace('__VARIANT__', variant)
out.write_text(html, encoding='utf-8')
print('wrote', out, round(out.stat().st_size / 2**20, 1), 'MiB', len(items), 'pairs')
