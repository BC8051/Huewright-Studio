"""Lens Blur GPU acceptance kit (2.4.1 round). Run on the physical machine; returns results-*.zip.

    Mac:      Run_LensGPU_Acceptance_Mac.command        (beside ToneRelay.app)
    Windows:  Run_LensGPU_Acceptance_Windows.cmd        (beside ToneRelay.exe)
    Source:   python scripts/lens_gpu_acceptance.py --models MODELS [--raw-dir DIR] [--out DIR]

Inputs are the two public pinned fixtures (X-T5 RAF 40 MP, a7R V ARW 61 MP; downloaded and SHA-256
checked unless found in --raw-dir). No personal photo is read. The gates are the ones pre-registered
in docs/studio/LENS-GPU-241.md and are evaluated here without changes:

    G1 correctness   GPU vs CPU, RGB16: max <= 2, mean <= .02, >= 99.99 % within 1 code
    G2 speed         drag p50 <= CPU and <= 100 ms, drag p95 <= CPU, still/40 MP/61 MP <= .85 x CPU,
                     peak RAM <= CPU + 10 %
    G3 stability     cancel, forced row banding, simulated device loss, 50 renders over two photos

Big renders run in child processes so each mode has its own peak RAM. When there is no physical GPU
adapter (or only a software one) the GPU rows are written as "not-run" — never as passed.
"""
from argparse import ArgumentParser
from dataclasses import replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
from time import perf_counter
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

SCHEMA = 1
G1 = dict(max_code=2, mean_code=.02, within_1=.9999)


def log(*a):
    print(*a, flush=True)


def gate(a, b):
    worst, total, within, n = 0, 0., 0, 0
    for y in range(0, a.shape[0], 512):
        d = np.abs(a[y:y + 512].astype(np.int32) - b[y:y + 512].astype(np.int32))
        worst, total = max(worst, int(d.max())), total + float(d.sum())
        within, n = within + int((d <= 1).sum()), n + d.size
    r = dict(max_code=worst, mean_code=round(total / n, 5), within_1=round(within / n, 7))
    r['pass'] = r['max_code'] <= G1['max_code'] and r['mean_code'] <= G1['mean_code'] and r['within_1'] >= G1['within_1']
    return r


def peak_rss_mib():
    from tone_relay.device_report import process_memory
    value = process_memory().get('peak_rss_bytes')
    return round(value / 2**20, 1) if value else None


def settings(**kw):
    from tone_relay.lens_blur import LensBlur
    from tone_relay.model_store import DEPTH_FP32, SUBJECT
    base = dict(enabled=True, amount=.65, mode='subject', boost=.2, depth_model=DEPTH_FP32.version,
                subject_model=SUBJECT.version)
    base.update(kw)
    return LensBlur(**base)


def resized(image, side):
    import cv2
    h, w = image.shape[:2]
    if not side or side >= max(h, w):
        return image
    f = side / max(h, w)
    return cv2.resize(image, (round(w * f), round(h * f)), interpolation=cv2.INTER_AREA)


def set_gpu(on):
    os.environ['TONERELAY_LENS_GPU'] = '1' if on else '0'


# ------------------------------------------------------------------ child: one timed render set

def child(work, name, side, mode, repeat, live):
    """Render `name` at `side` in `mode` (cpu|gpu); save the last result; print one JSON line."""
    from tone_relay import lens_gpu, lens_native
    from tone_relay.lens_analysis import LensMaps
    set_gpu(mode == 'gpu')
    planes = np.load(work / f'{name}-planes.npz')
    maps = LensMaps(planes['depth'], planes['subject'], None, (), ())
    image = resized(np.load(work / f'{name}.npy', mmap_mode='r'), side)
    image = np.ascontiguousarray(image)
    s = settings()
    amounts = [float(a) for a in np.linspace(.3, .9, 7)] if live else [.65]
    maps.render(image, replace(s, amount=amounts[0]), live=live)                  # warm-up
    times = []
    result = None
    for _ in range(repeat):
        for a in amounts:
            t = perf_counter()
            result = maps.render(image, replace(s, amount=a), live=live)
            times.append(perf_counter() - t)
    np.save(work / f'out-{name}-{side}-{mode}.npy', result)
    from tone_relay.device_report import nvidia_snapshot
    print('RESULT ' + json.dumps(dict(
        name=name, side=side, mode=mode, live=live, runs=len(times), shape=list(image.shape),
        p50_s=round(float(np.percentile(times, 50)), 4), p95_s=round(float(np.percentile(times, 95)), 4),
        min_s=round(min(times), 4), peak_rss_mib=peak_rss_mib(), nvidia_after=nvidia_snapshot(),
        lens_gpu=lens_gpu.status(), lens_native=lens_native.status())), flush=True)


