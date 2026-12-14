"""Require the extracted Studio package to actually render through Native CPU.

The same-platform comparison runs the binding directly in a second interpreter:
it tests the integration without imposing floating-point equality across CPUs.
"""
from concurrent.futures import CancelledError
from dataclasses import replace
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event

FIXTURES = {
    '70D-full.CR2': ('00e42517013bd043b7145001399bbc320a8ff235a6dcd16033580d8a130bee1e', (3670, 5496, 3)),
    'X-T5.RAF': ('b2a067e7fda16338f15c2532caa12b238b2415dc1c75a96a6d24d3445cfd0ae3', (5178, 7752, 3)),
    'a7RV-lossless-large.ARW': ('c294c388ad9bccbee169f87b9ceb661001515fb039d63f587dcabba76df5636d', (6374, 9566, 3)),
}


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def digest(image):
    return hashlib.sha256(memoryview(image).cast('B')).hexdigest()


def reference(extension, path):
    import numpy as np
    spec = importlib.util.spec_from_file_location('_tonerelay_raw', extension)
    binding = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(binding)
    assert binding.studio_highlight_available()
    binding.set_studio_filter_threads(1)
    raw = binding.RawSession(path)
    meta = raw.metadata()
    assert meta['decoder'].startswith('0.22.2'), meta['decoder']
    assert meta['cfa'] == ('X-Trans' if path.suffix == '.RAF' else 'Bayer')
    scene = raw.develop(method='edge', recovery=.8, wb=None, threads=4)
    del raw
    image = scene.render(ev=None, shadows=0., preview_side=0)
    assert image.dtype == np.uint16 and tuple(image.shape) == FIXTURES[path.name][1]
    assert image.max() > image.min()
    print(digest(image), flush=True)


def check(fixtures, *, source=False):
    import numpy as np
    import tifffile
    from tone_relay import native_f
    from tone_relay.imaging import load_photo
    from tone_relay.color import build_cube
    from tone_relay.color_gpu import accelerator
    from tone_relay.edit_state import EditSettings, decode_state, encode_state
    from tone_relay.raw_engine import RawOptions
    from tone_relay.exports import export_photo, Formats
    assert RawOptions().engine == 'legacy'
    assert native_f.available()
    extension = native_f._extension()
    if not source:
        resources = Path.cwd().resolve()
        assert (resources / 'BUILD_INFO.json').is_file()
        assert extension.parent == resources / 'native_f_runtime'
        assert Path(native_f.__file__).resolve().parent == resources / 'tone_relay'
        assert (resources / 'Native-F-Notices' / 'LibRaw-0.22.2.tar.gz').is_file()
        manifest = json.loads((resources / 'Native-F-Notices' / 'manifest.json').read_text())
        assert manifest['arch'] == platform.machine().lower()
        assert sorted(manifest['runtime']) == sorted(p.name for p in extension.parent.iterdir())
    accelerator.set_enabled(False)
    print('Native F:', platform.system(), platform.machine(), 'binding SHA256:', sha(extension), flush=True)
    state = EditSettings(raw=RawOptions('native_f'))
    assert decode_state(encode_state(state)).raw == state.raw
    for name, (raw_sha, shape) in FIXTURES.items():
        with TemporaryDirectory(prefix='studio-f-check-') as temp:
            folder = Path(temp)
            path = fixtures / name
            assert sha(path) == raw_sha
            assert '_tonerelay_raw' not in sys.modules
            expected = subprocess.check_output(
                [sys.executable, '-I', '-B', '-X', 'utf8', str(Path(__file__).resolve()),
                 '--reference', str(extension), str(path)], text=True, timeout=600).strip()
            preview = load_photo(path, 1280, raw_options=state.raw)
            diag = preview.diagnostics
            assert diag and diag.method.startswith(native_f.NAME) and not diag.fallback, diag
            assert preview.size == shape[:2][::-1] and diag.mask is not None
            assert max(preview.image.shape) == 1280 and preview.image.dtype == np.uint16
            output, = export_photo(path, folder, 'integrated', Formats(tiff=True), build_cube(), state=state)
            with tifffile.TiffFile(output) as tiff:
                page = tiff.pages[0]
                assert page.dtype == np.uint16 and page.shape == shape
                assert page.tags[34675].value[36:40] == b'acsp'
                assert digest(page.asarray()) == expected, 'Unexpected transformation or silent fallback'
            if name == '70D-full.CR2':
                wb = load_photo(path, 1280, raw_options=replace(state.raw, wb_kelvin=4600))
                assert wb.as_shot_wb.adjustable and wb.diagnostics.method.startswith(native_f.NAME)
                assert digest(wb.image) != digest(preview.image)
                cancel = Event()
                cancel.set()
                try:
                    load_photo(path, 300, raw_options=state.raw, native_cancel=cancel)
                except CancelledError:
                    pass
                else:
                    raise AssertionError('Cancelled work rendered')
                for options in (replace(state.raw, noise=.1), replace(state.raw, method='ahd')):
                    try:
                        load_photo(path, raw_options=options)
                    except ValueError as error:
                        assert 'Native F' in str(error)
                    else:
                        raise AssertionError('Unsupported mode exported as Native F')
                for engine in ('legacy', 'fp32'):
                    photo = load_photo(path, 400, raw_options=RawOptions(engine))
                    assert max(photo.image.shape) == 400
                    if engine == 'fp32':
                        assert photo.diagnostics.method.startswith('FP32')
            assert sha(path) == raw_sha and '_tonerelay_raw' not in sys.modules
            print(name, shape, 'RGB16 direct = Studio ICC TIFF:', expected, 'source preserved', flush=True)
    print('Native F CPU RAW source checks passed' if source else 'Native F CPU RAW package checks passed',
          flush=True)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Checks require assertions enabled')
    if sys.argv[1] == '--reference':
        args = (Path(sys.argv[2]), Path(sys.argv[3]))
        if os.name == 'nt':
            import threading
            from concurrent.futures import ThreadPoolExecutor
            threading.stack_size(8 * 1024 * 1024)
            # Only the portable VC++ DLLs are needed; do not import Qt.
            from contextlib import ExitStack
            with ExitStack() as dirs:
                adjacent = args[0].resolve().parent
                crt = Path(sys.executable).resolve().parent / 'Lib/site-packages/PySide6'
                dirs.enter_context(os.add_dll_directory(str(adjacent)))
                if crt.is_dir():
                    dirs.enter_context(os.add_dll_directory(str(crt)))
                with ThreadPoolExecutor(max_workers=1) as worker:
                    worker.submit(reference, *args).result()
        else:
            reference(*args)
    elif len(sys.argv) == 3 and sys.argv[1] == '--source':
        check(Path(sys.argv[2]).resolve(), source=True)
    elif len(sys.argv) == 2:
        check(Path(sys.argv[1]).resolve())
    else:
        raise ValueError('Expected a pinned RAW fixture directory')
