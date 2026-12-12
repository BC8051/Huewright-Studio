"""Compare actual 2.2 AI brushes and 2.3 region edits on pinned public photographs.

Choose one tree with PYTHONPATH per invocation. Requires approved local FP32
weights and local fixtures. Never reads the user's catalog or writes to inputs.
"""
import argparse
from hashlib import file_digest, sha256
import json
import math
from pathlib import Path
import platform
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter

import cv2
import numpy as np
import onnxruntime as ort

from tone_relay import lama, retouch
from tone_relay.model_store import LAMA_FP32, configure_store


# scikit-image v0.25.2/skimage/data. No source images in the benchmark report.
SOURCE = 'https://raw.githubusercontent.com/scikit-image/scikit-image/v0.25.2/skimage/data/'
INPUTS = {
    'camera.png': 'b0793d2adda0fa6ae899c03989482bff9a42d3d5690fc7e3648f2795d730c23a',
    'coffee.png': 'cc02f8ca188b167c775a7101b5d767d1e71792cf762c33d6fa15a4599b5a8de7',
    'rocket.jpg': 'c2dd0de7c538df8d111e479619b129464d0269d0ae5fd18ca91d33a7fdfea95c',
}
# Name, image, start and end (native x,y), radius, hide known pixels?
CASES = (
    ('tripod', 'camera.png', (272, 399), (320, 403), 22, True),
    ('saucer', 'coffee.png', (434, 306), (460, 302), 24, True),
    ('sky', 'rocket.jpg', (113, 77), (146, 207), 22, True),
    ('tower-removal', 'camera.png', (421, 120), (421, 174), 21, False),
    ('spoon-removal', 'coffee.png', (366, 273), (362, 290), 45, False),
)


def digest(path):
    with path.open('rb') as f:
        return file_digest(f, 'sha256').hexdigest()


def scores(reference, output, core):
    # Score only held-out RGB samples. SSIM windows must fit wholly in the hole.
    x, y = (a.astype(np.float32) / 65535 for a in (reference, output))
    mse = np.mean((x[core] - y[core]) ** 2, dtype=np.float64)
    kernel = np.ones((11, 11), np.uint8)
    valid = cv2.erode(core.astype(np.uint8), kernel).astype(bool)
    luma = np.array([.2126, .7152, .0722], np.float32)
    a, b = x @ luma, y @ luma

    def blur(z):
        return cv2.GaussianBlur(z, (11, 11), 1.5)

    u, v = blur(a), blur(b)
    structure = (2 * (blur(a*b) - u*v) + .03**2) / (blur(a*a) - u*u + blur(b*b) - v*v + .03**2)
    light = (2*u*v + .01**2) / (u*u + v*v + .01**2)
    return dict(held_out=int(core.sum()), psnr_db=round(-10*math.log10(mse), 5) if mse else None,
                rmse_rgb=round(math.sqrt(mse), 7), ssim_y=round(float((light * structure)[valid].mean()), 6))


