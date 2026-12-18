"""Separate RAW decoder variability from repeat Lens rendering on frozen RGB."""
from argparse import ArgumentParser
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path

import cv2
import numpy as np

from tone_relay.edit_state import EditSettings
from tone_relay.imaging import load_photo, resize_photo
from tone_relay.lens_analysis import analyze
from tone_relay.lens_blur import LensBlur, focus_range
from tone_relay.model_store import DEPTH_FP32, SUBJECT, configure_store


def run(source, models):
    cv2.setNumThreads(2)
    configure_store(models)
    lens = LensBlur(enabled=True, depth_model=DEPTH_FP32.version, subject_model=SUBJECT.version, boost=.35)
    with source.open('rb') as stream:
        digest = file_digest(stream, 'sha256').hexdigest()
    report = dict(source_sha256=digest, omp=os.environ.get('OMP_NUM_THREADS'), decoded=[], frozen=[])
    def measurement(image, maps):
        return dict(rgb=sha256(image).hexdigest(), depth=sha256(maps.depth).hexdigest(),
                    subject=sha256(maps.subject).hexdigest(), focus=focus_range(maps.depth, lens, maps.subject))
    options = EditSettings().raw
    for _ in range(2):
        image = load_photo(source, raw_options=options).image
        report['decoded'].append(measurement(image, analyze(image, lens)))
    work = resize_photo(image, 1560)
    for _ in range(2):
        maps = analyze(work, lens)
        row = measurement(work, maps)
        row['output'] = sha256(maps.render(work, lens)).hexdigest()
        report['frozen'].append(row)
    with source.open('rb') as stream:
        assert file_digest(stream, 'sha256').hexdigest() == digest
    print(json.dumps(report, indent=2))
    assert report['frozen'][0] == report['frozen'][1]


if __name__ == '__main__':
    parser = ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('models', type=Path)
    args = parser.parse_args()
    run(args.source, args.models)
