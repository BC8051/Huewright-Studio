"""Local-only DA3 comparison. No Studio registration, download or model fallback."""
from hashlib import file_digest
import json
from pathlib import Path

import cv2
import numpy as np

from tone_relay.color import as_float

PINS = json.loads(Path(__file__).with_name('da3-models.json').read_text())


def verified(root, key):
    pin = PINS[key]
    path = Path(root) / pin['repo'].split('/')[-1]
    for f in pin['files']:
        p = path / f['name']
        if p.stat().st_size != f['size']:
            raise ValueError('Different DA3 file size')
        with p.open('rb') as stream:
            if file_digest(stream, 'sha256').hexdigest() != f['sha256']:
                raise ValueError('Different DA3 revision')
    return path / 'onnx' / 'model.onnx'


def inverse(depth):
    if depth.ndim != 2 or not np.isfinite(depth).all() or depth.min() <= 0:
        raise ValueError('Invalid axial depth')
    disparity = 1. / depth
    lo, hi = np.percentile(disparity, (4, 96))
    if hi - lo < 1e-5:
        raise ValueError('No disparity variation')
    return np.clip((disparity - float(lo)) / float(hi - lo), 0, 1).astype('f')


class DA3:
    def __init__(self, root, key):
        import onnxruntime as ort
        cfg = ort.SessionOptions()
        cfg.intra_op_num_threads = 3
        cfg.inter_op_num_threads = 1
        cfg.enable_cpu_mem_arena = False
        self.session = ort.InferenceSession(str(verified(root, key)), sess_options=cfg,
                                            providers=['CPUExecutionProvider'])

    def __call__(self, image):
        h, w = image.shape[:2]
        size = tuple(max(14, 14 * round(s * 37 / max(h, w))) for s in (w, h))
        rgb = as_float(cv2.resize(image, size, interpolation=cv2.INTER_CUBIC))
        rgb = (rgb - np.array([.485, .456, .406], 'f')) / np.array([.229, .224, .225], 'f')
        x = np.ascontiguousarray(rgb.transpose(2, 0, 1)[None, None])
        d, c = self.session.run(['predicted_depth', 'confidence'], {'pixel_values': x})
        if d.shape != (1, 1, size[1], size[0]) or c.shape != d.shape or not np.isfinite(c).all():
            raise ValueError('Unexpected DA3 outputs')
        return inverse(d[0, 0]), c[0, 0]
