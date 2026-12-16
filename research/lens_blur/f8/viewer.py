"""Build the self-contained F8 HTML viewer from package.py's items.json.

    python -m research.lens_blur.f8.viewer PACKAGE OUT.html
"""
import json
import sys
from pathlib import Path

PAGE = r"""<!DOCTYPE html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ToneRelay Lens Blur F8 視覺檢視</title>
<meta name="claude:search" content="A dark image-comparison viewer for lens blur research results. Pick a photo or synthetic test scene from the sidebar, swipe between two renders or maps, and inspect 100 percent crops. Shows depth, confidence, alpha, signed circle-of-confusion and difference maps, with error tables against a ray-traced reference.">
<style>
:root{--bg:#14161a;--panel:#1d2026;--line:#2c3038;--text:#e8e6e1;--mute:#9a9ea8;--accent:#e0a458}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.5 -apple-system,"PingFang TC","Noto Sans TC",system-ui,sans-serif}
header{padding:18px 24px;border-bottom:1px solid var(--line)}h1{margin:0;font-size:18px;font-weight:600;letter-spacing:.02em}
header p{margin:4px 0 0;color:var(--mute);font-size:12.5px;max-width:980px}
.wrap{display:grid;grid-template-columns:240px 1fr;min-height:calc(100vh - 80px)}
nav{border-right:1px solid var(--line);padding:10px 0;overflow:auto;max-height:calc(100vh - 80px);position:sticky;top:0}
nav h3{font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:var(--mute);margin:14px 16px 6px}
nav button{display:block;width:100%;text-align:left;background:none;border:0;color:var(--text);padding:6px 16px;cursor:pointer;font:inherit}
nav button small{display:block;color:var(--mute);font-size:11.5px}nav button.on{background:var(--panel);box-shadow:inset 3px 0 var(--accent)}
main{padding:18px 24px}.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:12px}
select,.seg button{background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:6px;padding:5px 8px;font:inherit}
.seg{display:inline-flex}.seg button{border-radius:0;cursor:pointer}.seg button:first-child{border-radius:6px 0 0 6px}.seg button:last-child{border-radius:0 6px 6px 0}
.seg button.on{background:#2a2e36;color:var(--accent)}label{color:var(--mute);font-size:12.5px}
.stage{position:relative;display:inline-block;max-width:100%;user-select:none;background:#000;border:1px solid var(--line)}
.stage img{display:block;max-width:100%;max-height:72vh}.stage .b{position:absolute;inset:0;overflow:hidden}
.stage .b img{max-width:none}.bar{position:absolute;top:0;bottom:0;width:2px;background:var(--accent);pointer-events:none}
.tag{position:absolute;top:8px;padding:2px 7px;font-size:11.5px;background:rgba(0,0,0,.65);border-radius:4px}
.crops{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:10px;margin-top:16px}
.crops figure{margin:0;background:var(--panel);border:1px solid var(--line);border-radius:6px;overflow:hidden}
.crops img{width:100%;image-rendering:pixelated;display:block}.crops figcaption{padding:5px 8px;font-size:12px;color:var(--mute)}
.meta{color:var(--mute);font-size:12.5px;margin:10px 0 0}.meta b{color:var(--text);font-weight:500}
table{border-collapse:collapse;margin-top:10px;font-size:12.5px}td,th{border-bottom:1px solid var(--line);padding:4px 10px;text-align:right}th{color:var(--mute);font-weight:500}td:first-child,th:first-child{text-align:left}
</style></head><body>
<header><h1>ToneRelay Lens Blur F8 · 視覺檢視</h1>
<p>研究版。實拍取自 F3 包（manifest 焦段、Amount 0.65）；合成場景有獨立光線真值。沒有任何 Lightroom 輸出，本頁不比較 Lightroom。16-bit TIFF 見同包的 tiff/ 資料夾；本頁影像為 8-bit 預覽。</p></header>
<div class="wrap"><nav id="nav"></nav><main id="main"></main></div>
<script>
const ITEMS = __ITEMS__;
const LABEL = {'input':'原圖','r2':'R2（F7 核心）','hybrid':'F6 hybrid','hybrid-f8-alpha':'hybrid＋F8 alpha','r2-prior-guard':'R2＋重複模糊防護',
 'reference-oracle':'光線真值','true-depth-r2':'真值深度 R2','ai-depth-r2':'AI 深度 R2','ai-depth-hybrid':'AI 深度 hybrid','ai-depth-hybrid-f8-alpha':'AI 深度 hybrid＋F8 alpha',
 'prior-bokeh-input':'已有散景的原圖','prior-bokeh-no-guard':'再模糊（無防護）','prior-bokeh-guard':'再模糊（F8 防護）',
 'depth':'深度圖','confidence':'深度信心（暗＝低）','alpha':'BiRefNet alpha','alpha-f8':'F8 alpha','coc':'Signed CoC（橘＝前景、藍＝背景）',
 'diff-hybrid-vs-r2':'差異：hybrid − R2（×8）','diff-f8alpha-vs-hybrid':'差異：F8 alpha − hybrid（×8）','true-depth':'真值深度','ai-depth':'AI 深度',
 'true-alpha':'真值 alpha','diff-ai-hybrid-vs-reference':'差異：AI hybrid − 真值（×8）','diff-true-r2-vs-reference':'差異：真值深度 R2 − 真值（×8）'};
const lab = k => LABEL[k] || k;
let cur = 0, mode = 'swipe';
function nav(){const n=document.getElementById('nav');n.innerHTML='';
 for(const kind of ['photo','synthetic']){const h=document.createElement('h3');h.textContent=kind==='photo'?'實拍（F3 包）':'合成回歸組（有真值）';n.append(h);
  ITEMS.forEach((it,i)=>{if(it.kind!==kind)return;const b=document.createElement('button');b.className=i===cur?'on':'';
   b.innerHTML=it.name+'<small>'+it.family+'</small>';b.onclick=()=>{cur=i;nav();show()};n.append(b)})}}
function opts(sel,keys,def){sel.innerHTML='';keys.forEach(k=>{const o=document.createElement('option');o.value=k;o.textContent=lab(k);sel.append(o)});sel.value=def}
function show(){const it=ITEMS[cur],m=document.getElementById('main'),keys=Object.keys(it.views);
 const A=it.kind==='photo'?'input':'reference-oracle',B=it.kind==='photo'?'hybrid':'ai-depth-hybrid';
 m.innerHTML=`<div class="row"><label>左</label><select id="a"></select><label>右</label><select id="b"></select>
  <span class="seg"><button data-m="swipe">滑動比較</button><button data-m="a">只看左</button><button data-m="b">只看右</button></span></div>
  <div class="stage" id="st"><img id="ia"><div class="b" id="bw"><img id="ib"></div><div class="bar" id="bar"></div>
  <span class="tag" id="ta" style="left:8px"></span><span class="tag" id="tb" style="right:8px"></span></div>
  <div class="meta" id="meta"></div><h3 style="font-size:13px;margin:18px 0 0">100% 局部（alpha 過渡最多的區塊，${it.box[3]-it.box[1]} px）</h3><div class="crops" id="cr"></div>`;
 const a=m.querySelector('#a'),b=m.querySelector('#b');opts(a,keys,A);opts(b,keys,keys.includes(B)?B:keys[1]);
 const upd=()=>{m.querySelector('#ia').src=it.views[a.value];m.querySelector('#ib').src=it.views[b.value];
  m.querySelector('#ta').textContent=lab(a.value);m.querySelector('#tb').textContent=lab(b.value);layout()};
 a.onchange=b.onchange=upd;m.querySelectorAll('.seg button').forEach(x=>{x.onclick=()=>{mode=x.dataset.m;layout()}});
 const st=m.querySelector('#st');let pos=.5;
 function layout(){m.querySelectorAll('.seg button').forEach(x=>x.classList.toggle('on',x.dataset.m===mode));
  const w=st.clientWidth,bw=m.querySelector('#bw'),ib=m.querySelector('#ib'),bar=m.querySelector('#bar');ib.style.width=w+'px';
  const p=mode==='swipe'?pos:(mode==='a'?1:0);bw.style.left=(p*w)+'px';ib.style.marginLeft=(-p*w)+'px';bar.style.left=(p*w)+'px';bar.style.display=mode==='swipe'?'':'none'}
 st.onpointermove=e=>{if(mode!=='swipe')return;const r=st.getBoundingClientRect();pos=Math.min(1,Math.max(0,(e.clientX-r.left)/r.width));layout()};
 m.querySelector('#ia').onload=layout;window.onresize=layout;upd();
 let meta=`<b>${it.name}</b> · ${it.family} · ${it.size[0]}×${it.size[1]}`;
 if(it.kind==='photo')meta+=` · 焦段 ${it.focus.map(v=>v.toFixed(3)).join('–')} · 深度信心 ${it.scene_confidence} · 重複模糊防護：${it.prior.accepted?'套用（k='+it.prior.k+'）':'未套用（'+it.prior.reason+'）'}`;
 m.querySelector('#meta').innerHTML=meta;
 if(it.error_vs_reference){let t='<table><tr><th>結果</th><th>對真值平均誤差（RGB16 比例）</th></tr>';
  for(const [k,v] of Object.entries(it.error_vs_reference))t+=`<tr><td>${lab(k)}</td><td>${v.toFixed(5)}</td></tr>`;m.querySelector('#meta').innerHTML+=t+'</table>'}
 const cr=m.querySelector('#cr');for(const [k,v] of Object.entries(it.crops)){const f=document.createElement('figure');f.innerHTML=`<img src="${v}"><figcaption>${lab(k)}</figcaption>`;cr.append(f)}}
nav();show();
</script></body></html>"""


def main(package, out):
    items = json.loads((Path(package) / 'items.json').read_text())
    Path(out).write_text(PAGE.replace('__ITEMS__', json.dumps(items, ensure_ascii=False)), encoding='utf-8')
    print(out, Path(out).stat().st_size // 1024, 'KiB')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
