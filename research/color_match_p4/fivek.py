"""P4 real-photo data from MIT-Adobe FiveK (research licences, see DATA_AND_LICENSES.md).

    python -m research.color_match_p4.fivek extract SHARD.parquet EXPERT OUT_DIR
    python -m research.color_match_p4.fivek index OUT_DIR                 # -> fivek_index.json

Source: the HuggingFace mirror logasja/mit-adobe-fivek (lossless WebP conversion of the official
files). "original" is the mirror's rendering of the DNG (no ICC, treated as sRGB); "augmented" is
the expert's Lightroom export in ProPhoto RGB (embedded ICC), converted here to sRGB with
relative-colorimetric intent (out-of-sRGB colours are clipped; recorded as a limitation).
The original covers the full DNG area; it is registered to the expert frame with ECC (affine) and
both are stored at 512 px on the long edge as 8-bit PNG. Pairs with edge correlation < 0.6 are excluded.
"""
from __future__ import annotations

import io
import json
import sys
from hashlib import sha256
from pathlib import Path

import cv2
import numpy as np
import pyarrow.parquet as pq
from PIL import Image, ImageCms

SIDE = 512
MIN_CORR = .6     # edge correlation after registration (tone differs, so ECC is too strict)
SRGB = ImageCms.createProfile('sRGB')
LABELS = {'location': ['outdoor', 'indoor', 'unknown'], 'time': ['day', 'unknown', 'dusk', 'night'],
          'light': ['sun_sky', 'artificial', 'unknown', 'mixed'],
          'subject': ['people', 'man_made', 'nature', 'unknown', 'animals', 'abstract'], 'license': ['Adobe', 'AdobeMIT']}


def to_srgb(image):
    icc = image.info.get('icc_profile')
    image = image.convert('RGB')
    if not icc:
        return np.asarray(image), 'none (assumed sRGB)'
    prof = ImageCms.ImageCmsProfile(io.BytesIO(icc))
    name = ImageCms.getProfileDescription(prof).strip()
    out = ImageCms.profileToProfile(image, prof, SRGB, renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
                                    outputMode='RGB')
    return np.asarray(out), name


def resize(x, side=SIDE):
    h, w = x.shape[:2]
    s = side / max(h, w)
    return cv2.resize(x, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)


def _edge(x):
    g = cv2.cvtColor(x, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
    return np.hypot(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))


ROTATIONS = {0: None, 90: cv2.ROTATE_90_CLOCKWISE, -90: cv2.ROTATE_90_COUNTERCLOCKWISE, 180: cv2.ROTATE_180}


