"""Build the P2 visual report (one self-contained HTML; images from local caches, not committed)."""
from __future__ import annotations

import argparse
import base64
import html
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
R = ROOT / 'benchmarks/results/color-match-p2'
N = {'none': '不編輯', 'target': '已知目標', 's22': 'Scene 2.2', 's22_guard': 'S2.2＋人物保護', 'reinhard': 'Reinhard',
     'mkl': 'MKL', 'cc_mkl': '色彩恆常＋MKL', 'sem_guard': '語意 MKL', 's22_75': 'S2.2 75%', 's22_50': 'S2.2 50%',
     's22_content': 'S2.2＋內容保護', 's22_content75': 'P2 候選'}
MATS = ('skin', 'sky', 'vegetation', 'clothes', 'neutral', 'dark', 'saturated')
MN = dict(skin='膚色', sky='天空', vegetation='植被', clothes='服裝', neutral='中性灰', dark='深色', saturated='飽和色')


def img(a, w=None):
    im = Image.fromarray((np.asarray(a) >> 8).astype(np.uint8))
    b = io.BytesIO()
    im.save(b, 'JPEG', quality=92)
    return f'<img src="data:image/jpeg;base64,{base64.b64encode(b.getvalue()).decode()}" alt="" class="px">'


def tbl(head, rows, hi=None):
    h = ''.join(f'<th>{html.escape(x)}</th>' for x in head)
    body = ''.join('<tr class="{}">{}</tr>'.format('hi' if hi and r[0] == hi else '', ''.join(f'<td>{c}</td>' for c in r)) for r in rows)
    return f'<div class="scroll"><table><thead><tr>{h}</tr></thead><tbody>{body}</tbody></table></div>'


def bars(rows, key_max):
    out = []
    for label, v, cls in rows:
        out.append(f'<div class="bar"><span class="bl">{label}</span><span class="bt"><i class="{cls}" style="width:{min(100, v / key_max * 100):.1f}%"></i></span><b>{v:.2f}</b></div>')
    return ''.join(out)


