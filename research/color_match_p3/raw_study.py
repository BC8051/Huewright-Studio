"""P3 RAW colour study on the digest-pinned RAW fixtures (scripts/fetch_raw_qa.py).

    python -m research.color_match_p3.raw_study FIXTURES OUT.json

1. Metadata actually present in each RAW (LibRaw via rawpy): as-shot white balance (the camera's
   AsShotNeutral equivalent), daylight multipliers, camera->XYZ matrix, black/white levels, CFA.
2. Measurement vs estimate: angular error between the camera's as-shot neutral and illuminant
   estimates computed from pixels (grey world, shades of grey, white patch, grey edge) in camera
   RGB. This bounds what any sRGB-only "white balance layer" can claim.
3. Scene-linear vs display LUT: a white-balance change is an exact diagonal in camera space.
   How well does a global 33^3 / 64^3 cube in encoded sRGB reproduce it (CIEDE2000 on the image)?
   Also: is a WB change still representable after tone mapping (it is not a per-channel gain
   there)?
No spectral claim is made: there is no colour chart or spectral data for these scenes.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import rawpy
from skimage.color import deltaE_ciede2000, rgb2lab

from tone_relay.color import apply_cube

RAWS = ('X-T5.RAF', 'a7RV-lossless-large.ARW', '70D-full.CR2')
XYZ_TO_SRGB = np.array([[3.2404542, -1.5371385, -0.4985314], [-0.9692660, 1.8760108, 0.0415560],
                        [0.0556434, -0.2040259, 1.0572252]])


def angle(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    return float(np.degrees(np.arccos(np.clip(a @ b / np.linalg.norm(a) / np.linalg.norm(b), -1, 1))))


def encode(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= .0031308, 12.92 * x, 1.055 * np.power(x, 1 / 2.4) - .055)


def camera_rgb(raw):
    """Black-subtracted, white-normalised camera RGB (half-size demosaic, then every 2nd pixel;
    no WB, no matrix)."""
    out = raw.postprocess(half_size=True, use_camera_wb=False, use_auto_wb=False, user_wb=[1, 1, 1, 1],
                          output_color=rawpy.ColorSpace.raw, gamma=(1, 1), no_auto_bright=True, output_bps=16,
                          user_flip=0)
    out = out[::2, ::2]                     # quarter of the full sensor area per channel: <= ~4 MP
    return out.astype(np.float32) / 65535


def estimates(cam):
    x = cam.reshape(-1, 3)
    ok = (x.max(1) < .95) & (x.min(1) > .002)
    x = x[ok]
    est = {'grey_world': x.mean(0), 'shades_of_grey_p6': np.power(np.power(x, 6).mean(0), 1 / 6),
           'white_patch_p99': np.percentile(x, 99, axis=0)}
    gx = np.abs(np.diff(cam, axis=1)).reshape(-1, 3)
    gy = np.abs(np.diff(cam, axis=0)).reshape(-1, 3)
    est['grey_edge'] = np.r_[gx, gy].mean(0)
    return est


def cam_to_srgb_matrix(raw):
    """Camera RGB -> linear sRGB from LibRaw's rgb_xyz_matrix (XYZ D65 -> camera)."""
    cam_from_xyz = np.asarray(raw.rgb_xyz_matrix, float)[:3]
    xyz_from_cam = np.linalg.inv(cam_from_xyz)
    m = XYZ_TO_SRGB @ xyz_from_cam
    return m / m.sum(1, keepdims=True)           # white (1,1,1) in WB-ed camera space maps to white


def develop(cam, gains, matrix, exposure):
    lin = (cam * gains.astype(np.float32)) @ matrix.T.astype(np.float32) * np.float32(exposure)
    return lin


def cube_of(fn, n):
    axis = np.linspace(0, 1, n)
    grid = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1).reshape(-1, 3)
    return fn(grid).reshape(n, n, n, 3).astype(np.float32)


