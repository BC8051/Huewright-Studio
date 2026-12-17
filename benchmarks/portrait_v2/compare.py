"""Render the same photo through 2.3.3 and Portrait V2 localisation and build a local comparison viewer.

  python -m benchmarks.portrait_v2.compare OUT_DIR PHOTO [PHOTO ...]
Writes per-photo layer images, analysis JSON and OUT_DIR/index.html (switch photo, pick two layers, wipe, zoom).
"""
import base64
import json
from pathlib import Path
import sys

import cv2
import numpy as np

from portrait_lab.session import Session
from tone_relay.portrait_v2 import overlay, store

LAYERS = (('original', '原圖', None), ('legacy', 'ToneRelay 2.3.3 定位', None),
          ('v2_overview', 'V2 總覽（骨架／輪廓／部位／五官點）', ('ids', 'skeleton', 'silhouette', 'body_regions', 'face_contour', 'face_points')),
          ('v2_mesh', 'V2 密集臉部網格 478 點', ('face_mesh', 'face_contour')),
          ('v2_face_parts', 'V2 臉部語義分割', ('face_parts',)),
          ('v2_body_parts', 'V2 身體部位歸屬與橫截面', ('parts', 'body_regions')),
          ('v2_clothing', 'V2 衣物／頭髮／皮膚', ('clothing', 'hair', 'skin')),
          ('v2_protected', 'V2 保護區域與遮擋', ('protected', 'occlusion')),
          ('v2_confidence', 'V2 可信度', ('skeleton', 'body_regions', 'face_points', 'confidence')))


def draw_legacy(rgb, legacy):
    canvas = rgb.copy()
    width = max(1, round(max(rgb.shape[:2]) / 600))
    for a, b in legacy['lines']:
        cv2.line(canvas, tuple(map(int, a)), tuple(map(int, b)), (255, 235, 60), width + 1, cv2.LINE_AA)
    for name, point in legacy['markers']:
        cv2.circle(canvas, tuple(map(int, point)), 4 * width + 2, (255, 60, 60) if name == '胸部' else (60, 120, 255), -1, cv2.LINE_AA)
    for face, lip, eyes in zip(legacy['faces'], legacy['lips'], legacy['eyes']):
        x, y, w, h = map(int, face[:4])
        cv2.rectangle(canvas, (x, y), (x + w, y + h), (255, 160, 40), width, cv2.LINE_AA)
        for px, py in face[4:14].reshape(5, 2):
            cv2.circle(canvas, (int(px), int(py)), 2 * width + 1, (255, 160, 40), -1, cv2.LINE_AA)
        for outline in [lip, *eyes]:
            if outline is not None:
                cv2.polylines(canvas, [np.rint(outline).astype(np.int32)], True, (255, 160, 40), width, cv2.LINE_AA)
    return canvas