def render_case(case, route, args):
    name, filename, start, end, radius, holdout = case
    path = args.fixtures / filename
    if digest(path) != INPUTS[filename]:
        raise ValueError(f'Unrecognized fixture {filename}')
    reference = cv2.cvtColor(cv2.imread(str(path)), cv2.COLOR_BGR2RGB).astype(np.uint16) * 257
    height, width = reference.shape[:2]
    mask = np.zeros((height, width), np.uint8)
    cv2.line(mask, start, end, 255, radius*2, cv2.LINE_8)
    for pt in (start, end):
        cv2.circle(mask, pt, radius, 255, -1)
    points = tuple((x/(width-1), y/(height-1)) for x, y in (start, end))
    image = reference.copy()
    if holdout:
        # Eight-pixel clearance keeps the hidden patch inside the hard core
        # for both the old distance feather and the new region compositor.
        core = cv2.distanceTransform(mask, cv2.DIST_L2, 5) > 8.
        image[core] = (65535, 0, 65535)

    if route == 'brush':
        stroke = retouch.Stroke('ai_remove', points, radius/min(width, height), 1.)
    else:
        from tone_relay.removal import Selection
        selection = Selection.make(mask, 'lama' if route == 'region' else 'heal')
        if route == 'region' and selection.model != LAMA_FP32.version:
            raise RuntimeError('Unexpected LaMa variant')
        stroke = retouch.Stroke('region', (), 0., 1., selection=selection)

    output = image.copy()
    progress = []
    t = perf_counter()
    retouch._apply_stroke(output, stroke, progress=lambda i, n: progress.append((i, n)))
    elapsed = perf_counter() - t
    changed = np.any(image != output, axis=2)
    if not changed.any() or np.any(changed & (mask == 0)) or digest(path) != INPUTS[filename]:
        raise RuntimeError('No repair, unexpected edit outside selection, or source changed')
    result = dict(case=name, route=route, file=filename, start=start, end=end, radius=radius,
                  input_sha256=sha256(image).hexdigest(), selection_pixels=int(np.count_nonzero(mask)),
                  changed_pixels=int(changed.sum()), outside_changed=0,
                  output_sha256=sha256(output).hexdigest(), seconds=round(elapsed, 5))
    if route != 'heal':
        if lama._session is None or lama._failed or not progress or progress[-1][0] != progress[-1][1]:
            raise RuntimeError('Expected real model inference and completion')
        if not lama._session_path.samefile(args.weights):
            raise RuntimeError('Fallback is not comparable')
        result.update(providers=lama._session.get_providers(), passes=progress[-1][1])
    if route == 'region':
        replay = image.copy()
        replay_progress = []
        t = perf_counter()
        retouch._apply_stroke(replay, stroke, progress=lambda i, n: replay_progress.append((i, n)))
        result['replay_seconds'] = round(perf_counter() - t, 5)
        if replay_progress or not np.array_equal(output, replay):
            raise RuntimeError('Cache miss or changed replay pixels')
        result['replay_exact_without_inference'] = True
    if holdout:
        result.update(scores(reference, output, core))
    if args.inspect:
        args.inspect.mkdir(parents=True, exist_ok=True)
        path = args.inspect / f'{name}-{route}.png'
        if path.exists() or not cv2.imwrite(str(path), cv2.cvtColor(output, cv2.COLOR_RGB2BGR)):
            raise RuntimeError(f'Cannot write fresh review image {path}')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixtures', type=Path, required=True)
    parser.add_argument('--weights', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--inspect', type=Path)
    parser.add_argument('--routes', choices=('brush', 'region', 'heal'), nargs='+', required=True)
    args = parser.parse_args()
    part = LAMA_FP32.files[0]
    if digest(args.weights) != part.sha256 or args.weights.name != part.name:
        raise ValueError('Supply the registered FP32 ONNX file')
    if args.output.exists():
        raise FileExistsError(args.output)
    cv2.setNumThreads(1)
    package = Path(retouch.__file__).resolve().parent
    commit = subprocess.check_output(['git', '-C', str(package), 'rev-parse', 'HEAD'], text=True).strip()
    meta = dict(revision=commit, platform=platform.system(), arch=platform.machine(),
                python=platform.python_version(), numpy=np.__version__, opencv=cv2.__version__,
                ort=ort.__version__, weights=LAMA_FP32.version, sha256=part.sha256,
                source=SOURCE, fixtures=INPUTS, module_sha256={
                    p.name: digest(p) for p in map(package.joinpath,
                    ('retouch.py', 'background.py', 'lama.py', 'removal.py')) if p.is_file()})
    with TemporaryDirectory() as temp:
        manager = configure_store(Path(temp) / 'models')
        # Read-only package layout. Verification checks the registered SHA-256.
        manager.assets = args.weights.resolve().parents[3]
        selected = manager.model_path('inpaint')
        if selected is None or not selected.samefile(args.weights):
            raise ValueError('Expected assets/models/inpaint/<version>/lama_fp32.onnx')
        meta['results'] = [render_case(case, route, args) for route in args.routes for case in CASES]
        lama.clear_session()
    try:
        import resource
        if platform.system() == 'Linux':
            meta['process_peak_rss_kib'] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    except ImportError:
        pass
    with args.output.open('x', encoding='utf-8') as f:
        json.dump(meta, f, indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    main()
