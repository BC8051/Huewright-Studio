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
        if 'workload' in self.data:
            self.data['workload']['observed'] = workload_evidence(self.data['cases'])
        self.data['device_memory_after'] = nvidia_snapshot()
        self.flush()


def workload_evidence(cases):
    # Missing, interrupted or failed cases provide no evidence of a release threshold.
    measured = {case['name']: case['result'] for case in cases if case['status'] == 'pass'}
    batch = measured.get('raw_batch_export', {})
    catalog = measured.get('catalog_load', {})
    stress = measured.get('continuous_photo_switching', {})
    return {'distinct_raw_exports': batch.get('exported'),
            'catalog_photos': catalog.get('files'),
            'continuous_seconds': stress.get('elapsed_s'),
            'all_three_stress_thresholds_met': all((batch.get('meets_100_raw_gate'),
                                                      catalog.get('meets_500_image_gate'),
                                                      stress.get('meets_two_hour_duration')))}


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


def verify_editor(app, window, path, work):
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
    from tone_relay.tool_search import TOOLS
    require(window.canvas.light_gizmo is not None and not window.studio_controls.isTabVisible(1)
            and not any(key.startswith('relight') for key in window.optical_knobs)
            and not any(tool.key in ('light', 'shafts') for tool in TOOLS),
            'The editor must offer the lamps (3.1), and neither the single light nor the old light shafts')
    knob = window.optical_knobs['diffusion_amount']
    require(knob.isEnabled(), 'Diffusion control was disabled')
    knob.slider.setValue(72)
    wait_for(app, lambda: preview_ready(window), 'Diffusion preview did not finish')
    edited = window.preview_pixels.copy()
    require(not np.array_equal(before, edited), 'Diffusion slider did not change pixels')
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
    return {'effect': 'Diffusion', 'lighting_controls_absent': True, 'tiff_dtype': str(passed.dtype),
            'tiff_shape': list(passed.shape), 'effect_setting': 'diffusion_amount',
            'effect_value': .72, 'preview_matches_export': True, 'undo_redo': True, 'source_preserved': True}


def verify_update_center(app, window):
    """Exercise the installed dialog with networking explicitly disabled."""
    from tone_relay.updates import platform_id, precedence

    center = window.updates
    center.show_center()
    app.processEvents()
    try:
        require(center.center.isVisible(), 'The Update Center dialog did not open')
        center._check()
        require(center.offline and center.manager is None and not center.manual.isEnabled(),
                'Offline validation tried to start an update request')
        require(precedence('2.3.0-rc.2', 20300) < precedence('2.3.0-rc.10', 20300)
                < precedence('2.3.0', 20300), 'Invalid release channel ordering')
        return {'dialog_shown': center.center.isVisible(), 'target': platform_id(),
                'forced_offline': True, 'semver_rc_order': True}
    finally:
        center.center.close()
        app.processEvents()