def run_child(work, name, side, mode, repeat, live, models):
    command = [sys.executable, '-B', '-s', str(Path(__file__).resolve()), '--child', str(work), name, str(side),
               mode, str(repeat), '1' if live else '0', '--models', str(models)]
    env = dict(os.environ)
    process = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', errors='replace', env=env)
    for line in process.stdout.splitlines():
        if line.startswith('RESULT '):
            return json.loads(line[7:])
    return dict(name=name, side=side, mode=mode, error=(process.stderr or process.stdout)[-2000:],
                returncode=process.returncode)


# ------------------------------------------------------------------ parent

def environment(allow_software=False):
    from tone_relay import __build__, __version__, lens_gpu, lens_native
    from tone_relay.device_report import hardware
    info = dict(version=__version__, build=__build__, python=platform.python_version(), hardware=hardware(),
                lens_native=lens_native.status())
    try:
        commit = json.loads((ROOT / 'BUILD_INFO.json').read_text(encoding='utf-8')).get('commit')
    except (OSError, ValueError):
        commit = None
    if not commit:
        try:
            commit = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True, text=True).stdout.strip() or None
        except OSError:
            commit = None
    info['commit'] = commit
    try:
        import wgpu
        info['wgpu'] = dict(version=wgpu.__version__, adapters=[
            {k: a.info.get(k) for k in ('backend_type', 'adapter_type', 'device', 'vendor', 'driver')}
            for a in wgpu.gpu.enumerate_adapters_sync()])
    except Exception as error:  # noqa: BLE001
        info['wgpu'] = dict(error=str(error))
    try:
        import onnxruntime as ort
        info['onnxruntime'] = dict(version=ort.__version__, providers=ort.get_available_providers())
    except Exception as error:  # noqa: BLE001
        info['onnxruntime'] = dict(error=str(error))
    set_gpu(True)
    if allow_software:
        os.environ['TONERELAY_LENS_GPU_ALLOW_CPU'] = '1'               # kit self-check only, never evidence
    else:
        os.environ.pop('TONERELAY_LENS_GPU_ALLOW_CPU', None)          # physical adapters only
    info['lens_gpu_probe'] = lens_gpu.status(probe=True)
    lens_gpu.reset()
    return info


def fixtures(raw_dir):
    import fetch_raw_qa
    wanted = {'X-T5.RAF': 'xt5', 'a7RV-lossless-large.ARW': 'a7rv'}
    found = {}
    raw_dir.mkdir(parents=True, exist_ok=True)
    for name, identifier, original, size, digest in fetch_raw_qa.FIXTURES:
        if name in wanted:
            url = f'https://raw.pixls.us/getfile.php/{identifier}/nice/{original}'
            found[wanted[name]] = fetch_raw_qa.fetch(raw_dir, name, url, size, digest)
    return found


