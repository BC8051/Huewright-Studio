"""Does a lens correction give the geometry of the camera's own JPEG? (3.2, `tone_relay/lens_checked.py`)

    python benchmarks/lens32/against_jpeg.py [--json out.json] [--source lensfun|<file.lcp>] <RAW file or folder ...>

For each file with numbers of its own lens: the RAW developed at half size without a correction and with every number the file has,
each laid on the JPEG inside the file, tile by tile (phase correlation of the fine detail). Printed, in pixels of a frame 1200 wide,
for the tiles farther out than 0.55 of half the diagonal: the median distance before and after, nine in ten after, the shift of the
middle (which a correction does not touch) and the scale that is left. Nothing is fitted.

A lens passes with at most 1 px after, less than half of what was there before, and a scale within 0.1 %; then the line for
`lens_checked.CHECKED` is printed, unless it is there already or belongs to a maker of 3.1. It cannot pass where the camera's own correction was switched off (the JPEG is then as crooked
as the RAW: 'before' is near 0) or with a lens that hardly bends anything (under 1.5 px before).

The light of the edges ('vignetting') is measured too where there are numbers: how much of it the JPEG shows, `k` (1: all of it, 0:
nothing), as the share of the numbers that makes one tone relation hold for the whole picture; with the scatter of the tiles
without, with that share and with all of it.

`--source`: the numbers of Lensfun, or of a profile, for the same lens in place of the file's own. How large the camera draws the picture is
not known for these: the scale is fitted first and stated ('drawn'), and the distance is what is left then.
"""
import argparse
from dataclasses import replace
from io import BytesIO
import json
from pathlib import Path
import sys
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import rawpy  # noqa: E402

from tone_relay import lens_checked, lens_curves, lens_database, lens_lcp, lens_makers, lens_profile, lens_sources, raw_container  # noqa: E402
from tone_relay.imaging import open_raw  # noqa: E402

WIDE, TILE, STEP, FAR = 1200, 96, 48, .55
PASS = dict(after=1., share=.5, scale=.001, before=1.5)


def frames(path):
    """(half-size linear frame, the camera's JPEG laid on it (linear light, 0 to 1), the sensor's area) of a RAW file."""
    with open_raw(path) as raw:
        sizes = raw.sizes
        try:
            thumb = raw.extract_thumb()
            data = bytes(thumb.data) if thumb.format == rawpy.ThumbFormat.JPEG else None
        except rawpy.LibRawError:
            data = None
        data = data or raw_container.embedded_jpeg(path)
        if not data or sizes.flip:
            return None
        frame = raw.postprocess(use_camera_wb=True, no_auto_bright=True, output_bps=16, half_size=True, gamma=(1, 1),
                                output_color=rawpy.ColorSpace.sRGB, highlight_mode=rawpy.HighlightMode.Clip)
        full = sizes.width, sizes.height
        box = [sizes.crop_left_margin - sizes.left_margin, sizes.crop_top_margin - sizes.top_margin, sizes.crop_width, sizes.crop_height]
    camera = np.asarray(Image.open(BytesIO(data)).convert('RGB'))
    shape = camera.shape[1] / camera.shape[0]
    if not box[2] or abs(box[2] / box[3] / shape - 1) > .01 or min(box[:2]) < 0:    # not stated: the largest of that shape, centred
        wide = min(full[0], full[1] * shape)
        box = [(full[0] - wide) / 2, (full[1] - wide / shape) / 2, wide, wide / shape]
    height, width = frame.shape[:2]
    across, down = width / full[0], height / full[1]
    by = camera.shape[1] / box[2] / across, camera.shape[0] / box[3] / down
    if by[0] > 1:
        camera = cv2.GaussianBlur(camera, (0, 0), .35 * by[0])
    move = np.float32([[by[0], 0, (.5 / across - box[0]) * camera.shape[1] / box[2] - .5],
                       [0, by[1], (.5 / down - box[1]) * camera.shape[0] / box[3] - .5]])
    laid = cv2.warpAffine(camera, move, (width, height), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP).astype(np.float32) / 255
    return frame, np.where(laid <= .04045, laid / 12.92, ((laid + .055) / 1.055) ** 2.4), full


