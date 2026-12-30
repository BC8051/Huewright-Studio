"""Do photos retouched with an earlier version keep every pixel?

    python former_pixels.py write <tree> <out.json> <photo...>     once with PYTHONPATH=<3.0.1>, once with this tree
    python former_pixels.py compare <a.json> <b.json>

Each tree reads the same stored records (made by hand below as 3.0.1 wrote them, without `method`) through its own
`decode_state` and renders each photo with them: preview frame, full frame with the preview's analysis (100 % view and
export), and turned by 90 degrees. The digests of the 16-bit results must be equal. Photos are only read.
`write2` in place of `write`: the same records as 3.1.0 wrote them, with `method` 2 and 眼白血絲 (for 3.1.0 and later).
"""
from hashlib import sha256
import json
from pathlib import Path
import sys
import zlib

RECORDS = {
    'natural': {'smooth': .32, 'redness': .45, 'acne': .63, 'redeye': .8, 'shine': .21, 'eye_light': .25, 'eye_white': .22},
    'stray 50': {'flyaway': .5},
    'stray 100': {'flyaway': 1., 'hair_search': .6, 'hair_protect': .4, 'hair_blend': .3, 'hair_grain': .3},
    'dodge burn': {'local_dodge': 1., 'local_burn': 1.},
    'all': {'smooth': 1., 'redness': 1., 'acne': 1., 'redeye': 1., 'shine': 1., 'eye_light': 1., 'eye_white': 1.,
            'backdrop': 1., 'cool_skin': 1., 'flyaway': .7, 'skin_even': 1., 'skin_relief': .5, 'hand_soft': 1.,
            'teeth_white': 1., 'eye_detail': 1., 'lips': 1., 'blush': 1., 'eye_makeup': 1., 'hair_light': 1.,
            'under_eye_tone': 1., 'under_eye_relief': 1., 'local_dodge': .5, 'local_burn': .5, 'cloth_even': .5},
    'healed by hand': {},
}
HAND = [{'kind': 'heal', 'points': [[.45, .4], [.47, .42]], 'radius': .012, 'strength': .9, 'source': None},
        {'kind': 'hair_keep', 'points': [[.5, .2]], 'radius': .03, 'strength': 1., 'source': None}]


SECOND = {'method': 2, 'eye_veins': .8}


def record(name, more=()):
    settings = {'portrait': {**RECORDS[name], **dict(more)}, 'strokes': HAND if name == 'healed by hand' else []}
    return zlib.compress(json.dumps({'version': 1, 'settings': settings}).encode())


def digest(image):
    return sha256(str(image.dtype).encode() + str(image.shape).encode() + image.tobytes()).hexdigest()


def write(tree, target, photos, more=()):
    sys.path.insert(0, str(Path(tree).resolve()))
    import cv2
    import numpy as np
    import tone_relay
    from tone_relay.edit_state import decode_state
    from tone_relay.imaging import load_photo, resize_photo
    from tone_relay.retouch import analyze, render_retouch
    assert Path(tone_relay.__file__).resolve().is_relative_to(Path(tree).resolve()), tone_relay.__file__
    target, done = Path(target), {}
    if target.is_file():
        done = json.loads(target.read_text())
    for path in photos:
        key = '/'.join(Path(path).parts[-2:])
        if key in done:
            continue
        full = load_photo(path).image
        if max(full.shape[:2]) < 3000:              # a full frame larger than the preview, as a camera's file has
            full = cv2.resize(full, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        small = resize_photo(full, 1560)
        analysis = analyze(small)
        turned = np.ascontiguousarray(np.rot90(small))
        turned_analysis = analyze(turned)
        found = {}
        for name in RECORDS:
            state = decode_state(record(name, more))
            for view, image, by in (('preview', small, analysis), ('drag', resize_photo(small, 520), analysis),
                                    ('full', full, analysis), ('turned', turned, turned_analysis)):
                if view in ('full', 'turned') and name not in ('natural', 'stray 50', 'all'):
                    continue
                # (LaMa is the same file in both trees; without it hundreds of renders take minutes, not hours.)
                neural = name == 'stray 100' and view == 'preview'
                out = render_retouch(image, state.portrait, state.strokes, by, detect_pose=False, fast=not neural)
                found[f'{name} | {view}'] = digest(out), bool(np.array_equal(out, image))
        done[key] = found
        target.write_text(json.dumps(done, indent=1))
        print(key, len(found), 'unchanged from the photo:', sum(same for _, same in found.values()), flush=True)


def compare(first, second):
    a, b = (json.loads(Path(path).read_text()) for path in (first, second))
    names = [(photo, view) for photo in a if photo in b for view in a[photo]]
    other = [(photo, view) for photo, view in names if a[photo][view] != b[photo][view]]
    active = sum(not a[photo][view][1] for photo, view in names)
    print(f'{len(names)} renders of {len({photo for photo, _ in names})} photos, {active} of them differ from their photo; '
          f'{len(other)} differ between the versions')
    for item in other[:40]:
        print('  ', *item)
    return 1 if other or not names else 0


if __name__ == '__main__':
    if sys.argv[1] == 'write':
        write(sys.argv[2], sys.argv[3], sys.argv[4:])
    elif sys.argv[1] == 'write2':
        write(sys.argv[2], sys.argv[3], sys.argv[4:], SECOND)
    else:
        sys.exit(compare(*sys.argv[2:4]))