def prepare(work, raws, report):
    """Decode, analyse once on CPU (reference planes), then time ONNX GPU providers against CPU."""
    from tone_relay import depth as depth_module
    from tone_relay.imaging import load_photo, resize_photo
    from tone_relay.lens_analysis import analyze
    for name, path in raws.items():
        image = load_photo(path).image
        np.save(work / f'{name}.npy', image)
        maps = analyze(image, settings(), cache={}, gpu=False)
        np.savez(work / f'{name}-planes.npz', depth=maps.depth, subject=maps.subject)
        report['inputs'][name] = dict(file=path.name, shape=list(image.shape), backends=list(maps.backends))
        log(f'{name}: {image.shape}')
        if name != 'xt5':
            continue
        sample = resize_photo(image, 1560)
        rows = {}
        from tone_relay.compute import clear_fallback
        for mode in ('cpu', 'gpu', 'gpu_relaxed'):
            gpu = mode != 'cpu'
            set_gpu(mode == 'gpu_relaxed')            # the experimental switch also relaxes the ONNX session rule
            depth_module.clear_sessions()
            clear_fallback('depth')
            times, plane, provider = [], None, None
            for _ in range(4):
                t = perf_counter()
                plane, provider = depth_module.depth_map(sample, gpu=gpu, cache=None)
                times.append(perf_counter() - t)
            from tone_relay.compute import fallbacks
            rows[mode] = dict(provider=provider, first_s=round(times[0], 3), fallback_reason=fallbacks().get('depth'),
                              p50_warm_s=round(float(np.median(times[1:])), 3), plane=plane)
        set_gpu(False)
        cpu = rows['cpu'].pop('plane')
        rank = lambda a: np.argsort(np.argsort(a.ravel())).astype(np.float64)   # noqa: E731
        for mode in ('gpu', 'gpu_relaxed'):
            plane = rows[mode].pop('plane')
            spearman = float(np.corrcoef(rank(cpu), rank(plane))[0, 1])
            used_gpu = rows[mode]['provider'] != 'CPU'
            agree = spearman >= .999 and float(np.abs(cpu - plane).max()) <= .01
            faster = rows[mode]['p50_warm_s'] < rows['cpu']['p50_warm_s']
            rows[mode].update(spearman=round(spearman, 6), max_abs=round(float(np.abs(cpu - plane).max()), 6),
                              verdict=('not-run (GPU execution provider refused: see fallback_reason)' if not used_gpu else
                                       'keep GPU provider' if agree and faster else
                                       'prefer CPU (GPU provider slower)' if agree else
                                       'prefer CPU (GPU provider disagrees)'))
        report['onnx_depth'] = rows
        log('onnx depth', rows['gpu']['verdict'], '| relaxed', rows['gpu_relaxed']['verdict'])


def compare_modes(work, report, models, physical):
    plan = [('xt5', 520, 5, True), ('xt5', 1560, 5, False), ('xt5', 0, 1, False), ('a7rv', 0, 1, False)]
    rows = []
    for name, side, repeat, live in plan:
        cpu = run_child(work, name, side, 'cpu', repeat, live, models)
        gpu = run_child(work, name, side, 'gpu', repeat, live, models) if physical else dict(mode='gpu', status='not-run')
        row = dict(name=name, side=side or 'full', live=live, cpu=cpu, gpu=gpu)
        a, b = work / f'out-{name}-{side}-cpu.npy', work / f'out-{name}-{side}-gpu.npy'
        if physical and a.is_file() and b.is_file():
            row['g1'] = gate(np.load(b, mmap_mode='r'), np.load(a, mmap_mode='r'))
            row['gpu_used'] = bool(gpu.get('lens_gpu', {}).get('calls'))
        for path in (a, b):
            path.unlink(missing_ok=True)
        rows.append(row)
        log(json.dumps({k: row.get(k) for k in ('name', 'side', 'g1')}),
            'cpu', cpu.get('p50_s'), 'gpu', gpu.get('p50_s'))
    report['renders'] = rows


def settings_matrix(work, report, physical):
    """G1 over shapes, boost, cat-eye and Amount at the still-preview size (in-process)."""
    if not physical:
        report['settings_matrix'] = 'not-run'
        return
    from tone_relay import lens_gpu
    from tone_relay.lens_analysis import LensMaps
    planes = np.load(work / 'xt5-planes.npz')
    maps = LensMaps(planes['depth'], planes['subject'], None, (), ())
    image = resized(np.load(work / 'xt5.npy', mmap_mode='r'), 1560)
    rows = []
    for kw in (dict(), dict(shape='five', boost=.8), dict(cat_eye=.6), dict(shape='bubble'), dict(boost=0.)):
        for amount in (.3, .65, .9):
            s = settings(amount=amount, **kw)
            set_gpu(False)
            cpu = maps.render(image, s)
            set_gpu(True)
            gpu = maps.render(image, s)
            rows.append(dict(settings=dict(kw, amount=amount), **gate(gpu, cpu)))
    report['settings_matrix'] = rows
    report['settings_matrix_gpu_calls'] = lens_gpu.status()['calls']


