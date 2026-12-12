"""Measure one full-size Legacy CPU RAW-to-TIFF export against a known revision."""
from argparse import ArgumentParser
from hashlib import file_digest, sha256
import json
from pathlib import Path
import platform
from tempfile import TemporaryDirectory
from time import perf_counter

import cv2
import numpy as np
import tifffile
from tone_relay.color import Color, build_cube
from tone_relay.color_gpu import accelerator
from tone_relay.edit_state import EditSettings
from tone_relay.exports import Formats, export_photo


def _digest(path):
    with path.open('rb') as source:
        return file_digest(source, 'sha256').hexdigest()


def _rss_mib():
    try:
        import resource
    except ImportError:
        return None
    # Darwin reports bytes while Linux reports KiB.
    divisor = 1024**2 if platform.system() == 'Darwin' else 1024
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / divisor, 1)


def run(source, sample, mode):
    accelerator.set_enabled(False)
    cv2.setNumThreads(1)
    original = _digest(source)
    cube = build_cube(None, 0., 0., 0., Color())
    options = {}
    if mode == 'sharpen':
        from tone_relay.output_finish import EncodingOptions, Sharpening

        options = dict(sharpening=Sharpening('matte', .60), encoding=EncodingOptions(preserve_metadata=True))
    with TemporaryDirectory() as temp:
        start = perf_counter()
        target = export_photo(source, Path(temp), 'test', Formats(tiff=True, **options), cube,
                              state=EditSettings())[0]
        elapsed = perf_counter() - start
        with tifffile.TiffFile(target) as written:
            page = written.pages[0]
            height, width, channels = page.shape
            digest = sha256()
            clipped = 0
            for stripe, _, _ in page.segments(maxworkers=1):
                digest.update(stripe)
                clipped += int(np.count_nonzero(stripe == 65535))
            return {
                'sample': sample, 'mode': mode, 'width': width, 'height': height, 'channels': channels,
                'bit_depth': page.bitspersample, 'decoder': 'Legacy', 'backend': 'CPU',
                'elapsed_seconds': round(elapsed, 4), 'max_rss_mib': _rss_mib(), 'export_bytes': target.stat().st_size,
                'pixels_sha256': digest.hexdigest(), 'capture_make_tag': 271 in page.tags,
                'clipped_samples': clipped, 'platform': platform.machine(),
                'source_sha256_unchanged': original == _digest(source),
            }


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--sample', required=True)
    parser.add_argument('--mode', choices=('baseline', 'default', 'sharpen'), required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.source, args.sample, args.mode)))
