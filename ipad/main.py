"""Huewright on an iPad, experiment (owner 2026-12-28): the desktop program as it is, started inside an iPad app.

What an iPad app cannot have is taken away here, so that the program's own fallbacks take over:
- packages without an iOS build: ONNX Runtime (every AI function), wgpu, imagecodecs, pillow-heif;
- child processes (LaMa's worker, Native F, raw_unpack, DNG converters): iOS refuses to start any.

HUEWRIGHT_IPAD_TEST=<folder> runs the self test instead of a session: open the RAW file beside this one, change it,
export a JPEG, and write report.json and pictures of the window to that folder.
"""
import json
import os
from pathlib import Path
import sys
import time
import traceback

HERE = Path(__file__).resolve().parent
STARTED = time.time()
MISSING = {'onnxruntime', 'wgpu', 'imagecodecs', 'pillow_heif'}
MOBILE = sys.platform in ('ios', 'android')


class NotOnIPad:
    def find_spec(self, name, path=None, target=None):
        if name.partition('.')[0] in MISSING:
            raise ImportError(f'{name} has no iPad build yet')
        return None


def no_processes():
    import subprocess

    class Popen:
        def __init__(self, command, *_args, **_kwargs):
            raise OSError(f'an iPad app cannot start another program: {command!r:.120}')
    subprocess.Popen = Popen


def native_cores():
    """In the app each .so has become a framework of its own, with a .fwork file in its place that says where."""
    from tone_relay import color_native, lens_native
    for module, name in ((color_native, 'color_core'), (lens_native, 'lens_core')):
        pointer = Path(module.__file__).with_name('native') / f'{name}.fwork'
        if pointer.is_file():
            library = (HERE / pointer.read_text('utf-8').strip()).resolve()
            module._DIR = library.parent
            if module is color_native:
                module.library_path = lambda path=library: path
            else:
                module._candidates = lambda path=library: [path]


def finished_painters():
    """Qt for Python's iOS build keeps a QPainter alive after the paintEvent that made it has returned (854 warnings
    in the first simulator run, "endPaint() called with active painter"); on the computers it ends there. End it."""
    from PySide6.QtGui import QPainter
    from PySide6.QtWidgets import QWidget
    made, depth = [], [0]

    class Painter(QPainter):
        def __init__(self, *arguments):
            super().__init__(*arguments)
            if depth[0]:
                made.append(self)

    def ending(paint):
        def paintEvent(self, event):    # noqa: N802 - Qt's name
            first = len(made)
            depth[0] += 1
            try:
                return paint(self, event)
            finally:
                depth[0] -= 1
                for painter in made[first:]:
                    if painter.isActive():
                        painter.end()
                del made[first:]
        return paintEvent

    for name, module in list(sys.modules.items()):
        if name.startswith('tone_relay') and module is not None:
            if getattr(module, 'QPainter', None) is QPainter:
                module.QPainter = Painter
            for kind in list(vars(module).values()):
                if (isinstance(kind, type) and issubclass(kind, QWidget) and kind.__module__ == name
                        and 'paintEvent' in vars(kind)):
                    kind.paintEvent = ending(vars(kind)['paintEvent'])


def memory_mb():
    """{'now', 'highest', 'left'}: the memory iOS holds against the app, and how much more it would give."""
    import ctypes
    try:
        if sys.platform not in ('ios', 'darwin'):
            import resource
            return {'highest': round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**10)}
        system = ctypes.CDLL(None)
        values = (ctypes.c_uint64 * 64)()       # rusage_info_v4: a 16-byte id, then 64-bit numbers
        if system.proc_pid_rusage(os.getpid(), 4, ctypes.byref(values)):
            return None
        found = {'now': round(values[2 + 7] / 2**20), 'highest': round(values[2 + 28] / 2**20)}
        if sys.platform == 'ios':
            system.os_proc_available_memory.restype = ctypes.c_size_t
            found['left'] = round(system.os_proc_available_memory() / 2**20)
        return found
    except Exception as error:           # noqa: BLE001 - only a figure for the report
        return {'error': repr(error)}


