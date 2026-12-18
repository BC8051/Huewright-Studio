"""Apply the pre-registered E1/E2/T1/S1 gates (docs/studio/LENS-EDGE-241.md) to a metrics file."""
import json, sys
import numpy as np
R = json.load(open(sys.argv[1]))
names = sys.argv[2].split(',')
bins = R[0]['transition_bins']
i10, i20 = bins.index(-0.1), bins.index(-0.2)
def med(xs): xs = [x for x in xs if x is not None]; return float(np.median(xs)) if xs else float('nan')
out = {}
for n in names + (['lightroom'] if 'lightroom' in R[0]['outputs'] else []):
    rows = [r['outputs'][n] for r in R if n in r['outputs']]
    base = [r['outputs']['eq'] for r in R if n in r['outputs']]
    edge = [o['edge_inner'] for o in rows]
    leak = [o.get('leakage') for o in rows]
    curve = np.nanmedian(np.array([[np.nan if v is None else v for v in o['transition']] for o in rows], float), 0)
    worse = [ (o.get('leakage') or 0) - (b.get('leakage') or 0) for o, b in zip(rows, base) if o.get('leakage') is not None and b.get('leakage') is not None]
    faces = [o['face'] for o in rows if o['face'] is not None]
    g = dict(edge_median=round(med(edge), 3), edge_min=round(min(edge), 3), leak_median=round(med(leak), 3),
             leak_worst_vs_eq=round(max(worse), 3) if worse else None, t10=round(float(curve[i10]), 3), t20=round(float(curve[i20]), 3),
             subject=round(med([o['subject'] for o in rows]), 3), face=round(med(faces), 3), face_min=round(min(faces), 3),
             sigma=round(med([o['sigma'] for o in rows]), 2))
    g['E1'] = g['edge_median'] >= .99 and g['edge_min'] >= .90
    g['E2'] = (g['leak_median'] <= .069 if g['leak_median'] == g['leak_median'] else True) and (g['leak_worst_vs_eq'] is None or g['leak_worst_vs_eq'] <= .03)
    g['T1'] = g['t10'] <= .95 and g['t20'] <= .85
    g['S1'] = g['subject'] >= .97 and g['face'] >= .98 and g['face_min'] >= .95
    g['ALL'] = g['E1'] and g['E2'] and g['T1'] and g['S1']
    out[n] = g
    print(f"{n:10}", g)
json.dump(out, open(sys.argv[1].replace('.json', '-gates.json'), 'w'), indent=1)