def register(original, expert, full_shape=None):
    """Original -> expert frame. The mirror's DNG rendering ignores the EXIF orientation and keeps
    the full sensor area, so try the four orientations, centre-crop to the expert size, refine
    the translation by phase correlation on edges, and score by edge correlation.
    Returns (aligned original, edge correlation, rotation, (dx, dy))."""
    h, w = full_shape or expert.shape[:2]
    best = (None, -1., None, None)
    for rot, code in ROTATIONS.items():
        o = original if code is None else cv2.rotate(original, code)
        ho, wo = o.shape[:2]
        if not (0 <= ho - h <= .03 * h + 8 and 0 <= wo - w <= .03 * w + 8):
            continue
        y0, x0 = (ho - h) // 2, (wo - w) // 2
        size = (max(32, w // 4), max(32, h // 4))
        ee = _edge(cv2.resize(expert, size, interpolation=cv2.INTER_AREA) if expert.shape[1::-1] != size else expert)
        cc = _edge(cv2.resize(o[y0:y0 + h, x0:x0 + w], size, interpolation=cv2.INTER_AREA))
        (dx, dy), _ = cv2.phaseCorrelate(cc, ee)
        dx, dy = dx * w / size[0], dy * h / size[1]
        ys, xs = int(round(y0 - dy)), int(round(x0 - dx))
        ys, xs = min(max(ys, 0), ho - h), min(max(xs, 0), wo - w)
        crop = o[ys:ys + h, xs:xs + w]
        corr = float(np.corrcoef(ee.ravel(), _edge(cv2.resize(crop, size, interpolation=cv2.INTER_AREA)).ravel())[0, 1])
        if corr > best[1]:
            best = (crop, corr, rot, (xs - x0, ys - y0))
    return best


def _column(f, name):
    """One column chunk at a time, one cell at a time: the mirror stores each shard as a single
    row group (reading both image columns at once needs ~5 GiB)."""
    for batch in f.iter_batches(batch_size=1, columns=[name], use_threads=False):
        yield batch.column(0)[0].as_py()


def extract(shard, expert, out):
    out = Path(out)
    (out / 'img').mkdir(parents=True, exist_ok=True)
    meta_path = out / f'meta_{expert}_{Path(shard).stem}.json'
    import pyarrow as pa
    pa.set_memory_pool(pa.system_memory_pool())
    f = pq.ParquetFile(shard, memory_map=True, pre_buffer=False, buffer_size=8 << 20)
    labels = f.read_row_group(0, columns=list(LABELS), use_threads=False).to_pylist()
    experts, rows = {}, []
    for cell in _column(f, 'augmented'):
        name = Path(cell['path']).stem
        img, profile = to_srgb(Image.open(io.BytesIO(cell['bytes'])))
        # keep only what is needed: the 512 px product and a quarter-size copy for registration
        h, w = img.shape[:2]
        quarter = cv2.resize(img, (w // 4, h // 4), interpolation=cv2.INTER_AREA)
        experts[name] = (resize(img), quarter, (h, w), profile, sha256(cell['bytes']).hexdigest())
        del img
    for cell, lab in zip(_column(f, 'original'), labels):
        name = Path(cell['path']).stem
        e_small, quarter, (h, w), profile, exp_sha = experts.pop(name)
        orig = np.asarray(Image.open(io.BytesIO(cell['bytes'])).convert('RGB'))
        aligned, score, rot, shift = register(orig, quarter, (h, w))
        del orig
        row = dict(name=name, expert=expert, edge_corr=round(score, 4), rotation=rot,
                   shift=None if shift is None else list(map(int, shift)), expert_icc=profile,
                   source_original_sha256=sha256(cell['bytes']).hexdigest(), source_expert_sha256=exp_sha,
                   **{k: LABELS[k][lab[k]] for k in LABELS})
        if aligned is not None and score >= MIN_CORR:
            o_small = resize(aligned)
            if o_small.shape != e_small.shape:
                o_small = cv2.resize(o_small, e_small.shape[1::-1], interpolation=cv2.INTER_AREA)
            Image.fromarray(e_small).save(out / 'img' / f'{name}_{expert}.png')
            opath = out / 'img' / f'{name}_orig.png'
            if not opath.exists():
                Image.fromarray(o_small).save(opath)
            row.update(sha_expert=sha256(e_small.tobytes()).hexdigest(), sha_orig=sha256(o_small.tobytes()).hexdigest())
        rows.append(row)
    meta_path.write_text(json.dumps(rows, indent=1))
    print(shard, len(rows), sum('sha_expert' in r for r in rows), 'kept')


def index(out):
    out = Path(out)
    items = {}
    for m in sorted(out.glob('meta_*.json')):
        for r in json.loads(m.read_text()):
            it = items.setdefault(r['name'], {k: r[k] for k in ('name', 'location', 'time', 'light', 'subject', 'license')})
            it.setdefault('experts', {})[r['expert']] = {k: r.get(k) for k in ('edge_corr', 'rotation', 'sha_expert', 'sha_orig', 'source_expert_sha256',
                                                                              'source_original_sha256', 'expert_icc')}
    (out / 'fivek_index.json').write_text(json.dumps(items, indent=1))
    full = [n for n, it in items.items() if all(it['experts'].get(e, {}).get('sha_expert') for e in ('a', 'c', 'e'))]
    print(len(items), 'images,', len(full), 'with experts a, c and e')


if __name__ == '__main__':
    if sys.argv[1] == 'extract':
        extract(sys.argv[2], sys.argv[3], sys.argv[4])
    else:
        index(sys.argv[2])