def study(path):
    with rawpy.imread(str(path)) as raw:
        meta = dict(file=path.name, cfa=raw.color_desc.decode(), pattern=np.asarray(raw.raw_pattern).tolist(),
                    black_level_per_channel=list(map(int, raw.black_level_per_channel)), white_level=int(raw.white_level),
                    camera_whitebalance=[round(float(v), 5) for v in raw.camera_whitebalance],
                    daylight_whitebalance=[round(float(v), 5) for v in raw.daylight_whitebalance],
                    rgb_xyz_matrix=np.round(np.asarray(raw.rgb_xyz_matrix)[:3], 5).tolist(),
                    sizes=dict(raw=[int(raw.sizes.raw_height), int(raw.sizes.raw_width)],
                               image=[int(raw.sizes.height), int(raw.sizes.width)]))
        cam = camera_rgb(raw)
        wb = np.asarray(raw.camera_whitebalance[:3], float)
        wb = wb / wb[1]
        matrix = cam_to_srgb_matrix(raw)
    neutral = 1 / wb                                   # as-shot neutral in camera RGB (AsShotNeutral)
    meta['as_shot_neutral'] = [round(float(v), 5) for v in neutral / neutral[1]]
    errs = {k: round(angle(v, neutral), 2) for k, v in estimates(cam).items()}
    # exposure so that the median as-shot luminance is ~0.18
    base = develop(cam, wb, matrix, 1.)
    exposure = .18 / max(float(np.median(base @ [.2126, .7152, .0722])), 1e-6)
    # a +1500 K-ish warm shift expressed as a camera-space diagonal (applied to the as-shot gains)
    shift = np.array([1.12, 1., .86])
    ref = encode(develop(cam, wb * shift, matrix, exposure))
    src = encode(develop(cam, wb, matrix, exposure))
    # what a global display cube can do: the exact mapping is not a function of the encoded colour
    # once clipping and the matrix mix channels; fit the cube by paired regression on the image
    sample = np.random.default_rng(0).choice(src.reshape(-1, 3).shape[0], 200000, replace=False)
    a, b = src.reshape(-1, 3)[sample], ref.reshape(-1, 3)[sample]
    lut = {}
    for n in (17, 33, 64):
        idx = np.clip(np.rint(a * (n - 1)).astype(int), 0, n - 1)
        flat = (idx[:, 0] * n + idx[:, 1]) * n + idx[:, 2]
        count = np.bincount(flat, minlength=n ** 3)
        sums = np.stack([np.bincount(flat, b[:, c], n ** 3) for c in range(3)], -1)
        axis = np.linspace(0, 1, n)
        grid = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1).reshape(-1, 3)
        # unseen cells: the analytic per-channel encoded mapping of the diagonal (no matrix)
        analytic = encode(np.power(np.where(grid <= .04045, grid / 12.92, ((grid + .055) / 1.055) ** 2.4), 1) * shift)
        table = np.where(count[:, None] > 0, sums / np.maximum(count[:, None], 1), analytic)
        out = apply_cube(src.astype(np.float32), table.reshape(n, n, n, 3).astype(np.float32))
        d = deltaE_ciede2000(rgb2lab(np.clip(out, 0, 1)), rgb2lab(ref))
        lut[f'{n}^3'] = dict(mean=round(float(d.mean()), 3), p99=round(float(np.percentile(d, 99)), 3))
    shift_de = deltaE_ciede2000(rgb2lab(src), rgb2lab(ref))
    return dict(meta=meta, estimate_vs_as_shot_deg=errs,
                wb_shift=dict(camera_diagonal=shift.tolist(), exposure=round(exposure, 3),
                              change_mean_de=round(float(shift_de.mean()), 3),
                              display_cube_fit=lut,
                              note='exact in scene-linear camera space; the cube is fitted on encoded sRGB pairs'))


def main():
    fixtures, out = Path(sys.argv[1]), Path(sys.argv[2])
    rows = [study(fixtures / name) for name in RAWS]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(dict(rawpy=rawpy.__version__, libraw=rawpy.libraw_version, rows=rows), indent=1) + '\n')
    print(json.dumps(rows, indent=1)[:4000])


if __name__ == '__main__':
    main()
