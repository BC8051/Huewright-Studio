"""Recalculate the development comparisons and check the frozen R1 controls."""
import argparse
import json
from pathlib import Path
from statistics import mean

DOC = Path(__file__).resolve().parents[1]/'research/lens_blur'


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def verify(folder):
    charts = load(folder/'studio-charts.json')
    photos = load(folder/'studio-photos.json')
    old = {(r['case'],r['variant']):r['output'] for r in load(DOC/'cross.json') if r['renderer']==1}
    control = {v['input']:v for v in load(DOC/'continuation/first-studio/studio-photos.json')}
    if len(charts)!=74 or len({(v['scene'],v['model'],v['version']) for v in charts})!=74:
        raise ValueError('Incomplete charts')
    if len(photos)!=23 or set(control)!={r['input'] for r in photos}:
        raise ValueError('Unmatched photo runs')
    if len({r['scene'] for r in photos})!=21:
        raise ValueError('Scene number changed')
    for r in photos:
        baseline = control[r['input']]
        if (baseline['versions']['r1']['output']!=r['versions']['r1']['output'] or
                any(r[k]!=baseline[k] for k in ('size','focus','scene'))):
            raise ValueError('Photo control changed on '+r['scene'])
    matched = {(r['scene'],r['model']):r['output'] for r in charts
               if r['version']==1 and (r['scene'],r['model']) in old}
    if matched!=old or len(matched)!=27:
        raise ValueError('R1 calibration changed')
    groups = [('mae',{'incline','floor'},2), ('mae',{'pavement','tilted','opposite'},3),
              ('edge',None,6), ('spill',None,6), ('partial',None,3)]
    print('model / version / ambiguous slopes / perspective / edge / background-side / partial')
    for m in ('truth','fp32','q4','drag'):
        for v in ((2,) if m=='drag' else (1,2)):
            rows = [x for x in charts if x['model']==m and x['version']==v]
            if len(rows)!=(2 if m=='drag' else 12):
                raise ValueError('Incomplete group')
            fields = []
            for metric,names,count in groups[:1 if m=='drag' else len(groups)]:
                values = [x[metric] for x in rows if x[metric] is not None and
                          (names is None or x['scene'] in names)]
                if len(values)!=count:
                    raise ValueError(f'Wrong sample count {m} {v} {metric}')
                fields.append(format(mean(values),'.6f'))
            print(m,v,*fields)
    print('27 R1 charts and 23 real-photo controls verified')
    for row in photos:
        if row['scene']=='white':
            for name,metrics in row['versions'].items():
                print('White',max(row['size']),name,'antler, staff, face, background',
                      *(format(metrics[k],'.2f') for k in ('antler','staff','face','background')))


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('folder',type=Path,nargs='?',default=DOC/'continuation/final-studio')
    verify(**vars(p.parse_args()))
