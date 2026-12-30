"""An earlier version opens what this one stored: is anything damaged, or written although nobody edited anything?

    python older.py write <this tree> <folder> <raw folder> <fixtures>      photos and edits of every new kind, stored by the window itself
    python older.py open <earlier tree> <folder> [--empty] [--edit <photo>]  the earlier version opens the folder and shows every photo

`--edit`: one photo is edited there, to see that this check sees it. `--empty`: with a catalog of its own, so that only the .xmp beside the photos speak. `open` begins with what `write` left (kept in
<folder>.kept), prints which rows of the catalog and which files are not what they were, what the program said, and what it made of each
photo. The photos are copies in <folder>; nothing goes into the repository."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
CATALOG = 'photo-edits.sqlite3'
os.environ.update(TONERELAY_PREFETCH='0', TONERELAY_OFFLINE='1')


def use(tree):
    sys.path[:0] = [str(Path(tree).resolve()), str(Path(tree).resolve() / 'tests')]
    import tone_relay
    assert Path(tone_relay.__file__).resolve().is_relative_to(Path(tree).resolve()), tone_relay.__file__


class Window:
    def __init__(self, root):
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication, QMessageBox
        self.app = QApplication.instance() or QApplication([])
        self.app.setQuitOnLastWindowClosed(False)
        self.said = []

        def told(box):
            self.said.append(f'{box.text()} {box.informativeText()}'.strip())
            return int(QMessageBox.StandardButton.No)
        QMessageBox.exec = told
        from tone_relay import desktop
        self.w = desktop.MainWindow(settings=QSettings(str(root / 'data' / 'preferences.ini'), QSettings.Format.IniFormat), data_dir=root / 'data')
        self.w._alert = lambda title, text: self.said.append(f'{title}: {text}')
        self.w.resize(1400, 900)
        self.w.show()

    def wait(self, ready, seconds=180):
        end = time.monotonic() + seconds
        while not ready():
            self.app.processEvents()
            time.sleep(.004)
            assert time.monotonic() < end, 'timeout'

    def pump(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(.004)

    def idle(self):
        w = self.w
        self.wait(lambda: not w.jobs and not w.loading and not w.preview_running and not w.preview_timer.isActive() and not w.pending_saves)

    def folder(self, path):
        self.w.browse_folder(path)
        self.wait(lambda: len(self.w.photos) == sum(file.suffix != '.xmp' for file in path.iterdir()) and self.w.gallery_open)

    def show(self, shot):
        if self.w.gallery_open:
            self.w._set_gallery(False)
        self.w.list.setCurrentRow(self.w.photos.index(shot))
        self.pump(.1)
        self.idle()
        self.pump(.4)
        return shot

    def close(self):
        self.pump(4)                    # (the files beside the photos are written some seconds later)
        self.idle()
        self.w._save_catalog()
        self.w.close()
        self.wait(lambda: not self.w.isVisible())


def stored(root):
    """{what: digest}: every row of the catalog's tables, every .xmp, every photo."""
    found = {}
    if (root / 'data' / CATALOG).is_file():
        db = sqlite3.connect(root / 'data' / CATALOG)
        for name, in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
            for row in db.execute(f'SELECT * FROM "{name}"'):
                paths = [Path(value).name for value in row if isinstance(value, str) and '/photos/' in value]
                found[f'{name} {paths[0] if paths else row[0]}'] = sha256(repr(row).replace(str(root), '').encode()).hexdigest()[:16]
    for file in sorted((root / 'photos').iterdir()):
        found[f'file {file.name}'] = sha256(file.read_bytes()).hexdigest()[:16]
    return found


