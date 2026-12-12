"""Compare 2.2 and 2.3 shafts on real photos with the same verified depth and subject models."""
import argparse
from dataclasses import asdict, replace
from hashlib import sha256
import json
from pathlib import Path
import platform
import shutil
from tempfile import TemporaryDirectory
from time import perf_counter

import cv2
import numpy as np
import onnxruntime as ort
import tifffile

from tone_relay.ai_masks import resolve_ai_mattes
from tone_relay.color import build_cube
from tone_relay.depth import depth_map
from tone_relay.exports import export_photo, Formats
from tone_relay.imaging import load_photo, Optics, render_color, render_mask_requests
from tone_relay.model_store import configure_store, DEPTH_FP32, SUBJECT
from tone_relay.preview import PreviewRenderer
from tone_relay.relight import SHAFT_PRESETS, studio_fields
from tone_relay.retouch import Retouch

# Local evaluation only. No image files are redistributed.
CASES = (
    ('forest', '1441974231531-c6227db76b6e', 0),
    ('window', '1497366811353-6870744d04b2', 1),
    ('backlit portrait', '1508214751196-bcfd4ca60f91', 4),
    ('architecture', '1497366754035-f200968a6e72', 2),
    ('concert', '1492684223066-81342ee5ff30', 3),
)


def sample(path, name, preset, work, proof):
    photo_hash = sha256(path.read_bytes()).hexdigest()
    image = load_photo(path).image
    shafts = SHAFT_PRESETS[preset][1]
    settings = Optics(light_shafts=shafts)
    cube = build_cube()
    before = perf_counter()
    depth, provider = depth_map(image, gpu=False)
    depth_ms = (perf_counter() - before) * 1000.
    mattes = resolve_ai_mattes(image, render_mask_requests(settings), gpu=False)
    subject = cv2.resize(mattes['subject'], depth.shape[::-1])
    record = dict(scene=name, source='https://images.unsplash.com/photo-' + path.stem + '?w=960&q=85',
                  sha256=photo_hash, shape=image.shape, depth_provider=provider,
                  depth_ms=round(depth_ms, 3), settings=asdict(shafts))
    views = [image]
    for variant in ('2.2', '2.3'):
        rig = replace(settings, light_shafts=replace(shafts, legacy=(variant == '2.2')))
        times = []
        for _ in range(4):
            start = perf_counter()
            alpha = studio_fields(depth, rig, subject=mattes['subject'])[3]
            times.append(round((perf_counter() - start) * 1000., 3))
        rgb = render_color(image, cube, rig, depth=depth, ai_mattes=mattes, use_gpu=False)
        assert np.isfinite(alpha).all()
        views.append(rgb)
        foreground = subject >= .99
        record[variant] = dict(field_ms=times, peak_alpha=float(alpha.max()),
                               fraction_alpha_over_002=float(np.mean(alpha > .02)),
                               subject_samples=int(foreground.sum()),
                               mean_subject_alpha=float(alpha[foreground].mean()) if foreground.any() else None,
                               output_sha256=sha256(rgb.astype('<u2').tobytes()).hexdigest())
    off = replace(settings, light_shafts=replace(shafts, enabled=False))
    np.testing.assert_array_equal(render_color(image, cube, off, use_gpu=False), image)
    # Check the app's settled renderer, a second edit on the same photo, then
    # the low-resolution drag renderer with the already available AI maps.
    renderer = PreviewRenderer(scopes=False)
    drag = PreviewRenderer(live=True)
    def preview(optics):
        return renderer.render(image, (None,), optics, Retouch(), (), None)
    settled, *_, cached = preview(settings)
    np.testing.assert_array_equal(settled, views[-1])
    moved = replace(settings, light_shafts=replace(shafts, azimuth=shafts.azimuth + 15))
    start = perf_counter()
    changed, *_, refreshed = preview(moved)
    record['changed_angle_render_ms'] = round((perf_counter() - start) * 1000., 3)
    assert not np.array_equal(changed, settled)
    for key in ('subject', '_relight_depth'):
        assert cached[key] is refreshed[key]
    record['depth_and_subject_reused'] = True
    start = perf_counter()
    proxy, *_ = drag.render(image, (None,), moved, Retouch(), (), None, cached_ai=cached)
    record['drag_proxy_ms'] = round((perf_counter() - start) * 1000., 3)
    proxy_off, *_ = drag.render(image, (None,), off, Retouch(), (), None, cached_ai=cached)
    assert not np.array_equal(proxy, proxy_off)
    record['drag_shape'] = proxy.shape
    record['settled_preview_pixel_exact'] = True
    exported, = export_photo(path, work, path.stem, Formats(tiff=True), cube, settings)
    np.testing.assert_array_equal(tifffile.imread(exported), views[-1])
    assert sha256(path.read_bytes()).hexdigest() == photo_hash
    record.update(tiff_same_resolution_pixel_exact=True, disabled_pixel_exact=True, input_unchanged=True)
    if proof:
        proof.mkdir(parents=True, exist_ok=True)
        strip = np.concatenate([cv2.resize(view, (395, round(view.shape[0]*395/view.shape[1])),
                                           interpolation=cv2.INTER_AREA) for view in views], axis=1)
        cv2.imwrite(str(proof / (name + '.png')), (strip[..., ::-1] >> 8).astype(np.uint8))
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('images', type=Path, help='JPEGs named <Unsplash ID>.jpg')
    parser.add_argument('depth', type=Path, help='Folder containing the locked FP32 ONNX and tensor data')
    parser.add_argument('--proof', type=Path)
    args = parser.parse_args()
    cv2.setNumThreads(1)
    with TemporaryDirectory() as directory:
        work = Path(directory)
        manager = configure_store(work)
        shutil.copytree(args.depth, manager.directory(DEPTH_FP32))
        manager.activate(DEPTH_FP32)
        assert manager.active('subject') is SUBJECT
        report = dict(system=platform.system(), arch=platform.machine(), python=platform.python_version(),
                      opencv=cv2.__version__, numpy=np.__version__, onnxruntime=ort.__version__,
                      depth=DEPTH_FP32.version, subject=SUBJECT.version, opencv_threads=1,
                      depth_hashes=[file.sha256 for file in DEPTH_FP32.files],
                      subject_hashes=[file.sha256 for file in SUBJECT.files],
                      cases=[sample(args.images / (slug + '.jpg'), name, preset, work, args.proof)
                             for name, slug, preset in CASES])
        print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
