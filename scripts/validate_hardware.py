"""Exercise the installed runtime offline and write a local hardware report."""
from argparse import ArgumentParser
from datetime import datetime, timezone
from hashlib import file_digest
import json
import logging
from math import ceil
import os
from pathlib import Path
import platform
import re
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tone_relay import __build__, __version__
from tone_relay.device_report import hardware, nvidia_snapshot, process_memory


class SkipValidation(Exception):
    pass


def require(value, message):
    if not value:
        raise RuntimeError(message)


def sha256(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def source_commit():
    try:
        commit = json.loads((ROOT / 'BUILD_INFO.json').read_text(encoding='utf-8'))['commit']
        return commit if re.fullmatch('[0-9a-f]{40}', commit) else None
    except (KeyError, OSError, TypeError, ValueError):
        return None


class Report:
    def __init__(self, folder, redactions):
        folder.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc)
        self.path = folder / f'Validation-{now.strftime("%Y%m%dT%H%M%SZ")}-{os.getpid()}.json'
        self.redactions = sorted({str(path) for path in redactions}, key=len, reverse=True)
        self.data = {
            'schema': 1, 'version': __version__, 'build': __build__, 'source_commit': source_commit(),
            'utc_started': now.isoformat(), 'status': 'running', 'python': platform.python_version(),
            'status_scope': 'Requested QA cases on this host. Hardware evidence is reported separately.',
            'hardware': hardware(), 'cases': [],
        }
        self.flush()

    def flush(self):
        staged = self.path.with_suffix('.partial')
        staged.write_text(json.dumps(self.data, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
                          encoding='utf-8')
        staged.replace(self.path)

    def clean(self, detail):
        message = str(detail)
        for path in self.redactions:
            message = message.replace(path, '[local path]')
        return message[:1500]

    def case(self, name, work):
        case = {'name': name, 'status': 'running'}
        self.data['cases'].append(case)
        self.flush()
        start = monotonic()
        try:
            case['result'] = work()
            case['status'] = 'pass'
        except SkipValidation as error:
            case.update(status='skipped', reason=str(error))
        except KeyboardInterrupt:
            case.update(status='cancelled', reason='User cancelled')
            raise
        except Exception as error:
            case.update(status='fail', error=type(error).__name__, detail=self.clean(error))
        finally:
            case.update(seconds=round(monotonic() - start, 3), process_memory=process_memory())
            self.flush()
            print(f"{case['status']:9s} {name}", flush=True)
        return case.get('result')

    def finish(self, cancelled=False):
        states = {case['status'] for case in self.data['cases']}
        self.data['status'] = ('cancelled' if cancelled else 'fail' if 'fail' in states else
                               'partial' if 'skipped' in states else 'pass')
        self.data['utc_finished'] = datetime.now(timezone.utc).isoformat()
        self.data['device_memory_after'] = nvidia_snapshot()
        self.flush()


def timed(call, count):
    samples = []
    for _ in range(count):
        begin = monotonic()
        result = call()
        samples.append(round(monotonic() - begin, 4))
    warm = sorted(samples[1:])
    return result, {'cold_s': samples[0], 'warm_s': samples[1:],
                    'warm_median_s': statistics.median(warm) if warm else None,
                    'warm_p95_s': warm[ceil(.95 * len(warm)) - 1] if warm else None}


def difference(first, second):
    import numpy as np

    if first.shape != second.shape:
        return {'same_shape': False}
    error = first.astype(np.float32) - second
    return {'same_shape': True, 'max_abs': float(np.max(np.abs(error))),
            'rmse': float(np.sqrt(np.mean(error * error, dtype=np.float64)))}


def verify_lut(source, clean):
    import numpy as np

    from tone_relay.color import apply_cube
    from tone_relay.color_gpu import ColorAccelerator

    accelerator = ColorAccelerator()
    cube = np.random.default_rng(20200).random((9, 9, 9, 3), dtype=np.float32)
    reference, cpu_time = timed(lambda: apply_cube(source, cube), 6)
    actual, native_time = timed(lambda: accelerator.apply(source, cube), 6)
    metrics = difference(actual, reference)
    require(metrics['same_shape'] and metrics['max_abs'] <= 3e-6,
            f'LUT CPU and selected backend disagree ({metrics})')
    adapter = accelerator.mapper.info if accelerator.mapper is not None else {}
    return {'pixels': list(source.shape), 'label': accelerator.label(),
            'backend': adapter.get('backend_type', 'CPU'), 'adapter': adapter.get('device'),
            'adapter_type': adapter.get('adapter_type'), 'backend_detail': clean(accelerator.detail),
            'cpu': cpu_time,
            'selected_backend': native_time, 'rgb_float_difference': metrics}


def verify_depth(source, work, cpu, measurements, clean):
    import numpy as np
    import onnxruntime

    from tone_relay.compute import CPU, trace_inference
    from tone_relay.depth import clear_sessions, depth_map, ready

    if not ready():
        raise SkipValidation('Verified bundled depth weights are missing')
    warnings = []

    class BackendWarnings(logging.Handler):
        def emit(self, record):
            warnings.append(clean(record.getMessage()))

    logger = logging.getLogger('tone_relay.depth')
    handler = BackendWarnings(logging.WARNING)
    logger.addHandler(handler)
    clear_sessions()
    try:
        with trace_inference(work) as records:
            (depth, label), duration = timed(lambda: depth_map(source, gpu=not cpu), 3)
            memory = nvidia_snapshot()
    finally:
        clear_sessions()
        logger.removeHandler(handler)
    require(np.isfinite(depth).all() and float(np.ptp(depth)) > .01, 'Depth is invalid or flat')
    executed = sorted({provider for row in records for provider in row['executed_nodes']})
    require(executed, 'ONNX Runtime reported no executed node provider')
    require(not cpu or executed == [CPU], 'CPU fixture used an unexpected provider')
    measurements['depth_' + ('cpu' if cpu else 'auto')] = depth
    return {'ort_version': onnxruntime.__version__, 'available': onnxruntime.get_available_providers(),
            'label': label, 'shape': list(depth.shape), 'finite': True, 'timing': duration,
            'profile': records, 'executed_providers': executed, 'backend_warnings': warnings,
            'device_memory_after_run_before_session_release': memory}


def model_rollback(source, baseline):
    from tone_relay.depth import clear_sessions, depth_map
    from tone_relay.model_store import DEPTH_Q4, store

    manager = store()
    before = manager.active('depth')
    if before is None or before is DEPTH_Q4 or manager.location(DEPTH_Q4) is None:
        raise SkipValidation('Both verified depth variants must be present')
    manager.activate(DEPTH_Q4)
    try:
        clear_sessions()
        require(manager.active('depth') is DEPTH_Q4, 'Quantized variant was not selected')
        (depth, label), duration = timed(lambda: depth_map(source, gpu=False), 2)
        return {'requested': DEPTH_Q4.version, 'rolled_back_to': before.version, 'label': label,
                'timing': duration, 'relative_depth_difference': difference(depth, baseline) if baseline is not None else None}
    finally:
        clear_sessions()
        manager.rollback('depth')
        require(manager.active('depth') is before, 'Model rollback did not restore the previous variant')


def wait_for(app, condition, description):
    deadline = monotonic() + 120
    while not condition():
        app.processEvents()
        if monotonic() >= deadline:
            raise TimeoutError(description)
        sleep(.01)


def preview_ready(window):
    return (window.preview_pixels is not None and window.last_preview == window.preview_revision
            and not window.preview_failed)


def verify_editor(app, window, path, work, use_relight):
    import numpy as np
    import tifffile

    from tone_relay.color import build_cube
    from tone_relay.edit_state import EditSettings
    from tone_relay.exports import Formats, export_photo

    before_hash = sha256(path)
    window.show()
    window.add_files([str(path)])
    wait_for(app, lambda: preview_ready(window), 'Initial Qt preview timed out')
    before = window.preview_pixels.copy()
    window.nav.button(4).click()
    knob = window.optical_knobs['relight' if use_relight else 'bloom']
    require(knob.isEnabled(), 'Light Studio control was disabled')
    knob.slider.setValue(72)
    wait_for(app, lambda: preview_ready(window), 'Light Studio preview did not finish')
    edited = window.preview_pixels.copy()
    require(not np.array_equal(before, edited), 'Light Studio slider did not change pixels')
    state = EditSettings.from_edit(window.current)
    output, = export_photo(path, work, 'validation', Formats(tiff=True), build_cube(),
                           state.optics, state=state)
    with tifffile.TiffFile(output) as tiff:
        page = tiff.pages[0]
        require(page.dtype == np.uint16 and 34675 in page.tags, 'Edited TIFF must have 16 bits and ICC')
        passed = page.asarray()
    require(np.array_equal(edited, passed), 'Preview and 16-bit export do not match')
    window.undo_action.trigger()
    wait_for(app, lambda: preview_ready(window), 'Undo preview timed out')
    require(np.array_equal(before, window.preview_pixels), 'Undo did not restore input')
    window.redo_action.trigger()
    wait_for(app, lambda: preview_ready(window), 'Redo preview timed out')
    require(np.array_equal(edited, window.preview_pixels), 'Redo did not restore the edit')
    require(before_hash == sha256(path), 'Demo input changed during edit or export')
    return {'effect': 'AI relight' if use_relight else 'Bloom', 'tiff_dtype': str(passed.dtype),
            'tiff_shape': list(passed.shape), 'effect_setting': 'relight' if use_relight else 'bloom',
            'effect_value': .72, 'preview_matches_export': True, 'undo_redo': True, 'source_preserved': True}


def raw_evidence(path, destination):
    import numpy as np
    import tifffile

    from tone_relay.color import build_cube
    from tone_relay.edit_state import EditSettings
    from tone_relay.exports import Formats, export_photo
    from tone_relay.imaging import load_photo, resize_photo
    from tone_relay.raw_engine import RawOptions

    first_hash = sha256(path)
    opt = RawOptions('fp32')
    try:
        legacy, legacy_time = timed(lambda: load_photo(path, 1280), 1)
        preview, preview_time = timed(lambda: load_photo(path, 1280, raw_options=opt), 1)
        require(preview.diagnostics is not None, 'Expected FP32 diagnostics were not returned')
        (output,), export_time = timed(
            lambda: export_photo(path, destination, 'raw-validation', Formats(tiff=True), build_cube(),
                                 state=EditSettings(raw=opt)), 1)
        with tifffile.TiffFile(output) as tif:
            page = tif.pages[0]
            require(page.dtype == np.uint16 and 34675 in page.tags, 'Export must be 16-bit RGB with ICC')
            full = page.asarray()
        output.unlink()
        require(full.shape == (*preview.size[::-1], 3), 'Full-size TIFF dimensions are wrong')
        reduced = resize_photo(full, 1280)
        delta = difference(reduced.astype(np.float32) / 65535, preview.image.astype(np.float32) / 65535)
        require(delta['same_shape'], 'FP32 preview orientation or dimensions differ from full-size export')
        return {'format': path.suffix.lower(), 'original_sha256': first_hash, 'source_preserved': True,
                'preview_diagnostics': preview.diagnostics.method, 'fallback': bool(preview.diagnostics.fallback),
                'sensor': preview.diagnostics.sensor.family, 'full_dimensions': list(full.shape[:2][::-1]),
                'legacy_preview': legacy_time, 'fp32_preview': preview_time, 'fp32_tiff': export_time,
                'legacy_preview_shape': list(legacy.image.shape), 'fp32_preview_vs_resized_tiff': delta}
    finally:
        require(sha256(path) == first_hash, 'RAW source SHA-256 changed')


def catalog_load(app, window, path, count):
    begin = monotonic()
    window.browse_folder(path, root=True)
    wait_for(app, lambda: window.folder == path and bool(window.photos), 'Catalog did not load')
    return {'files': len(window.photos), 'seconds': round(monotonic() - begin, 3),
            'meets_500_image_gate': count >= 500 and len(window.photos) >= 500}


def batch_verification(raw_paths, work, count, cancel_after):
    from PIL import Image

    from tone_relay.batch import BatchPhoto, process_batch
    from tone_relay.edit_state import EditSettings
    from tone_relay.exports import Formats
    from tone_relay.raw_engine import RawOptions

    use = raw_paths[:count]
    if not use:
        raise SkipValidation('No distinct RAW inputs for the batch run')
    state = EditSettings(raw=RawOptions('fp32'))
    records = [BatchPhoto(path, None, state.grade, state.optics, state.portrait, (), None, None,
                         0., 0., 0., raw=state.raw) for path in use]
    hashes = {path: sha256(path) for path in use}
    completed = 0

    def progress(event):
        nonlocal completed
        completed = event.done

    try:
        results = process_batch(records, destination=work, formats=Formats(jpeg=True, long_edge=2048),
                                progress=progress,
                                cancelled=lambda: cancel_after is not None and completed >= cancel_after)
        expected = min(len(use), cancel_after) if cancel_after is not None else len(use)
        require(len(results) == expected and all(len(result.outputs) == 1 and not result.problems
                                                 for result in results),
                'Batch did not produce the expected number of files')
        for result in results:
            with Image.open(result.outputs[0]) as image:
                require(image.format == 'JPEG' and max(image.size) <= 2048, 'Batch JPEG read-back failed')
                image.verify()
            result.outputs[0].unlink()
    finally:
        require(all(sha256(path) == checksum for path, checksum in hashes.items()), 'Batch modified an original')
    return {'distinct_inputs': len(use), 'exported': len(results), 'requested': count,
            'cancel_requested_after': cancel_after,
            'stopped_before_next_input': cancel_after is not None and len(results) < len(use),
            'meets_100_raw_gate': len(results) >= 100,
            'format': 'JPEG 2048 px, full RAW developed before resizing', 'source_sha256_preserved': True}


def long_session(app, window, minutes):
    if len(window.photos) < 2:
        raise SkipValidation('Load a catalog of several images for continuous switching')
    deadline = monotonic() + minutes * 60
    begin = monotonic()
    cycles = 0
    edit_cycles = 0
    memory = [process_memory()]
    next_sample = begin + 60
    window._set_gallery(False)
    while monotonic() < deadline:
        position = (window.list.currentRow() + 1) % len(window.photos)
        window.list.setCurrentRow(position)
        wait_for(app, lambda: window.current is window.photos[position] and preview_ready(window),
                 'Photo switch timed out')
        cycles += 1
        if cycles % 10 == 0:
            knob = window.optical_knobs['bloom']
            knob.slider.setValue(30 if knob.slider.value() != 30 else 0)
            wait_for(app, lambda: preview_ready(window), 'Long-run edit timed out')
            window.undo_action.trigger()
            wait_for(app, lambda: preview_ready(window), 'Long-run undo timed out')
            window.redo_action.trigger()
            wait_for(app, lambda: preview_ready(window), 'Long-run redo timed out')
            edit_cycles += 1
        if monotonic() >= next_sample:
            memory.append({'elapsed_s': round(monotonic() - begin, 3), **process_memory()})
            next_sample += 60
    return {'minutes_requested': minutes, 'photo_switches': cycles, 'edit_undo_redo_cycles': edit_cycles,
            'meets_two_hour_duration': monotonic() - begin >= 7200, 'memory_samples': memory}


def device_evidence(report, lut, auto):
    info = report.data['hardware']
    providers = auto.get('executed_providers', []) if auto else []
    is_m4 = (info['system'] == 'Darwin' and bool(re.search(r'\bApple M4\b', info['cpu']))
             and 'Virtual' not in info.get('mac_model', ''))
    nvidia = info['nvidia']
    rtx_inventory = [gpu for gpu in nvidia if gpu['name'].casefold().endswith('rtx 3080')]
    nvidia_dedicated_target = (info['system'] == 'Windows' and len(rtx_inventory) == len(nvidia) == 1
                               and not os.environ.get('CUDA_VISIBLE_DEVICES'))
    return {
        'm4_inventory': is_m4, 'm4_metal_lut_measured': is_m4 and bool(lut and lut['backend'] == 'Metal'),
        'core_ml_operator_profile': 'CoreMLExecutionProvider' in providers,
        'core_ml_ane_or_gpu_device_counters': False,
        'windows_rtx_3080_inventory': bool(info['system'] == 'Windows' and rtx_inventory),
        'cuda_operator_profile': 'CUDAExecutionProvider' in providers,
        'cuda_rtx_3080_single_device_measured': nvidia_dedicated_target and 'CUDAExecutionProvider' in providers,
        'directml_operator_profile': 'DmlExecutionProvider' in providers,
        'vram_note': 'NVIDIA device-wide snapshots, not per-process VRAM or high-water marks.',
    }


def collect_paths(paths, directory, extensions):
    candidates = list(paths)
    if directory is not None and directory.is_dir():
        candidates.extend(sorted(directory.iterdir(), key=lambda path: path.name.casefold()))
    return list(dict.fromkeys(path.resolve() for path in candidates
                              if path.is_file() and path.suffix.lower() in extensions))


def run(args, report, work):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    import numpy as np
    from PySide6 import __version__ as pyside
    import rawpy
    from PIL import Image
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from tone_relay.depth import ready
    from tone_relay.desktop import ASSETS, MainWindow
    from tone_relay.imaging import PHOTO_EXTS, RAW_EXTS

    fixture = work / 'demo.png'
    with Image.open(ASSETS / 'demo_source.jpg') as original:
        rgb = original.convert('RGB')
        rgb.thumbnail((440, 440))
        rgb.save(fixture)
        source = np.asarray(rgb)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    window = MainWindow(settings=QSettings(str(work / 'settings.ini'), QSettings.Format.IniFormat),
                        data_dir=work)
    report.data['qt_platform'] = app.platformName()
    report.data['runtime'] = {'PySide6': pyside, 'numpy': np.__version__, 'rawpy': rawpy.__version__,
                              'LibRaw': list(rawpy.libraw_version)}
    errors = []
    window._alert = lambda title, detail: errors.append(report.clean(detail))
    measurements = {}
    edited = None
    try:
        lut = report.case('tetrahedral_lut', lambda: verify_lut(source, report.clean))
        report.case('onnx_depth_cpu', lambda: verify_depth(source, work, True, measurements, report.clean))
        auto = report.case('onnx_depth_auto', lambda: verify_depth(source, work, False, measurements, report.clean))
        if len(measurements) == 2:
            report.data['cpu_vs_auto_depth'] = difference(measurements['depth_cpu'], measurements['depth_auto'])
        report.data['device_evidence'] = device_evidence(report, lut, auto)
        report.case('model_switch_and_rollback', lambda: model_rollback(source, measurements.get('depth_cpu')))
        edited = report.case('qt_edit_export_undo', lambda: verify_editor(app, window, fixture, work, ready()))
        raw_paths = collect_paths(args.raw, args.raw_dir, RAW_EXTS)
        if not raw_paths:
            report.case('real_raw', lambda: skip('No RAW inputs. Supply --raw or use validation-raw next to the launcher.'))
        for index, path in enumerate(raw_paths, 1):
            report.case(f'real_raw_{index:03}', lambda: raw_evidence(path, work))
        if args.catalog is not None:
            count = len(collect_paths([], args.catalog, PHOTO_EXTS))
            if count:
                report.case('catalog_load', lambda: catalog_load(app, window, args.catalog.resolve(), count))
            else:
                report.case('catalog_load', lambda: skip('The requested catalog has no supported photos'))
        if args.batch_count:
            batch = collect_paths(args.raw, args.catalog or args.raw_dir, RAW_EXTS)
            report.case('raw_batch_export', lambda: batch_verification(batch, work, args.batch_count, args.cancel_after))
        if args.stress_minutes:
            report.case('continuous_photo_switching', lambda: long_session(app, window, args.stress_minutes))
    finally:
        def close():
            window.close()
            wait_for(app, lambda: not window.isVisible() and not window.jobs, 'Qt clean shutdown timed out')
            require(not errors, '\n'.join(errors))
            require(window.catalog is not None, 'Validation catalog could not be opened')
            if edited:
                path = fixture.resolve()
                entry = window.catalog.read_many([path]).get(path)
                require(entry is not None and getattr(entry.optics, edited['effect_setting']) == edited['effect_value'],
                        'Editor state did not persist in the isolated catalog')
            return {'catalog': True, 'edit_reloaded': edited is not None, 'worker_jobs_remaining': len(window.jobs)}
        report.case('qt_close', close)


def skip(reason):
    raise SkipValidation(reason)


def reveal_report(path):
    try:
        if platform.system() == 'Darwin':
            subprocess.Popen(['/usr/bin/open', '-R', str(path.resolve())])
        elif platform.system() == 'Windows':
            subprocess.Popen(['explorer.exe', '/select,' + str(path.resolve())])
    except OSError:
        print(f'Cannot reveal the file. The report is saved at {path}.', flush=True)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--raw', type=Path, action='append', default=[])
    parser.add_argument('--raw-dir', type=Path, help='Read-only directory of RAW files')
    parser.add_argument('--catalog', type=Path, help='Directory to exercise the large-library load')
    parser.add_argument('--batch-count', type=int, default=0, help='Export up to this many distinct RAW inputs')
    parser.add_argument('--cancel-after', type=int, help='Request cancellation after this many completed batch exports')
    parser.add_argument('--stress-minutes', type=float, default=0., help='Continuous photo switching duration')
    parser.add_argument('--report-dir', type=Path, default=Path.home() / 'ToneRelay-Validation')
    parser.add_argument('--reveal-report', action='store_true', help='Reveal the completed report in Finder or Explorer')
    args = parser.parse_args()
    if args.batch_count < 0 or not 0 <= args.stress_minutes < float('inf'):
        parser.error('Batch count and stress duration must be nonnegative')
    if args.cancel_after is not None and not 1 <= args.cancel_after < args.batch_count:
        parser.error('--cancel-after requires a larger --batch-count')
    redactions = [Path.home(), ROOT, *args.raw]
    redactions.extend(path for path in (args.raw_dir, args.catalog) if path is not None)
    with TemporaryDirectory(prefix='tonerelay-validation-') as directory:
        work = Path(directory)
        report = Report(args.report_dir.expanduser(), [*redactions, work])
        print(f'Validation report / 驗證報告: {report.path}', flush=True)
        cancelled = False
        try:
            run(args, report, work)
        except KeyboardInterrupt:
            cancelled = True
        except Exception as error:
            report.data['cases'].append({'name': 'validation_startup', 'status': 'fail',
                                         'error': type(error).__name__, 'detail': report.clean(error)})
        finally:
            report.finish(cancelled)
    print(f"Report saved / 報告已儲存 ({report.data['status']})\n{report.path}", flush=True)
    if args.reveal_report:
        reveal_report(report.path)
    return 130 if cancelled else int(report.data['status'] == 'fail')


if __name__ == '__main__':
    sys.exit(main())
