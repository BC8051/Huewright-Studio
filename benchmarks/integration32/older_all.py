"""The catalog and the .xmp files of the whole of 3.2, opened by an earlier version and then again by this one.

    python older_all.py write <this tree> <folder> <raw folder> <X-T5.RAF>       what every room added, stored by the window itself
    python older_all.py open <earlier tree> <folder> [--empty] [--edit <photo>]  as benchmarks/edited32/older.py: what is changed there
    python older_all.py again <this tree> <folder>                               this version opens what the earlier one left

benchmarks/edited32/older.py has the lens corrections and the develop of room 1 alone; here they stand beside virtual copies, snapshots, an album,
rules for photos opened for the first time (room 2), single persons, eye make-up, another sky and scene effects (room 3)."""
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1] / 'edited32'))
from older import CATALOG, Window, opened, stored, use        # noqa: E402

PLACE = .5, .3


def said_of(window):
    """{photo or copy: what this version has of it}"""
    from tone_relay.edit_state import EditSettings, feature_levels
    w, found = window.w, {}
    for shot in w.photo_index.values():
        w._read_external_settings(shot)
        state = EditSettings.from_edit(shot)
        found[shot.title] = dict(exposure=round(shot.grade.exposure, 3), lens=(shot.raw.lens_correction, shot.lens_kept),
                                 features=feature_levels(state), snapshots=[one.name for one in w.catalog.snapshots(shot.path)])
    return dict(albums=[(album.name, sorted(f'{place.path.name} {place.path.parent.name}' if '<copy' in str(place.path) else place.path.name
                                            for place in w.catalog.album_photos(album.id)[0])) for album in w.catalog.albums()],
                rules=[rule.name for _, rule in w.catalog.rules()], photos=dict(sorted(found.items())))


def write(tree, folder, raws, raf):
    use(tree)
    import cv2
    from test_match_region33 import PERSON
    from test_sky32 import new_sky
    from tone_relay import scene_effects, sky_store
    from tone_relay.color import Color
    from tone_relay.edit_state import file_signature
    from tone_relay.open_rules import Rule
    from tone_relay.retouch import Retouch
    root, raws = Path(folder).resolve(), Path(raws)
    photos = root / 'photos'
    photos.mkdir(parents=True)
    (root / 'data').mkdir()
    for name in ('R6III-CRAW.CR3', 'OM-3.ORF', 'Z50II-lossless.NEF'):
        shutil.copyfile(raws / name, photos / name)
    shutil.copyfile(raf, photos / 'X-T5.RAF')
    for name in ('person', 'sky', 'plain'):
        shutil.copyfile(PERSON, photos / f'{name}.jpg')
        with open(photos / f'{name}.jpg', 'ab') as file:
            file.write(name.encode())
    cv2.imwrite(str(root / 'sky.png'), new_sky()[..., ::-1])
    window = Window(root)
    w = window.w
    w.settings.setValue('copies/told', True)
    w.catalog.save_rules([(None, Rule('ISO', kind='raw', denoise=20))])
    window.folder(photos)
    window.pump(1)

    def change(name, **values):
        shot = window.show(next(shot for shot in w.photos if shot.title == name))
        w._change_photo('x', **{key: value(shot) if callable(value) else value for key, value in values.items()})
        w._sync()
        window.idle()
        window.pump(.3)
        return shot

    def snapshot(shot, name):
        from tone_relay.edit_state import EditSettings
        w._save_catalog()
        window.idle()
        w.catalog.add_snapshot(shot.path, shot.signature, name, EditSettings.from_edit(shot))
    for name in ('R6III-CRAW.CR3', 'OM-3.ORF'):
        shot = change(name, grade=Color(exposure=.3))
        snapshot(shot, 'first')
        before = len(w.photos)
        w._make_copies()
        window.wait(lambda: len(w.photos) == before + 1 and not w.jobs)
        copy = next(one for one in w.photos if one.file == shot.path and one is not shot)
        change(copy.title, grade=Color(exposure=-.4))
        snapshot(copy, 'of the copy')
    portrait = replace(Retouch(smooth=.2), people=((PLACE, (('smooth', .7),)),), eye_shadow=.6, iris_tint=.5, face_form=.4)
    change('person.jpg', portrait=portrait, grade=Color(exposure=.1))
    change('sky.jpg', optics=lambda shot: replace(shot.optics, sky=replace(sky_store.add(root / 'sky.png').edit(), gaps=((.2, .1),)),
                                                  scene_effects=replace(scene_effects.start('petals'), amount=.5)))
    window.show(next(shot for shot in w.photos if shot.title == 'X-T5.RAF'))
    album = w.catalog.add_album('Best')
    chosen = [shot.path for shot in w.photos if 'CR3' in shot.path.name or shot.path.name == 'plain.jpg']
    w.catalog.put_in_album(album.id, [(path, w.photo_index[path].signature) for path in chosen])
    window.close()
    window.said.clear()
    (root / 'said.json').write_text(json.dumps(said_of(window), indent=1, ensure_ascii=False))
    print((root / 'said.json').read_text())
    print(len(stored(root)), 'rows and files; xmp:', *sorted(file.name for file in photos.glob('*.xmp')))


def again(tree, folder):
    use(tree)
    root = Path(folder).resolve()
    before = json.loads((root / 'said.json').read_text())
    window = Window(root)
    window.folder_of = root / 'photos'
    window.w.browse_folder(root / 'photos')
    window.wait(lambda: len(window.w.photos) >= 7 and window.w.gallery_open)
    window.idle()
    window.pump(2)
    now = json.loads(json.dumps(said_of(window)))
    differ = [(name, before['photos'].get(name), now['photos'].get(name)) for name in sorted(before['photos'].keys() | now['photos'].keys())
              if before['photos'].get(name) != now['photos'].get(name)]
    print('albums', now['albums'] == before['albums'], '| rules', now['rules'] == before['rules'], '| photos that differ:', differ or 'none')
    for text in dict.fromkeys(window.said):
        print('   said:', text[:200].replace('\n', ' '))
    with sqlite3.connect(root / 'data' / CATALOG) as db:
        print('catalog', db.execute('PRAGMA integrity_check').fetchone()[0])


if __name__ == '__main__':
    if sys.argv[1] == 'write':
        write(*sys.argv[2:6])
    elif sys.argv[1] == 'again':
        again(*sys.argv[2:4])
    else:
        opened(*sys.argv[2:4], empty='--empty' in sys.argv, edit=sys.argv[sys.argv.index('--edit') + 1] if '--edit' in sys.argv else '')
    sys.stdout.flush()
    os._exit(0)
