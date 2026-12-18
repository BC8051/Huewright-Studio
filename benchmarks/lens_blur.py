"""Measure registered Lens Blur models and rendered TIFFs. Keep all photos outside Git."""
import argparse
from dataclasses import asdict, replace
from hashlib import file_digest, sha256
import json
from pathlib import Path
import platform
import subprocess
import sys
from time import perf_counter

import cv2
import numpy as np
import tifffile

from tone_relay.color import build_cube
from tone_relay.color_gpu import accelerator
from tone_relay.exports import Formats, export_photo
from tone_relay.imaging import Optics, load_photo, resize_photo
from tone_relay.lens_analysis import analyze
from tone_relay.lens_blur import LensBlur, SHAPES, focus_range
from tone_relay.model_store import configure_store, DEPTH_FP32, DEPTH_Q4, SUBJECT, MODNET, BIREFNET
from tone_relay.preview import PreviewRenderer
from tone_relay.retouch import Retouch


def measure(call):
    start = perf_counter()
    result = call()
    return result, round(1000*(perf_counter() - start), 2)


def digest(p):
    with p.open('rb') as f:
        return file_digest(f, 'sha256').hexdigest()


def peak():
    if sys.platform == 'win32':
        return None
    import resource
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (2**20 if sys.platform == 'darwin' else 1024))


def stats(times):
    return dict(samples_ms=times, median_ms=float(np.median(times)), p95_ms=round(float(np.percentile(times, 95)), 2))


def run(args):
    configure_store(args.models)
    cv2.setNumThreads(2)
    accelerator.enabled = False
    args.out.mkdir(exist_ok=True, parents=True)
    name = args.photo.stem
    original = digest(args.photo)
    s = LensBlur(enabled=True, depth_model=(DEPTH_Q4 if args.q4 else DEPTH_FP32).version,
                 subject_model=(BIREFNET if args.biref else SUBJECT).version, boost=.35,
                 alpha_model=MODNET.version if args.matte else '')
    metadata = dict(source_sha256=original, commit=subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
                    platform=platform.platform(), python=platform.python_version(), cv2=cv2.__version__,
                    settings=asdict(s), optics='CPU')
    if args.raw:
        def export():
            return export_photo(args.photo, args.out, name + '-lens', Formats(tiff=True), build_cube(), Optics(lens=s))
        (out,), elapsed = measure(export)
        with tifffile.TiffFile(out) as tif:
            page = tif.pages[0]
            assert page.dtype == np.uint16 and page.shape[-1] == 3
            pixels = page.asarray()
        assert pixels.min() < pixels.max()
        metadata.update(export_ms=elapsed, shape=pixels.shape, output_pixels=sha256(pixels).hexdigest())
    else:
        rgb = load_photo(args.photo).image
        maps, cold = measure(lambda: analyze(rgb, s))
        interval = focus_range(maps.depth, s, maps.subject)
        renderer = PreviewRenderer(scopes=False)
        live = PreviewRenderer(live=True)
        def render(r, amount, cached=None):
            return r.render(rgb, (None,), Optics(lens=replace(s, amount=amount)), Retouch(), (), None, cached_ai=cached)
        (output, *_, cache), first = measure(lambda: render(renderer, .5))
        assert not np.array_equal(output, rgb)
        assert np.array_equal(output, maps.render(rgb, s))
        times, drag = [], []
        for i in range(args.repeat):
            amount = .45 + .01*i
            (_, *_, repeated), elapsed = measure(lambda: render(renderer, amount))
            assert repeated['_lens'] is cache['_lens']
            times.append(elapsed)
            _, elapsed = measure(lambda: render(live, amount, cache))
            drag.append(elapsed)
        metadata.update(analysis_ms=cold, first_preview_ms=first, inference=maps.backends, focus=interval,
                        settled=stats(times), live=stats(drag), shape=rgb.shape, output_pixels=sha256(output).hexdigest())
        for suffix, data in [('input', rgb), ('lens', output), ('depth', maps.render(rgb, s, visualize=True))]:
            tifffile.imwrite(args.out / f'{name}-{suffix}.tif', data, photometric='rgb')
        if args.proofs:
            for shape in SHAPES:
                bokeh = maps.render(rgb, replace(s, shape=shape))
                tifffile.imwrite(args.out / f'{name}-{shape}.tif', bokeh, photometric='rgb')
            y, x = [v//2 for v in rgb.shape[:2]]
            crop = np.s_[max(0, y-160):y+160, max(0, x-160):x+160]
            tifffile.imwrite(args.out / f'{name}-crop.tif', np.hstack([rgb[crop], output[crop]]), photometric='rgb')
    assert digest(args.photo) == original
    metadata.update(original_unchanged=True, peak_rss_mib=peak())
    print(json.dumps(metadata, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('photo', type=Path)
    parser.add_argument('models', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('--repeat', type=int, default=5)
    for flag in ('raw', 'q4', 'biref', 'matte', 'proofs'):
        parser.add_argument('--'+flag, action='store_true')
    run(parser.parse_args())
