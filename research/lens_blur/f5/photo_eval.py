"""F5 real photographs (development set only). Replays F4 R1/F3 and adds F5.

Inputs are rebuilt from the frozen sources and must match the F4 input
digests. R1 and F3 outputs are compared with the F4 records; any drift is
recorded, never hidden. No pixel truth exists for these photos: report
changes and write images for visual and blind review.
"""
import argparse
from dataclasses import replace
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
import tifffile

from tone_relay.ai_masks import subject_probability
from tone_relay.depth import depth_map
from tone_relay.exports import SRGB_PROFILE
from tone_relay.imaging import load_photo
from tone_relay.lens_analysis import LensMaps, prepare_lab
from tone_relay.lens_blur import LensBlur
from tone_relay.lens_multilayer import render_auto
from tone_relay.model_store import BIREFNET, DEPTH_FP32, MODNET, SUBJECT, configure_store, store
from tone_relay.portrait_matte import portrait_alpha
from ..baseline import digest
from ..photos import approved, checked

DOC = Path(__file__).resolve().parents[1] / 'continuation'


def write_tiff(path, pixels):
    tifffile.imwrite(path, pixels, photometric='rgb', metadata=None, compression='deflate',
                     predictor=2, iccprofile=SRGB_PROFILE.tobytes())
    with tifffile.TiffFile(path) as f:
        if digest(f.asarray()) != digest(pixels) or f.pages[0].tags[34675].value != SRGB_PROFILE.tobytes():
            raise ValueError('TIFF readback mismatch')


def run(models, sources, output, only=None):
    output.mkdir(parents=True, exist_ok=False)
    cv2.setNumThreads(1)
    configure_store(models)
    m = store()
    sel = {k: (k, m.location(k) / k.files[0].name) for k in (SUBJECT, BIREFNET)}
    matte = m.location(MODNET) / MODNET.files[0].name
    files = {name: (f, sha) for name, f, sha, *_ in approved()}
    for v in json.loads((DOC / 'additional.json').read_text()):
        files[v['scene']] = v['file'], v['sha256']
    person = {v['scene']: v['portrait_alpha'] for v in json.loads((DOC.parent / 'photos.json').read_text())}
    for v in json.loads((DOC / 'additional.json').read_text()):
        person.setdefault(v['scene'], v['person'])
    rows = []
    for rec in json.loads((DOC / 'followup/studio-photos.json').read_text()):
        name = rec['scene']
        file, sha = files[name]
        if only and name not in only:
            continue
        if not (sources / file).exists():
            rows.append(dict(scene=name, size=rec['size'], status='source unavailable'))
            print(name, 'source unavailable', flush=True)
            continue
        checked(sources / file, sha)
        im = load_photo(sources / file, max(rec['size'])).image
        tag = f'{name}-{max(rec["size"])}'
        row = dict(scene=name, size=rec['size'], input=digest(im), input_match=digest(im) == rec['input'],
                   focus=rec['focus'], versions={})
        t = perf_counter()
        depth = depth_map(im, gpu=False, model=DEPTH_FP32)[0]
        sal = subject_probability(im, gpu=False, strict=True, selection=sel[SUBJECT])[0]
        fine = subject_probability(im, gpu=False, strict=True, selection=sel[BIREFNET])[0]
        alpha = portrait_alpha(im, weight=matte)[0]
        row['analysis_ms'] = round((perf_counter() - t) * 1000, 1)
        lo, hi = rec['focus']
        s = LensBlur(enabled=True, mode='manual', low=lo, high=hi, amount=.65, boost=0.,
                     depth_model=DEPTH_FP32.version, subject_model=SUBJECT.version,
                     alpha_model=MODNET.version if person[name] else '')
        versions = [('r1', s, sal), ('f3', replace(s, renderer=2), sal)]
        if 'fine' in rec['versions']:
            versions.append(('f3_fine', replace(s, renderer=2, subject_model=BIREFNET.version), fine))
        folder = output / tag
        folder.mkdir()
        write_tiff(folder / 'input.tif', im)
        for key, settings, seg in versions:
            t = perf_counter()
            maps = prepare_lab(im, LensMaps(depth, seg, alpha if person[name] else None, (), ()), settings)
            out = maps.render(im, settings)
            ms = (perf_counter() - t) * 1000
            prior = rec['versions'].get({'f3': 'studio', 'f3_fine': 'fine'}.get(key, key), {})
            row['versions'][key] = dict(output=digest(out), f4_match=digest(out) == prior.get('output'),
                                        ms=round(ms, 1), changed_vs_input=float(abs(out.astype('i') - im).mean()))
            write_tiff(folder / f'{key}.tif', out)
            print(tag, key, row['versions'][key]['f4_match'], round(ms), flush=True)
        # F5: layered automatic path. Uses the portrait matte for people only.
        t = perf_counter()
        s5 = replace(s, renderer=2)
        if person[name]:
            out, info = render_auto(im, depth, alpha, sal, s5)
        else:
            out, info = render_auto(im, depth, np.zeros_like(alpha), sal, s5)
        ms = (perf_counter() - t) * 1000
        row['versions']['f5'] = dict(output=digest(out), ms=round(ms, 1), info={k: (list(v) if isinstance(v, tuple) else v)
                                                                               for k, v in info.items()},
                                     changed_vs_input=float(abs(out.astype('i') - im).mean()),
                                     vs_f3=float(abs(out.astype('i') - tifffile.imread(folder / 'f3.tif')).mean()))
        write_tiff(folder / 'f5.tif', out)
        print(tag, 'f5', round(ms), info, flush=True)
        np.savez_compressed(folder / 'analysis.npz', fp32=depth, subject=sal, birefnet=fine, modnet=alpha)
        rows.append(row)
    (output / 'photos.json').write_text(json.dumps(rows, indent=1, allow_nan=False) + '\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('models', type=Path)
    p.add_argument('sources', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--only', nargs='*')
    run(**vars(p.parse_args()))