def stability(work, report, physical):
    from tone_relay import lens_gpu, lens_native
    from tone_relay.lens_analysis import LensMaps
    out = {}
    photos = {}
    for name in ('xt5', 'a7rv'):
        planes = np.load(work / f'{name}-planes.npz')
        photos[name] = (LensMaps(planes['depth'], planes['subject'], None, (), ()),
                        resized(np.load(work / f'{name}.npy', mmap_mode='r'), 1560))
    set_gpu(physical)
    s = settings(amount=.8)
    # 1. Cancel during a render, then render again.
    maps, image = photos['xt5']
    event, caught = threading.Event(), []

    def work_thread():
        try:
            with lens_native.cancel_scope(event):
                maps.render(image, s)
        except lens_native.LensCancelled:
            caught.append(True)
    thread = threading.Thread(target=work_thread)
    thread.start()
    event.set()
    thread.join(120)
    again = maps.render(image, s)
    out['cancel'] = dict(cancelled=bool(caught), finished=not thread.is_alive(), rerender_ok=again.shape == image.shape)
    # 2. Forced row banding (16 MB budget) gives the same pixels.
    if physical:
        device = lens_gpu._state['device']
        if device is not None:
            budget = device.budget
            device.budget = 16 << 20
            banded = maps.render(image, s)
            device.budget = budget
            out['banding_16mb'] = dict(identical=bool(np.array_equal(banded, again)), bands=lens_gpu.status()['bands'])
        else:
            out['banding_16mb'] = 'not-run (GPU did not start: ' + str(lens_gpu.status()['error']) + ')'
    else:
        out['banding_16mb'] = 'not-run'
    # 3. Fifty renders alternating two photos: no mixing, bounded memory.
    first = {name: m.render(img, s, live=True) for name, (m, img) in photos.items()}
    rss = []
    mixed = 0
    for i in range(50):
        name = ('xt5', 'a7rv')[i % 2]
        m, img = photos[name]
        result = m.render(img, s, live=True)
        mixed += int(not np.array_equal(result, first[name]))
        if i % 10 == 9:
            from tone_relay.device_report import process_memory
            rss.append(round((process_memory().get('rss_bytes') or 0) / 2**20, 1))
    out['switching'] = dict(renders=50, results_differing_from_first=mixed, rss_mib_every_10=rss,
                            rss_growth_mib=round(rss[-1] - rss[0], 1) if rss else None)
    # 4. Simulated device loss mid-session: CPU result, reason visible.
    if physical and lens_gpu._state['device'] is not None:
        lens_gpu._fallback('simulated device loss (acceptance kit)', disable=True)
        after = maps.render(image, s)
        st = lens_gpu.status()
        set_gpu(False)
        cpu = maps.render(image, s)
        out['device_loss'] = dict(cpu_result_identical=bool(np.array_equal(after, cpu)),
                                  reason_visible=bool(st['error']), active_after=st['active'])
    else:
        out['device_loss'] = 'not-run'
    report['stability'] = out


def verdict(report, physical):
    v = {}
    if not physical:
        reason = 'no physical GPU adapter: ' + str(report['environment']['lens_gpu_probe'].get('error'))
        report['verdict'] = dict(G1='not-run', G2='not-run', G3='not-run', default_gpu=False, reason=reason)
        return
    renders = report['renders']
    g1_rows = [r.get('g1') for r in renders] + [m for m in report['settings_matrix'] if isinstance(m, dict)]
    v['G1'] = 'pass' if g1_rows and all(r and r['pass'] for r in g1_rows) else 'fail'
    by = {(r['name'], r['side']): r for r in renders}

    def ratio(key, field='p50_s'):
        r = by.get(key)
        try:
            return r['gpu'][field] / r['cpu'][field]
        except (KeyError, TypeError, ZeroDivisionError):
            return None
    drag = by.get(('xt5', 520))
    checks = {
        'drag_p50_not_slower': (ratio(('xt5', 520)) or 9) <= 1.,
        'drag_p95_not_slower': (ratio(('xt5', 520), 'p95_s') or 9) <= 1.,
        'drag_p50_le_100ms': bool(drag) and drag['gpu'].get('p50_s', 9) <= .1,
        'still_le_085': (ratio(('xt5', 1560)) or 9) <= .85,
        'export40_le_085': (ratio(('xt5', 'full')) or 9) <= .85,
        'export61_le_085': (ratio(('a7rv', 'full')) or 9) <= .85,
        'ram_le_cpu_plus_10pct': all((r['gpu'].get('peak_rss_mib') or 1e9) <= 1.1 * (r['cpu'].get('peak_rss_mib') or 0)
                                     for r in renders if r['side'] == 'full'),
        'gpu_actually_used': all(r.get('gpu_used') for r in renders if r['side'] != 520),
    }
    v['G2_checks'] = checks
    v['G2'] = 'pass' if all(checks.values()) else 'fail'
    st = report['stability']
    ok = (st['cancel']['finished'] and st['cancel']['rerender_ok']
          and isinstance(st['banding_16mb'], dict) and st['banding_16mb']['identical']
          and st['switching']['results_differing_from_first'] == 0
          and (st['switching']['rss_growth_mib'] or 0) < 300
          and isinstance(st['device_loss'], dict) and st['device_loss']['cpu_result_identical']
          and st['device_loss']['reason_visible'])
    v['G3'] = 'pass' if ok else 'fail'
    v['default_gpu'] = v['G1'] == v['G2'] == v['G3'] == 'pass'
    v['still_target_0_3s'] = (by.get(('xt5', 1560)) or {}).get('gpu', {}).get('p50_s')
    report['verdict'] = v


