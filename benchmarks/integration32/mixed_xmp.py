"""A folder with its .xmp files goes to a computer with an earlier version, is edited there, and comes back to the catalog with copies, snapshots, an album and rules.

    python benchmarks/integration32/mixed_xmp.py <this tree> <tree of v3.1.0> <empty folder>

What is on the photo and beside it afterwards, for a photo with the new settings that was edited there, one that was only rated, one that was edited here
meanwhile, and one nobody touched; for a camera RAW (`tr:State`) and for other photos (`tr:Edits`)."""
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1] / 'edited32'))
from older import Window, use                       # noqa: E402

NAMES = 'edited.tif', 'rated.tif', 'both.tif', 'left.tif', 'raw.ARW', 'plain.tif'


def shots(window):
    from tone_relay.photo_copies import number_of
    return {(shot.path.name if number_of is None else shot.title): shot for shot in window.w.photos}


def change(window, name, mark=None, **values):
    from tone_relay.edit_state import CatalogMark
    w = window.w
    shot = window.show(next(one for one in w.photos if getattr(one, 'title', one.path.name) == name))
    if values:
        w._change_photo('x', **{key: value(shot) for key, value in values.items()})
    if mark is not None:
        change_ = sys.modules['tone_relay.desktop'].PhotoChange.apply(shot, catalog_mark=CatalogMark(mark))
        w._record_edit('評分', [change_])
        w._marks_changed([shot])
    w._sync()
    window.idle()
    window.pump(.3)
    return shot


def exposure(value):
    return dict(grade=lambda shot: replace(shot.grade, exposure=value))


def said(window):
    w = window.w
    found = {}
    for shot in w.photos:
        w._read_external_settings(shot)
        snapshots = [one.name for one in w.catalog.snapshots(shot.path)] if hasattr(w.catalog, 'snapshots') else None
        found[getattr(shot, 'title', shot.path.name)] = dict(exposure=round(shot.grade.exposure, 2), rating=shot.catalog_mark.rating, eye=round(getattr(shot.portrait, 'eye_shadow', -1.), 2),
                                                             vignetting=getattr(shot.raw, 'vignetting', None), snapshots=snapshots)
    return found


def first(tree, root):
    use(tree)
    import numpy as np
    import tifffile
    from synthetic_raw301 import jpeg_of, mosaic, scene, write_raw
    from tone_relay.edit_state import EditSettings
    from tone_relay.open_rules import Rule
    root = Path(root).resolve()
    (root / 'photos').mkdir(parents=True)
    (root / 'data').mkdir()
    for number, name in enumerate(NAMES):
        if name.endswith('.tif'):
            tifffile.imwrite(root / 'photos' / name, np.random.default_rng(number).integers(9000, 40000, (120, 180, 3), np.uint16), photometric='rgb')
    picture = scene(300, 200)
    write_raw(root / 'photos' / 'raw.ARW', sensor=mosaic(picture), jpeg=jpeg_of(picture))
    window = Window(root)
    w = window.w
    w.settings.setValue('copies/told', True)
    w.catalog.save_rules([(None, Rule('r', denoise=20))])
    window.folder(root / 'photos')
    album = w.catalog.add_album('A')
    for name in NAMES[:5]:
        shot = change(window, name, **exposure(.2), portrait=lambda shot: replace(shot.portrait, eye_shadow=.4), raw=lambda shot: replace(shot.raw, vignetting=30.))
        w._save_catalog()
        window.idle()
        w.catalog.add_snapshot(shot.path, shot.signature, f'of {name}', EditSettings.from_edit(shot))
        w.catalog.put_in_album(album.id, [(shot.path, shot.signature)])
        before = len(w.photos)
        w._make_copies()
        window.wait(lambda: len(w.photos) == before + 1 and not w.jobs)
        change(window, next(one.title for one in w.photos if one.file == shot.path and one is not shot), **exposure(-.6))
    window.close()
    print('stored:', json.dumps(said(window), ensure_ascii=False))


def elsewhere(tree, root):
    use(tree)
    root = Path(root).resolve()
    window = Window(root)
    window.folder(root / 'photos')
    change(window, 'edited.tif', **exposure(.9))
    change(window, 'both.tif', **exposure(.8))
    change(window, 'raw.ARW', **exposure(.7))
    change(window, 'rated.tif', mark=5)
    window.close()
    print('there, said:', [text[:90] for text in dict.fromkeys(window.said)])
    print('there:', json.dumps(said(window), ensure_ascii=False))


def meanwhile(tree, root):
    use(tree)
    window = Window(Path(root).resolve())
    window.w.browse_folder(Path(root).resolve() / 'photos')
    window.wait(lambda: len(window.w.photos) == len(NAMES) + 5)
    change(window, 'both.tif', **exposure(-.3))
    window.close()


def back(tree, root):
    use(tree)
    window = Window(Path(root).resolve())
    asked = []
    window.w._ask_sidecar = lambda shot: asked.append(shot.path.name)
    window.w.browse_folder(Path(root).resolve() / 'photos')
    window.wait(lambda: len(window.w.photos) == len(NAMES) + 5)
    window.idle()
    window.pump(2)
    for shot in list(window.w.photos):
        window.show(shot)
    album = window.w.catalog.albums()[0]
    print('back:', json.dumps(said(window), ensure_ascii=False))
    print('asked which edits count:', asked, '| said:', [text[:110] for text in dict.fromkeys(window.said)])
    print('album:', [place.path.name for place in window.w.catalog.album_photos(album.id)[0]])
    history = window.w.xmp_history if hasattr(window.w, 'xmp_history') else None
    print('kept versions of the files:', None if history is None else {file.name: len(history.versions(file)) for file in sorted((Path(root) / 'photos').glob('*.xmp'))})
    window.close()


def main(tree, old, folder):
    root, other = Path(folder).resolve() / 'here', Path(folder).resolve() / 'there'

    def run(step, where, which):
        done = subprocess.run([sys.executable, __file__, step, which, where], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[-3000:]
        print(done.stdout, end='', flush=True)
    run('first', root, tree)
    (other / 'data').mkdir(parents=True)
    shutil.copytree(root / 'photos', other / 'photos')
    run('elsewhere', other, old)
    run('meanwhile', root, tree)
    for file in (other / 'photos').glob('*.xmp'):
        shutil.copyfile(file, root / 'photos' / file.name)
        os.utime(root / 'photos' / file.name)
    run('back', root, tree)


if __name__ == '__main__':
    if sys.argv[1] in ('first', 'elsewhere', 'meanwhile', 'back'):
        globals()[sys.argv[1]](sys.argv[2], sys.argv[3])
        sys.stdout.flush()
        os._exit(0)
    main(*sys.argv[1:4])
