"""Reproduce RAW, inpainting, depth and denoising measurements locally."""
from argparse import ArgumentParser
from hashlib import file_digest
import json
from pathlib import Path
import platform
from tempfile import TemporaryDirectory
from time import perf_counter

import cv2
import numpy as np
import rawpy
from skimage.color import deltaE_ciede2000, rgb2lab
from skimage.metrics import peak_signal_noise_ratio, structural_similarity

from tone_relay.background import restore_region
from tone_relay.color import as_float, build_cube, to_u16
from tone_relay.denoise import denoise_rgb
from tone_relay.depth import depth_map
from tone_relay.edit_state import EditSettings
from tone_relay.exports import Formats, export_photo
from tone_relay.imaging import load_photo
from tone_relay.model_store import DEPTH_FP32, DEPTH_Q4, configure_store
from tone_relay.raw_engine import LEGACY, RawOptions, recover_highlights
from tone_relay.retouch import Retouch, analyze, plan_hair, render_retouch


def measure(run):
    start = perf_counter()
    value = run()
    return value, round(perf_counter() - start, 3)


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def closeness(expected, result, *, maximum=1., color=False):
    result = as_float(result)
    expected = as_float(expected)
    metrics = {'PSNR_dB': float(peak_signal_noise_ratio(expected, result, data_range=maximum)),
               'SSIM': float(structural_similarity(expected, result, data_range=maximum, channel_axis=-1))}
    if color:
        delta = deltaE_ciede2000(rgb2lab(expected), rgb2lab(result))
        metrics.update(DE00_median=float(np.median(delta)), DE00_p95=float(np.quantile(delta, .95)))
    return metrics


def raw_cases(inputs, full, rt):
    results = []
    full = set(full)
    for path in inputs:
        row = {'file': path.name, 'input_sha256': digest(path)}
        for options in (LEGACY, RawOptions('fp32'), RawOptions('fp32', 'ahd')):
            key = options.engine if options.method == 'auto' else options.method
            photo, seconds = measure(lambda: load_photo(path, 1320, raw_options=options))
            diagnostic = photo.diagnostics
            item = {'preview_s': seconds, 'dimensions': photo.size, 'range16': [int(photo.image.min()), int(photo.image.max())]}
            if diagnostic:
                sensor = diagnostic.sensor
                item.update(sensor=sensor.family, method=diagnostic.method, black=sensor.black, white=sensor.white,
                            iso=sensor.iso, fallback=diagnostic.fallback,
                            clipped_sample_fraction=diagnostic.sensor_saturated)
            reference = rt / f'{path.stem}.tif' if rt is not None else None
            if reference is not None and reference.is_file():
                compare = load_photo(reference, 840).image
                scaled = cv2.resize(photo.image, compare.shape[1::-1], interpolation=cv2.INTER_AREA)
                item['RawTherapee_appearance_distance'] = closeness(compare, scaled, color=True)
            row[key] = item
        if path.name in full:
            with TemporaryDirectory() as folder:
                native, elapsed = measure(lambda: load_photo(path, raw_options=RawOptions('fp32')))
                state = EditSettings(raw=RawOptions('fp32'))
                formats = Formats(linear_dng=True, tiff=True)
                outputs, export_s = measure(lambda: export_photo(path, folder, 'FP32', formats, build_cube(), state=state))
                tiff = next(output for output in outputs if output.suffix == '.tif')
                np.testing.assert_array_equal(load_photo(tiff).image, native.image)
                dng = next(output for output in outputs if output.suffix == '.dng')
                reread = load_photo(dng).image
                assert reread.shape == native.image.shape
                diff = int(np.max(np.abs(reread.astype(np.int32) - native.image)))
                row['native'] = {'seconds': elapsed, 'dng_and_tiff_s': export_s,
                                 'shape': native.image.shape, 'tiff_pixel_exact': True,
                                 'dng_roundtrip_max_u16_delta': diff}
        assert digest(path) == row['input_sha256']
        results.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    return results


