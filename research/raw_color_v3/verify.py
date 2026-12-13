"""Audit committed experiment receipts offline. No private paths or model weights needed."""
from pathlib import Path
import json
import hashlib
from .matrix import build

ROOT=Path(__file__).resolve().parents[2]


def read(p):
    return json.loads(p.read_text(encoding='utf-8'),
                      parse_constant=lambda v: (_ for _ in ()).throw(ValueError(v)))


def check(good, name):
    if not good:
        raise ValueError(name)


def audit():
    index=read(ROOT/'EXPERIMENTS.json')
    results={}
    for group in index['experiments']:
        for file,expected in group['receipts'].items():
            p=ROOT/file
            check(hashlib.sha256(p.read_bytes()).hexdigest()==expected,file)
            results[p.stem]=read(p)
    check(set(results)=={f.stem for f in (ROOT/'benchmarks/results/raw-color-v3').glob('*.json')},'coverage')
    check(read(ROOT/'RAW_COMPATIBILITY_MATRIX.json')==build(),'compatibility index')
    check(all(r['original_preserved'] and r['export_roundtrip']['tiff_pixel_exact']
              for r in results['raw22']['records']),'roundtrip')
    for group in results['wave']['runs']:
        key='rowpairs' if group['half_size'] else 'wavefront'
        check(all(r['hash']==group['stock_omp1'] for r in group['groups'][key]),key)
    frozen=results['frozen-1']['trials']+results['frozen-4']['trials']
    for k in ['input','segmentation','look','grade']:
        check(all(t[k]==frozen[0][k] for t in frozen),k)
    for a,b in zip(results['paired']['cases'],results['guard']['cases'],strict=True):
        check((a['style'],a['refs'],a['metrics']['scene22'])==
              (b['style'],b['refs'],b['metrics']['scene22']),'identical control')
    models=read(ROOT/'MODEL_CANDIDATES.json')['candidates']
    check(models[0]['weight_sha256']==read(ROOT/'SOURCE_ASSETS.json')['files']
          ['tone_relay/assets/portrait.onnx']['sha256'],'portrait')
    check(models[1]['weight_sha256']==results['frozen-1']['model_digest'],'ridge')
    print(f'{len(results)} receipts verified, including controls, model pins and matrix.')


if __name__=='__main__':
    audit()
