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


def memory_mb():
    """(now, highest so far) of this process, as iOS counts it against the app's limit."""
    try:
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(peak / (2**20 if sys.platform in ('ios', 'darwin') else 2**10))
    except Exception:           # noqa: BLE001 - only a figure for the report
        return None


class SelfTest:
    def __init__(self, app, window, folder):
        self.app, self.window, self.folder = app, window, Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.report = {'platform': sys.platform, 'python': sys.version.split()[0], 'steps': [], 'alerts': []}
        window._alert = lambda title, error='', *_a, **_k: self.report['alerts'].append([str(title), str(error)])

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
                                     'peak_mb': memory_mb(), 'detail': detail})
        self.save()
        print('STEP', name, passed, round(time.time() - start, 2), 's peak', memory_mb(), 'MB', detail, flush=True)

    def save(self):
        (self.folder / 'report.json').write_text(json.dumps(self.report, ensure_ascii=False, indent=1), 'utf-8')

    def picture(self, name):
        self.window.grab().save(str(self.folder / f'{name}.png'))

    def run(self):
        import importlib
        w = self.window
        photo = Path(os.environ.get('HUEWRIGHT_IPAD_PHOTO') or next(iter(sorted(HERE.glob('*.RAF')))))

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
            if not self.wait(lambda: w.current is not None and w.preview_pixels is not None, 180):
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

        def exported():
            from tone_relay.color import build_cube
            from tone_relay.edit_state import EditSettings
            from tone_relay.exports import Formats, export_photo
            state = EditSettings.from_edit(w.current)
            cube = build_cube(None, state.tone / 100, state.chroma / 100, state.skin / 100, state.grade)
            out = self.folder / 'export'
            out.mkdir(exist_ok=True)
            made = export_photo(photo, out, 'ipad', Formats(jpeg=True), cube, state.optics, state=state)
            return [[path.name, path.stat().st_size] for path in map(Path, made)]

        for name, work in (('versions', versions), ('window', shown), ('open RAW', opened), ('edit', changed),
                           ('export full size JPEG', exported)):
            self.step(name, work)
        self.report['done'] = True
        self.report['seconds'] = round(time.time() - STARTED, 1)
        self.save()
        print('SELFTEST DONE', flush=True)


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
    window.showFullScreen() if MOBILE else (window.resize(1180, 820), window.show())
    if test:
        check = SelfTest(app, window, folder)
        QTimer.singleShot(500, lambda: (check.run(), os._exit(0)))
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
