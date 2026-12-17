"""Repeat / non-destructive matrix for the same-scene precise match, run on product APIs only.

    PYTHONPATH=. python benchmarks/same_scene_repeat_matrix.py FIXTURES OUT.json

FIXTURES holds the digest-pinned files of ``scripts/fetch_raw_qa.py`` (X-T5.RAF,
a7RV-lossless-large.ARW, 70D-full.CR2, 000000000872.jpg). ``tone_relay/assets`` must hold the
pinned demo_source.jpg / demo_reference.jpg (SOURCE_ASSETS.json). Mirrors the P2 research matrix
(research/color_match_p2/repeat_matrix.py) on the integrated code path.
"""
from argparse import ArgumentParser
import hashlib
import io
import json
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import cv2
import numpy as np
from PIL import Image

from tone_relay import same_scene as S
from tone_relay.batch import BatchPhoto, BatchReference, SameSceneBatch, process_batch
from tone_relay.color import Color, Match, apply_cube, as_float, build_cube, fit_match
from tone_relay.edit_state import EditSettings, decode_state, encode_state
from tone_relay.film_negative import Negative
from tone_relay.imaging import Optics, load_photo
from tone_relay.raw_engine import LEGACY
from tone_relay.retouch import Retouch

ASSETS = Path(__file__).resolve().parents[1] / 'tone_relay' / 'assets'
PREVIEW = 1560
RAWS = ('X-T5.RAF', 'a7RV-lossless-large.ARW', '70D-full.CR2')


def sha(data):
    return hashlib.sha256(np.ascontiguousarray(data).tobytes()).hexdigest()


def file_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def regrade(image):
    """A known creative grade (lifted shadows, warm highlights, cooler shadows)."""
    x = as_float(image)
    x = np.clip(x ** .9 * [1.05, .99, .9] + [0, .012, .035], 0, 1)
    return np.rint(x * 65535).astype(np.uint16)


def jpeg(image, quality=92):
    buffer = io.BytesIO()
    Image.fromarray((as_float(image) * 255 + .5).astype(np.uint8)).save(buffer, 'JPEG', quality=quality)
    buffer.seek(0)
    return np.asarray(Image.open(buffer)).astype(np.uint16) * 257


def render(source, match):
    return np.rint(apply_cube(as_float(source), build_cube(match, 1, 1, 0)) * 65535).astype(np.uint16) \
        if match is not None else source


def analyse(source, refs):
    route = S.analyse(source, refs)
    return route, S.make_match(route)


def case_repeat(source, ref):
    hashes = []
    for _ in range(3):
        route, match = analyse(source, [ref])
        hashes.append(sha(render(source, match)))
    return dict(status=route.status, identical=len(set(hashes)) == 1, render_sha=hashes[0])


def case_switch(source, a, b):
    first = sha(render(source, analyse(source, [a])[1]))
    middle = sha(render(source, analyse(source, [b])[1]))
    last = sha(render(source, analyse(source, [a])[1]))
    return dict(a_b_a_equal=first == last, b_differs=middle != first)


def case_refit_on_output(source, ref):
    """New route re-analysing its own output converges; the old practice (fit the distribution
    of the previous output again) is shown for contrast."""
    route, match = analyse(source, [ref])
    out = render(source, match)
    again = S.analyse(out, [ref]).status
    old, drift = source, []
    for _ in range(4):
        fitted = fit_match(old, ref, 'distribution')
        new = np.rint(apply_cube(as_float(old), build_cube(fitted, .65, .85, .4)) * 65535).astype(np.uint16)
        drift.append(round(float(np.abs(as_float(new) - as_float(old)).mean()), 5))   # change per round
        old = new
    ramp = np.linspace(0, 1, 256, dtype=np.float32)[:, None].repeat(3, 1)
    neutral = apply_cube(ramp, build_cube(match, 1, 1, 0)).mean(1)
    return dict(reanalysed_output=again, neutral_monotone=bool((np.diff(neutral) > -1e-4).all()),
                old_distribution_refit_change_per_round=drift)


def case_recipe_new_process(source, ref, folder):
    route, match = analyse(source, [ref])
    record = S.record(route, source, S.decode_digest(LEGACY, Negative()), '0' * 64)
    state = EditSettings(match=match, tone=100, chroma=100, skin=0, match_p1=record)
    blob = Path(folder) / 'state.bin'
    blob.write_bytes(encode_state(state))
    src = Path(folder) / 'source.npy'
    np.save(src, source)
    code = ('import sys,hashlib,numpy as np;from tone_relay.edit_state import decode_state;'
            'from tone_relay.color import apply_cube,as_float,build_cube;'
            's=decode_state(open(sys.argv[1],"rb").read());x=np.load(sys.argv[2]);'
            'o=np.rint(apply_cube(as_float(x),build_cube(s.match,s.tone/100,s.chroma/100,s.skin/100))*65535).astype(np.uint16);'
            'print(hashlib.sha256(np.ascontiguousarray(o).tobytes()).hexdigest(), s.match_p1["status"])')
    out = subprocess.run([sys.executable, '-c', code, str(blob), str(src)], capture_output=True, text=True,
                         check=True).stdout.split()
    return dict(replay_equal=out[0] == sha(render(source, match)), status=out[1])


