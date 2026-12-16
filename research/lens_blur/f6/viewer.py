"""Offline F6 Renderer Arena viewer (no network). Reuses the F5 page shell."""
import argparse
import html
import json
from pathlib import Path

import tifffile

from ..f5.viewer import PAGE, webp

LABELS = {'input': '原圖', 'reference': '光線真值', 'depth': '深度', 'alpha': 'Alpha', 'coc': 'CoC 圖',
          'fp32': 'DA V2 深度', 'modnet': 'MODNet', 'r1': 'R1', 'r2': 'R2', 'f3': 'F3', 'f5': 'F5',
          'bm_classical': 'BokehMe 傳統(γ4)', 'bm_classical_linear': 'BokehMe 傳統(線性)',
          'bokehme': 'BokehMe 完整', 'drbokeh_style': 'Dr.Bokeh 式原型', 'f6_hybrid': 'F6 混合（MODNet）',
          'f5_birefnet': 'F5＋BiRefNet', 'f6_hybrid_birefnet': 'F6 混合＋BiRefNet'}
ORDER = ['input', 'reference', 'r1', 'r2', 'f3', 'f5', 'f6_hybrid', 'f6_hybrid_birefnet', 'f5_birefnet', 'bokehme', 'bm_classical', 'bm_classical_linear',
         'drbokeh_style', 'depth', 'fp32', 'alpha', 'modnet', 'coc']


def arena(folder, stage, group_label):
    rows = json.loads((folder / f'arena-stage{stage}.json').read_text())
    scenes = []
    for name in dict.fromkeys(r['scene'] for r in rows):
        d = folder / name
        items = {k: webp(tifftile) for k in ORDER if (tifftile := _read(d / f'{k}.tif')) is not None}
        m = {r['method']: r for r in rows if r['scene'] == name}
        note = f'第 {stage} 階段（{"真值深度＋真值 alpha" if stage == 1 else "共用模型輸入 DA V2 FP32＋MODNet＋U²-Net-P"}）。對光線真值線性 MAE：' + \
            '，'.join(f"{LABELS[k]} {v['mae']:.4f}" for k, v in m.items())
        if stage == 2 and 'reference' not in items:
            ref = folder.parent / 'arena1' / name / 'reference.tif'
            if ref.exists():
                items['reference'] = webp(tifffile.imread(ref))
        scenes.append(dict(name=name, group=group_label, images=items, note=note))
    return scenes


def _read(path):
    return tifffile.imread(path) if path.exists() else None


def photos(folder):
    rows = json.loads((folder / 'photos.json').read_text())
    out = []
    for r in rows:
        d = folder / r['scene']
        items = {k: webp(t) for k in ORDER if (t := _read(d / f'{k}.tif')) is not None}
        extra = folder / 'photos-extra.json'
        if extra.exists():
            for e in json.loads(extra.read_text()):
                if e['scene'] == r['scene']:
                    r['versions'].update(e['versions'])
        note = ('F3 對照包實拍（像素 SHA 已核對），無像素真值；全部方法共用同一組深度／matte／焦段。'
                '相對原圖平均變動：' + '，'.join(f"{LABELS[k]} {v['change']:.0f}" for k, v in r['versions'].items()))
        out.append(dict(name=r['scene'], group='實拍（無真值）', images=items, note=note))
    return out


def main(out, arena1, arena2, photo_dir, stamp=''):
    scenes = photos(photo_dir) + arena(arena1, 1, '第 1 階段：真值輸入') + arena(arena2, 2, '第 2 階段：模型輸入')
    page = (PAGE.replace('LABELS', json.dumps(LABELS, ensure_ascii=False))
            .replace('DATA_STAMP', html.escape(stamp)).replace('SCENES', json.dumps(scenes), 1))
    page = page.replace('Lens Blur F5 · 同圖對照', 'Lens Blur F6 · Renderer Arena')
    page = page.replace("const b=k.includes('f5')?'f5':(k.includes('f5_auto')?'f5_auto':k[k.length-1]);",
                        "const b=k.includes('reference')?'reference':(k.includes('f6_hybrid_birefnet')?'f6_hybrid_birefnet':(k.includes('f5')?'f5':k[k.length-1]));")
    out.write_text(page, encoding='utf-8')
    print(out, len(scenes), 'scenes', out.stat().st_size, 'bytes')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('out', type=Path)
    p.add_argument('--arena1', type=Path, required=True)
    p.add_argument('--arena2', type=Path, required=True)
    p.add_argument('--photos', type=Path, required=True)
    p.add_argument('--stamp', default='')
    a = p.parse_args()
    main(a.out, a.arena1, a.arena2, a.photos, a.stamp)
