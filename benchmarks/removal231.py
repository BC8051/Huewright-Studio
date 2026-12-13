"""Reproduce the 2.3 tiled repair failure and measure the corrected path on a pinned RAW."""
from argparse import ArgumentParser
from hashlib import file_digest, sha256
import json
from pathlib import Path
import platform
from tempfile import TemporaryDirectory
from time import perf_counter

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image

from tone_relay.imaging import load_photo
from tone_relay.model_store import LAMA_COMPACT, configure_store
from tone_relay.removal import Selection
from tone_relay.retouch import Stroke, render_retouch


SOURCE_SHA = '00e42517013bd043b7145001399bbc320a8ff235a6dcd16033580d8a130bee1e'
CROP = np.s_[1980:2310, 1600:2360]


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def measure(path, crops=None, allow_baseline_failure=False):
    if digest(path) != SOURCE_SHA:
        raise ValueError('Unexpected 70D RAW fixture hash')
    cv2.setNumThreads(2)
    start = perf_counter()
    source = load_photo(path).image
    decode = perf_counter() - start
    height, width = source.shape[:2]
    mask = np.zeros((1200, 1800), np.uint8)
    mask[678:739, 557:745] = 255
    selected = cv2.resize(mask, (width, height), interpolation=cv2.INTER_NEAREST_EXACT)
    with TemporaryDirectory() as tmp:
        manager = configure_store(Path(tmp) / 'models')
        manager.set_quality_profile('lite')
        selection = Selection.make(mask, 'lama')
        if selection.model != LAMA_COMPACT.version or not manager.location(LAMA_COMPACT):
            raise RuntimeError('This benchmark requires the verified compact LaMa model')
        stroke = Stroke('region', ((.35, .59),), .01, 1., selection=selection)
        start = perf_counter()
        failure = ''
        try:
            pixels = render_retouch(source, strokes=(stroke,))
        except ValueError as error:
            if not allow_baseline_failure or 'broadcast' not in str(error):
                raise
            failure = str(error)
            pixels = source  # The baseline editor leaves the original preview visible.
        elapsed = perf_counter() - start
        changed = np.any(source != pixels, axis=-1)
        inside = int(np.count_nonzero(changed & (selected > 0)))
        outside = int(np.count_nonzero(changed & (selected == 0)))
        unchanged_file = digest(path) == SOURCE_SHA
        assert unchanged_file and outside == 0 and (inside or failure)
        if crops is not None:
            crops.mkdir(parents=True, exist_ok=True)
            for name, raster in (('before', source), ('after', pixels)):
                Image.fromarray((raster[CROP] // 257).astype(np.uint8)).save(crops / f'{name}.png')
        return {
            'platform': platform.platform(),
            'onnxruntime': ort.__version__,
            'source_sha256': SOURCE_SHA,
            'model': selection.model,
            'model_sha256': LAMA_COMPACT.files[0].sha256,
            'seed': selection.seed,
            'backend': 'CPUExecutionProvider',
            'decode_seconds': round(decode, 3),
            'repair_seconds': round(elapsed, 3),
            'shape': list(source.shape),
            'mask_rect_xyxy': [557, 678, 745, 739],
            'mask_size_wh': [1800, 1200],
            'selected_pixels': int(np.count_nonzero(selected)),
            'inside_changed': inside,
            'outside_changed': outside,
            'source_sha256_unchanged': unchanged_file,
            'result_sha256': sha256(pixels).hexdigest(),
            'error': failure,
        }


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--crops', type=Path, help='Save 100%% original and repaired crops')
    parser.add_argument('--allow-baseline-failure', action='store_true')
    args = parser.parse_args()
    print(json.dumps(measure(args.source, args.crops, args.allow_baseline_failure), indent=2))
