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


def build():
    return dict(schema=1, policy='Unlisted combinations unverified. Scope is a test backlog only. '
                'Null codec means unknown. Preview, fallback, errors and full renders are distinct.',
                scope={k: v.split('|') for k, v in SCOPE.items()},
                sampling_scope=['Bayer', 'X-Trans', 'Quad Bayer', 'Nona Bayer', 'RGBW', 'RYYB',
                                'RGBE', 'Foveon', 'Super CCD', 'EXR', 'Monochrome', 'multiframe',
                                'composite', 'linear RGB'], historical_only=historical(), measured=[])


if __name__ == '__main__':
    INDEX.write_text(json.dumps(build(), indent=2, ensure_ascii=False, allow_nan=False) + '\n')
