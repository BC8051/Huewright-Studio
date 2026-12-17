import sys


def launch_test(shot):
    """Open the real window on the native platform, analyse the bundled sample, save a screenshot, exit."""
    from time import monotonic, sleep
    from PySide6.QtWidgets import QApplication
    from tone_relay.portrait_v2 import models
    from . import model_fetch
    from .app import Window
    app = QApplication(sys.argv[:1])
    model_fetch.configure()
    if model_fetch.missing():
        model_fetch.fetch(model_fetch.missing())
    window = Window()
    window.show()
    window.open(str(models.ASSETS / 'demo_source.jpg'))
    end = monotonic() + 240
    while monotonic() < end and (window.session.photo is None or window.worker is not None):
        app.processEvents()
        sleep(.02)
    if window.session.photo is None or not window.session.photo.people:
        return 1
    window.advanced.setChecked(True)
    for key in ('face_mesh', 'parts', 'clothing'):
        window.checks[key].setChecked(True)
    app.processEvents()
    ok = window.grab().save(shot)
    window.close()
    app.processEvents()
    return 0 if ok else 1


def main():
    args = sys.argv[1:]
    if '--self-test' in args:
        from .selftest import run
        report = args[args.index('--report') + 1] if '--report' in args else None
        photo = next((a for a in args if not a.startswith('--') and a != report), None)
        return run(photo, report)
    if '--launch-test' in args:
        return launch_test(args[args.index('--launch-test') + 1])
    from .app import main as gui
    return gui(sys.argv)


if __name__ == '__main__':
    sys.exit(main())
