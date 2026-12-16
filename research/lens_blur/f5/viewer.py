"""Self-contained offline comparison page for F5 (no network, no external assets).

python -m research.lens_blur.f5.viewer OUT.html --photos DIR --charts DIR --xt5 DIR
Each scene offers the same methods on the same input; images are WebP q92
previews of the RGB16 TIFFs (display only, not the measurement data).
"""
import argparse
import base64
import html
import json
from pathlib import Path

import cv2
import numpy as np
import tifffile

LABELS = {'f1': 'F1 細件', 'f2': 'F2 手動雙層', 'studio': 'F3 進階', 'input': '原圖', 'reference': '光線真值', 'r1': 'R1 正式', 'f3': 'F3 進階',
          'f3_fine': 'F3 BiRefNet', 'f3_studio': 'F3 進階', 'f5': 'F5 多層', 'f5_auto': 'F5 多層',
          'alpha': 'MODNet 透明度'}


def webp(pixels, limit=None):
    a = np.asarray(pixels)
    if a.dtype == np.uint16:
        a = (a >> 8).astype(np.uint8)
    if limit and max(a.shape[:2]) > limit:
        f = limit / max(a.shape[:2])
        a = cv2.resize(a, (round(a.shape[1] * f), round(a.shape[0] * f)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode('.webp', cv2.cvtColor(a, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_WEBP_QUALITY, 92])
    return 'data:image/webp;base64,' + base64.b64encode(buf).decode()


def collect(photos, charts, xt5, kit=None, kit_f5=None):
    scenes = []
    if kit and kit_f5:
        rows = {r['scene']: r for r in json.loads((kit_f5 / 'kit.json').read_text())}
        for e in json.loads((kit / 'manifest.json').read_text()):
            if e['kind'] != 'photo' or e['id'] not in rows:
                continue
            items = {k: webp(tifffile.imread(kit / e['id'] / f'{k}.tif'))
                     for k in ('input', 'r1', 'studio', 'f1', 'f2') if f"{e['id']}/{k}.tif" in e['files']}
            items['f5'] = webp(tifffile.imread(kit_f5 / e['id'] / 'f5.tif'))
            ch = rows[e['id']]['changes']
            note = ('F3 對照包（SHA 已核對）。R1/F3/F1/F2 為 F4 主機原輸出，F5 為本輪。'
                    '相對原圖 RGB16 平均變動：' + '，'.join(f"{LABELS[k]} {v['whole']:.0f}" for k, v in ch.items()))
            if e['id'] == 'white-1200':
                note += '。右角飾窗：' + '，'.join(f"{LABELS[k]} {v['antler']:.0f}" for k, v in ch.items()) + \
                        '；左上角尖窗：' + '，'.join(f"{LABELS[k]} {v['left_tip']:.0f}" for k, v in ch.items()) + \
                        '（越低越保留；背景需模糊，這不是畫質分數）'
            scenes.append(dict(name=e['id'], group='實拍 · F3 對照包', images=items, note=note))
    if photos:
        meta = {f"{r['scene']}-{max(r['size'])}": r for r in json.loads((photos / 'photos.json').read_text())
                if 'versions' in r}
        for folder in sorted(p for p in photos.iterdir() if p.is_dir()):
            items = {k: webp(tifffile.imread(folder / f'{k}.tif'))
                     for k in ('input', 'r1', 'f3', 'f3_fine', 'f5') if (folder / f'{k}.tif').exists()}
            scenes.append(dict(name=folder.name, group='實拍（開發組）', images=items,
                               note='實拍沒有像素真值；只做目視與盲評。' +
                                    (' 依 F4 焦段。' if folder.name in meta else '')))
    if charts:
        rows = json.loads((charts / 'auto.json').read_text())
        for name in dict.fromkeys(r['scene'] for r in rows):
            items = {}
            for k in ('input', 'reference', 'r1', 'f3_studio', 'f5_auto', 'alpha'):
                f = charts / f'{name}-{k}.tif'
                if f.exists():
                    items[k] = webp(tifffile.imread(f))
            m = {r['method']: r for r in rows if r['scene'] == name}
            note = '自動輸入（DA V2 + MODNet + U²-Net-P），對光線真值的線性 MAE：' + '，'.join(
                f"{LABELS[k]} {m[k]['mae']:.4f}" for k in ('r1', 'f3_studio', 'f5_auto') if k in m)
            scenes.append(dict(name=name, group='合成失敗族（有真值）', images=items, note=note))
    if xt5:
        for crop in ('focus', 'roof', 'grid', 'crane'):
            items = {}
            for k, f in (('input', f'xt5-input-{crop}.png'), ('r1', f'xt5-r1-{crop}.png'),
                         ('f3', f'xt5-f3-{crop}.png'), ('f5', f'xt5-f5-{crop}.png')):
                if (xt5 / f).exists():
                    items[k] = webp(cv2.cvtColor(cv2.imread(str(xt5 / f), cv2.IMREAD_UNCHANGED), cv2.COLOR_BGR2RGB))
            if items:
                scenes.append(dict(name=f'X-T5 40MP · {crop}', group='原尺寸 100% 裁切', images=items,
                                   note='7752×5178 LR 共同輸入（像素 SHA f66653cd…），100% 原尺寸裁切。'))
    return scenes


PAGE = r'''<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ToneRelay Lens Blur F5 · 同圖對照（研究版）</title>
<style>
:root{--bg:#141517;--panel:#1d1f22;--line:#2c2f34;--ink:#e8e6e1;--dim:#9a9890;--acc:#d9a441}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 -apple-system,"PingFang TC","Noto Sans TC",sans-serif}
header{padding:14px 18px;border-bottom:1px solid var(--line);display:flex;gap:16px;align-items:baseline;flex-wrap:wrap}
h1{font-size:16px;margin:0;font-weight:600}.tag{color:var(--acc);font-size:12px;border:1px solid var(--acc);padding:1px 6px;border-radius:3px}
main{display:grid;grid-template-columns:260px 1fr;min-height:calc(100vh - 54px)}
nav{border-right:1px solid var(--line);padding:10px;overflow:auto;max-height:calc(100vh - 54px)}
nav h2{font-size:11px;color:var(--dim);text-transform:uppercase;letter-spacing:.06em;margin:14px 6px 6px}
nav button{display:block;width:100%;text-align:left;background:none;border:0;color:var(--ink);padding:6px 8px;border-radius:4px;cursor:pointer;font:inherit}
nav button.on{background:var(--panel);color:var(--acc)}
section{padding:14px 18px}.bar{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:10px}
select,.bar button{background:var(--panel);color:var(--ink);border:1px solid var(--line);border-radius:4px;padding:5px 8px;font:inherit}
.stage{position:relative;display:inline-block;max-width:100%;user-select:none;cursor:ew-resize;background:#000}
.stage img{display:block;max-width:100%;height:auto;image-rendering:auto}.stage.px img{image-rendering:pixelated}
.stage .top{position:absolute;inset:0;overflow:hidden}.stage .top img{max-width:none}
.split{position:absolute;top:0;bottom:0;width:2px;background:var(--acc);pointer-events:none}
.cap{position:absolute;top:6px;padding:2px 6px;background:#000a;font-size:12px;border-radius:3px}
.note{color:var(--dim);max-width:900px;margin-top:10px}.rate{margin-top:12px;display:flex;gap:8px;align-items:center}
footer{color:var(--dim);font-size:12px;padding:10px 18px;border-top:1px solid var(--line)}
</style></head><body>
<header><h1>Lens Blur F5 · 同圖對照</h1><span class="tag">研究版 · 未經 Lightroom 對照與盲評</span>
<span style="color:var(--dim)">拖曳分割線比較；鍵盤 ← → 切換場景，S 交換左右，Z 切換 100%</span></header>
<main><nav id="nav"></nav><section>
<div class="bar"><label>左 <select id="a"></select></label><label>右 <select id="b"></select></label>
<button id="swap">交換 (S)</button><button id="zoom">100% (Z)</button></div>
<div class="stage" id="stage"><img id="ib" alt=""><div class="top" id="top"><img id="ia" alt=""></div>
<div class="split" id="split"></div><span class="cap" id="ca" style="left:6px"></span><span class="cap" id="cb" style="right:6px"></span></div>
<div class="note" id="note"></div>
<div class="rate">評分（僅本機，匯出 JSON）：<select id="vote"><option value="">—</option><option>左較好</option><option>相同</option><option>右較好</option><option>嚴重破壞</option></select>
<button id="export">匯出評分 JSON</button></div>
</section></main>
<footer>影像僅供開發對照。實拍來源與授權見 manifest；合成場景有獨立光線真值。DATA_STAMP</footer>
<script>
const S=SCENES,L=LABELS;let cur=0,pos=.5,zoom=false;const votes={};
const $=id=>document.getElementById(id);
function nav(){const n=$('nav');n.innerHTML='';let g='';S.forEach((s,i)=>{if(s.group!==g){g=s.group;const h=document.createElement('h2');h.textContent=g;n.append(h)}
const b=document.createElement('button');b.textContent=s.name;b.className=i===cur?'on':'';b.onclick=()=>show(i);n.append(b)})}
function opts(sel,keys,pick){sel.innerHTML='';keys.forEach(k=>{const o=document.createElement('option');o.value=k;o.textContent=L[k]||k;sel.append(o)});sel.value=pick}
function show(i){cur=i;const s=S[i],k=Object.keys(s.images);const a=k.includes('r1')?'r1':k[0];const b=k.includes('f5')?'f5':(k.includes('f5_auto')?'f5_auto':k[k.length-1]);
opts($('a'),k,a);opts($('b'),k,b);$('note').textContent=s.note;$('vote').value=votes[s.name]||'';nav();draw()}
function draw(){const s=S[cur];$('ia').src=s.images[$('a').value];$('ib').src=s.images[$('b').value];$('ca').textContent=L[$('a').value];$('cb').textContent=L[$('b').value];
$('stage').classList.toggle('px',zoom);const w=$('ib');w.onload=()=>{const W=zoom?w.naturalWidth:w.clientWidth;$('ib').style.width=zoom?w.naturalWidth+'px':'';$('ia').style.width=$('ib').getBoundingClientRect().width+'px';place()};place()}
function place(){const r=$('ib').getBoundingClientRect();$('top').style.width=(pos*r.width)+'px';$('split').style.left=(pos*r.width)+'px';$('ia').style.width=r.width+'px'}
$('stage').addEventListener('pointermove',e=>{if(e.buttons!==1&&e.pointerType!=='mouse')return;const r=$('ib').getBoundingClientRect();pos=Math.min(1,Math.max(0,(e.clientX-r.left)/r.width));place()});
$('stage').addEventListener('pointerdown',e=>{const r=$('ib').getBoundingClientRect();pos=Math.min(1,Math.max(0,(e.clientX-r.left)/r.width));place()});
$('a').onchange=$('b').onchange=draw;$('swap').onclick=()=>{const t=$('a').value;$('a').value=$('b').value;$('b').value=t;draw()};
$('zoom').onclick=()=>{zoom=!zoom;draw()};$('vote').onchange=e=>{votes[S[cur].name]={choice:e.target.value,left:$('a').value,right:$('b').value}};
$('export').onclick=()=>{const b=new Blob([JSON.stringify({page:'F5',votes},null,1)],{type:'application/json'});const u=URL.createObjectURL(b);const x=document.createElement('a');x.href=u;x.download='f5-votes.json';x.click()};
addEventListener('keydown',e=>{if(e.target.tagName==='SELECT')return;if(e.key==='ArrowRight')show((cur+1)%S.length);if(e.key==='ArrowLeft')show((cur+S.length-1)%S.length);if(e.key==='s')$('swap').click();if(e.key==='z')$('zoom').click()});
addEventListener('resize',place);show(0);
</script></body></html>'''


def main(out, photos=None, charts=None, xt5=None, kit=None, kit_f5=None, stamp=''):
    scenes = collect(photos, charts, xt5, kit, kit_f5)
    # Insert the large base64 payload last so no placeholder can match inside it.
    page = (PAGE.replace('LABELS', json.dumps(LABELS, ensure_ascii=False))
            .replace('DATA_STAMP', html.escape(stamp)).replace('SCENES', json.dumps(scenes), 1))
    out.write_text(page, encoding='utf-8')
    print(out, len(scenes), 'scenes', out.stat().st_size, 'bytes')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('out', type=Path)
    p.add_argument('--photos', type=Path)
    p.add_argument('--charts', type=Path)
    p.add_argument('--xt5', type=Path)
    p.add_argument('--kit', type=Path)
    p.add_argument('--kit-f5', type=Path)
    p.add_argument('--stamp', default='')
    main(**vars(p.parse_args()))