def verify_closed_selection(app, window, work):
    """Use the installed canvas and repair controller on the disposable demo only."""
    import numpy as np
    import tifffile
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QMouseEvent
    from tone_relay.color import build_cube
    from tone_relay.edit_state import EditSettings
    from tone_relay.exports import Formats, export_photo

    window.nav.button(5).click()
    window.modes.button(2).click()
    panel, canvas = window.removal, window.canvas
    panel.choose('heal')
    app.processEvents()
    canvas.fit()
    before = window.preview_pixels.copy()
    count = len(window.undo_history)
    initial_hash = sha256(window.current.path)
    height, width = before.shape[:2]
    loop = ((.4, .4), (.6, .4), (.6, .6), (.4, .6), (.4, .4))
    center = (height // 2, width // 2)

    def drag(points):
        # QMouseEvent works on the installed offline runtime without QtTest.
        btn, event = Qt.MouseButton, QEvent.Type
        for index, xy in enumerate(points):
            point = canvas._view_point(xy, canvas.photo_rect())
            kind, changed, down = (event.MouseMove, btn.NoButton, btn.LeftButton)
            if not index:
                kind, changed = event.MouseButtonPress, btn.LeftButton
            elif index == len(points) - 1:
                kind, changed, down = event.MouseButtonRelease, btn.LeftButton, btn.NoButton
            app.sendEvent(canvas, QMouseEvent(kind, point, point, changed, down, Qt.KeyboardModifier.NoModifier))

    def settled():
        return preview_ready(window) and not window.preview_running and panel.cancel is None

    drag(loop[:-1])
    require(panel.mask is not None and panel.mask.any() and panel.mask[center] == 0,
            'An open repair stroke was incorrectly filled')
    panel.clear.click()
    drag(loop)
    require(panel.mask is not None and panel.mask[center] == 255 and panel.mask[0, 0] == 0,
            'The closed repair stroke did not select only the intended area')
    selection = panel.mask.copy()
    require(len(window.undo_history) == count and np.array_equal(before, window.preview_pixels),
            'A pending selection must not edit the demo')
    panel.apply.click()
    wait_for(app, settled, 'Repair did not finish')
    require(len(window.undo_history) == count + 1, 'A confirmed repair should create one undo step')
    stroke, = window.current.strokes
    require(stroke.selection.method == 'heal' and np.array_equal(stroke.selection.mask(), selection),
            'Applied repair selection differs from the preview')
    after = window.preview_pixels.copy()
    require(not np.array_equal(before, after), 'The confirmed repair did not change pixels')
    state = EditSettings.from_edit(window.current)
    output, = export_photo(window.current.path, work, 'repair', Formats(tiff=True), build_cube(),
                           state.optics, strokes=state.strokes, state=state)
    require(np.array_equal(tifffile.imread(output), after), 'Repair preview and TIFF differ')
    window.undo_action.trigger()
    wait_for(app, settled, 'Repair undo timed out')
    require(not window.current.strokes and np.array_equal(before, window.preview_pixels),
            'Undo did not restore the state before repair')
    window.redo_action.trigger()
    wait_for(app, settled, 'Repair redo timed out')
    require(np.array_equal(after, window.preview_pixels), 'Redo did not restore the repair')
    require(sha256(window.current.path) == initial_hash, 'Repair or export altered the demo file')
    return {'selected_pixels': int(np.count_nonzero(selection)), 'open_path_unfilled': True,
            'changed_samples': int(np.count_nonzero(before != after)), 'device_pixel_ratio': canvas.devicePixelRatioF(),
            'preview_matches_tiff': True, 'single_undo_and_redo': True, 'source_preserved': True}


def verify_people(app, window, work, path):
    """Operate on a temporary, independently loaded preview. Never edit the supplied image."""
    import numpy as np
    from PIL import Image
    from tone_relay.imaging import load_photo

    original_hash = sha256(path)
    try:
        preview = load_photo(path, 1024).image
        if preview.dtype == np.uint16:
            preview = (preview >> 8).astype(np.uint8)
        fixture = (work / 'people.png').resolve()
        Image.fromarray(preview).save(fixture)
        window.add_files([str(fixture)])
        wait_for(app, lambda: window.current and window.current.path == fixture and preview_ready(window),
                 'Portrait fixture did not open')
        window._change_page(5)
        panel = window.removal
        panel.choose('people')
        before = window.preview_pixels.copy()
        panel.detect.click()
        wait_for(app, lambda: panel.cancel is None, 'Person detection did not finish')
        persons = panel.people
        require(persons and any(p.protected for p in persons), 'No protected subject detected')
        require(len({p.id for p in persons}) == len(persons)
                and all(np.isfinite(p.mask).all() and p.mask.shape == before.shape[:2]
                        and 0. <= p.confidence <= 1. for p in persons), 'Invalid person instance data')
        main = next(p for p in persons if p.protected)
        panel.none.click()
        panel._toggle(main.id)
        panel._toggle(main.id)
        panel.all.click()
        require(main.id in panel.keep and not panel.mask[main.mask >= .20].any(),
                'Explicitly kept subject lost protection')
        require(not window.current.strokes and np.array_equal(window.preview_pixels, before),
                'Photo changed before confirmation')
        record = {'preview_shape': list(before.shape), 'detected_instances': len(persons),
                  'protected_pin': True, 'detection_only_preserves_source': True,
                  'assesses_visual_quality': False, 'removal_confirmed': False}
        if len(persons) > 1:
            require(panel.apply.isEnabled(), 'No removable instance outside the protected subject')
            selected = panel.mask.copy()
            panel.apply.click()
            wait_for(app, lambda: preview_ready(window) and not window.preview_running,
                     'Confirmed person repair did not finish')
            result = window.preview_pixels
            require(np.any(result != before) and np.array_equal(result[selected == 0], before[selected == 0]),
                    'Expected changes only inside the confirmed mask')
            record.update(removal_confirmed=True, selected_pixels=int(np.count_nonzero(selected)),
                          selected_model=window.current.strokes[-1].selection.model,
                          outside_mask_unchanged=True)
            window.undo_action.trigger()
            wait_for(app, lambda: preview_ready(window), 'Repair undo timed out')
            require(np.array_equal(window.preview_pixels, before), 'Repair undo did not restore source')
        else:
            record['removal_skip'] = 'A second detected person is required for the removal check'
        window._change_page(0)
        return record
    finally:
        require(sha256(path) == original_hash, 'Portrait source SHA-256 changed')


def verify_interruption(work, path):
    """Interrupt a child writing only to a disposable copy of a validation catalog."""
    from contextlib import closing
    from PySide6.QtCore import QSettings
    from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, file_signature

    with TemporaryDirectory(dir=work) as tmp:
        private = Path(tmp)
        catalog = EditStore(private / 'isolated.sqlite3')
        photo = path.resolve()
        mark = CatalogMark(4, 'validation')
        signature = file_signature(photo)
        catalog.save_many([(photo, signature, 1, EditSettings())], marks=[(photo, signature, 1, mark)])
        prefs = str(private / 'prefs.ini')
        settings = QSettings(prefs, QSettings.Format.IniFormat)
        settings.setValue('ui_language', 'en')
        settings.sync()
        require(settings.status() == QSettings.Status.NoError, 'Isolated preferences could not be synced')
        # Exit only this child, without unwinding the uncommitted editor transaction.
        script = ('import os,sqlite3; db=sqlite3.connect("isolated.sqlite3"); '
                  'db.execute("BEGIN IMMEDIATE"); db.execute("DELETE FROM edits"); '
                  'db.execute("DELETE FROM photo_marks"); os._exit(73)')
        child = subprocess.run([sys.executable, '-B', '-s', '-c', script], cwd=private,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        require(child.returncode == 73, 'Isolated writer did not reach the intentional interruption')
        resumed = EditStore(catalog.location)
        with closing(resumed.connect()) as db:
            require(db.execute('PRAGMA quick_check').fetchone() == ('ok',), 'SQLite integrity check failed')
        require(resumed.read_marks([photo]).get(photo) == mark and photo in resumed.read_many([photo]),
                'Interrupted transaction damaged the last confirmed edit')
        restored = QSettings(prefs, QSettings.Format.IniFormat)
        require(restored.value('ui_language') == 'en', 'Saved local preference could not be reopened')
        return {'isolated_uncommitted_sqlite_write_rolled_back': True,
                'committed_edit_and_mark_readable': True, 'qsettings_readable': True,
                'scope': 'Disposable catalog only. Does not test unsaved UI edits or a GPU driver crash.'}


def unique_raw_inputs(paths, count):
    fingerprints = set()
    selected = {}
    duplicates = 0
    for path in paths:
        if len(selected) >= count:
            break
        digest = sha256(path)
        if digest in fingerprints:
            duplicates += 1
            continue
        fingerprints.add(digest)
        selected[path] = digest
    return selected, duplicates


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

    hashes, duplicates = unique_raw_inputs(raw_paths, count)
    use = list(hashes)
    if not use:
        raise SkipValidation('No distinct RAW inputs for the batch run')
    state = EditSettings(raw=RawOptions('fp32'))
    records = [BatchPhoto(path, None, state.grade, state.optics, state.portrait, (), None, None,
                         0., 0., 0., raw=state.raw) for path in use]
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
            'input_sha256': list(hashes.values()), 'duplicate_content_skipped': duplicates,
            'meets_100_raw_gate': len(results) >= 100 and cancel_after is None,
            'format': 'JPEG 2048 px, full RAW developed before resizing', 'source_sha256_preserved': True}


def long_session(app, window, minutes, checkpoint=None):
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
            if checkpoint:
                checkpoint({'elapsed_s': memory[-1]['elapsed_s'], 'photo_switches': cycles,
                            'edit_undo_redo_cycles': edit_cycles, 'process_memory': memory[-1]})
            next_sample += 60
    elapsed = monotonic() - begin
    return {'minutes_requested': minutes, 'elapsed_s': round(elapsed, 3), 'photo_switches': cycles,
            'edit_undo_redo_cycles': edit_cycles, 'meets_two_hour_duration': elapsed >= 7200,
            'memory_samples': memory}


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
    os.environ['TONERELAY_OFFLINE'] = '1'
    import numpy as np
    from PySide6 import __version__ as pyside
    import rawpy
    from PIL import Image
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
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
        edited = report.case('qt_edit_export_undo', lambda: verify_editor(app, window, fixture, work))
        if __build__ >= 20300:
            report.case('qt_update_offline', lambda: verify_update_center(app, window))
            if edited:
                report.case('qt_closed_repair', lambda: verify_closed_selection(app, window, work))
                report.case('qt_people', lambda: verify_people(app, window, work, args.people_photo or fixture))
        report.case('interrupted_catalog_write', lambda: verify_interruption(work, fixture))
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
            batch = collect_paths(raw_paths, args.catalog, RAW_EXTS)
            report.case('raw_batch_export', lambda: batch_verification(batch, work, args.batch_count, args.cancel_after))
        if args.stress_minutes:
            def checkpoint(progress):
                report.data['last_stress_checkpoint'] = progress
                report.flush()
            report.case('continuous_photo_switching', lambda: long_session(app, window, args.stress_minutes, checkpoint))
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
    parser.add_argument('--people-photo', type=Path, help='Optional local group portrait for a temporary removal test')
    parser.add_argument('--catalog', type=Path, help='Directory to exercise the large-library load')
    parser.add_argument('--batch-count', type=int, default=0, help='Export up to this many distinct RAW inputs')
    parser.add_argument('--cancel-after', type=int, help='Request cancellation after this many completed batch exports')
    parser.add_argument('--stress-minutes', type=float, default=0., help='Continuous photo switching duration')
    parser.add_argument('--archive', type=Path, help='The downloaded ZIP to identify in the report')
    parser.add_argument('--report-dir', type=Path, default=Path.home() / 'Huewright-Validation')
    parser.add_argument('--reveal-report', action='store_true', help='Reveal the completed report in Finder or Explorer')
    args = parser.parse_args()
    if args.batch_count < 0 or not 0 <= args.stress_minutes < float('inf'):
        parser.error('Batch count and stress duration must be nonnegative')
    if args.cancel_after is not None and not 1 <= args.cancel_after < args.batch_count:
        parser.error('--cancel-after requires a larger --batch-count')
    if args.people_photo is not None and not args.people_photo.is_file():
        parser.error('Provide a readable local image for --people-photo')
    if args.archive is not None and (not args.archive.is_file() or args.archive.suffix.lower() != '.zip'):
        parser.error('Provide the downloaded ZIP for --archive')
    redactions = [Path.home(), ROOT, *args.raw]
    redactions.extend(path for path in (args.raw_dir, args.catalog, args.people_photo, args.archive)
                      if path is not None)
    with TemporaryDirectory(prefix='tonerelay-validation-') as directory:
        work = Path(directory)
        report = Report(args.report_dir.expanduser(), [*redactions, work])
        report.data['workload'] = {
            'requested_batch_count': args.batch_count, 'requested_stress_minutes': args.stress_minutes,
            'cancel_after': args.cancel_after, 'catalog_requested': args.catalog is not None,
            'supplied_group_fixture': args.people_photo is not None, 'offline': True,
            'targets': {'distinct_raw_exports': 100, 'catalog_photos': 500, 'continuous_seconds': 7200},
        }
        report.flush()
        print(f'Validation report / 驗證報告: {report.path}', flush=True)
        cancelled = False
        try:
            if args.archive is not None:
                report.data['archive'] = {'name': args.archive.name, 'size': args.archive.stat().st_size,
                                          'sha256': sha256(args.archive)}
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
