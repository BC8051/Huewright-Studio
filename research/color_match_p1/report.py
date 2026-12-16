"""Build the P1 visual report (single self-contained HTML) from committed result JSON and
local image caches. Images are never committed; the HTML is delivered separately."""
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
RES = ROOT / 'benchmarks/results/color-match-p1'
KINDS = [('same', '同場景已知風格'), ('cross', '跨場景單參考'), ('xcam', '不同相機'), ('consensus', '三參考共識'),
         ('conflict', '多參考衝突 2:1'), ('id_same', '無風格差 · 同場景'), ('id_cross', '無風格差 · 跨場景'),
         ('id_multi', '無風格差 · 三參考')]
NAMES = dict(none='不編輯', s22='Scene 2.2', B='B 固定保護', P1='P1 人物保護', P1full='P1 完整風格', E1='E1 估計器',
             P1lock='P1 鎖定(色調0%)', P1g='Scene2.2+P1 保護', B_deg='B · 劣化遮罩', P1_deg='P1 · 劣化遮罩',
             P1lock_deg='P1 鎖定 · 劣化遮罩', P1noref_deg='P1 無邊界細化 · 劣化遮罩', P1s50='P1 保護 50%', target='已知目標')


def png(u16, scale=1):
    im = Image.fromarray((np.asarray(u16) >> 8).astype(np.uint8))
    if scale != 1:
        im = im.resize((im.width * scale, im.height * scale), Image.NEAREST)
    b = io.BytesIO()
    im.save(b, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(b.getvalue()).decode()


def f(x, d=2):
    return '—' if x is None else f'{x:.{d}f}'


def table(summary, methods, cols):
    head = ''.join(f'<th>{html.escape(c[1])}</th>' for c in cols)
    rows = []
    for kind, kname in KINDS:
        if kind not in summary:
            continue
        for i, m in enumerate(methods):
            s = summary[kind][m]
            cells = ''.join(f'<td>{f(s[c[0]])}</td>' for c in cols)
            first = f'<th rowspan="{len(methods)}">{kname}<br><span class="n">n={s["n"]}</span></th>' if i == 0 else ''
            rows.append(f'<tr class="{"grp" if i == 0 else ""}">{first}<td class="m">{NAMES.get(m, m)}</td>{cells}</tr>')
    return f'<table><thead><tr><th>情境</th><th>方法</th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table>'


def strength_chart(dev, hold):
    # mean over positive (graded) kinds; protect-intent cost vs grade-intent cost
    pts = {}
    for split, data in (('dev', dev), ('holdout', hold)):
        rows = [c for c in data['cases'] if not c['kind'].startswith('id')]
        for key, s in (('P1full', 0), ('P1s25', 25), ('P1s50', 50), ('P1s75', 75), ('P1', 100)):
            pts.setdefault(split, []).append((s, float(np.mean([r['metrics'][key]['prot'] for r in rows])),
                                             float(np.mean([r['metrics'][key]['prot_vs_target'] for r in rows]))))
    W, H, L, B = 560, 260, 48, 34
    ymax = max(max(p[1], p[2]) for v in pts.values() for p in v) * 1.1
    X = lambda s: L + s / 100 * (W - L - 120)
    Y = lambda v: H - B - v / ymax * (H - B - 12)
    svg = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="保護力度與兩種意圖誤差" class="chart">']
    for t in np.linspace(0, ymax, 5):
        svg.append(f'<line x1="{L}" x2="{W - 120}" y1="{Y(t):.1f}" y2="{Y(t):.1f}" class="grid"/>'
                   f'<text x="{L - 6}" y="{Y(t) + 4:.1f}" class="ax" text-anchor="end">{t:.1f}</text>')
    for s in (0, 25, 50, 75, 100):
        svg.append(f'<text x="{X(s):.1f}" y="{H - B + 16}" class="ax" text-anchor="middle">{s}%</text>')
    svg.append(f'<text x="{(L + W - 120) / 2}" y="{H - 4}" class="ax" text-anchor="middle">人物保護力度</text>')
    for split, dash in (('holdout', ''), ('dev', '4 3')):
        for idx, cls, label in ((1, 's1', '人物相對原圖 ΔE00'), (2, 's2', '人物相對全追色目標 ΔE00')):
            p = pts[split]
            d = ' '.join(f'{"M" if i == 0 else "L"}{X(a[0]):.1f},{Y(a[idx]):.1f}' for i, a in enumerate(p))
            svg.append(f'<path d="{d}" class="{cls}" stroke-dasharray="{dash}" fill="none"/>')
            for a in p:
                svg.append(f'<circle cx="{X(a[0]):.1f}" cy="{Y(a[idx]):.1f}" r="5" class="{cls}f"><title>{split} · {label} · {a[0]}%: {a[idx]:.2f}</title></circle>')
            if split == 'holdout':
                svg.append(f'<text x="{X(100) + 8:.1f}" y="{Y(p[-1][idx]) + 4:.1f}" class="lab">{label}</text>')
    svg.append('</svg>')
    return ''.join(svg) + '<p class="cap">實線＝封存組，虛線＝開發組；滑鼠移到點上可看數值。兩條線交叉代表沒有單一正確的預設：使用者意圖決定應保護多少。</p>'


def crops_synth(npz_path, title):
    if not npz_path.is_file():
        return f'<p class="muted">{title}：本機影像快取不存在，未產生。</p>'
    z = np.load(npz_path, allow_pickle=False)
    meta = json.loads(str(z['meta']))
    out = [f'<h3>{title}</h3>']
    shown = 0
    for i, m in enumerate(meta):
        if shown >= 6:
            break
        a = z[f'{i}_alpha']
        ys, xs = np.nonzero(a > .5)
        top, cx = ys.min(), int(np.median(xs[ys < ys.min() + 40]))
        y0, x0 = max(0, top - 24), max(0, cx - 90)
        sl = (slice(y0, y0 + 120), slice(x0, x0 + 180))
        keys = ['none', 'target', 's22', 'B', 'P1', 'P1full', 'B_deg', 'P1_deg']
        cells = ''.join(f'<figure><img src="{png(z[f"{i}_{k}"][sl])}" class="px"><figcaption>{NAMES.get(k, k)}</figcaption></figure>'
                        for k in keys if f'{i}_{k}' in z)
        out.append(f'<div class="cropset"><div class="ct">{html.escape(m["scene"])} · {m["look"]} · {m["kind"]}</div><div class="crops">{cells}</div></div>')
        shown += 1
    return ''.join(out)


def crops_real(npz_path):
    if not npz_path.is_file():
        return '<p class="muted">真實照片裁切快取不存在。</p>'
    z = np.load(npz_path, allow_pickle=False)
    groups = {}
    for k in z.files:
        g, m = k.rsplit('|', 1)
        groups.setdefault(g, {})[m] = z[k]
    out = []
    for g, d in groups.items():
        subject, look, kind, i = g.split('|')
        keys = ['none', 'target', 's22', 'B', 'P1', 'P1full', 'P1s50']
        cells = ''.join(f'<figure><img src="{png(d[k])}" class="px"><figcaption>{NAMES.get(k, k)}</figcaption></figure>'
                        for k in keys if k in d)
        src = 'NASA（公共領域）' if subject == 'nasa' else 'COCO 872（CC BY 2.0，Flickr 7805810128）'
        out.append(f'<div class="cropset"><div class="ct">{src} · {look} · {kind} · 裁切 {i}</div><div class="crops">{cells}</div></div>')
    return ''.join(out)


def real_table(real):
    rows = []
    for c in real['cases']:
        m = c['metrics']
        cells = ''.join(f'<td>{f(m[k]["bg_vs_target"])}</td><td>{f(m[k]["person_change"])}</td><td>{f(m[k]["all_vs_target"])}</td>'
                        for k in ('none', 's22', 'B', 'P1', 'P1full'))
        rows.append(f'<tr><td>{c["subject"]}</td><td>{c["look"]}</td><td>{c["kind"]}</td><td class="m">{c["route"]}</td>{cells}</tr>')
    sub = ''.join(f'<th colspan="3">{NAMES[k]}</th>' for k in ('none', 's22', 'B', 'P1', 'P1full'))
    sub2 = '<th>背景</th><th>人物變化</th><th>全圖</th>' * 5
    return (f'<table class="small"><thead><tr><th rowspan="2">照片</th><th rowspan="2">風格</th><th rowspan="2">情境</th>'
            f'<th rowspan="2">P1 判定</th>{sub}</tr><tr>{sub2}</tr></thead><tbody>{"".join(rows)}</tbody></table>')


def perf_table(perf):
    if not perf:
        return '<p class="muted">效能結果尚未產生。</p>'
    rows = ''.join(f'<tr><td>{k}</td><td>{v["shape"][1]}×{v["shape"][0]}</td><td>{f(v["masks"]["warm_median_s"])}</td>'
                   f'<td>{f(v["fit_cross_scene"]["warm_median_s"])}</td><td>{f(v["fit_same_scene"]["warm_median_s"])}</td>'
                   f'<td>{f(v["render_guarded"]["warm_median_s"])}</td><td>{f(v["cube_only"]["warm_median_s"])}</td><td>{v["peak_rss_mib"]}</td></tr>'
                   for k, v in perf['rows'].items())
    return ('<table><thead><tr><th>尺寸</th><th>像素</th><th>遮罩 s</th><th>擬合·跨場景 s</th><th>擬合·同場景 s</th>'
            f'<th>保護渲染 s</th><th>僅全域色表 s</th><th>峰值 RSS MiB</th></tr></thead><tbody>{rows}</tbody></table>'
            f'<p class="cap">{html.escape(perf["platform"])} · {perf["cpu_count"]} vCPU · OMP={perf["omp"]} · warm median of {perf["repeats"]}；'
            '僅 Linux CPU，未測 Apple Silicon、Windows、RTX 3080。</p>')


CSS = '''
:root{--bg:#fff;--fg:#191919;--mut:#666;--line:#e3e3e3;--acc:#9a6a2f;--s1:#257de0;--s2:#f47230;--card:#f7f6f4}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#191919;--fg:#efefef;--mut:#9c9c9c;--line:#333;--acc:#e7b678;--s1:#338ced;--s2:#e76624;--card:#222}}
:root[data-theme=dark]{--bg:#191919;--fg:#efefef;--mut:#9c9c9c;--line:#333;--acc:#e7b678;--s1:#338ced;--s2:#e76624;--card:#222}
main{overflow-x:clip}table{display:block;overflow-x:auto}
body{background:var(--bg);color:var(--fg);font:14px/1.55 -apple-system,"Noto Sans TC","PingFang TC",sans-serif;margin:0}
main{max-width:1180px;margin:auto;padding:28px 22px 80px}h1{font-size:26px;margin:0 0 4px}h2{margin-top:38px;border-bottom:1px solid var(--line);padding-bottom:6px}
.muted,.cap,.n{color:var(--mut)}.cap{font-size:12px}.verdict{background:var(--card);border-left:3px solid var(--acc);padding:12px 16px;margin:14px 0}
table{border-collapse:collapse;width:100%;margin:10px 0;font-variant-numeric:tabular-nums}th,td{border-bottom:1px solid var(--line);padding:4px 7px;text-align:right}
th{font-weight:600}td.m,th:first-child,td:first-child{text-align:left}tr.grp td,tr.grp th{border-top:2px solid var(--line)}
table.small{font-size:12px}.chart{width:100%;max-width:640px}.grid{stroke:var(--line)}.ax{fill:var(--mut);font-size:11px}.lab{fill:var(--fg);font-size:11px}
.s1{stroke:var(--s1);stroke-width:2}.s2{stroke:var(--s2);stroke-width:2}.s1f{fill:var(--s1);stroke:var(--bg);stroke-width:2}.s2f{fill:var(--s2);stroke:var(--bg);stroke-width:2}
.cropset{margin:14px 0}.ct{font-size:12px;color:var(--mut);margin-bottom:4px}.crops{display:flex;flex-wrap:wrap;gap:6px}
figure{margin:0}figcaption{font-size:11px;color:var(--mut);text-align:center}img.px{image-rendering:pixelated;display:block}
.legend span{display:inline-flex;align-items:center;gap:6px;margin-right:16px;font-size:12px}.legend i{width:14px;height:3px;display:inline-block}
code{font-size:12px}
'''


def build(out, shots_dir=None):
    dev = json.loads((RES / 'dev.json').read_text())
    hold = json.loads((RES / 'holdout.json').read_text())
    real = json.loads((RES / 'real.json').read_text()) if (RES / 'real.json').is_file() else None
    perf = json.loads((RES / 'perf.json').read_text()) if (RES / 'perf.json').is_file() else None
    p0 = json.loads((RES / 'p0_rerun.json').read_text())
    rp = json.loads((RES / 'repeat_probe.json').read_text())
    cache = ROOT.parent / 'cache'
    grade_cols = [('bg', '背景風格誤差'), ('all', '全圖相對目標'), ('prot', '人物相對原圖'), ('prot_vs_target', '人物相對目標'),
                  ('worst_bg', '最差個案·背景'), ('worst_prot_p95', '最差·人物P95')]
    edge_cols = [('edge', '邊界相對理想合成'), ('halo_out', '外圈光暈(1–8px)'), ('bleed_in', '內圈滲色(1–6px)'), ('worst_edge_p95', '最差·邊界P95')]
    id_cols = [('change', '整體變化(漂移)'), ('worst_change', '最差個案變化'), ('prot', '人物變化')]
    parts = [f'<style>{CSS}</style><main><h1>ToneRelay AI 追色 3.0 · P1 研究報告</h1>',
             f'<p class="muted">分支 research/color-matching-v3-p1 · 引擎 {dev["engine"]} · 路由 {dev["route"]} · '
             f'開發組 {len(dev["cases"])} 例、封存組 {len(hold["cases"])} 例（封存清單於任何評估前提交）。ΔE00 愈低愈好。</p>']
    parts.append(VERDICT)
    for split, data in (('封存組（holdout，未用於調參）', hold), ('開發組（dev）', dev)):
        s = data['summary']
        parts.append(f'<h2>{split}：風格精度與人物保護</h2>')
        parts.append(table({k: v for k, v in s.items() if not k.startswith('id')}, ['none', 's22', 'B', 'P1', 'P1full', 'E1'], grade_cols))
        parts.append(f'<h3>{split}：無風格差異時的漂移（應為 0）</h3>')
        parts.append(table({k: v for k, v in s.items() if k.startswith('id')}, ['none', 's22', 'B', 'P1', 'P1full', 'E1'], id_cols))
        parts.append(f'<h3>{split}：透明邊緣與光暈（同一 Scene 2.2 色表比較保護方法；理想值為鎖定人物）</h3>')
        parts.append(table({k: v for k, v in s.items() if k in ('cross', 'consensus', 'conflict')},
                           ['B', 'P1g', 'P1lock', 'B_deg', 'P1lock_deg', 'P1_deg', 'P1noref_deg'], edge_cols))
    parts.append('<h2>保護力度 0–100%：不能只靠鎖住就宣稱成功</h2>')
    parts.append('<div class="legend"><span><i style="background:var(--s1)"></i>人物相對原圖（保護意圖的成本）</span>'
                 '<span><i style="background:var(--s2)"></i>人物相對全追色目標（若使用者其實想讓人物一起追色）</span></div>')
    parts.append(strength_chart(dev, hold))
    if real:
        parts.append('<h2>真實照片（模型遮罩 portrait.onnx + skyseg.onnx）</h2><p class="muted">人物與背景指標用 P0 人工內部框，不用模型遮罩評分。'
                     + ' '.join(html.escape(x) for x in real.get('skipped', [])) + '</p>')
        parts.append(real_table(real))
        parts.append('<h3>100% 裁切（1 影像像素 = 1 螢幕像素）</h3>' + crops_real(cache / 'real_crops.npz'))
    parts.append('<h2>合成場景 100% 裁切（髮絲／假髮邊界）</h2>')
    parts.append(crops_synth(cache / 'holdout_images.npz', '封存組'))
    parts.append(crops_synth(cache / 'dev_images.npz', '開發組'))
    parts.append('<h2>重複追色與負片</h2>' + repeat_html(rp))
    parts.append('<h2>P0 B 基線重現</h2>' + p0_html(p0))
    parts.append('<h2>效能（CPU）</h2>' + perf_table(perf))
    if shots_dir and Path(shots_dir).is_dir():
        imgs = ''.join(f'<figure><img src="data:image/png;base64,{base64.b64encode(p.read_bytes()).decode()}" style="width:100%;max-width:1100px"><figcaption>{p.stem}</figcaption></figure>'
                       for p in sorted(Path(shots_dir).glob('*.png')) if p.stem in ('01_person_result', '02_view_masks', '02_view_heat', '03_brush_weight'))
        parts.append('<h2>研究介面（Linux offscreen 截圖）</h2>' + imgs)
    parts.append(LIMITS + '</main>')
    Path(out).write_text('<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8"><title>ToneRelay AI 追色 P1 研究報告</title>'
                         '<meta name="claude:search" content="ToneRelay AI 追色 P1 研究報告：比較不編輯、Scene 2.2、B 固定保護與 P1 在開發組與封存組的風格誤差、人物保護、無風格漂移與邊界光暈。含保護力度曲線、真實照片與合成場景 100% 裁切、重複追色與效能表。">'
                         '<meta name="viewport" content="width=device-width,initial-scale=1"></head><body>' + ''.join(parts) + '</body></html>')


def repeat_html(rp):
    rows = []
    for case, v in rp.items():
        for mode in ('scene', 'distribution', 'aligned'):
            last = v[mode][-1]
            rows.append(f'<tr><td>{case}</td><td>{mode}</td><td>{last.get("iteration")}</td><td>{f(last.get("change_vs_first"))}</td>'
                        f'<td>{"是" if last.get("inverted") else ("拒絕" if last.get("refused") else "否")}</td></tr>')
        rows.append(f'<tr><td>{case}</td><td class="m">P1（每次自原圖重播）</td><td>3</td><td>0.00</td><td>{"否" if v["p1_replay"]["identical"] else "不一致"}</td></tr>')
    return ('<p>以上一輪輸出當成下一輪來源（錯誤作法）重複擬合 6 次，量測與第一次結果的差距及中性軸是否反轉；P1 每次從不可變原圖重新擬合與渲染。</p>'
            '<table><thead><tr><th>案例</th><th>模式</th><th>次數</th><th>相對第一次 ΔE00</th><th>中性軸反轉</th></tr></thead><tbody>'
            + ''.join(rows) + '</tbody></table>')


def p0_html(p0):
    s, o = p0['summary']['positive'], p0['p0_summary']['positive']
    return (f'<p>COCO 872、三份 RAW 及凍結 TIFF（SHA b763932a…）在本機重建，輸入逐位相同。15 例中 {p0["hash_mismatches"]} 例 Scene 2.2 輸出雜湊與 P0 不同（Intel vs AMD 的 SIMD 浮點捨入），'
            f'但所有 ROI 中位數與 P95 的最大差異為 {p0["max_roi_abs_diff"]}（容許 {p0["tolerance"]}）。</p>'
            f'<table><thead><tr><th>版本</th><th>背景（本次／P0）</th><th>人物（本次／P0）</th></tr></thead><tbody>'
            + ''.join(f'<tr><td>{k}</td><td>{s[k]["background"]["mean_of_medians"]:.4f} / {o[k]["background"]["mean_of_medians"]:.4f}</td>'
                      f'<td>{s[k]["person"]["mean_of_medians"]:.4f} / {o[k]["person"]["mean_of_medians"]:.4f}</td></tr>' for k in s)
            + '</tbody></table>')


VERDICT = '<div class="verdict" id="verdict">VERDICT_PLACEHOLDER</div>'
LIMITS = '''<h2>限制</h2><ul>
<li>合成場景以實測光譜、照明與兩台 NPL 相機感光曲線生成，提供逐像素真值，但不是真實人像；人物分割模型無法辨識這些圖形，因此合成組使用真值遮罩與刻意劣化的遮罩，真實模型遮罩另以 NASA 與 COCO 照片評估。</li>
<li>跨場景（不同內容）的參考仍無法自動分辨「調色」與「場景本身的顏色」；P1 在此沿用 Scene 2.2，並以證據提示，而非宣稱已解決 identity 偵測。</li>
<li>單張 RGB 無法唯一還原反射光譜、光源與相機響應；本研究的白平衡層與保護層是可分離的影像處理合約，不是光譜重建。</li>
<li>全域 33³／64³ 色表只包含白平衡與全域風格；語意保護需要配方 JSON 或成品 TIFF。</li>
<li>所有計時為 Linux x86-64 共享 2 vCPU；未在實體 M4、Windows 或 RTX 3080 驗證。介面僅經 Linux offscreen 測試，不符合原生桌面 Gate D。</li></ul>'''


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('out')
    p.add_argument('--shots')
    p.add_argument('--verdict', type=Path, help='HTML fragment with the written conclusion')
    a = p.parse_args()
    build(a.out, a.shots)
    if a.verdict:
        t = Path(a.out).read_text().replace('VERDICT_PLACEHOLDER', a.verdict.read_text())
        Path(a.out).write_text(t)
