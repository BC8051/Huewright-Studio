"""Compare a checked-out 2.3 release to the model-free 2.3.1 shaft renderer."""
import argparse
from dataclasses import asdict, replace
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import platform
import resource
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image, ImageDraw
import tifffile

from tone_relay.color import build_cube
from tone_relay.color_gpu import accelerator
from tone_relay.depth import depth_map
from tone_relay.imaging import Optics, load_photo, render_color
from tone_relay.exports import Formats, export_photo
from tone_relay.model_store import DEPTH_FP32, SUBJECT, configure_store
from tone_relay.preview import PreviewRenderer
from tone_relay.relight import SHAFT_PRESETS
from tone_relay.retouch import Retouch


# The borrowed photographs are never included in packages. Composition
# measurements use the same source placement in both versions.
CASES = (
    ('forest', '1441974231531-c6227db76b6e.jpg', 'https://images.unsplash.com/photo-1441974231531-c6227db76b6e?w=960&q=85',
     'Unsplash CDN photo 1441974231531-c6227db76b6e', 0, dict(x=.26, y=.035, azimuth=49, length=.73), (.42, .51)),
    ('window', 'window.jpg', 'https://unsplash.com/photos/JQIH5eLRkCM/download?w=1400',
     'Takashi Sakamoto, Unsplash', 1, dict(x=.975, y=.35, azimuth=151, length=.55), (.77, .49)),
    ('backlit-portrait', '1508214751196-bcfd4ca60f91.jpg', 'https://images.unsplash.com/photo-1508214751196-bcfd4ca60f91?w=960&q=85',
     'Unsplash CDN photo 1508214751196-bcfd4ca60f91', 4, dict(x=.14, y=.17, azimuth=24, length=.78), (.5, .46)),
    ('cathedral', 'cathedral.jpg', 'https://unsplash.com/photos/YSUsAw0gxQs/download?w=1400',
     'Unsplash photo YSUsAw0gxQs, Basilique Saint-Quentin', 2, dict(x=.24, y=.29, azimuth=60, length=.51), (.45, .46)),
)
PHOTO_PINS = {
    'forest': 'bd1c12dc2b9bf2089c0ff630906d425184d2dce152e64d92b460353e70e596fd',
    'window': 'c1d382f0b92cb7fc4f402ed8ebb7f97a299848f3b97b96a8a954c41a4f665206',
    'backlit-portrait': 'd21ba4ac4cb3e667945b96664981c721e645a998dab8c6aa0bbd6481a9478188',
    'cathedral': 'b7d6ab9dbeea9d62dda0a8031af81418252e42828f4b5941524ee3cab3519d0a',
}
RAW_CASES = ('X-T5.RAF', 'a7RV-lossless-large.ARW')


def _seconds(function):
    start = perf_counter()
    result = function()
    return result, perf_counter() - start


def _hash(path):
    with path.open('rb') as handle:
        return file_digest(handle, 'sha256').hexdigest()


def _pixel_hash(image):
    return sha256(np.ascontiguousarray(image, dtype='<u2')).hexdigest()


def _cpu_name():
    try:
        for line in Path('/proc/cpuinfo').read_text().splitlines():
            if line.startswith('model name'):
                return line.partition(':')[2].strip()
    except OSError:
        pass
    return platform.processor()


def _peak_rss_mib():
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(rss / (2**20 if platform.system() == 'Darwin' else 2**10), 1)


def _millis(t):
    return round(1000 * t, 3)