def case_batch(folder, items, ref):
    root = Path(folder)
    paths = []
    for name, image in items:
        path = root / f'{name}.png'
        Image.fromarray((as_float(image) * 255 + .5).astype(np.uint8)).save(path)
        paths.append(path)
    before = {p.name: file_sha(p) for p in paths}
    entries = [BatchPhoto(p, None, Color(), Optics(), Retouch(), (), None, None, .65, .85, .4) for p in paths]
    reference = BatchReference(ref, 'scene', entries[0], .65, .85, .4, SameSceneBatch(images=(ref,)))
    runs = []
    for order in (entries, entries, entries[::-1]):
        results = process_batch(tuple(order), reference)
        runs.append({r.photo.source.name: (r.match_p1['status'], None if r.fit is None else
                                           sha(build_cube(r.fit, *(r.strength or (.65, .85, .4)))))
                     for r in results})
    after = {p.name: file_sha(p) for p in paths}
    return dict(statuses=runs[0], repeat_equal=runs[0] == runs[1], reverse_equal=runs[0] == runs[2],
                originals_unchanged=before == after)


def case_raw_jpeg(path):
    t = time.perf_counter()
    raw = load_photo(path, PREVIEW, raw_options=LEGACY).image
    decode = time.perf_counter() - t
    plain = jpeg(raw)
    h, w = raw.shape[:2]
    graded_crop = jpeg(regrade(raw[h // 20:-h // 25, w // 30:-w // 20]))
    out = dict(decode_s=round(decode, 2), size=list(raw.shape[:2]))
    for name, (src, ref) in {'raw_vs_ungraded_jpeg': (raw, plain), 'raw_vs_graded_crop_jpeg': (raw, graded_crop),
                             'jpeg_original_raw_reference': (plain, raw)}.items():
        t = time.perf_counter()
        route = S.analyse(src, [ref])
        e = route.references[0]
        out[name] = dict(status=route.status, ecc=e.get('ecc'), noise=e.get('noise'),
                         residual=e.get('paired_residual'), seconds=round(time.perf_counter() - t, 2))
        if route.cube is not None:
            target = regrade(src)[h // 20:-h // 25, w // 30:-w // 20]
            got = render(src, S.make_match(route))[h // 20:-h // 25, w // 30:-w // 20]
            out[name]['mean_abs_vs_known_grade'] = round(float(np.abs(as_float(got) - as_float(target)).mean()), 5)
            out[name]['mean_abs_no_edit'] = round(float(np.abs(as_float(src[h // 20:-h // 25, w // 30:-w // 20])
                                                              - as_float(target)).mean()), 5)
    return out


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('fixtures', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = dict(route_version=S.ROUTE_VERSION, python=platform.python_version(), machine=platform.machine(),
                  system=platform.system(), cases={})
    demo_src = load_photo(ASSETS / 'demo_source.jpg', PREVIEW).image
    demo_ref = load_photo(ASSETS / 'demo_reference.jpg', PREVIEW).image
    coco = load_photo(args.fixtures / '000000000872.jpg', PREVIEW).image
    coco_graded = jpeg(regrade(coco)[12:-10, 15:-9])
    other = jpeg(regrade(np.ascontiguousarray(coco[::-1, ::-1])))
    c = result['cases']
    c['demo_real_regrade_route'] = case_repeat(demo_src, demo_ref)
    c['coco_same_reference_3x'] = case_repeat(coco, coco_graded)
    c['coco_identity_3x'] = case_repeat(coco, coco)
    c['coco_A_B_A'] = case_switch(coco, coco_graded, jpeg(regrade(regrade(coco))))
    c['coco_refit_on_output'] = case_refit_on_output(coco, coco_graded)
    with TemporaryDirectory() as folder:
        c['coco_recipe_new_process'] = case_recipe_new_process(coco, coco_graded, folder)
    with TemporaryDirectory() as folder:
        c['batch_twice_and_reverse'] = case_batch(folder, (('same', coco), ('graded', coco_graded),
                                                           ('other', other)), coco_graded)
    for name in RAWS:
        c[f'raw_jpeg_{name}'] = case_raw_jpeg(args.fixtures / name)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=1, ensure_ascii=False) + '\n')
    print(json.dumps(result, indent=1, ensure_ascii=False))


if __name__ == '__main__':
    main()
