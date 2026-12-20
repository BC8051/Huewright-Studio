"""SegFormer-B2 vs bundled MediaPipe parser inside Portrait V2: label agreement and downstream edit agreement.

usage: parser_compare.py REPO OUT.json IMAGE...   (needs TONERELAY_PORTRAIT_V2_MODELS with the SegFormer file)
No ground truth here: these are agreement numbers between the two parsers, not accuracy.
"""
import os, sys, json, time
from pathlib import Path
import numpy as np
sys.path.insert(0, sys.argv[1])
from tone_relay.imaging import load_photo
from tone_relay.portrait_v2 import studio as pv2, parsing
from tone_relay.portrait_v2.parsing import INDEX

GROUPS = {
    'hair': ['hair'], 'face': ['face'], 'skin_all': list(parsing.SKIN),
    'arms': ['left_arm', 'right_arm'], 'legs': ['left_leg', 'right_leg'],
    'upper': ['upper_clothes'], 'lower': ['pants', 'skirt', 'dress'], 'cloth_all': list(parsing.SOFT_CLOTH),
    'rigid': list(parsing.RIGID), 'person': [n for n in parsing.LABELS if n != 'background'],
}
EDITS = {
    'smooth': (('smooth', .7),), 'flyaway': (('flyaway', .7),), 'waist': (('waist', -.6),),
    'legs': (('leg_length', .5),), 'thighs': (('thighs', -.5),), 'arms': (('upper_arms', -.5),), 'face_width': (('face_width', -.5),),
}


def analyse(image, which):
    os.environ['TONERELAY_PORTRAIT_V2_PARSER'] = which
    pv2.clear()
    t = time.perf_counter()
    found = pv2.analyze(image)
    return found, time.perf_counter() - t


rows = []
for name in sys.argv[3:]:
    image = load_photo(Path(name), 1560).image
    seg, t_seg = analyse(image, 'segformer')
    mp, t_mp = analyse(image, 'mediapipe')
    row = dict(image=Path(name).name, people=len(seg.photo.people), t_segformer=round(t_seg, 2), t_mediapipe=round(t_mp, 2))
    ious = {g: [] for g in GROUPS}
    for a, b in zip(seg.photo.people, mp.photo.people):
        if a.parsing is None or b.parsing is None or a.parsing.shape != b.parsing.shape:
            continue
        for g, names in GROUPS.items():
            ia = np.isin(a.parsing, [INDEX[n] for n in names])
            ib = np.isin(b.parsing, [INDEX[n] for n in names])
            u = (ia | ib).sum()
            if u > 50:
                ious[g].append(float((ia & ib).sum() / u))
    row['iou'] = {g: round(float(np.mean(v)), 3) for g, v in ious.items() if v}
    controls = {k for k, _ in pv2.SKIN} | {k for k, _ in pv2.BODY} | {k for k, _ in pv2.face_controls()}
    agreement = {}
    for edit, values in EDITS.items():
        values = tuple((k, v) for k, v in values if k in controls)
        if not values:
            continue
        e = pv2.PortraitV2(True, values, 'all')
        out_seg = pv2.apply(image, e, seg).astype(np.float32)
        out_mp = pv2.apply(image, e, mp).astype(np.float32)
        base = image.astype(np.float32)
        change = np.abs(out_seg - base).mean()
        disagree = np.abs(out_seg - out_mp).mean()
        agreement[edit] = dict(change_seg=round(float(change / 655.35), 4), change_mp=round(float(np.abs(out_mp - base).mean() / 655.35), 4),
                               disagreement=round(float(disagree / 655.35), 4))
    row['edits'] = agreement
    rows.append(row)
    print(json.dumps(row, ensure_ascii=False), flush=True)
Path(sys.argv[2]).write_text(json.dumps(rows, indent=1, ensure_ascii=False))