def _detail(picture):
    grey = np.log1p(np.maximum(picture.astype(np.float32) @ np.float32([.3, .59, .11]), 0) * 200)
    return cv2.GaussianBlur(grey, (0, 0), 1.) - cv2.GaussianBlur(grey, (0, 0), 6.)


def distance(frame, camera):
    """{what is measured: pixels of a frame 1200 wide} between the two, or None with too little to compare."""
    share = WIDE / max(frame.shape[:2])
    small = [cv2.resize(picture, None, fx=share, fy=share, interpolation=cv2.INTER_AREA) for picture in (frame / np.float32(65535), camera)]
    level = [max(float(np.median(picture)), 1e-6) for picture in small]
    ours, theirs = _detail(small[0] * (level[1] / level[0])), _detail(small[1])
    height, width = ours.shape
    window, half, found = cv2.createHanningWindow((TILE, TILE), cv2.CV_32F), np.hypot(width, height) / 2, []
    for y in range(6, height - TILE - 6, STEP):
        for x in range(6, width - TILE - 6, STEP):
            p, q = (picture[y:y + TILE, x:x + TILE].copy() for picture in (ours, theirs))
            if min(p.std(), q.std()) < .02:
                continue
            shift, sharp = cv2.phaseCorrelate(p, q, window)
            if sharp > .25:
                found.append(((x + TILE / 2 - width / 2) / half, (y + TILE / 2 - height / 2) / half, *shift))
    found = np.array(found).reshape(-1, 4)
    radius = np.hypot(found[:, 0], found[:, 1])
    far, near = radius > FAR, radius < .35
    if far.sum() < 12:
        return None
    apart = np.hypot(found[:, 2], found[:, 3])[far]
    along = (found[:, 0] * found[:, 2] + found[:, 1] * found[:, 3]) / np.maximum(radius, 1e-6)
    middle = np.median(found[near][:, 2:], 0) if near.sum() > 5 else (0., 0.)
    return dict(tiles=int(far.sum()), median=round(float(np.median(apart)), 2), nine=round(float(np.percentile(apart, 90)), 2),
                middle=round(float(np.hypot(*middle)), 2), scale=round(float((along * radius).sum() / (radius ** 2).sum() / half), 5))


