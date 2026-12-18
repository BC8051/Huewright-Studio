"""Check a fixed local ROI on actual 40/61 MP sources. No photos or paths enter the report."""
from hashlib import file_digest
import json
from pathlib import Path
import platform
from tempfile import TemporaryDirectory
from time import monotonic
import sys

import cv2
import numpy as np

from tone_relay.imaging import load_photo
from tone_relay.model_store import LAMA_COMPACT, configure_store
from tone_relay.retouch import Stroke, render_retouch
from tone_relay.removal import Selection


def sha(path):
    with path.open('rb') as f:
        return file_digest(f, 'sha256').hexdigest()


def evaluate(path):
    digest = sha(path)
    start = monotonic()
    source = load_photo(path).image
    decode = monotonic()-start
    height, width = source.shape[:2]
    small = np.zeros((round(height*1200/width), 1200), np.uint8)
    cv2.circle(small, (438, 321), 10, 255, -1)
    native = cv2.resize(small, (width, height), interpolation=cv2.INTER_NEAREST_EXACT)
    selection = Selection.make(small, 'lama')
    assert selection.model == LAMA_COMPACT.version
    strokes = (Stroke('region', ((.365, .4),), .01, 1., selection=selection),)
    stages = []
    start = monotonic()
    result = render_retouch(source, strokes=strokes, progress=lambda *s: stages.append(s))
    elapsed = monotonic()-start
    assert result.shape == source.shape and result.dtype == np.uint16
    inside = 0
    for y in range(0, height, 128):
        changed = np.any(source[y:y+128] != result[y:y+128], axis=-1)
        assert not np.any(changed[native[y:y+128] == 0])
        inside += int(np.count_nonzero(changed))
    assert inside and sha(path) == digest
    assert any('LaMa' in s[0] and len(s) == 3 and s[1] == s[2] for s in stages)
    return dict(sha256=digest, shape=list(result.shape), decode_seconds=round(decode, 3),
                repair_seconds=round(elapsed, 3), selected=int(np.count_nonzero(native)),
                changed=inside, changed_outside=0, input_sha_unchanged=True)


if __name__ == '__main__':
    root = Path(sys.argv[1])
    with TemporaryDirectory() as folder:
        models = configure_store(Path(folder) / 'models')
        models.set_quality_profile('lite')
        report = {'platform': platform.system(), 'backend': 'CPU', 'model': LAMA_COMPACT.version,
                  'model_sha256': LAMA_COMPACT.files[0].sha256,
                  'selection': 'circle center 438 321 radius 10 in 1200-wide preview',
                  'scope': 'ROI precision and file integrity, not restoration quality',
                  'samples': [evaluate(root / name) for name in ('X-T5.RAF', 'a7RV-lossless-large.ARW')]}
        print(json.dumps(report, indent=2))