def build(out, shots=None):
    B = json.load(open(R / 'p2blind.json'))['summary']
    RR = json.load(open(R / 'p2real.json'))['summary']
    P = json.load(open(R / 'perf.json'))['rows']
    RM = json.load(open(R / 'repeat_matrix.json'))
    order = ['none', 's22', 's22_guard', 's22_75', 's22_50', 's22_content', 's22_content75', 'sem_guard', 'reinhard', 'mkl', 'cc_mkl']
    blind_rows = []
    for m in order:
        c, x, k, i1, i3 = (B[t][m] for t in ('cross', 'xcam', 'consensus', 'id_cross', 'id_multi'))
        intr = sum(c.get(q + '_intrinsic', 0) for q in MATS) / len(MATS)
        blind_rows.append([N[m], f"{c['all']:.2f}", f"{x['all']:.2f}", f"{k['all']:.2f}", f"{c['worst_all']:.2f}", f'{intr:.2f}',
                           f"{c['skin_intrinsic']:.2f}", f"{c['new_clip_pct']:.2f}", f"{i1['change']:.2f}／{i3['change']:.2f}"])
    real_rows = []
    for m in order:
        c, k, i1, i3 = (RR[t][m] for t in ('cross', 'consensus', 'id_cross', 'id_multi'))
        real_rows.append([N[m], f"{c['all']:.2f}", f"{k['all']:.2f}", f"{c['bg_style']:.2f}", f"{c['person_intrinsic']:.2f}",
                          f"{i1['change']:.2f}／{i3['change']:.2f}"])
    mat_rows = [[N[m]] + [f"{B['cross'][m].get(q + '_style', float('nan')):.1f} / {B['cross'][m].get(q + '_intrinsic', float('nan')):.1f}" for q in MATS]
                for m in ('s22', 's22_guard', 's22_75', 's22_content', 's22_content75')]
    perf_rows = [[k, f"{v['render_guarded']['warm_median_s']:.1f} s", f"{v['render_p2_content']['warm_median_s']:.1f} s",
                  f"{v['fit_cross_scene']['warm_median_s']:.2f} s", f"{v['masks']['warm_median_s']:.2f} s", f"{v['peak_rss_mib'] / 1024:.2f} GiB"]
                 for k, v in P.items()]
    rm_rows = [[k, '通過' if v.get('passed') else '未通過'] for k, v in RM.items() if isinstance(v, dict) and 'passed' in v]
    drift = bars([('Scene 2.2', B['id_cross']['s22']['change'], 'a'), ('S2.2＋人物保護', B['id_cross']['s22_guard']['change'], 'a'),
                  ('P2 候選', B['id_cross']['s22_content75']['change'], 'b'), ('語意 MKL', B['id_cross']['sem_guard']['change'], 'a'),
                  ('MKL', B['id_cross']['mkl']['change'], 'a')], 15.5)
    skin = bars([('Scene 2.2', B['cross']['s22']['skin_intrinsic'], 'a'), ('S2.2 75%', B['cross']['s22_75']['skin_intrinsic'], 'a'),
                 ('P2 候選', B['cross']['s22_content75']['skin_intrinsic'], 'b'), ('語意 MKL', B['cross']['sem_guard']['skin_intrinsic'], 'a'),
                 ('MKL', B['cross']['mkl']['skin_intrinsic'], 'a')], 19)
    crops = ''
    cpath = ROOT.parent / 'cache/p2real_crops.npz'
    if cpath.is_file():
        z = np.load(cpath)
        groups = {}
        for k in z.files:
            g, m = k.rsplit('|', 1)
            groups.setdefault(g, {})[m] = z[k]
        boxes = {'nasa': (140, 20, 340, 220), 'coco': (240, 70, 440, 270)}
        for g, d in groups.items():
            subj, look, kind = g.split('|')
            x0, y0, x1, y1 = boxes[subj]
            cells = ''.join(f'<figure>{img(d[m][y0:y1, x0:x1])}<figcaption>{N.get(m, m)}</figcaption></figure>'
                            for m in ('none', 'target', 's22', 's22_guard', 's22_content75', 'sem_guard', 'mkl') if m in d)
            src = 'NASA（公共領域）' if subj == 'nasa' else 'COCO 872（CC BY 2.0，Flickr 7805810128）'
            what = {'cross': '跨場景單參考（咖啡）', 'consensus': '三參考共識', 'id_cross': '未調色參考：理想結果＝原圖'}[kind]
            crops += f'<h3>{src} · {look} · {what}</h3><div class="crops">{cells}</div>'
    shot = ''
    sp = Path(shots) / '01_person_result.png' if shots else None
    if sp and sp.is_file():
        shot = f'<img src="data:image/png;base64,{base64.b64encode(sp.read_bytes()).decode()}" alt="研究介面" style="width:100%;border-radius:8px">'
    hold_same = json.load(open(ROOT / 'benchmarks/results/color-match-p1/r2_holdout.json'))['summary']['same']
    page = TEMPLATE.format(
        blind=tbl(['方法', '跨場景', '不同相機', '三參考', '最差（跨場景）', '材質固有色', '膚色固有色', '新增剪裁 %', '無調色漂移 單／三'], blind_rows, 'P2 候選'),
        real=tbl(['方法', '跨場景', '三參考', '背景風格', '人物固有色', '無調色漂移 單／三'], real_rows, 'P2 候選'),
        mats=tbl(['方法'] + [MN[q] for q in MATS], mat_rows, 'P2 候選'),
        perf=tbl(['尺寸', '人物保護渲染', 'P2 渲染', '跨場景擬合', '遮罩', '峰值 RSS'], perf_rows),
        rm=tbl(['重複追色情境', '結果'], rm_rows), drift=drift, skin=skin, crops=crops, shot=shot,
        p2drift=f"{B['id_cross']['s22_content75']['change']:.2f}", s22drift=f"{B['id_cross']['s22']['change']:.2f}",
        p2skin=f"{B['cross']['s22_content75']['skin_intrinsic']:.2f}", s22skin=f"{B['cross']['s22']['skin_intrinsic']:.2f}",
        same=f"{hold_same['P1_bg'][1]:.2f}", none=f"{B['cross']['none']['all']:.2f}", p2all=f"{B['cross']['s22_content75']['all']:.2f}")
    Path(out).write_text(page)


