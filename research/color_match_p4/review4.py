"""Blind HTML review for P4 (real photographs; AdobeMIT-licensed FiveK images only).

    python -m research.color_match_p4.review4 DATA OUT.html KIT_DIR [--cases 18]

Methods use the frozen settings (p4_frozen.json). The letter key is written next to the page
(OUT.key.json) and is NOT embedded in the page, so the review stays blind. KIT_DIR receives the
RGB16 TIFFs of every case (original, expert, each method) plus a SHA-256 manifest.

Each case shows the ungraded original and the expert's version (the style to match), then 3-4
candidate renders with shuffled letters. The reviewer ranks each candidate (1 = closest to the
expert's style without damaging the photo; plus a flag for wrong colours on people/objects).
Ratings stay in the page (exportable as JSON); the letter key is kept outside the page (OUT.key.json).
Thumbnails are JPEG q90 at 512 px.
"""
from __future__ import annotations

import base64
import io
import json
import random
import sys
from pathlib import Path

import numpy as np
from PIL import Image

from . import bench4 as B
from . import p4 as P
from .splits import EXPERTS

SHOW = ('s22', 'p3', 'p4u', 'p4p')


def jpeg(img16):
    buf = io.BytesIO()
    Image.fromarray((img16 // 257).astype(np.uint8)).save(buf, 'JPEG', quality=90)
    return 'data:image/jpeg;base64,' + base64.b64encode(buf.getvalue()).decode()


def build(data, out, kit, n_cases=18, k=5, seed=17):
    import cv2, hashlib
    B.DATA = data
    from .splits import check, references
    manifest = check(data)
    frozen = json.loads((Path(P.__file__).with_name('p4_frozen.json')).read_text())
    for name, v in frozen['variants'].items():
        B.VARIANTS[name] = (v['base'], B._tuning(v.get('tuning', {})), P.Controls(**v.get('controls', {})))
    prior = P.load_prior()
    pool = sorted(manifest['splits']['holdout'])
    mit = [n for n in pool if manifest['splits']['holdout'][n]['license'] == 'AdobeMIT']
    rng = random.Random(seed)
    picks = rng.sample(mit, min(n_cases, len(mit)))
    from research.color_match_p1.masks import model_masks
    kit = Path(kit); kit.mkdir(parents=True, exist_ok=True)
    sums = {}

    def tif(rel, img):
        path = kit / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(path), cv2.cvtColor(img.astype(np.uint16), cv2.COLOR_RGB2BGR))
        sums[rel] = hashlib.sha256(path.read_bytes()).hexdigest()

    cases = []
    for i, name in enumerate(picks):
        expert = EXPERTS[i % len(EXPERTS)]
        target = B.load(name, 'orig')
        truth = B.load(name, expert)
        masks, _ = model_masks(target)
        refs = references(name, pool, k, salt=expert)
        cid = f'{name}-{expert}'
        tif(f'{cid}/original.tif', target)
        tif(f'{cid}/expert_{expert}.tif', truth)
        cands = []
        for m in SHOW + ('s22_75', 'p2', 'same_scene'):
            img = B.run_method(m, target, name, refs, expert, masks, prior, None, None)
            tif(f'{cid}/{m}.tif', img)
            if m in SHOW:
                cands.append((m, img))
        (kit / cid / 'references.json').write_text(json.dumps(dict(expert=expert, k=k, references=refs), indent=1))
        rng.shuffle(cands)
        cases.append(dict(id=cid, original=jpeg(target), expert=jpeg(truth),
                          letters=[dict(letter='ABCD'[j], image=jpeg(img)) for j, (m, img) in enumerate(cands)],
                          key={'ABCD'[j]: m for j, (m, _) in enumerate(cands)}))
    key = {c['id']: c.pop('key') for c in cases}
    html = TEMPLATE.replace('__CASES__', json.dumps(cases)).replace('__K__', str(k))
    Path(out).write_text(html)
    Path(out).with_suffix('.key.json').write_text(json.dumps(dict(seed=seed, k=k, key=key), indent=1))
    (kit / 'MANIFEST.json').write_text(json.dumps(dict(frozen=frozen['version'], k=k, sha256=sums,
        license='MIT-Adobe FiveK images under the AdobeMIT licence only; see DATA_AND_LICENSES.md'), indent=1))
    print(out, len(cases), 'cases', len(sums), 'tiffs')


TEMPLATE = r'''<!DOCTYPE html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ToneRelay P4 盲評</title>
<style>
:root{--bg:#f6f5f2;--fg:#1d1d1b;--mut:#6b6a66;--line:#d9d6cf;--acc:#2f5d8a}
@media (prefers-color-scheme:dark){:root{--bg:#171716;--fg:#ecebe7;--mut:#a3a19b;--line:#33322f;--acc:#8fb7e0}}
*{box-sizing:border-box}body{margin:0;font:15px/1.55 -apple-system,"Segoe UI","PingFang TC","Noto Sans TC",sans-serif;background:var(--bg);color:var(--fg)}
header{padding:28px 32px 8px;max-width:1280px;margin:auto}h1{font-size:22px;margin:0 0 6px}p{margin:6px 0;color:var(--mut);max-width:820px}
main{max-width:1280px;margin:auto;padding:8px 32px 64px}.case{border-top:1px solid var(--line);padding:22px 0}
.row{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:14px}figure{margin:0}
img{width:100%;height:auto;display:block;border-radius:4px}figcaption{font-size:13px;color:var(--mut);margin-top:6px;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
select,button{font:inherit;padding:4px 8px;border:1px solid var(--line);background:transparent;color:var(--fg);border-radius:4px}
button.primary{background:var(--acc);color:#fff;border-color:var(--acc)}.bar{position:sticky;top:0;background:var(--bg);border-bottom:1px solid var(--line);padding:10px 32px;display:flex;gap:12px;align-items:center;z-index:2}
.tag{font-weight:600}.n{color:var(--mut)}label{display:flex;gap:4px;align-items:center}
</style></head><body>
<div class="bar"><span class="n" id="progress"></span><button class="primary" id="export">複製評分 JSON</button><textarea id="out" hidden readonly style="flex:1;height:44px;font:12px monospace"></textarea></div>
<header><h1>ToneRelay AI 追色 P4 · 真實照片盲評</h1>
<p>每一組：左邊兩張是「原圖」與「修圖師的版本」（要追的風格），下面是四個候選，字母順序已打亂。每個候選都用同一位修圖師的其他 __K__ 張作品當參考。</p>
<p>請為每個候選排名（1 = 最接近修圖師的風格、而且沒有把照片弄壞），並勾選是否把人物膚色、衣服或物件換成不合理的顏色。評分只存在這個頁面裡，請按「複製評分 JSON」，把文字貼回研究聊天室解碼；字母對應的方法不在頁面中。</p></header>
<main id="cases"></main>
<script>
const CASES=__CASES__;
let ratings={};try{ratings=JSON.parse(localStorage.getItem('p4review')||'{}')}catch(e){ratings={}}
function save(){try{localStorage.setItem('p4review',JSON.stringify(ratings))}catch(e){}progress()}
function progress(){const done=CASES.filter(c=>c.letters.every(l=>ratings[c.id]&&ratings[c.id][l.letter]&&ratings[c.id][l.letter].rank)).length;document.getElementById('progress').textContent=`已完成 ${done} / ${CASES.length} 組`}
const root=document.getElementById('cases');
CASES.forEach((c,i)=>{const s=document.createElement('section');s.className='case';
s.innerHTML=`<div class="row"><figure><img src="${c.original}" alt="原圖"><figcaption><span class="tag">原圖</span> 第 ${i+1} 組</figcaption></figure><figure><img src="${c.expert}" alt="修圖師的版本"><figcaption><span class="tag">修圖師的版本（目標風格）</span></figcaption></figure></div><div class="row" style="margin-top:14px"></div>`;
const row=s.querySelectorAll('.row')[1];
c.letters.forEach(l=>{const f=document.createElement('figure');const r=(ratings[c.id]||{})[l.letter]||{};
f.innerHTML=`<img src="${l.image}" alt="候選 ${l.letter}"><figcaption><span class="tag">${l.letter}</span><select><option value="">排名</option>${[1,2,3,4].map(n=>`<option ${r.rank==n?'selected':''}>${n}</option>`).join('')}</select><label><input type="checkbox" ${r.wrong?'checked':''}>顏色被不合理替換</label></figcaption>`;
f.querySelector('select').onchange=e=>{(ratings[c.id]=ratings[c.id]||{})[l.letter]={...(ratings[c.id][l.letter]||{}),rank:+e.target.value};save()};
f.querySelector('input').onchange=e=>{(ratings[c.id]=ratings[c.id]||{})[l.letter]={...(ratings[c.id][l.letter]||{}),wrong:e.target.checked};save()};
row.appendChild(f)});root.appendChild(s)});
document.getElementById('export').onclick=async()=>{const t=JSON.stringify({schema:'tonerelay.p4.review/1',ratings},null,1);const box=document.getElementById('out');box.value=t;box.hidden=false;box.select();try{await navigator.clipboard.writeText(t);document.getElementById('export').textContent='已複製評分 JSON'}catch(e){document.getElementById('export').textContent='請手動複製下方文字'}};
progress();
</script></body></html>'''


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2], sys.argv[3])