class SelfTest:
    def __init__(self, app, window, folder, photo):
        self.app, self.window, self.folder, self.photo = app, window, Path(folder), Path(photo).resolve()
        self.folder.mkdir(parents=True, exist_ok=True)
        self.report = {'platform': sys.platform, 'python': sys.version.split()[0], 'steps': [], 'alerts': []}

    def wait(self, what, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            if what():
                return True
            time.sleep(.01)
        return False

    def step(self, name, work):
        start = time.time()
        try:
            detail, passed = work(), True
        except Exception:       # noqa: BLE001 - the report says what failed; the next step still runs
            detail, passed = traceback.format_exc()[-1800:], False
        self.report['steps'].append({'name': name, 'passed': passed, 'seconds': round(time.time() - start, 2),
                                     'memory_mb': memory_mb(), 'detail': detail})
        self.save()
        print('STEP', name, passed, round(time.time() - start, 2), 's', memory_mb(), detail, flush=True)

    def save(self):
        (self.folder / 'report.json').write_text(json.dumps(self.report, ensure_ascii=False, indent=1), 'utf-8')

    def picture(self, name):
        self.window.grab().save(str(self.folder / f'{name}.png'))

    def run(self):
        import importlib
        w, photo = self.window, self.photo
        alert = w._alert
        w._alert = lambda title, error='', *_a, **_k: self.report['alerts'].append([str(title), str(error)])

        def versions():
            found = {}
            for name in ('numpy', 'cv2', 'rawpy', 'PIL', 'tifffile', 'PySide6'):
                found[name] = getattr(importlib.import_module(name), '__version__', '?')
            import rawpy
            found['libraw'] = '.'.join(map(str, rawpy.libraw_version))
            from tone_relay import color_native, lens_native
            found['color core'] = bool(color_native.available())
            found['lens core'] = bool(lens_native._library() is not None)
            screen = self.app.primaryScreen()
            found['screen'] = [screen.size().width(), screen.size().height(), screen.devicePixelRatio()]
            found['window'] = [w.width(), w.height()]
            return found

        def shown():
            self.wait(lambda: False, 2)
            self.picture('1-window')

        def opened():
            w.add_files([str(photo)])
            shot = lambda: next((s for s in w.photos if Path(s.path) == photo), None)
            if not self.wait(lambda: shot() is not None, 30):
                raise TimeoutError('the photo was not taken in')
            self.wait(lambda: False, 1)
            w._open_from_gallery(shot())
            if not self.wait(lambda: w.current is not None and Path(w.current.path) == photo
                             and w.preview_pixels is not None, 180):
                raise TimeoutError('no preview after 180 s')
            self.wait(lambda: False, 3)
            self.picture('2-raw')
            return [photo.name, list(w.current.photo.image.shape)]

        def changed():
            before = w.preview_pixels.copy()
            for key, value in (('exposure', 60), ('contrast', 20), ('highlights', -40), ('shadows', 40),
                               ('vibrance', 30)):
                knob = w.grade_knobs[key]
                knob.slider.setValue(value)
            if not self.wait(lambda: w.preview_pixels is not None and (w.preview_pixels.shape != before.shape
                                                                      or (w.preview_pixels != before).any()), 60):
                raise TimeoutError('the preview did not change in 60 s')
            self.wait(lambda: False, 3)
            self.picture('3-edited')

        def dragged():
            # the exposure slider in small steps, each waiting for its picture
            knob, times = w.grade_knobs['exposure'], []
            for value in range(62, 92, 2):
                before, start = w.preview_pixels, time.perf_counter()
                knob.slider.setValue(value)
                if not self.wait(lambda: w.preview_pixels is not before, 20):
                    raise TimeoutError(f'no picture for {value}')
                times.append(round(1000 * (time.perf_counter() - start)))
            return {'ms': times, 'median': sorted(times)[len(times) // 2]}

        def footprint_of(work):
            """Run `work(tell)` and note the memory every tenth of a second under the last thing it told."""
            import threading
            seen, stage, stop = {}, ['start'], [False]

            def watch():
                while not stop[0]:
                    value = (memory_mb() or {}).get('now')
                    if value is not None:
                        low, high = seen.get(stage[0], (value, value))
                        seen[stage[0]] = min(low, value), max(high, value)
                    time.sleep(.1)
            thread = threading.Thread(target=watch, daemon=True)
            thread.start()
            try:
                result = work(lambda text: stage.__setitem__(0, str(text)))
            finally:
                stop[0] = True
                thread.join()
            return result, seen

        def given_back():
            import ctypes
            import gc
            found = {'after': memory_mb()}
            gc.collect()
            found['collected'] = memory_mb()
            if sys.platform in ('ios', 'darwin'):
                relief = ctypes.CDLL(None).malloc_zone_pressure_relief
                relief.restype, relief.argtypes = ctypes.c_size_t, (ctypes.c_void_p, ctypes.c_size_t)
                found['relieved_mb'] = round(relief(None, 0) / 2**20)
                found['then'] = memory_mb()
            return found

        def developed():
            from tone_relay.imaging import load_photo
            _, seen = footprint_of(lambda tell: load_photo(photo, progress=lambda name, *_: tell(name)))
            return {'stages': seen, **given_back()}

        def exported():
            from tone_relay.color import build_cube
            from tone_relay.edit_state import EditSettings
            from tone_relay.exports import Formats, export_photo
            state = EditSettings.from_edit(w.current)
            cube = build_cube(None, state.tone / 100, state.chroma / 100, state.skin / 100, state.grade)
            out = self.folder / 'export'
            out.mkdir(exist_ok=True)
            for old in out.iterdir():
                old.unlink()
            made, seen = footprint_of(lambda tell: export_photo(photo, out, 'ipad', Formats(jpeg=True), cube,
                                                                state.optics, state=state, progress=tell))
            return {'files': [[path.name, path.stat().st_size] for path in map(Path, made)], 'stages': seen,
                    **given_back()}

        for name, work in (('versions', versions), ('window', shown), ('open RAW', opened), ('edit', changed),
                           ('slider steps', dragged), ('memory after that', given_back),
                           ('develop full size', developed), ('export full size JPEG', exported),
                           ('export again', exported)):
            self.step(name, work)
        self.report['done'] = True
        self.report['seconds'] = round(time.time() - STARTED, 1)
        self.save()
        w._alert = alert
        print('SELFTEST DONE', flush=True)


def ipad_session(app, window):
    """What a person needs on the iPad: the app's own folder in the Files app as the place for photos and exports,
    the program's own file window (it shows that folder), and a menu entry for the test with its report."""
    from PySide6.QtWidgets import QMessageBox
    from tone_relay import file_dialogs
    documents = Path.home() / 'Documents'
    exports = documents / '匯出'
    exports.mkdir(parents=True, exist_ok=True)
    # (iOS gives the app's folder a new address with every installation: never keep the old one)
    for key, value in (('browse_root', documents), ('last_photo_folder', documents), ('input_folder', documents),
                       ('output_folder', exports)):
        window.settings.setValue(key, str(value))
    file_dialogs.set_own(True)

    def test():
        photo = next(iter(sorted((*documents.glob('*.RAF'), *documents.glob('*.raf')))), None)
        if photo is None:
            QMessageBox.information(window, 'iPad 試驗', '請先用「檔案」App 放一張 RAF 到「我的 iPad › Huewright 試驗」。')
            return
        import shutil
        folder = documents / '測試報告'
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        copy = folder / f'測試_{photo.name}'         # a copy: the test must not touch the edits of the photo
        shutil.copy2(photo, copy)
        check = SelfTest(app, window, folder, copy)
        check.run()
        failed = [step['name'] for step in check.report['steps'] if not step['passed']]
        QMessageBox.information(window, 'iPad 試驗', ('有步驟沒有通過：' + '、'.join(failed) if failed else '全部通過。')
                                + '\n報告在「我的 iPad › Huewright 試驗 › 測試報告 › report.json」。')
    window.menuBar().addMenu('iPad 試驗').addAction('執行測試並寫出報告', test)


def start():
    sys.path.insert(0, str(HERE))
    sys.meta_path.insert(0, NotOnIPad())
    no_processes()
    if MOBILE:
        # An iPad app may write to its Documents, Library and tmp folders only.
        os.environ.setdefault('XDG_STATE_HOME', str(Path.home() / 'Library/State'))
        (Path.home() / 'Documents').mkdir(exist_ok=True)
    test = os.environ.get('HUEWRIGHT_IPAD_TEST')
    # (Qt's tool links the modules it sees imported here: all that tone_relay uses)
    from PySide6 import QtCore, QtGui, QtNetwork, QtWidgets      # noqa: F401
    from PySide6.QtCore import QSettings, QTimer
    from tone_relay import desktop
    native_cores()
    finished_painters()
    app = desktop.Application(sys.argv[:1])
    app.setApplicationName('Huewright')
    app.setOrganizationName('Huewright')
    app.setApplicationVersion(desktop.__version__)
    app.setStyle('Fusion')
    app.setStyleSheet(desktop.STYLE + desktop.WORKSPACE_STYLE + desktop.WORKSPACE_MODE_STYLE)
    if test:
        folder = Path(test)
        folder.mkdir(parents=True, exist_ok=True)
        window = desktop.MainWindow(settings=QSettings(str(folder / 'test.ini'), QSettings.Format.IniFormat),
                                    data_dir=folder / 'data')
    else:
        window = desktop.MainWindow()
    if window.menuBar() is not None:
        window.menuBar().setNativeMenuBar(False)
    if not test and (MOBILE or os.environ.get('HUEWRIGHT_IPAD_SESSION')):
        ipad_session(app, window)
    window.showFullScreen() if MOBILE else (window.resize(1180, 820), window.show())
    if test:
        check = SelfTest(app, window, folder, os.environ['HUEWRIGHT_IPAD_PHOTO'])
        def probe_then_check():
            if os.environ.get('HUEWRIGHT_IPAD_PROBE'):
                try:
                    from tone_relay import ipad_leaks
                    ipad_leaks.run(memory_mb, check.photo, app, folder / 'probe.txt')
                except Exception:       # noqa: BLE001 - a probe
                    with open(folder / 'probe.txt', 'a', encoding='utf-8') as stream:
                        stream.write('PROBE ' + traceback.format_exc() + 'PROBE DONE\n')
                if os.environ['HUEWRIGHT_IPAD_PROBE'] == 'only':
                    os._exit(0)
            check.run()
            os._exit(0)
        QTimer.singleShot(500, probe_then_check)
    else:
        QTimer.singleShot(0, window.open_last_folder)
    return app.exec()


if __name__ == '__main__':
    try:
        sys.exit(start())
    except Exception:           # noqa: BLE001 - an app on an iPad has no console: leave the reason in a file
        text = traceback.format_exc()
        print(text, file=sys.stderr, flush=True)
        where = Path(os.environ.get('HUEWRIGHT_IPAD_TEST') or Path.home() / 'Documents')
        try:
            where.mkdir(parents=True, exist_ok=True)
            (where / 'start-error.txt').write_text(text, 'utf-8')
        except OSError:
            pass
        raise
