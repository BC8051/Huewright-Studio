"""How even the faces of a set come out when settings are pasted onto it with 依每張的臉微調 (tone_relay/even_faces.py).

    python benchmarks/even_faces32/measure.py made              the sets made from the portrait that comes with the program
    python benchmarks/even_faces32/measure.py FOLDER [NAME]     your own photos of one scene; NAME: the photo to copy from

Nothing is written to the photos or beside them. Photos of people do not belong in the repository. "Lightness" is OKLab's,
0 to 1, of the skin of the main face as the preview shows it; .01 cannot be seen between two photos, .05 can. The numbers of
docs/studio/EVEN-FACES-3.2.md were made with `made`.
"""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from tone_relay import even_faces                               # noqa: E402
from tone_relay.color import Color                              # noqa: E402
from tone_relay.edit_state import EditSettings                  # noqa: E402
from tone_relay.imaging import PHOTO_EXTS                       # noqa: E402
from dataclasses import replace                                 # noqa: E402

LOOK = EditSettings(grade=Color(exposure=.2, contrast=.15, warmth=.1, tint=.02, saturation=.05))


def measured(title, source, others, settings=LOOK):
    print(f'\n{title}: settings of {source.name} on {len(others)} photos')
    began = perf_counter()
    reading, outcomes = even_faces.even((source, settings, None), [(path, settings, None) for path in others])
    spent = perf_counter() - began
    if reading.why:
        print('  the source has no face that can be used:', reading.why)
        return
    before, after = [reading.skin], [reading.skin]
    print(f'  {"":14}{"lightness":>18}{"exposure":>10}{"warmth":>8}{"tint":>6}{"Kelvin":>8}')
    for path, outcome in zip(others, outcomes):
        grade = outcome.grade or settings.grade
        print(f'  {path.name:14}', end='')
        if outcome.before is None:
            print(f'  {outcome.state} ({outcome.why}{outcome.error})')
            continue
        was = even_faces.read(path, settings)[0].skin
        given = replace(settings, grade=grade)
        if outcome.kelvin is not None:
            given = replace(given, raw=replace(given.raw, wb_kelvin=outcome.kelvin))
        now = even_faces.read(path, given)[0].skin
        print(f'{was[0]:9.3f}{now[0]:9.3f}{grade.exposure - settings.grade.exposure:+10.2f}'
              f'{(grade.warmth - settings.grade.warmth) * 100:+8.0f}{(grade.tint - settings.grade.tint) * 100:+6.0f}'
              f'{outcome.kelvin if outcome.kelvin is not None else "":>8}  {outcome.state} {outcome.why}')
        if outcome.state == even_faces.DONE:
            before.append(was)
            after.append(now)
    before, after = np.array(before), np.array(after)
    print(f'  {len(before)} corrected in brightness and colour (with the source): largest difference between two faces, '
          f'before -> after')
    for index, name in enumerate(('lightness', 'red - green', 'yellow - blue')):
        print(f'    {name:14}{np.ptp(before[:, index]):7.3f} -> {np.ptp(after[:, index]):.3f}')
    print(f'  {spent / (len(others) + 1):.2f} s a photo')


def made(folder):
    import face_set32 as sets
    scene = sets.person()
    files = [sets.save(folder / f'{name}.jpg', sets.taken(sets.framed(scene, window, mirrored=mirrored), stops, light))
             for name, window, mirrored, stops, light in sets.SET]
    measured('JPEG, exposures and light', files[0], files[1:])
    measured('JPEG, exposures only', files[0], [
        sets.save(folder / f'ev{stops:+}.jpg', sets.taken(sets.framed(scene, (.1, 0., .9, .8)), stops))
        for stops in (-1.4, -1., -.5, .3, .6)])
    measured('JPEG, light only', files[0], [
        sets.save(folder / f'{light}K.jpg', sets.taken(sets.framed(scene, (.1, 0., .9, .8)), 0., light))
        for light in (4200, 4800, 6200, 7500)])
    raws = [sets.raw(folder / 'raw.dng', sets.framed(scene))]
    for name, stops, light, stated in (('raw_dark', -1., 5500, (1., 1.)), ('raw_awb1', .4, 5500, (1.12, .90)),
                                       ('raw_awb2', -.5, 5500, (.93, 1.09)), ('raw_warm', -.3, 4600, (1., 1.))):
        raws.append(sets.raw(folder / f'{name}.dng', sets.taken(sets.framed(scene, (.05, 0., .95, .9)), stops, light), stated))
    measured('RAW, as shot', raws[0], raws[1:])
    others = [sets.save(folder / f'{name}.jpg', sets.taken(sets.framed(sets.painted(scene, colour), (.1, 0., .9, .8)), -.4))
              for name, colour in (('white', (.93, .91, .90)), ('blue', (.35, .50, .85)), ('green', (.40, .65, .35)),
                                   ('red', (.75, .20, .18)))]
    others.append(sets.save(folder / 'nobody.jpg', sets.framed(scene, (0., .45, 1., 1.))))
    others.append(sets.save(folder / 'too_dark.jpg', sets.taken(sets.framed(scene), -2.8)))
    measured('Painted faces (taken .4 stops darker), nobody, too dark', files[0], others)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    if sys.argv[1] == 'made':
        with TemporaryDirectory() as folder:
            made(Path(folder))
        return
    paths = sorted(path for path in Path(sys.argv[1]).iterdir() if path.suffix.lower() in PHOTO_EXTS)
    source = next((path for path in paths if path.name == sys.argv[2]), None) if len(sys.argv) > 2 else paths[0]
    measured(sys.argv[1], source, [path for path in paths if path != source])


if __name__ == '__main__':
    main()