def restoration_cases(portraits):
    rgb = load_photo(Path(__file__).resolve().parents[1] / 'tone_relay/assets/demo_source.jpg', 384).image
    rng = np.random.default_rng(12061)
    noisy = to_u16(as_float(rgb) + rng.normal(0, .042, rgb.shape).astype(np.float32))
    enhanced, seconds = measure(lambda: denoise_rgb(noisy, .34, gpu=False))
    result = {'ffdnet': {'CPU_seconds': seconds, 'before': closeness(rgb, noisy), 'after': closeness(rgb, enhanced)}}
    y, x = np.indices((270, 320), dtype=np.float32)
    bars = (np.mod(x - y * .23, 47) < 3).astype(np.float32)
    ground = np.stack((.32 + y / 2000 + .19 * bars, .41 + x / 1000 + .16 * bars, .64 + .16 * bars), -1)
    mask = np.zeros(ground.shape[:2], np.uint8)
    cv2.ellipse(mask, (172, 130), (33, 37), 23, 0, 360, 1, -1)
    damaged = np.where(mask[..., None] != 0, .99, ground).astype(np.float32)
    stages = []
    filled, seconds = measure(lambda: restore_region(damaged, mask, progress=lambda *e: stages.append(e)))
    roi = mask != 0
    result['lama'] = {'CPU_seconds': seconds, 'progress': stages,
                      'masked_rmse_before': float(np.sqrt(np.mean((damaged[roi] - ground[roi])**2))),
                      'masked_rmse_after': float(np.sqrt(np.mean((filled[roi] - ground[roi])**2)))}
    y, x = np.indices((94, 160))
    target = (.3 + x*.006 + y*.0004).astype(np.float32)[..., None] * np.array([1.17, .82, .70], np.float32)
    input_pixels = np.minimum(target, 1.)
    recovered = input_pixels.copy()
    flags = recover_highlights(recovered, target >= 1., 1.)
    partial = flags & 1 != 0
    result['highlights'] = {'partial_count': int(np.count_nonzero(partial)), 'estimate_count': int(np.count_nonzero(flags & 4)),
                            'partial_rmse_before': float(np.sqrt(np.mean((target[partial] - input_pixels[partial])**2))),
                            'partial_rmse_after': float(np.sqrt(np.mean((target[partial] - recovered[partial])**2)))}
    for portrait in portraits:
        scene = load_photo(portrait, 1560).image
        analysis, detection_time = measure(lambda: analyze(scene))
        settings = Retouch(flyaway=1., hair_search=.60, hair_protect=.32, hair_blend=.32, hair_grain=.30)
        plan = plan_hair(scene, analysis, settings, ())
        assert plan is not None
        adjusted, cleanup_time = measure(lambda: render_retouch(scene, settings, analysis=analysis, hair_plan=plan))
        change = np.any(adjusted != scene, axis=2)
        assert not np.any(change & (plan.preview_mask(scene.shape[:2]) == 0))
        result[portrait.name] = {'faces': len(analysis.faces), 'detect_CPU_s': detection_time,
                                 'repair_CPU_s': cleanup_time, 'selected_pixels': int(plan.mask.sum()),
                                 'dense_pixels': int(np.count_nonzero(plan.dense)) if plan.dense is not None else 0,
                                 'changed_pixels': int(change.sum()), 'outside_mask_changed': 0}
    return result


def depth_cases(source, weights):
    image = load_photo(source, 900).image
    values = {}
    outputs = []
    with TemporaryDirectory() as folder:
        manager = configure_store(folder)
        for model in (DEPTH_FP32, DEPTH_Q4):
            manager.install(model, source=weights)
            (relative, provider), seconds = measure(lambda: depth_map(image, gpu=False))
            (_, _), warm = measure(lambda: depth_map(image, gpu=False))
            outputs.append(relative)
            values[model.version] = {'provider': provider, 'cold_s': seconds, 'warm_s': warm, 'shape': relative.shape}
        manager.rollback('depth')
        assert manager.active('depth') is DEPTH_FP32
        values['rollback'] = manager.active('depth').version
    values['FP32_Q4_relative_depth_MAE'] = float(np.mean(np.abs(outputs[0] - outputs[1])))
    return values


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--raw', type=Path, nargs='*', default=[])
    parser.add_argument('--portrait', type=Path, nargs='*', default=[])
    parser.add_argument('--full', nargs='*', default=[])
    parser.add_argument('--rawtherapee', type=Path)
    parser.add_argument('--depth-weights', type=Path)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    cv2.setNumThreads(2)
    report = {'platform': platform.platform(), 'libraw': rawpy.libraw_version, 'rawpy': rawpy.__version__,
              'libraw_flags': {key: value for key, value in rawpy.flags.items()},
              'raw': raw_cases(args.raw, args.full, args.rawtherapee),
              'restoration': restoration_cases(args.portrait)}
    if args.depth_weights:
        source = args.portrait[0] if args.portrait else Path(__file__).resolve().parents[1] / 'tone_relay/assets/demo_source.jpg'
        report['depth'] = depth_cases(source, args.depth_weights)
    if platform.system() != 'Windows':
        import resource
        report['peak_RSS_platform_units'] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