TEMPLATE = '''<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8"><title>ToneRelay AI 追色 P2 跨場景研究</title>
<meta name="claude:search" content="ToneRelay AI 追色 P2 研究報告：比較 Scene 2.2、Reinhard、MKL、色彩恆常、語意轉換與 P2 候選在跨場景人像追色上的風格誤差、材質固有色、無調色漂移與剪裁。含盲測與真實照片表格、同圖裁切、重複追色矩陣與 61MP 效能。">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{{color-scheme:light dark;--bg:light-dark(#ffffff,#141618);--ink:light-dark(#191919,#efefef);--mut:light-dark(#5d6165,#a3a7ab);--line:light-dark(#e4e2de,#2d3033);--band:light-dark(#0a2540,#0a2540);--sky:#8fd3ff;--pink:#ff5c8a;--card:light-dark(#f5f6f7,#1d2023)}}
:root[data-theme=light]{{color-scheme:light}}:root[data-theme=dark]{{color-scheme:dark}}
*{{box-sizing:border-box;min-width:0}}body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.6 "Hanken Grotesk","Noto Sans TC","PingFang TC",sans-serif;overflow-x:clip}}
.scroll{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;font-size:14px}}th,td{{padding:6px 9px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}}th:first-child,td:first-child{{text-align:left}}tr.hi td{{font-weight:700;background:color-mix(in srgb,var(--pink) 12%,transparent)}}
@media (prefers-reduced-motion:reduce){{*,*::before,*::after{{animation:none!important;transition:none!important}}}}
</style></head><body>
<style>.hero{{background:var(--band);color:#fff;padding:48px 20px 40px}}.hero div{{max-width:1180px;margin:auto}}.hero h1{{font-weight:300;font-size:clamp(32px,5vw,50px);line-height:1.08;margin:0 0 14px}}.hero p{{max-width:760px;color:#d8ecff}}.kpi{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px;margin-top:26px}}.kpi div{{border-top:2px solid var(--sky);padding-top:10px}}.kpi b{{font-size:30px;font-weight:300;color:var(--sky)}}.kpi small{{display:block;color:#bcd6ef}}</style>
<header class="hero"><div><h1>跨場景追色：保留固有色，風格不過度搬運</h1>
<p>P2 候選（Scene 2.2 75%＋內容保護）在盲測與真實照片上讓膚色、天空、服裝的固有色偏差大幅下降，未調色參考造成的漂移減半，沒有新增剪裁。分布轉換類方法（Reinhard、MKL、色彩恆常、語意 MKL）會把參考的場景內容一併搬過來，全部不建議。單張不同場景的參考，所有方法都只與不編輯打平；精準追色要靠多參考或同一張照片的參考。</p>
<div class="kpi"><div><b>{s22skin} → {p2skin}</b><small>膚色固有色偏差 ΔE00（盲測，跨場景）</small></div><div><b>{s22drift} → {p2drift}</b><small>參考未調色時的漂移（盲測）</small></div><div><b>{p2all} vs {none}</b><small>P2 單參考跨場景全圖誤差 vs 不編輯</small></div><div><b>{same}</b><small>同一張照片參考（P1 路由）背景誤差，Scene 2.2 為 5.99</small></div></div></div></header>
<style>main{{max-width:1180px;margin:auto;padding:10px 20px 70px}}h2{{font-size:26px;line-height:1.15;margin:44px 0 8px}}h3{{font-size:15px;color:var(--mut);margin:22px 0 6px;font-weight:600}}.note{{color:var(--mut);font-size:14px}}.two{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:28px}}.bar{{display:grid;grid-template-columns:112px minmax(0,1fr) 48px;gap:10px;align-items:center;margin:7px 0;font-size:14px}}.bt{{background:var(--card);height:14px;border-radius:7px;overflow:hidden}}.bt i{{display:block;height:100%;border-radius:7px}}.bt i.a{{background:#7f8a96}}.bt i.b{{background:var(--pink)}}.crops{{display:flex;flex-wrap:wrap;gap:6px}}figure{{margin:0}}figcaption{{font-size:12px;color:var(--mut);text-align:center}}img.px{{image-rendering:pixelated;display:block;width:200px;height:200px}}</style>
<main>
<h2>P2 候選保住固有色，也把無調色漂移減半</h2><div class="two"><div><h3>膚色固有色偏差（盲測，跨場景單參考，愈低愈好）</h3>{skin}</div><div><h3>參考未調色時的漂移（盲測，理想值 0）</h3>{drift}</div></div>
<h2>盲測組：只評一次，風格全是新的</h2><p class="note">12 景、4 種從未用過的風格；每景 3 張不同場景參考（其中 1 張換相機）。ΔE00，固有色相對原圖、其他相對已知目標。</p>{blind}
<h3>各材質：風格誤差 / 固有色偏差（跨場景單參考）</h3>{mats}
<h2>真實照片：P2 在每一項都優於 Scene 2.2</h2><p class="note">NASA（公共領域）與 COCO 872；參考為咖啡、貓、火箭。人物與背景以 P0 人工框評分，不用模型遮罩自評。</p>{real}
<h2>同圖 100% 裁切與失敗例</h2><p class="note">1 影像像素 = 1 螢幕像素（200×200 區塊）。MKL 與語意 MKL 把參考場景的顏色搬進人像，是本輪的主要失敗例；未調色參考那組，理想結果就是原圖。</p>{crops}
<h2>重複追色：全部從原圖與配方重播</h2>{rm}
<h2>61 MP 可完整處理</h2><p class="note">Linux x86-64，2 vCPU，無 GPU；引擎 p1.2，雙執行緒，每種尺寸獨立程序。未測 Apple Silicon、Windows、RTX 3080。</p>{perf}
<h2>研究介面</h2><p class="note">Linux offscreen 截圖；跨場景策略預設為 P2 候選，可切回 P1。</p>{shot}
<h2>整合建議與限制</h2><ul><li>先整合「同一張照片的精準追色」研究開關（合約草案已完成），最確定、風險最低。</li><li>P2 策略作為跨場景的可選模式，不取代預設；介面說明單張不同場景參考只做柔和的建議，並鼓勵多參考。</li><li>不整合 Reinhard、MKL、色彩恆常正規化、語意 MKL、錨點偵測。</li><li>未實測任何深度模型：WCT2（MIT）等待使用者同意執行；其他候選授權或專利不允許。</li><li>合成場景人物為程序化生成；真實人像只有兩位，不同膚色、彩色假髮、逆光的授權實拍仍待提供。</li></ul>
</main></body></html>'''

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('out')
    p.add_argument('--shots')
    a = p.parse_args()
    build(a.out, a.shots)