def main(out, photos):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    cases = []
    for photo in photos:
        lab = Session()
        lab.open(photo)
        analysis = lab.analyze()
        legacy = lab.analyze_legacy()
        name = Path(photo).stem
        folder = out / name
        folder.mkdir(exist_ok=True)
        images = {}
        for key, _, layers in LAYERS:
            image = lab.work if key == 'original' else draw_legacy(lab.work, legacy) if key == 'legacy' else overlay.draw(lab.work, analysis, layers)
            scale = min(1., 1600 / max(image.shape[:2]))
            if scale < 1:
                image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            ok, data = cv2.imencode('.jpg', image[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 88])
            (folder / f'{key}.jpg').write_bytes(data.tobytes())
            images[key] = 'data:image/jpeg;base64,' + base64.b64encode(data.tobytes()).decode()
        data = store.export(analysis)
        (folder / 'analysis.json').write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
        notes = [f'2.3.3：{len(legacy["faces"])} 張臉（各 5 點）、{"1 組骨架" if legacy["has_pose"] else "無骨架"}',
                 f'V2：{len(analysis.people)} 人，{sum(p.face is not None for p in analysis.people)} 組 478 點臉部網格，分析 {analysis.timings["total"]:.1f} 秒（CPU）']
        for p in analysis.people:
            blocked = p.summary()['blocked']
            notes.append(f'#{p.id} {p.orientation.get("view", "—")}　' + ('；'.join(f'{k}: {v[0]}' for k, v in list(blocked.items())[:4]) or '全部可調整'))
        cases.append({'name': name, 'images': images, 'notes': notes})
        print(name, notes[1], flush=True)
    labels = {key: label for key, label, _ in LAYERS}
    html = '''<!doctype html><meta charset="utf-8"><title>ToneRelay Portrait V2 對照</title>
<style>body{margin:0;background:#1c1c1e;color:#eee;font:14px system-ui,sans-serif}header{padding:10px 14px;display:flex;gap:12px;flex-wrap:wrap;align-items:center;background:#2a2a2d}
select,button{font:inherit;padding:4px 8px;background:#3a3a3d;color:#eee;border:1px solid #555;border-radius:6px}#stage{position:relative;overflow:hidden;height:calc(100vh - 150px);cursor:grab}
#stage img{position:absolute;left:0;top:0;transform-origin:0 0;user-select:none;-webkit-user-drag:none}#clip{position:absolute;left:0;top:0;height:100%;overflow:hidden;border-right:2px solid #fff}
#notes{padding:8px 14px;white-space:pre-wrap;color:#bbb;max-height:70px;overflow:auto}label{display:flex;gap:6px;align-items:center}</style>
<header><label>照片<select id="case"></select></label><label>左<select id="a"></select></label><label>右<select id="b"></select></label>
<label><input type="checkbox" id="wipe" checked>拖曳分割比較</label><button id="fit">符合視窗</button><button id="full">100%</button><span id="zoom"></span></header>
<div id="stage"><img id="right"><div id="clip"><img id="left"></div></div><div id="notes"></div>
<script>const CASES=__CASES__,LABELS=__LABELS__;const $=id=>document.getElementById(id);let z=1,ox=0,oy=0,split=.5,drag=null;
for(const c of CASES)$('case').add(new Option(c.name));for(const s of ['a','b'])for(const k in LABELS)$(s).add(new Option(LABELS[k],k));$('a').value='legacy';$('b').value='v2_overview';
function place(){for(const id of ['left','right'])$(id).style.transform=`translate(${ox}px,${oy}px) scale(${z})`;$('clip').style.width=($('wipe').checked?split*100:0)+'%';$('zoom').textContent=Math.round(z*100)+'%'}
function fit(){const i=$('right'),s=$('stage');z=Math.min(s.clientWidth/i.naturalWidth,s.clientHeight/i.naturalHeight);ox=(s.clientWidth-i.naturalWidth*z)/2;oy=(s.clientHeight-i.naturalHeight*z)/2;place()}
function load(){const c=CASES[$('case').selectedIndex];$('left').src=c.images[$('a').value];$('right').src=c.images[$('b').value];$('notes').textContent=c.notes.join('\\n');$('right').onload=fit}
for(const id of ['case','a','b'])$(id).onchange=load;$('wipe').onchange=place;$('fit').onclick=fit;$('full').onclick=()=>{const s=$('stage'),cx=s.clientWidth/2,cy=s.clientHeight/2;ox=cx-(cx-ox)/z;oy=cy-(cy-oy)/z;z=1;place()};
$('stage').onwheel=e=>{e.preventDefault();const r=$('stage').getBoundingClientRect(),x=e.clientX-r.left,y=e.clientY-r.top,f=e.deltaY<0?1.15:1/1.15;ox=x-(x-ox)*f;oy=y-(y-oy)*f;z*=f;place()};
$('stage').onmousedown=e=>{const r=$('stage').getBoundingClientRect();drag={x:e.clientX,y:e.clientY,ox,oy,wipe:$('wipe').checked&&Math.abs((e.clientX-r.left)/r.width-split)<.02}};
window.onmousemove=e=>{if(!drag)return;const r=$('stage').getBoundingClientRect();if(drag.wipe)split=Math.min(1,Math.max(0,(e.clientX-r.left)/r.width));else{ox=drag.ox+e.clientX-drag.x;oy=drag.oy+e.clientY-drag.y}place()};window.onmouseup=()=>drag=null;load()</script>'''
    html = html.replace('__CASES__', json.dumps(cases, ensure_ascii=False)).replace('__LABELS__', json.dumps(labels, ensure_ascii=False))
    (out / 'index.html').write_text(html, encoding='utf-8')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2:])
