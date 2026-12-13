"""Build a sample-level index. Never infer support from an extension or verified download."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / 'benchmarks/results'
INDEX = ROOT / 'RAW_COMPATIBILITY_MATRIX.json'
SCOPE = {
    'Fujifilm': 'RAF X-Trans|RAF Bayer|RAF Super CCD|RAF EXR',
    'Sony': 'ARW compressed|ARW uncompressed|ARW lossless L/M/S|SR2|SRF|Pixel Shift',
    'Canon': 'CRW|CR2|CR3|C-RAW|sRAW|mRAW|Dual Pixel',
    'Nikon': 'NEF|NRW|NEF HE|NEF HE*',
    'Panasonic': 'RW2', 'Olympus / OM System': 'ORF',
    'Pentax / Ricoh': 'PEF|DNG|Pixel Shift', 'Leica': 'DNG|RWL|Monochrom',
    'Hasselblad': '3FR|FFF', 'Phase One / Leaf / Mamiya': 'IIQ|MOS',
    'Sigma': 'X3F Foveon|DNG', 'Kodak': 'DCR|KDC', 'Minolta': 'MRW', 'Samsung': 'SRW|mobile DNG',
    'Apple': 'ProRAW|DNG', 'Google': 'DNG|HDR+ composite', 'Huawei': 'DNG|RYYB device',
    'DJI': 'DNG', 'GoPro': 'GPR', 'Autel': 'DNG',
}


def historical():
    report = json.loads((RESULTS / 'raw22-compatibility.json').read_text())
    rows = []
    for s in report['samples']:
        row = {key: s.get(key) for key in ('make', 'model', 'mode', 'file', 'sha256', 'license',
                                           'url', 'iso', 'orientation')}
        row['container'] = Path(s['file']).suffix.upper()[1:]
        row['codec'] = None  # aspect ratio or bit depth does not identify compression
        row['sampling'] = s.get('layout')
        row['isp'] = {}
        for engine in ('legacy', 'fp32'):
            route = s[engine]
            state = ('error' if 'error_type' in route else 'fallback' if route.get('fallback')
                     or (engine == 'fp32' and route.get('method') == 'Legacy') else 'preview')
            row['isp'][engine] = dict(outcome=state, **route)
        rows.append(row)
    return dict(receipt='benchmarks/results/raw22-compatibility.json', environment=report['environment'],
                preview_limit=report['preview_side'], samples=rows)


def measured():
    d = RESULTS/'raw-color-v3'
    bench = json.loads((d/'raw22.json').read_text())
    meta = json.loads((d/'ingest.json').read_text())
    labels = {'X-T5.RAF': ('Fujifilm','X-T5','14-bit compressed RAF, 3:2'),
              'a7RV-lossless-large.ARW': ('Sony','ILCE-7RM5','14-bit ARW, QA fixture labelled lossless large'),
              '70D-full.CR2': ('Canon','EOS 70D','full RAW CR2')}
    rows = []
    for item in meta:
        name = item['file']
        make, model, mode = labels[name]
        isp = {}
        for r in bench['records']:
            if r['file'] != name:
                continue
            if r['input_sha256'] != item['sha256'] or not r['original_preserved']:
                raise ValueError('Mismatched input')
            isp[r['settings']['engine']] = dict(
                method=r.get('method','Legacy'), fallback=r.get('fallback',''),
                full_shape=r['full_shape'], preview_shape=r['preview_shape'],
                pixel_sha256=r['full_pixel_sha256'], export=r['export_roundtrip'])
        if set(isp) != {'legacy','fp32'}:
            raise ValueError('Missing measured route')
        rows.append(dict(make=make,model=model,mode=mode,container=Path(name).suffix[1:],
                         codec_basis='Source catalogue and QA label, no bitstream audit',
                         rawpy=bench['rawpy'],libraw=bench['libraw'],isp=isp,
                         **{k: item[k] for k in ('file','url','license','sha256','sampling')}))
    return rows


def build():
    return dict(schema=1, policy='Unlisted combinations unverified. Scope is a test backlog only. '
                'Null codec means unknown. Preview, fallback, errors and full renders are distinct.',
                scope={k: v.split('|') for k, v in SCOPE.items()},
                sampling_scope=['Bayer', 'X-Trans', 'Quad Bayer', 'Nona Bayer', 'RGBW', 'RYYB',
                                'RGBE', 'Foveon', 'Super CCD', 'EXR', 'Monochrome', 'multiframe',
                                'composite', 'linear RGB'], historical_only=historical(),
                receipts=['benchmarks/results/raw-color-v3/'+f+'.json' for f in ('raw22','ingest')],
                measured=measured())


if __name__ == '__main__':
    INDEX.write_text(json.dumps(build(), indent=2, ensure_ascii=False, allow_nan=False) + '\n')