def light(frame, camera, percent):
    """(k, scatter without, with k, with all, in stops). `percent`: the light by the radius, as a function."""
    size = 700, round(700 * frame.shape[0] / frame.shape[1])
    small = [cv2.resize(picture, size, interpolation=cv2.INTER_AREA).astype(np.float64) for picture in (frame / np.float32(65535), camera)]
    height, width, n = size[1] // 10 * 10, size[0] // 10 * 10, 10
    a, b = (picture[:height, :width].reshape(height // n, n, width // n, n, 3) for picture in small)
    weights = np.array([.2126, .7152, .0722])
    ours, theirs = (a @ weights), (b @ weights)
    mean, wanted = ours.mean((1, 3)), theirs.mean((1, 3))
    y, x = np.mgrid[:height // n, :width // n]
    radius = np.hypot((x + .5) * n - width / 2, (y + .5) * n - height / 2) / (np.hypot(width, height) / 2)
    colour = a.mean((1, 3))
    colour = (colour.max(-1) - colour.min(-1)) / np.maximum(colour.max(-1), 1e-6)
    good = ((ours.std((1, 3)) < .35 * np.maximum(mean, 1e-6)) & (a.max((1, 3, 4)) < .9) & (b.max((1, 3, 4)) < .97) & (wanted > .004)
            & (mean > 1e-4))
    if good.sum() < 300:
        return None
    dark, tone, colour = np.log2(mean[good]), np.log2(wanted[good]), colour[good] - colour[good].mean()
    lost = -np.log2(percent(radius[good]) / 100)
    shares, scatter = np.arange(-1, 2.01, .05), []
    for share in shares:
        lit = dark + share * lost
        order = np.array_split(np.argsort(lit), 24)
        left = tone - np.interp(lit, [np.median(lit[i]) for i in order], [np.median(tone[i]) for i in order])
        left -= colour * (colour @ left) / max(float(colour @ colour), 1e-9)
        scatter.append(1.48 * float(np.median(np.abs(left))))
    best = int(np.argmin(scatter))
    return dict(k=round(float(shares[best]), 2), none=round(scatter[20], 4), best=round(scatter[best], 4), all=round(scatter[40], 4))


def elsewhere(path, where):
    """(source, title, `LensTables`) of Lensfun's numbers or a profile's for this photo."""
    setting, taken = lens_sources.setting_of(path)
    if where == 'lensfun':
        found = lens_database.find(taken.lens or '', taken.make or '', taken.model or '')
    else:
        found = lens_lcp.read_file(where)
    text = '' if found is None else lens_curves.tables(*found.curves(setting, taken.camera))
    return where.split('/')[-1], found and found.title, lens_curves.unpack(text)


def compare(path, where=None):
    told = lens_makers.info(path)
    if where:
        source, title, tables = elsewhere(path, where)
        got = frames(path) if tables else None
        if got is None:
            return dict(said='no numbers' if not tables else 'no JPEG to compare (or the photo is turned)', source=source, title=title)
        frame, camera, full = got
        tables = lens_profile.placed(tables, full, frame.shape[1], frame.shape[0])
        row = dict(source=source, title=title, off=list(told.off) if told else [], before=distance(frame, camera), checked=True)
        if tables.distortion:
            smaller, bent = lens_profile.scale(tables, frame.shape[1], frame.shape[0]), frame
            for _ in range(3):                          # (the scale that lays it on the JPEG)
                drawn = replace(tables, vignetting=None, drawn=smaller)
                with patch.object(lens_profile, 'scale', lambda *_: smaller):
                    bent = lens_profile.apply(frame.copy(), drawn)
                row['after'] = distance(bent, camera)
                smaller *= 1 + (row['after'] or dict(scale=0))['scale']
            row['drawn'], frame = round(smaller, 4), bent
        if tables.vignetting:
            knots = np.r_[0., tables.knots]
            row['light'] = light(frame, camera, lambda radius: np.interp(radius, knots, np.r_[100., tables.vignetting]))
        return row
    if told is None:
        return dict(said='no numbers')
    got = frames(path)
    if got is None:
        return dict(said='no JPEG to compare (or the photo is turned)', lens=told.lens)
    frame, camera, full = got
    make, model = raw_container.identity(path)
    row = dict(source='file:' + told.maker, camera=model, lens=told.lens, off=list(told.off), checked='distortion' not in told.unchecked,
               before=distance(frame, camera))
    tables = lens_profile.placed(lens_profile.read(path, 'always'), full, frame.shape[1], frame.shape[0])
    if told.distortion and tables and tables.distortion:
        bent = lens_profile.apply(frame.copy(), lens_profile.LensTables(tables.knots, tables.distortion, None, False, tables.reference,
                                                                      tables.drawn))
        row['after'] = distance(bent, camera)
        before, after = row['before'], row['after']
        row['passes'] = bool(before and after and before['median'] >= PASS['before'] and after['median'] <= PASS['after']
                             and after['median'] <= PASS['share'] * before['median'] and abs(after['scale']) <= PASS['scale'])
        frame = bent
    if told.vignetting and tables and tables.vignetting:
        knots = np.r_[0., tables.knots]
        row['light'] = light(frame, camera, lambda radius: np.interp(radius, knots, np.r_[100., tables.vignetting]))
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('paths', nargs='+', type=Path)
    parser.add_argument('--json', type=Path)
    parser.add_argument('--source')
    options = parser.parse_args()
    files = sorted(file for path in options.paths for file in (path.rglob('*') if path.is_dir() else [path])
                   if raw_container.identity(file)[1] or file.suffix.lower() in ('.raf', '.cr3'))
    rows, lines = {}, []
    for file in files:
        try:
            rows[file.name] = row = compare(file, options.source)
        except (OSError, ValueError, rawpy.LibRawError) as error:
            rows[file.name] = row = dict(said=repr(error))
        print(file.name, json.dumps(row, ensure_ascii=False), flush=True)
        if row.get('passes') and not row['checked']:
            before, after = row['before'], row['after']
            lines.append(f"    Checked({row['source']!r}, {row['camera']!r}, {row['lens']!r}, ('distortion',), "
                         f"{lens_checked.NOW + 1},\n            '{before['median']} -> {after['median']} px of a frame 1200 wide, "
                         f"scale {100 * after['scale']:+.2f} % ({file.name})'),")
    print('\nNew ones that pass, for lens_checked.CHECKED (the number: `since`, see there):', *lines or ['    none'], sep='\n')
    if options.json:
        options.json.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()
