"""Start the native Lens Blur research UI with its own catalog and preferences."""
import argparse
from pathlib import Path
import sys

from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication

from tone_relay.desktop import MainWindow, STYLE, WORKSPACE_STYLE
from tone_relay.model_store import DEPTH_FP32, MODNET, SUBJECT


def lab_folder(directory):
    path = directory.expanduser().resolve()
    if Path(__file__).resolve().parents[1] in (path,*path.parents):
        raise ValueError('Use a lab directory outside the source tree')
    path.mkdir(exist_ok=True,parents=True)
    marker = path/'.tonerelay-lens-lab'
    expected = 'ToneRelay Lens Blur 2\n'
    if marker.is_file() and not marker.is_symlink() and marker.read_text()==expected:
        return path
    if any(path.iterdir()):
        raise ValueError('Choose a new directory or an existing Lens Blur lab')
    with marker.open('x',encoding='utf-8') as f:
        f.write(expected)
    return path


def run(folder, models=None, check=False):
    folder = lab_folder(folder)
    app = QApplication([sys.argv[0]])
    app.setOrganizationName('ToneRelay Lab')
    app.setApplicationName('Lens Blur Lab')
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE+WORKSPACE_STYLE)
    settings = QSettings(str(folder/'lab.ini'), QSettings.Format.IniFormat)
    window = MainWindow(settings=settings, data_dir=folder)
    if window.catalog is None:
        raise RuntimeError('Cannot open lab catalog')
    if models:
        for model in (DEPTH_FP32,SUBJECT,MODNET):
            if not window.models.installed(model):
                window.models.install(model,source=models/model.family/model.version)
    window.setWindowTitle('ToneRelay · Lens Blur Lab')
    print('Lab folder',folder,flush=True)
    window.show()
    if check:
        QTimer.singleShot(250,window.close)
    result = app.exec()
    settings.sync()
    if check and (result or window.isVisible() or window.jobs
                  or not (folder/'photo-edits.sqlite3').exists() or not (folder/'lab.ini').exists()):
        raise RuntimeError('Lab startup or shutdown did not complete')
    return result


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    parser.add_argument('--models',type=Path,help='Optional local source for registered FP32, U2-Net-P and MODNet')
    parser.add_argument('--check',action='store_true',help='Close after startup and verify catalog isolation')
    raise SystemExit(run(**vars(parser.parse_args())))
