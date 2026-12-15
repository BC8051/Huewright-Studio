"""Lossless crop comparison of the frozen white-wig test for local QA."""
import argparse
import json
from pathlib import Path

import numpy as np
import tifffile

from research.lens_blur.baseline import digest
from research.lens_blur.review import png


def report(root,guard,out):
    files=[root/(x+'.tif') for x in ('input','r1','r2')]+[guard/'candidate.tif']
    base=Path(__file__).resolve().parents[1]/'research/lens_blur'
    record=next(x for x in json.loads((base/'second-size.json').read_text(encoding='utf-8'))
                if x['scene']=='white')
    test=next(x for x in json.loads((base/'attachments.json').read_text())['bounded']
              if x['input']==record['input'])
    expected=[record[k] for k in ('input','r1','r2')]+[test['candidate']]
    arrays=[tifffile.imread(f) for f in files]
    if [digest(a) for a in arrays]!=expected:
        raise ValueError('This comparison requires the frozen 1200px proof')
    labels=['輸入','Renderer 1','Renderer 2 初版','Renderer 2 配件修正']
    frames=[]
    for name,image in zip(labels,arrays):
        crop=png(image[308:576,355:641]/65535)
        frames.append(f'<figure><figcaption>{name}</figcaption><img src="{crop}" alt="{name}"></figure>')
    rows=[]
    for key,tag in [('staff','手杖內部'),('antler','右側角飾與背景'),('face','臉部對照'),('background','背景對照')]:
        nums=[test[key][k+'_input_mae_u16'] for k in ('r1','r2','candidate')]
        cells=''.join(f'<td>{v:,.2f}</td>' for v in nums)
        rows.append(f'<tr><th>{tag}</th>{cells}</tr>')
    display=[png(v/65535) for v in arrays]
    document="""<!doctype html>
<html lang="zh-Hant"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ToneRelay · 白假髮與手杖</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#15191d;color:#f0f1ef;font:16px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
main{margin:auto;max-width:1270px;padding:3vw}p,footer{color:#bec7cd;max-width:880px}small,a,figcaption{color:#91e0c6}small{letter-spacing:.14em}
h1{font-size:clamp(26px,4vw,42px);line-height:1.2;letter-spacing:.01em;margin:14px 0}h2{font-size:20px;margin-top:2rem}
figure{margin:0}figcaption{padding:8px 0}img{display:block;width:100%}.grid{display:grid;gap:10px;grid-template-columns:repeat(4,1fr)}
table{width:100%;font-variant-numeric:tabular-nums;border-collapse:collapse}th,td{padding:8px 4px;border-bottom:1px solid #30393c;text-align:right}th:first-child{text-align:left}
#view{max-width:901px}button{font:inherit;background:#27353a;border:0;color:white;border-radius:6px;padding:7px 13px;margin:0 4px 10px 0;cursor:pointer}
button[aria-pressed=true]{color:#102321;background:#91e0c6}footer{padding-top:18px;font-size:14px}a{overflow-wrap:anywhere}
@media(max-width:900px){.grid{grid-template-columns:repeat(2,1fr)}body{font-size:14px}}
</style>
<main>
<small>TONERELAY　 /　 LENS BLUR　 ·　 LB5</small>
<h1>白假髮、角飾與手杖</h1>
<p>先看人物右側。第一輪 Renderer 2 把焦內手杖當成背景。加入連通物件和局部深度檢查後，杖頭細節回來了，但角飾和握把邊緣仍有缺損。這張照片用於調校，沒有配對的光學真值。</p>
<div class="grid">__FRAMES__</div>
<h2>焦內物件保留程度</h2>
<p>以原始輸入為基準，表內是 16 位元 RGB 平均絕對差，數字越小代表改動越少。背景本來就應該模糊，背景差值不能當成畫質分數。修正前後的臉部與背景對照框均逐像素一致。</p>
<table><thead><tr><th>固定裁切</th><th>R1</th><th>R2 初版</th><th>R2 修正</th></tr></thead><tbody>__ROWS__</tbody></table>
<h2>全圖切換</h2>
<p>點選下方按鈕，或按鍵盤 1 到 4。四張都使用 901 × 1200 測試尺寸。預覽以 8 位元顯示，原始 RGB16 TIFF 收在研究資料包。</p>
<div id="tabs">__BUTTONS__</div>
<img id="view" alt="白髮實拍測試" width="901">
<p>相同相片、焦段 0.58109–0.73141、圓形光圈、模糊量 65%、高光增強 0。R2 使用 128 個樣本。配件修正沒有變動強度。沒有 Lightroom 輸出。</p>
<footer>攝影 Leiem，<a href="https://commons.wikimedia.org/wiki/File:Cosplayer_with_white_hair_at_NJ_ComicDawn.jpg">Cosplayer with white hair at NJ ComicDawn</a>。畫面經縮放、裁切與標示的離焦處理。照片及衍生影像依 <a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a> 提供。作者未替本研究背書。</footer>
</main>
<script>
const images=__IMAGES__,buttons=[...document.querySelectorAll('button')];
function show(i){const v=document.getElementById('view');v.src=images[i];v.alt=buttons[i].textContent;buttons.forEach((b,j)=>b.setAttribute('aria-pressed',String(j===i)))}
buttons.forEach((b,i)=>b.onclick=()=>show(i));
document.onkeydown=e=>{if(/^[1234]$/.test(e.key))show(+e.key-1)};
show(3);
</script></html>"""
    buttons=''.join(f'<button>{i+1}　{label}</button>' for i,label in enumerate(labels))
    with out.open('x',encoding='utf-8') as f:
        f.write(document.replace('__FRAMES__',''.join(frames)).replace('__ROWS__',''.join(rows))
                .replace('__BUTTONS__',buttons).replace('__IMAGES__',json.dumps(display)))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for k in ('root','guard','out'):
        p.add_argument(k,type=Path)
    report(**vars(p.parse_args()))
