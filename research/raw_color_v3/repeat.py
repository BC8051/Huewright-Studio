"""X-T5 diagnostic. Set OMP_NUM_THREADS before starting a fresh Python process."""
import argparse
from dataclasses import asdict
from hashlib import sha256, file_digest
import json
import os
from pathlib import Path
import platform
import resource
from time import perf_counter

import cv2
import numpy as np
import rawpy
import tifffile

from scripts.fetch_raw_qa import FIXTURES
from tone_relay.imaging import load_photo
from tone_relay.raw_engine import sensor_info, RawOptions


def file_hash(path):
    with path.open('rb') as f:
        return file_digest(f, 'sha256').hexdigest()


def digest(a):
    return sha256(np.ascontiguousarray(a)).hexdigest()


def compare(a, b):
    if a.shape != b.shape or a.dtype != b.dtype or a.dtype != np.uint16:
        raise ValueError('Expected equal-sized uint16 arrays')
    count = large = total = maximum = rows = 0
    for y in range(0, len(a), 128):
        delta = np.abs(a[y:y+128].astype(np.int32) - b[y:y+128])
        peak = delta.max(axis=-1) if delta.ndim == 3 else delta
        count += int(np.count_nonzero(peak))
        large += int(np.count_nonzero(peak > 257))
        rows += int(np.count_nonzero(peak.any(axis=1)))
        maximum = max(maximum, int(peak.max()))
        total += int(delta.sum())
    return dict(changed_pixels=count, changed_rows=rows, any_channel_gt_257=large,
                max_abs_code=maximum, mae_code=total/a.size)


def sample(path, mode):
    if mode in ('legacy', 'fp32'):
        photo = load_photo(path, raw_options=RawOptions(mode))
        diag = photo.diagnostics
        return photo.image, dict(method=diag.method if diag else 'Legacy',
                                 fallback=diag.fallback if diag else '')
    with rawpy.imread(str(path)) as raw:
        if mode == 'unpack':
            meta = asdict(sensor_info(raw, path))
            pattern = meta.pop('pattern')
            meta['cfa'] = None if pattern is None else pattern.tolist()
            return raw.raw_image_visible.copy(), meta
        kw = dict(use_camera_wb=True, no_auto_bright=True, gamma=(1., 1.), output_bps=16,
                  output_color=rawpy.ColorSpace.ProPhoto, half_size=mode == 'half',
                  highlight_mode=rawpy.HighlightMode.Clip if mode == 'clip' else rawpy.HighlightMode.Blend)
        if mode == 'linear':
            kw['demosaic_algorithm'] = rawpy.DemosaicAlgorithm.LINEAR
        return raw.postprocess(**kw), {k: str(v) for k, v in kw.items()}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('tiff', type=Path)
    p.add_argument('--freeze', action='store_true')
    p.add_argument('--repeats', type=int, default=3)
    p.add_argument('--modes', nargs='+', default=['unpack','legacy','blend','clip','half','linear','fp32'],
                   choices=['unpack','legacy','blend','clip','half','linear','fp32'])
    args = p.parse_args()
    if args.repeats < 2 or args.out.exists() or (args.freeze and args.tiff.exists()):
        p.error('Use >=2 trials, a new report and a new freeze destination')
    if file_hash(args.source) != FIXTURES[0][-1]:
        p.error('Only the pinned X-T5 fixture is eligible')
    cv2.setNumThreads(2)
    report = dict(source_sha256=FIXTURES[0][-1], platform=platform.platform(), rawpy=rawpy.__version__,
                  libraw=rawpy.libraw_version, flags=rawpy.flags, omp_threads=os.environ['OMP_NUM_THREADS'],
                  cv_threads=cv2.getNumThreads(), trials=args.repeats, rows={})
    for mode in args.modes:
        row = report['rows'][mode] = dict(hashes=[], seconds=[], vs_first=[])
        first = None
        try:
            for i in range(args.repeats):
                start = perf_counter()
                img, meta = sample(args.source, mode)
                row['seconds'].append(round(perf_counter()-start, 4))
                row['hashes'].append(digest(img))
                if i == 0:
                    first = img
                    row.update(shape=img.shape, settings=meta)
                    if mode == 'legacy':
                        if args.freeze:
                            # Explicit sRGB contract in the manifest. No clock-dependent ICC header.
                            with args.tiff.open('xb') as f:
                                tifffile.imwrite(f, img, photometric='rgb', metadata=None, software='ToneRelay P0')
                        fixed = load_photo(args.tiff).image
                        row.update(frozen_tiff_sha256=file_hash(args.tiff), frozen_rgb16_srgb=digest(fixed),
                                   vs_frozen=(compare(fixed, img) if fixed.shape == img.shape
                                              else dict(incomparable_shapes=[fixed.shape, img.shape])))
                        if args.freeze and not np.array_equal(fixed, img):
                            raise AssertionError('TIFF mismatch')
                        del fixed
                else:
                    row['vs_first'].append(compare(first, img))
                del img
            row['exact'] = len(set(row['hashes'])) == 1
        except (rawpy.LibRawError, ValueError, IndexError) as exc:
            row['error'] = str(exc)
        del first
        print(mode, row.get('exact'), row.get('error'), row['seconds'], flush=True)
    report['preserved'] = file_hash(args.source) == report['source_sha256']
    report['peak_rss_kib_linux'] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if not report['preserved']:
        raise AssertionError('Input changed')
    with args.out.open('x') as f:
        json.dump(report, f, indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    main()
