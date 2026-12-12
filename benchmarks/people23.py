"""Measure local people proposals against COCO 2017 validation polygons.

Usage: PYTHONPATH=. python benchmarks/people23.py PATH/TO/FIXTURES > report.json
No images, embeddings, paths, or individual annotations leave the process.
"""
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import platform
import sys
from time import perf_counter

import cv2
import numpy as np

from tone_relay.people import detect_people
from tone_relay.portrait_pose import primary_pose


def samples(data):
    # Deterministic selection by ID, license and population; no output-based filtering.
    people = defaultdict(list)
    for ann in data['annotations']:
        if ann['category_id'] == 1:
            people[ann['image_id']].append(ann)
    counts = defaultdict(int)
    for item in sorted(data['images'], key=lambda x: x['id']):
        if item['license'] not in (4, 7, 8):
            continue
        group = people[item['id']]
        if not group or any(a['iscrowd'] for a in group):
            continue
        ratio = max(a['bbox'][3] for a in group) / item['height']
        group_type = ('distant' if ratio < .31 else 'single' if len(group) == 1
                      else 'group' if len(group) <= 4 else 'crowd')
        if counts[group_type] < 4:
            counts[group_type] += 1
            yield item, group, group_type


def evaluate(predicted, truth, small):
    pairs = []
    for i, mask in enumerate(predicted):
        for j, actual in enumerate(truth):
            pairs.append((float((mask & actual).sum() / (mask | actual).sum()), i, j))
    found, assigned, ious = set(), set(), []
    for iou, i, j in sorted(pairs, reverse=True):
        if iou >= .50 and j not in found and i not in assigned:
            found.add(j)
            assigned.add(i)
            ious.append(iou)
    return dict(predictions=len(predicted), hits=len(found), small_hits=len(found & small), matched_iou=ious)


def run(root):
    cv2.setNumThreads(2)
    labels = (root / 'instances_val2017.json').read_bytes()
    records = []
    for item, group, kind in samples(json.loads(labels)):
        image = (root / item['file_name']).read_bytes()
        rgb = cv2.imdecode(np.frombuffer(image, np.uint8), cv2.IMREAD_COLOR)[:, :, ::-1].copy()
        assert rgb.shape[:2] == (item['height'], item['width'])
        truth = []
        for ann in group:
            mask = np.zeros(rgb.shape[:2], np.uint8)
            for polygon in ann['segmentation']:
                cv2.fillPoly(mask, [np.rint(polygon).astype(np.int32).reshape(-1, 2)], 1)
            truth.append(mask.astype(bool))
        small = {i for i, p in enumerate(group) if p['bbox'][3] < 64}
        begin = perf_counter()
        pose = primary_pose(rgb.astype(np.uint16)*257)
        baseline = evaluate([] if pose is None else [pose.mask >= .5], truth, small)
        baseline['seconds'] = perf_counter()-begin
        begin = perf_counter()
        people = detect_people(rgb)
        current = evaluate([p.mask >= .5 for p in people], truth, small)
        current['seconds'] = perf_counter()-begin
        records.append(dict(id=item['id'], sha256=hashlib.sha256(image).hexdigest(), kind=kind,
                            people=len(group), small=len(small), baseline=baseline, current=current))
    result = dict(backend='OpenCV DNN CPU', cv2=cv2.__version__, os=platform.system(),
                  annotation_sha256=hashlib.sha256(labels).hexdigest(), records=records)
    for version in ('baseline', 'current'):
        hits = sum(r[version]['hits'] for r in records)
        preds = sum(r[version]['predictions'] for r in records)
        total = sum(r['people'] for r in records)
        result[version] = dict(hits=hits, predictions=preds, annotated=total, recall=hits/total,
                               precision=hits/preds if preds else None,
                               small_hits=sum(r[version]['small_hits'] for r in records),
                               small_total=sum(r['small'] for r in records),
                               median_seconds=float(np.median([r[version]['seconds'] for r in records])),
                               mean_matched_iou=float(np.mean([v for r in records
                                                              for v in r[version]['matched_iou']])) if hits else None)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == '__main__':
    run(Path(sys.argv[1]))