def write(tree, folder, raws, fixtures):
    use(tree)
    from dataclasses import replace
    from synthetic_raw301 import jpeg_of, mosaic, scene, write_raw
    import test_camera_updates32 as colours
    from tone_relay import lens_sources
    root, raws, fixtures = Path(folder).resolve(), Path(raws), Path(fixtures)
    photos = root / 'photos'
    photos.mkdir(parents=True)
    (root / 'data').mkdir()
    for name in ('R6III-CRAW.CR3', 'OM-3.ORF', 'X-T5.RAF', 'S1II.RW2', 'Z50II-lossless.NEF'):
        shutil.copyfile(raws / name, photos / name)
    shutil.copyfile(photos / 'OM-3.ORF', photos / 'OM-3-plain.ORF')
    shutil.copyfile(fixtures / '70D-full.CR2', photos / '70D-full.CR2')
    shutil.copyfile(fixtures / '000000000872.jpg', photos / 'manual.jpg')
    picture = scene(960, 640)
    write_raw(photos / 'newer.ARW', sensor=mosaic(picture), jpeg=jpeg_of(picture))
    window = Window(root)
    w = window.w
    colours.install(colours.made())
    window.folder(photos)
    shots = {shot.path.name: shot for shot in w.photos}

    def change(name, **values):
        window.show(shots[name])
        raw = replace(w.current.raw, **values)
        w._change_photo('x', grade=replace(w.current.grade, exposure=.3), **({'raw': raw} if values else {}))
        w._sync()
        window.idle()
        window.pump(.5)
    change('R6III-CRAW.CR3', lens_correction='always', lens_settled=False)
    change('OM-3.ORF')
    change('S1II.RW2', distortion=12., vignetting=30., vignetting_midpoint=40.)
    change('Z50II-lossless.NEF')
    change('manual.jpg', vignetting=40.)
    change('newer.ARW')
    window.show(shots['70D-full.CR2'])
    w._use_lens_source(w.current, lens_sources.for_choice(w.current.path)[1])
    window.idle()
    window.show(shots['X-T5.RAF'])
    w._take_camera_colours()
    window.idle()
    window.pump(1)
    window.show(shots['OM-3-plain.ORF'])
    window.close()
    from tone_relay.edit_state import EditStore, encode_state
    import zlib
    with sqlite3.connect(root / 'data' / CATALOG) as db:
        for path, state in db.execute('SELECT path, state FROM edits'):
            settings = json.loads(zlib.decompress(state))['settings']
            print(Path(path).name, 'frame', settings.get('frame'), 'features', settings.get('features'), 'lens', settings['raw'].get('lens_profile'),
                  'match', settings.get('match') is not None)
    print('xmp:', *sorted(file.name for file in photos.glob('*.xmp')), '| said:', *window.said)
    (root / 'stored.json').write_text(json.dumps(stored(root), indent=1))


def opened(tree, folder, empty=False, edit=''):
    use(tree)
    from dataclasses import replace
    root = Path(folder).resolve()
    kept = root.with_name(root.name + '.kept')
    if not kept.exists():
        shutil.copytree(root, kept)
    shutil.rmtree(root)
    shutil.copytree(kept, root)
    if empty:
        shutil.rmtree(root / 'data')
        (root / 'data').mkdir()
    before = stored(root)
    window = Window(root)
    window.folder(root / 'photos')
    window.pump(3)
    made = {}
    for shot in list(window.w.photos):
        window.show(shot)
        made[shot.path.name] = dict(shown=shot.photo is not None, edited=bool(getattr(shot, 'edited', None)), exposure=shot.grade.exposure,
                                    lens=shot.raw.lens_correction, match=shot.match is not None)
    if edit:
        window.show(next(shot for shot in window.w.photos if shot.path.name == edit))
        window.w._change_photo('x', grade=replace(window.w.current.grade, exposure=.7))
        window.w._sync()
        window.idle()
    window.close()
    after = stored(root)
    if empty:
        after = {name: value for name, value in after.items() if name.startswith('file ')}
    changed = sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))
    with sqlite3.connect(root / 'data' / CATALOG) as db:
        whole = db.execute('PRAGMA integrity_check').fetchone()[0]
    print(Path(tree).name, 'with an empty catalog' if empty else 'with the catalog', '| catalog', whole, f'| of {len(before)} rows and files not as before:', changed or 'nothing')
    for name, value in made.items():
        print('  ', name, value)
    for text in dict.fromkeys(window.said):
        print('   said:', text[:300].replace('\n', ' '))


if __name__ == '__main__':
    if sys.argv[1] == 'write':
        write(*sys.argv[2:6])
    else:
        opened(*sys.argv[2:4], empty='--empty' in sys.argv, edit=sys.argv[sys.argv.index('--edit') + 1] if '--edit' in sys.argv else '')
    os._exit(0)