def _proof(folder, scene, images, region):
    names = ('Original', '2.3 release', '2.3.1 procedural')
    originals = [Image.fromarray(((image.astype(np.uint32) + 128) // 257).astype(np.uint8)) for image in images]
    thumb_width, max_height, detail_edge = 320, 320, 274
    first = originals[0].copy()
    first.thumbnail((thumb_width - 10, max_height))
    thumb_height = first.height
    sheet = Image.new('RGB', (3 * thumb_width, thumb_height + detail_edge + 59), '#181818')
    label = ImageDraw.Draw(sheet)
    x, y = (round(length * fraction) for length, fraction in zip(originals[0].size, region))
    x = min(originals[0].width - detail_edge, max(0, x - detail_edge // 2))
    y = min(originals[0].height - detail_edge, max(0, y - detail_edge // 2))
    for index, (name, original) in enumerate(zip(names, originals)):
        column = index * thumb_width
        thumbnail = original.copy()
        thumbnail.thumbnail((thumb_width - 10, thumb_height))
        sheet.paste(thumbnail, (column + (thumb_width - thumbnail.width) // 2, 24))
        detail = original.crop((x, y, x + detail_edge, y + detail_edge))
        sheet.paste(detail, (column + (thumb_width - detail_edge) // 2, thumb_height + 50))
        label.text((column + 13, 6), name, fill='white', font_size=14)
        label.text((column + 13, thumb_height + 29), f'100% pixels | x={x}, y={y}',
                   fill='white', font_size=13)
    sheet.save(folder / f'{scene}.jpg', quality=81, subsampling=1, optimize=True)
    return x, y, detail_edge, detail_edge


def _preview(renderer, image, settings):
    return renderer.render(image, (None,), settings, Retouch(), (), None)


def _photo_baseline(args, work):
    manager = configure_store(work)
    manager.directory(DEPTH_FP32).parent.mkdir()
    manager.directory(DEPTH_FP32).symlink_to(args.depth.resolve(), target_is_directory=True)
    manager.activate(DEPTH_FP32)
    assert manager.active('subject') is SUBJECT
    cube = build_cube()
    for scene, name, source, attribution, index, position, _ in CASES:
        path = args.photos / name
        image = load_photo(path).image
        shafts = replace(SHAFT_PRESETS[index][1], **position)
        settings = Optics(light_shafts=shafts)
        depth, provider = depth_map(image, gpu=False)
        pixels, elapsed = _seconds(lambda: render_color(image, cube, settings, depth=depth, use_gpu=False))
        tifffile.imwrite(args.comparison / f'{scene}-baseline.tiff', pixels, photometric='rgb')
        yield dict(scene=scene, source=source, credit=attribution, input_sha256=_hash(path),
                   output_sha256=_pixel_hash(pixels), shape=image.shape, settings=asdict(shafts),
                   depth_provider=provider, render_ms=_millis(elapsed))


def _photo_candidate(args, work):
    cube = build_cube()
    previous = json.loads((args.comparison / 'baseline.json').read_text())
    assert previous['git_sha'] == '3207ad4fba3358561beeba64c0365b20d090f32f'
    previous_by_scene = {entry['scene']: entry for entry in previous['photos']}
    for scene, name, source, attribution, index, position, region in CASES:
        path = args.photos / name
        image = load_photo(path).image
        initial = _hash(path)
        baseline = previous_by_scene[scene]
        assert baseline['input_sha256'] == initial
        old = tifffile.imread(args.comparison / f'{scene}-baseline.tiff')
        assert _pixel_hash(old) == baseline['output_sha256']
        shafts = replace(SHAFT_PRESETS[index][1], **position)
        settings = Optics(light_shafts=shafts)
        settled = PreviewRenderer(scopes=False)
        proxy = PreviewRenderer(live=True)
        (output, *_, mattes), elapsed = _seconds(lambda: _preview(settled, image, settings))
        assert 'subject' not in mattes and '_relight_depth' not in mattes
        assert not np.array_equal(output, image)
        replay_path = args.comparison / f'{scene}-replay.tiff'
        if replay_path.is_file():
            replay = tifffile.imread(replay_path)
            assert np.array_equal(old, replay)
        moved = replace(settings, light_shafts=replace(shafts, azimuth=shafts.azimuth + 6))
        milliseconds = []
        for _ in range(4):
            (preview, *_, _), runtime = _seconds(lambda: _preview(proxy, image, moved))
            milliseconds.append(_millis(runtime))
        assert not np.array_equal(preview, proxy.working)
        (exported,), export = _seconds(lambda: export_photo(path, work, scene, Formats(tiff=True), cube, settings))
        np.testing.assert_array_equal(tifffile.imread(exported), output)
        assert _hash(path) == initial
        proof = _proof(args.comparison, scene, (image, old, output), region)
        difference = np.mean(np.abs(output.astype(np.int32) - image))
        yield dict(scene=scene, source=source, credit=attribution, input_sha256=initial,
                   output_sha256=_pixel_hash(output), shape=image.shape, settings=asdict(shafts),
                   baseline=baseline, baseline_replay_checked=replay_path.is_file(),
                   settled_ms=_millis(elapsed), proxy_ms=milliseconds,
                   proxy_median_ms=round(median(milliseconds), 3), export_ms=_millis(export),
                   mean_absolute_change_16bit=round(float(difference), 3), proof_crop=proof,
                   no_model_render=True, tiff_pixel_exact=True, original_unchanged=True)


def _replay(args, work):
    from tone_relay.relight import decode_studio_lighting
    manager = configure_store(work)
    manager.directory(DEPTH_FP32).parent.mkdir()
    manager.directory(DEPTH_FP32).symlink_to(args.depth.resolve(), target_is_directory=True)
    manager.activate(DEPTH_FP32)
    assert manager.active('subject') is SUBJECT
    baseline = json.loads((args.comparison / 'baseline.json').read_text())
    cube = build_cube()
    for entry, (_, file, *_rest) in zip(baseline['photos'], CASES):
        image = load_photo(args.photos / file).image
        _, shafts = decode_studio_lighting({'light_shafts': entry['settings']})
        pixels = render_color(image, cube, Optics(light_shafts=shafts), use_gpu=False)
        assert _pixel_hash(pixels) == entry['output_sha256']
        tifffile.imwrite(args.comparison / f"{entry['scene']}-replay.tiff", pixels, photometric='rgb')
        yield dict(scene=entry['scene'], pixel_exact=True, output_sha256=entry['output_sha256'])

    image = load_photo(args.photos / CASES[2][1]).image
    shafts = replace(SHAFT_PRESETS[4][1], use_depth=True, protect_subject=True)
    settings = Optics(light_shafts=shafts)
    changed = replace(settings, light_shafts=replace(shafts, amount=.55))
    renderer = PreviewRenderer(scopes=False)
    (first, *_, matte_first), cold = _seconds(lambda: _preview(renderer, image, settings))
    (second, *_, matte_later), warm = _seconds(lambda: _preview(renderer, image, changed))
    assert not np.array_equal(first, second)
    assert matte_first['_relight_depth'] is matte_later['_relight_depth']
    assert matte_first['subject'] is matte_later['subject']
    yield dict(scene='optional depth and subject on backlit portrait', changed_pixels=True,
               depth_provider=matte_first['_relight_backend'], both_arrays_reused=True,
               first_ms=_millis(cold), subsequent_parameter_ms=_millis(warm))


def _raw_current(args, work):
    cube = build_cube()
    settings = Optics(light_shafts=replace(SHAFT_PRESETS[0][1], x=-.12, y=.08, azimuth=41))
    for name in RAW_CASES:
        source = args.raw / name
        original = _hash(source)
        photo, decode = _seconds(lambda: load_photo(source))
        pixels, render = _seconds(lambda: render_color(photo.image, cube, settings, workers=2, use_gpu=False))
        assert not np.array_equal(pixels, photo.image)
        size, digest = pixels.shape, _pixel_hash(pixels)
        del photo, pixels
        (exported,), export = _seconds(lambda: export_photo(source, work, source.stem, Formats(tiff=True),
                                                           cube, settings, render_workers=2))
        stored = tifffile.imread(exported)
        assert stored.shape == size and _pixel_hash(stored) == digest
        assert _hash(source) == original
        exported.unlink()
        del stored
        yield dict(file=name, input_sha256=original, output_sha256=digest, shape=size, settings=asdict(settings.light_shafts),
                   decode_ms=_millis(decode), render_ms=_millis(render), export_ms=_millis(export), threads=2,
                   cumulative_process_peak_rss_mib=_peak_rss_mib(), tiff_pixel_exact=True, original_unchanged=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('baseline', 'replay', 'candidate', 'raw'))
    parser.add_argument('photos', type=Path)
    parser.add_argument('comparison', type=Path)
    parser.add_argument('--depth', type=Path)
    parser.add_argument('--raw', type=Path)
    args = parser.parse_args()
    if args.mode == 'raw' and args.raw is None:
        parser.error('Supply the locked RAW fixtures with --raw')
    if args.mode in ('baseline', 'replay') and args.depth is None:
        parser.error('Supply the verified FP32 depth assets with --depth')
    if args.mode != 'raw':
        for scene, filename, *_ in CASES:
            if _hash(args.photos / filename) != PHOTO_PINS[scene]:
                raise ValueError(f'Unexpected photo digest: {filename}')
    args.comparison.mkdir(parents=True, exist_ok=True)
    cv2.setNumThreads(1)
    accelerator.set_enabled(False)
    with TemporaryDirectory() as directory:
        work = Path(directory)
        action = {'baseline': _photo_baseline, 'replay': _replay, 'candidate': _photo_candidate, 'raw': _raw_current}
        cpu = dict(os=platform.system(), arch=platform.machine(), cpu=_cpu_name(), python=platform.python_version(),
                   numpy=np.__version__, opencv=cv2.__version__, onnxruntime=ort.__version__, opencv_threads=1,
                   openmp_threads=os.getenv('OMP_NUM_THREADS'))
        result = dict(git_sha=subprocess.check_output(('git', 'rev-parse', 'HEAD'), text=True).strip(), **cpu)
        entries = list(action[args.mode](args, work))
        result.update(cumulative_process_peak_rss_mib=_peak_rss_mib())
        key = 'raw' if args.mode == 'raw' else 'photos'
        if args.mode in ('baseline', 'replay'):
            result.update(depth=DEPTH_FP32.version, depth_hashes=[file.sha256 for file in DEPTH_FP32.files],
                          subject=SUBJECT.version, subject_hash=SUBJECT.files[0].sha256)
        result[key] = entries
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
