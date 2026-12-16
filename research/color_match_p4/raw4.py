"""P4 RAW-aware colour matching research on the 16 pinned CC0 RAW files.

    python -m research.color_match_p4.raw4 frames RAW_DIR CACHE_DIR      # decode once, write frame contract JSON + npz
    python -m research.color_match_p4.raw4 run CACHE_DIR OUT.json

Research interface `tonerelay.raw.frame/1` (versioned; what a RAW engine hands to colour matching):
  camera_rgb         scene-linear camera RGB, black-subtracted, white-normalised, *no* white balance
  as_shot_neutral    camera RGB of a neutral under the shooting light, as recorded by the camera
  camera_to_xyz      3x3, camera RGB (white-balanced) -> CIE XYZ (D65); source recorded
  exposure_ev        exposure normalisation applied to reach scene-linear working values
  decoder            name/version (rawpy/LibRaw here; a Native RAW Lab adapter fills the same keys)
These are camera metadata, not spectral measurements: the matrix is a fitted 3x3, the neutral is
the camera's own estimate. Nothing here reconstructs spectra.

Layers (each separable, each with its own parameters):
  camera response -> camera_to_xyz;  illumination -> as_shot_neutral (+ chromatic adaptation);
  exposure -> exposure_ev;  creative look -> scene-referred look parameters;  display -> fixed tone map.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import sys
from pathlib import Path

import cv2
import numpy as np

SCHEMA = 'tonerelay.raw.frame/1'
SIDE = 640
XYZ_TO_REC2020 = np.array([[1.7166512, -0.3556708, -0.2533663], [-0.6666844, 1.6164812, 0.0157685],
                           [0.0176399, -0.0427706, 0.9421031]])
REC2020_TO_XYZ = np.linalg.inv(XYZ_TO_REC2020)
XYZ_TO_SRGB = np.array([[3.2404542, -1.5371385, -0.4985314], [-0.9692660, 1.8760108, 0.0415560],
                        [0.0556434, -0.2040259, 1.0572252]])
BRADFORD = np.array([[0.8951, 0.2664, -0.1614], [-0.7502, 1.7135, 0.0367], [0.0389, -0.0685, 1.0296]])
D65 = np.array([0.95047, 1., 1.08883])


# ------------------------------------------------------------------ frame contract
def decode(path):
    import rawpy
    with rawpy.imread(str(path)) as raw:
        cam = raw.postprocess(half_size=True, use_camera_wb=False, use_auto_wb=False, user_wb=[1, 1, 1, 1],
                              output_color=rawpy.ColorSpace.raw, gamma=(1, 1), no_auto_bright=True, output_bps=16,
                              user_flip=0).astype(np.float32) / 65535
        wb = np.asarray(raw.camera_whitebalance[:3], float)
        if not np.all(wb > 0):
            wb = np.asarray(raw.daylight_whitebalance[:3], float)
        cam_from_xyz = np.asarray(raw.rgb_xyz_matrix, float)[:3]
        info = dict(cfa=raw.color_desc.decode(errors='replace'), white_level=int(raw.white_level))
        version = f'rawpy {rawpy.__version__} / LibRaw {rawpy.libraw_version}'
    if cam.ndim != 3 or cam.shape[2] != 3:
        raise ValueError(f'{info["cfa"]}: {cam.shape[-1]}-colour CFA, outside this 3x3 matrix study')
    h, w = cam.shape[:2]
    s = SIDE / max(h, w)
    cam = cv2.resize(cam, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
    neutral = 1 / (wb / wb[1])
    if np.abs(cam_from_xyz).sum() == 0:
        raise ValueError('no camera matrix in metadata')
    xyz_from_cam = np.linalg.inv(cam_from_xyz)
    # white-balanced camera RGB (1,1,1) must map to the D65 white: normalise rows of the product
    m = xyz_from_cam
    m = m * (D65 / (m @ np.ones(3)))[:, None]
    return cam, dict(schema=SCHEMA, as_shot_neutral=(neutral / neutral[1]).tolist(), camera_to_xyz=m.tolist(),
                     camera_to_xyz_source='LibRaw rgb_xyz_matrix (Adobe DNG-style), D65-normalised',
                     decoder=version, **info)


def scene_linear(cam, frame, exposure_ev=None):
    """Camera RGB -> white-balanced scene-linear Rec.2020 with mid-grey 0.18 (exposure layer)."""
    neutral = np.asarray(frame['as_shot_neutral'])
    m = XYZ_TO_REC2020 @ np.asarray(frame['camera_to_xyz'])
    lin = (cam / neutral) @ m.T.astype(np.float32)
    if exposure_ev is None:
        y = lin @ (REC2020_TO_XYZ[1].astype(np.float32))
        exposure_ev = float(np.log2(.18 / max(np.median(y[y > 0]), 1e-6)))
    return np.maximum(lin * np.float32(2 ** exposure_ev), 0), exposure_ev


# ------------------------------------------------------------------ display and looks
def display(lin):
    """Fixed display transform: per-channel rolloff (Reinhard-style shoulder), Rec.2020 -> sRGB, encode."""
    x = np.maximum(lin, 0)
    t = x * (1 + x / 16) / (1 + x)                     # shoulder; white at 4.0 scene
    srgb_lin = t @ (XYZ_TO_SRGB @ REC2020_TO_XYZ).T.astype(np.float32)
    srgb_lin = np.clip(srgb_lin, 0, 1)
    return np.where(srgb_lin <= .0031308, 12.92 * srgb_lin, 1.055 * np.power(srgb_lin, 1 / 2.4) - .055).astype(np.float32)


def cat_matrix(src_xyz_white, dst_xyz_white):
    s, d = BRADFORD @ src_xyz_white, BRADFORD @ dst_xyz_white
    return np.linalg.inv(BRADFORD) @ np.diag(d / s) @ BRADFORD


def cct_white(cct):
    """CIE daylight / Planckian approximation for x,y (Kim et al. cubic), returned as XYZ with Y=1."""
    t = cct
    x = (-3.0258469e9 / t ** 3 + 2.1070379e6 / t ** 2 + 0.2226347e3 / t + 0.24039) if t > 4000 else \
        (-0.2661239e9 / t ** 3 - 0.2343589e6 / t ** 2 + 0.8776956e3 / t + 0.179910)
    y = -3 * x * x + 2.87 * x - 0.275
    return np.array([x / y, 1., (1 - x - y) / y])


@dataclass(frozen=True)
class SceneLook:
    """A scene-referred creative look (parameters are the ground truth of the RAW experiments)."""
    name: str
    warm_k: float = 6504.     # render as if the white were this CCT (chromatic adaptation, Bradford)
    exposure: float = 0.      # EV
    saturation: float = 1.    # linear-light saturation around luminance
    shadow_tint: tuple = (0., 0., 0.)   # added in log2 space below mid-grey (split toning)
    highlight_tint: tuple = (0., 0., 0.)
    contrast: float = 1.      # log-space contrast around mid-grey


LOOKS = (SceneLook('warm_film', 5000, .2, .9, (0., 0., .06), (.06, .02, -.04), 1.05),
         SceneLook('cool_matte', 8000, -.1, .85, (-.03, .02, .05), (0., 0., 0.), .9),
         SceneLook('punchy', 6504, .3, 1.25, (0., 0., 0.), (.03, .01, -.02), 1.15),
         SceneLook('teal_amber', 6000, 0., 1.05, (-.06, .02, .06), (.07, .03, -.05), 1.08),
         SceneLook('soft_pastel', 7000, .4, .75, (.03, .0, .04), (.02, .02, .0), .85))


def apply_look(lin, look: SceneLook):
    y_w = REC2020_TO_XYZ
    if look.warm_k != 6504.:
        m = XYZ_TO_REC2020 @ cat_matrix(cct_white(look.warm_k), D65) @ y_w
        lin = lin @ m.T.astype(np.float32)
    lin = np.maximum(lin * np.float32(2 ** look.exposure), 0)
    y = (lin @ y_w[1].astype(np.float32))[..., None]
    lin = np.maximum(y + (lin - y) * look.saturation, 0)
    lg = np.log2(np.maximum(lin, 1e-6) / .18)
    lg = lg * look.contrast
    ylg = np.log2(np.maximum(lin @ y_w[1].astype(np.float32), 1e-6) / .18)[..., None]
    shadow = np.clip(-ylg / 4, 0, 1)
    high = np.clip(ylg / 3, 0, 1)
    lg = lg + shadow * np.array(look.shadow_tint, np.float32) + high * np.array(look.highlight_tint, np.float32)
    return (.18 * np.power(2., lg)).astype(np.float32)


# ------------------------------------------------------------------ LUT representations
def log_shaper(x, lo=-8., hi=6.):
    return np.clip((np.log2(np.maximum(x, 1e-6) / .18) - lo) / (hi - lo), 0, 1)


def log_shaper_inv(t, lo=-8., hi=6.):
    return .18 * np.power(2., t * (hi - lo) + lo)


def fit_cube(src01, dst, n):
    """Paired lattice regression: cube over src in [0,1]^3 -> dst values (any range)."""
    from research.color_match_p4.p4 import _blur3
    s = src01.reshape(-1, 3)
    d = dst.reshape(-1, 3)
    idx = np.clip(np.rint(s * (n - 1)).astype(int), 0, n - 1)
    flat = (idx[:, 0] * n + idx[:, 1]) * n + idx[:, 2]
    count = np.bincount(flat, minlength=n ** 3).astype(np.float64)
    grid = np.stack(np.meshgrid(*[np.linspace(0, 1, n)] * 3, indexing='ij'), -1).reshape(-1, 3)
    # regress the displacement from the identity of the *input encoding*
    disp = np.stack([np.bincount(flat, d[:, c] - s[:, c], n ** 3) for c in range(3)], -1)
    known = count > 0
    disp[known] /= count[known][:, None]
    conf = np.minimum(count / 20, 1).reshape(n, n, n)
    out = disp.reshape(n, n, n, 3).astype(np.float32)
    filled = known.reshape(n, n, n)
    for sigma in (1., 2., 4., 8.):
        num = np.stack([_blur3(out[..., c] * conf, sigma) for c in range(3)], -1)
        den = _blur3(conf.astype(np.float32), sigma)
        new = (~filled) & (den > 1e-4)
        out[new] = num[new] / den[new][:, None]
        filled |= new
    return (grid.reshape(n, n, n, 3) + out).astype(np.float32)


def apply_cube_any(src01, cube):
    from tone_relay.color import apply_cube
    return apply_cube(src01.astype(np.float32), cube)


# ------------------------------------------------------------------ experiments
def frames(raw_dir, cache):
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    rows = []
    for path in sorted(Path(raw_dir).iterdir()):
        if path.suffix.lower() not in ('.cr3', '.crw', '.nrw', '.rw2', '.orf', '.pef', '.rwl', '.iiq', '.gpr', '.sr2',
                                       '.srf', '.3fr', '.fff', '.raf', '.arw', '.cr2'):
            continue
        row = dict(file=path.name, sha256=sha256(path.read_bytes()).hexdigest())
        try:
            cam, frame = decode(path)
            np.savez_compressed(cache / f'{path.stem}.npz', cam=cam)
            row.update(frame=frame, shape=list(cam.shape))
        except Exception as error:
            row['error'] = repr(error)[:200]
        rows.append(row)
        print(row['file'], 'ok' if 'frame' in row else row['error'], flush=True)
    (cache / 'frames.json').write_text(json.dumps(rows, indent=1))


def inverse_display(d):
    """Invert the fixed display transform (exact below clipping)."""
    d = np.clip(d, 0, 1)
    lin = np.where(d <= .04045, d / 12.92, ((d + .055) / 1.055) ** 2.4)
    t = lin @ np.linalg.inv(XYZ_TO_SRGB @ REC2020_TO_XYZ).T.astype(np.float32)
    t = np.clip(t, 0, .999)
    # t = x (1 + x/16) / (1 + x)  ->  x^2/16 + x (1 - t) - t = 0
    a, b, c = 1 / 16, 1 - t, -t
    return ((-b + np.sqrt(b * b - 4 * a * c)) / (2 * a)).astype(np.float32)


def load_frames(cache):
    cache = Path(cache)
    rows = [r for r in json.loads((cache / 'frames.json').read_text()) if 'frame' in r]
    out = []
    for r in rows:
        cam = np.load(cache / f"{Path(r['file']).stem}.npz")['cam']
        lin, ev = scene_linear(cam, r['frame'])
        out.append(dict(file=r['file'], frame=r['frame'], lin=lin, ev=ev))
    return out


def _de(a, b):
    from skimage.color import deltaE_ciede2000, rgb2lab
    return float(deltaE_ciede2000(rgb2lab(np.clip(a, 0, 1)), rgb2lab(np.clip(b, 0, 1))).mean())


def _u16(x):
    return np.rint(np.clip(x, 0, 1) * 65535).astype(np.uint16)


def run(cache, out_path, ks=(1, 3, 5, 10), ev_jitter=0., lut_study=True):
    from research.color_match_p1 import engine as G
    from research.color_match_p4 import p4 as P
    frames_ = load_frames(cache)
    n = len(frames_)
    if ev_jitter:
        # different exposures per frame (as shot, not normalised away): refs and target no longer share one
        ev = np.random.default_rng(7).uniform(-ev_jitter, ev_jitter, n)
        for f, e in zip(frames_, ev):
            f['lin'] = f['lin'] * np.float32(2 ** e)
            f['ev_offset'] = float(e)
    # population prior for unpaired estimation: ungraded renders (display and scene-log encodings)
    disp0 = [display(f['lin']) for f in frames_]
    log0 = [log_shaper(f['lin']) for f in frames_]
    def prior_of(images):
        st = [P.stats(_u16(i)) for i in images]
        return {k: P.dispersion(P.stack(st, k)) for k in P.COMPONENTS} | {'consistency': {}}
    rows = []
    rng = np.random.default_rng(4)
    for look in LOOKS:
        graded_lin = [apply_look(f['lin'], look) for f in frames_]
        truth = [display(g) for g in graded_lin]
        glog = [log_shaper(g) for g in graded_lin]
        for t in range(n):
            others = [i for i in range(n) if i != t]
            order = list(rng.permutation(others))
            prior_d = prior_of([disp0[i] for i in others])
            prior_l = prior_of([log0[i] for i in others])
            for k in ks:
                refs = order[:k]
                res = {'none': disp0[t]}
                # Scene 2.2 consensus on graded displays (display-referred, unpaired)
                res['s22'] = apply_cube_any(disp0[t], G.scene22_cube(_u16(disp0[t]), [_u16(truth[i]) for i in refs]))
                # P4 unpaired, display-referred
                st = P.estimate([_u16(truth[i]) for i in refs], prior=prior_d)
                res['p4_unpaired_display'] = P.render(_u16(disp0[t]), st, P.Controls(skin=0, objects=0, sky=0))[0] / 65535.
                # P4 unpaired, RAW-aware: estimate in the scene-log encoding of inverse-displayed references
                ref_log = [log_shaper(inverse_display(truth[i])) for i in refs]
                st = P.estimate([_u16(x) for x in ref_log], prior=prior_l)
                tl = P.render(_u16(log0[t]), st, P.Controls(skin=0, objects=0, sky=0))[0] / 65535.
                res['p4_unpaired_raw'] = display(log_shaper_inv(tl))
                # P4 paired, display-referred (paired cube from reference pairs)
                disp_ = P.merge_pairs([P.pair_fit(_u16(disp0[i]), _u16(truth[i])) for i in refs])
                res['p4_paired_display'] = apply_cube_any(disp0[t], P.cube_from_disp(disp_))
                # P4 paired, RAW-aware: 1D log shaper + 33^3 cube fitted on scene-referred pairs
                src = np.concatenate([log0[i].reshape(-1, 3) for i in refs])
                dst = np.concatenate([glog[i].reshape(-1, 3) for i in refs])
                cube = fit_cube(src, dst, 33)
                res['p4_paired_raw'] = display(log_shaper_inv(np.clip(apply_cube_any(log0[t], cube), 0, 1)))
                for m, img in res.items():
                    rows.append(dict(look=look.name, target=frames_[t]['file'], k=k, method=m, de=round(_de(img, truth[t]), 4),
                                     clip=round(float(((img <= 0) | (img >= 1)).any(-1).mean()), 4),
                                     ref_files=[frames_[i]['file'] for i in refs]))
        print(look.name, flush=True)
    # LUT representation accuracy (scene-referred look -> display), pooled over all frames
    lut = []
    for look in (LOOKS if lut_study else ()):
        for rep in ('display_33', 'linear_33', 'linear_64', 'log_33', 'log_64'):
            errs, high = [], []
            for f in frames_:
                g = apply_look(f['lin'], look)
                truth = display(g)
                if rep == 'display_33':
                    cube = fit_cube(display(f['lin']).reshape(-1, 3), truth.reshape(-1, 3), 33)
                    img = apply_cube_any(display(f['lin']), cube)
                elif rep.startswith('linear'):
                    nn = int(rep[-2:])
                    s01 = np.clip(f['lin'] / 4, 0, 1)
                    cube = fit_cube(s01.reshape(-1, 3), np.clip(g / 4, 0, 1).reshape(-1, 3), nn)
                    img = display(apply_cube_any(s01, cube) * 4)
                else:
                    nn = int(rep[-2:])
                    cube = fit_cube(log_shaper(f['lin']).reshape(-1, 3), log_shaper(g).reshape(-1, 3), nn)
                    img = display(log_shaper_inv(np.clip(apply_cube_any(log_shaper(f['lin']), cube), 0, 1)))
                errs.append(_de(img, truth))
                hi = (f['lin'].max(-1) > 1.)
                if hi.any():
                    from skimage.color import deltaE_ciede2000, rgb2lab
                    high.append(float(deltaE_ciede2000(rgb2lab(img), rgb2lab(np.clip(truth, 0, 1)))[hi].mean()))
            lut.append(dict(look=look.name, representation=rep, de=round(float(np.mean(errs)), 4),
                            de_highlights=round(float(np.mean(high)), 4) if high else None))
    report = dict(schema=SCHEMA, ev_jitter=ev_jitter, frames=[dict(file=f['file'], exposure_ev=round(f['ev'], 3), **{k: f['frame'][k] for k in
                                                                                               ('as_shot_neutral', 'decoder', 'cfa')})
                                         for f in frames_], looks=[asdict(l) for l in LOOKS], rows=rows, lut=lut)
    Path(out_path).write_text(json.dumps(report, indent=1) + '\n')
    summary = {}
    for k in ks:
        for m in sorted({r['method'] for r in rows}):
            sel = [r['de'] for r in rows if r['k'] == k and r['method'] == m]
            summary.setdefault(m, {})[k] = (round(float(np.mean(sel)), 3), round(float(np.std(sel)), 3))
    print(json.dumps(summary, indent=1))
    print(json.dumps(lut, indent=0)[:3000])


if __name__ == '__main__':
    if sys.argv[1] == 'frames':
        frames(sys.argv[2], sys.argv[3])
    elif sys.argv[1] == 'run-ev':
        run(sys.argv[2], sys.argv[3], ev_jitter=1.5, lut_study=False)
    else:
        run(sys.argv[2], sys.argv[3])
