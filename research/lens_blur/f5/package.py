"""Package F5 RGB16 outputs with a manifest (file and pixel SHA-256, size, ICC).

Every TIFF is re-read after zipping and compared with the manifest.
"""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

import tifffile


def entry(path, arcname):
    data = path.read_bytes()
    with tifffile.TiffFile(path) as t:
        a = t.asarray()
        tag = t.pages[0].tags.get(34675)
        icc = hashlib.sha256(tag.value).hexdigest() if tag else None   # read while the file is open
    return dict(file=arcname, bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
                rgb16=hashlib.sha256(a.tobytes()).hexdigest(), shape=list(a.shape), dtype=str(a.dtype),
                icc_sha256=icc)


def build(out, groups, readme):
    files = []
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_STORED) as z:
        z.writestr('README.txt', readme)
        for prefix, folder, names in groups:
            for path in sorted(folder.rglob('*.tif')):
                if names and path.stem not in names:
                    continue
                arc = f'{prefix}/{path.relative_to(folder).as_posix()}'
                files.append(entry(path, arc))
                z.write(path, arc)
        z.writestr('manifest.json', json.dumps(files, indent=1) + '\n')
    # Re-read from the archive.
    with zipfile.ZipFile(out) as z:
        for f in files:
            data = z.read(f['file'])
            if hashlib.sha256(data).hexdigest() != f['sha256']:
                raise ValueError('ZIP mismatch ' + f['file'])
    print(out, len(files), 'TIFF', out.stat().st_size, 'bytes', hashlib.sha256(out.read_bytes()).hexdigest())
    return files


README = """ToneRelay Studio · Lens Blur F5（研究版）同圖輸出

研究版本，未經真實 Lightroom 對照與獨立盲評，不可當作正式畫質結論。
所有 TIFF 為 RGB16、內嵌 sRGB ICC。manifest.json 列出檔案 SHA-256 與
像素陣列 SHA-256（小端 RGB16）、尺寸與 ICC 雜湊。

kit/      F3 RGB16 對照包 9 組實拍的 F5 輸出（輸入、R1、F3、F1、F2 請用原對照包）
photos/   開發組實拍：input / r1 / f3 / f3_fine / f5（本機推論）
charts/   合成失敗族：input / reference（光線真值）/ r1 / f3_studio / f5_auto
xt5/      X-T5 7752x5178 原尺寸：r1 / f3 / f5（另一個 ZIP）

實拍與合成的署名、授權見 F3 對照包 manifest 與專案 research/lens_blur。
CC BY-SA 來源的衍生影像沿用相同授權。
"""


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('out_dir', type=Path)
    p.add_argument('--kit', type=Path)
    p.add_argument('--photos', type=Path)
    p.add_argument('--charts', type=Path)
    p.add_argument('--xt5', type=Path)
    a = p.parse_args()
    a.out_dir.mkdir(parents=True, exist_ok=True)
    report = {}
    report['main'] = build(a.out_dir / 'ToneRelay-Lens-Blur-F5-RGB16.zip',
                           [('kit', a.kit, {'f5'}), ('photos', a.photos, None), ('charts', a.charts, None)], README)
    if a.xt5:
        report['xt5'] = build(a.out_dir / 'ToneRelay-Lens-Blur-F5-XT5-Full.zip',
                              [('xt5', a.xt5, None)], README)
    (a.out_dir / 'packages.json').write_text(json.dumps(report, indent=1) + '\n')
