"""Repeatable comparisons of native RAW development and preview on local fixtures."""
from argparse import ArgumentParser
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
import json
import os
import platform

import cv2
import numpy as np
import rawpy

from tone_relay.imaging import load_photo, resize_photo
from tone_relay.raw_engine import LEGACY, RawOptions


def file_sha(path):
    with path.open('rb') as file:
        return file_digest(file, 'sha256').hexdigest()


def export_validation(path, settings, pixels):
    from tone_relay.color import build_cube
    from tone_relay.edit_state import EditSettings
    from tone_relay.exports import Formats, export_photo

    start = perf_counter()
    with TemporaryDirectory(prefix='tonerelay-raw22-') as directory:
        outputs = export_photo(path, directory, 'Benchmark', Formats(tiff=True, linear_dng=True),
                               build_cube(), state=EditSettings(raw=settings))
        tiff = load_photo(next(file for file in outputs if file.suffix == '.tif')).image
        if not np.array_equal(tiff, pixels):
            raise AssertionError('16-bit TIFF pixels changed during round trip')
        del tiff
        dng = load_photo(next(file for file in outputs if file.suffix == '.dng')).image
        max_delta = max(int(np.abs(actual.astype(np.int32) - reference).max())
                        for actual, reference in zip(dng, pixels, strict=True))
    return {'tiff_pixel_exact': True, 'linear_dng_max_delta_u16': max_delta,
            'seconds': round(perf_counter() - start, 4)}


def compare(path, side, options, verify_export):
    start = perf_counter()
    preview = load_photo(path, side, raw_options=options)
    preview_s = perf_counter() - start
    start = perf_counter()
    full = load_photo(path, raw_options=options)
    full_s = perf_counter() - start
    reference = resize_photo(full.image, side)
    assert preview.image.shape == reference.shape
    delta = preview.image.astype(np.float32) - reference
    rmse = float(np.sqrt(np.mean(delta**2)) / 65535)
    result = {
        'file': path.name, 'settings': vars(options), 'preview_s': round(preview_s, 4),
        'full_s': round(full_s, 4), 'preview_shape': preview.image.shape, 'full_shape': full.image.shape,
        'PSNR_preview_vs_reduced_full_dB': round(-20 * float(np.log10(rmse)), 3) if rmse else None,
        'MAE_u16': round(float(np.abs(delta).mean()), 3),
        'P95_abs_u16': round(float(np.quantile(np.abs(delta), .95)), 3),
        'full_pixel_sha256': sha256(np.ascontiguousarray(full.image)).hexdigest(),
    }
    diag = full.diagnostics
    if diag is not None:
        result.update(method=diag.method, sensor=diag.sensor.family, black=diag.sensor.black, white=diag.sensor.white,
                      iso=diag.sensor.iso, clipped_sample_fraction=diag.sensor_saturated, fallback=diag.fallback)
        if diag.mask is not None:
            result.update(partial_mask_pixels=int(np.count_nonzero(diag.mask & 1)),
                          fully_clipped_mask_pixels=int(np.count_nonzero(diag.mask & 2)),
                          estimated_mask_pixels=int(np.count_nonzero(diag.mask & 4)))
    if verify_export:
        result['export_roundtrip'] = export_validation(path, options, full.image)
    return result


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--raw', type=Path, nargs='+', required=True)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--revision', required=True)
    parser.add_argument('--side', type=int, default=1320)
    parser.add_argument('--method', choices=('auto', 'edge', 'linear', 'ahd', 'lmmse'), default='auto')
    parser.add_argument('--legacy', action='store_true', help='Also measure the legacy route on the same fixtures')
    parser.add_argument('--verify-export', action='store_true', help='Round-trip TIFF and rendered Linear DNG')
    args = parser.parse_args()
    if args.side < 32:
        parser.error('--side must be 32 pixels or more')
    if args.report.exists():
        parser.error('--report must be a new file')
    cv2.setNumThreads(2)
    records = []
    for path in args.raw:
        digest = file_sha(path)
        options = RawOptions('fp32', args.method)
        for setting in (options, LEGACY) if args.legacy else (options,):
            row = compare(path, args.side, setting, args.verify_export)
            assert file_sha(path) == digest, 'RAW input changed'
            row.update(input_sha256=digest, original_preserved=True)
            records.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
    data = {'revision': args.revision, 'platform': platform.platform(), 'processor': platform.machine(),
            'cpu_threads_available': os.cpu_count(), 'opencv_threads': cv2.getNumThreads(),
            'omp_threads': os.environ.get('OMP_NUM_THREADS'), 'rawpy': rawpy.__version__,
            'libraw': rawpy.libraw_version, 'opencv': cv2.__version__, 'numpy': np.__version__,
            'libraw_demosaic_packs': {name: rawpy.flags.get(name) for name in ('DEMOSAIC_PACK_GPL2', 'DEMOSAIC_PACK_GPL3')},
            'preview_side': args.side, 'records': records}
    if platform.system() in ('Linux', 'Darwin'):
        import resource

        units = 1024 if platform.system() == 'Darwin' else 1
        data['process_peak_rss_kib'] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // units
    with args.report.open('x', encoding='utf-8') as file:
        file.write(json.dumps(data, ensure_ascii=False, indent=2) + '\n')


if __name__ == '__main__':
    main()