def main():
    p = ArgumentParser()
    p.add_argument('--models', type=Path, help='model folder (scripts/stage_models.py); default: bundled models')
    p.add_argument('--raw-dir', type=Path, default=None)
    p.add_argument('--out', type=Path, default=None)
    p.add_argument('--allow-software', action='store_true',
                   help='run the GPU rows on a software adapter to check the kit itself; verdicts stay not-run')
    p.add_argument('--child', nargs=6, metavar=('WORK', 'NAME', 'SIDE', 'MODE', 'REPEAT', 'LIVE'))
    args = p.parse_args()
    from tone_relay.model_store import ModelStore, SUBJECT, configure_store
    with TemporaryDirectory() as scratch:
        store_root = args.models or Path(scratch) / 'models'
        configure_store(store_root)
        if args.child:
            work, name, side, mode, repeat, live = args.child
            child(Path(work), name, int(side), mode, int(repeat), live == '1')
            return
        out = args.out or Path.cwd()
        raw_dir = args.raw_dir or out / 'lensgpu-raw'
        now = datetime.now(timezone.utc)
        report = dict(schema=SCHEMA, kind='lens-gpu-acceptance', utc_started=now.isoformat(), gates=G1 | dict(
            note='pre-registered in docs/studio/LENS-GPU-241.md'), inputs={})
        report['environment'] = environment(args.allow_software)
        probe = report['environment']['lens_gpu_probe']
        software = probe.get('adapter_type') in ('CPU', 'Unknown')
        physical = bool(probe.get('active')) and (not software or args.allow_software)
        report['physical_gpu'] = bool(probe.get('active')) and not software
        report['software_adapter_run'] = bool(physical and software)
        log('GPU', probe.get('backend'), probe.get('adapter'), ('physical' if report['physical_gpu'] else 'software (kit self-check)' if physical else 'not available'), probe.get('error') or '')
        try:
            store = ModelStore(store_root)
            if not store.installed(SUBJECT) and store.bundled_directory(SUBJECT) is None:
                store.install(SUBJECT)
        except Exception as error:  # noqa: BLE001
            report['model_note'] = str(error)
        work = Path(scratch) / 'work'
        work.mkdir()
        try:
            raws = fixtures(raw_dir)
            prepare(work, raws, report)
            compare_modes(work, report, store_root, physical)
            settings_matrix(work, report, physical)
            stability(work, report, physical)
            verdict(report, physical)
            if report['software_adapter_run']:
                report['verdict'] = dict(report['verdict'], default_gpu=False, G2='not-run (software adapter)',
                                         note='software adapter: G1/G3 are kit self-checks, not hardware evidence')
            report['status'] = 'complete'
        except Exception as error:  # noqa: BLE001
            import traceback
            report['status'] = 'error'
            report['error'] = traceback.format_exc()[-4000:]
        report['utc_finished'] = datetime.now(timezone.utc).isoformat()
        system = {'Darwin': 'mac', 'Windows': 'windows'}.get(platform.system(), platform.system().lower())
        stem = f'results-lensgpu-{system}-{platform.machine().lower()}-{now.strftime("%Y%m%dT%H%M%SZ")}'
        out.mkdir(parents=True, exist_ok=True)
        text = json.dumps(report, indent=1, ensure_ascii=False, default=str)
        archive = out / f'{stem}.zip'
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr(f'{stem}.json', text)
        log('VERDICT', json.dumps(report.get('verdict'), ensure_ascii=False))
        log('Saved', archive)


if __name__ == '__main__':
    main()
