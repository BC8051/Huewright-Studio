"""Exercise the real edit and export paths. The clean suite does not need weights."""
from base64 import b64encode
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
import tifffile

from tone_relay.color import build_cube
from tone_relay.edit_state import EditSettings, decode_state, encode_state
from tone_relay.exports import Formats, export_photo
from tone_relay.imaging import Optics, render_color
from tone_relay.lens_analysis import analyze, device_plane, LensMaps
from tone_relay.lens_blur import LensBlur, Correction
from tone_relay.model_store import DEPTH_FP32, SUBJECT
from tone_relay.preview import PreviewRenderer
from tone_relay.retouch import Retouch


class Workflow(unittest.TestCase):
    def setUp(self):
        self.source = np.random.default_rng(9).integers(0, 65536, (94, 152, 3), np.uint16)
        self.depth = np.tile(np.linspace(0., 1., 30, dtype=np.float32), (18, 1))
        self.subject = (self.depth > .7).astype(np.float32)
        self.s = LensBlur(enabled=True, depth_model=DEPTH_FP32.version, subject_model=SUBJECT.version)
        self.maps = LensMaps(self.depth, self.subject, None, ('CPU', 'CPU', None), ())
        self.optics = Optics(lens=self.s)

    def test_off_and_zero_never_load_models(self):
        with patch('tone_relay.lens_analysis.analyze') as ai:
            for s in (LensBlur(), replace(self.s, amount=0)):
                self.assertIs(render_color(self.source, build_cube(), Optics(lens=s)), self.source)
            ai.assert_not_called()

    def test_settings_preview_and_tiff(self):
        s = replace(self.s, strokes=(Correction('focus', ((.3, .5), (.4, .6))),))
        state = EditSettings(optics=Optics(lens=s))
        self.assertEqual(decode_state(encode_state(state)).optics, state.optics)
        with TemporaryDirectory() as tmp, patch('tone_relay.lens_analysis.analyze', return_value=self.maps):
            path = Path(tmp) / 'original.tif'
            tifffile.imwrite(path, self.source, photometric='rgb')
            digest = sha256(path.read_bytes()).digest()
            renderer = PreviewRenderer(scopes=False)
            args = self.source, (None,), state.optics, Retouch(), (), None
            normal = renderer.render(*args)[0]
            viz = renderer.render(*args, lens_view=True)[0]
            self.assertFalse(np.array_equal(normal, self.source))
            self.assertFalse(np.array_equal(normal, viz))
            result, = export_photo(path, tmp, 'out', Formats(tiff=True), build_cube(), state.optics, state=state)
            np.testing.assert_array_equal(tifffile.imread(result), normal)
            self.assertEqual(digest, sha256(path.read_bytes()).digest())

    def test_cache_and_failure_recovery(self):
        from tone_relay.lens_analysis import configure_analysis_cache
        configure_analysis_cache(None)       # counts model calls: the app's disk cache would answer instead
        def select(family, version):
            return (DEPTH_FP32 if family == 'depth' else SUBJECT), version
        with patch('tone_relay.lens_analysis._registered', side_effect=select), \
                patch('tone_relay.lens_analysis.depth_map', side_effect=[RuntimeError('retry'),
                      (self.depth, 'CPU'), (self.depth, 'CPU')]) as depth, \
                patch('tone_relay.lens_analysis.subject_probability',
                      return_value=(self.subject, 'CPU', SUBJECT)) as subject:
            renderer = PreviewRenderer(scopes=False)
            args = (None,), self.optics, Retouch(), (), None
            # 3.0: a failed analysis costs the blur of that frame, not the preview; it is tried again the next time.
            *_, failed = renderer.render(self.source, *args)
            self.assertEqual(failed['_skipped'], {'lens': 'retry'})
            self.assertNotIn('_lens', failed)
            *_, maps = renderer.render(self.source, *args)
            PreviewRenderer(live=True).render(self.source, *args, cached_ai=maps)
            renderer.render(self.source, (None,), Optics(lens=self.s.preset('ring')), Retouch(), (), None)
            self.assertEqual((depth.call_count, subject.call_count), (2, 1))
            renderer.render(self.source.copy(), *args)
            self.assertEqual((depth.call_count, subject.call_count), (3, 2))

    def test_missing_model_and_stale_cancel(self):
        with patch('tone_relay.lens_analysis.store', return_value=None):
            self.assertRaises(ValueError, analyze, self.source, self.s)
        def cancel(event):
            if event.stage == '鏡頭模糊 · CPU':
                raise InterruptedError
        with patch('tone_relay.lens_analysis.analyze', return_value=self.maps):
            self.assertRaises(InterruptedError, PreviewRenderer().render, self.source, (None,),
                              self.optics, Retouch(), (), None, progress=cancel)

    def test_embedded_depth_orientation_and_contract(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'image.jpg'
            data = BytesIO()
            Image.fromarray(np.tile(np.arange(16, dtype=np.uint8)*17, (8, 1))).save(data, 'PNG')
            xmp = ('<d xmlns:g="http://ns.google.com/photos/1.0/depthmap/" g:Format="RangeInverse" '
                   'g:Near="0.2" g:Far="8" g:Mime="image/png" g:Data="' +
                   b64encode(data.getvalue()).decode() + '"/>')
            meta = Image.Exif()
            meta[274] = 6
            image = Image.new('RGB', (64, 32))
            image.save(path, exif=meta, xmp=xmp.encode())
            z = device_plane(path, (64, 32))
            self.assertEqual(z.shape, (16, 8))
            self.assertGreater(z[0, 0], z[-1, 0])
            self.assertRaises(ValueError, device_plane, path, (32, 64))
            image.save(path)
            self.assertRaises(ValueError, device_plane, path, (32, 64))

    def test_lens_cancel_removes_staging(self):
        with TemporaryDirectory() as tmp, patch('tone_relay.lens_analysis.analyze', return_value=self.maps):
            path = Path(tmp)/'source.tif'
            tifffile.imwrite(path, self.source, photometric='rgb')
            digest = sha256(path.read_bytes()).digest()
            for at in ('鏡頭模糊 · CPU', '正在整理輸出檔案'):
                def stop(message):
                    if message.startswith(at):
                        raise InterruptedError()
                with self.assertRaises(InterruptedError):
                    export_photo(path, tmp, 'out', Formats(tiff=True, png=True), build_cube(),
                                 self.optics, progress=stop)
                self.assertEqual(list(Path(tmp).iterdir()), [path])
                self.assertEqual(sha256(path.read_bytes()).digest(), digest)

    def test_independent_masks_and_depth_precede_defocus(self):
        with patch('tone_relay.imaging.resolve_render_mattes', return_value={}) as masks, \
                patch('tone_relay.imaging.resolve_render_depth', return_value=(None, None)) as depth:
            result = render_color(self.source, build_cube(), self.optics, lens_maps=self.maps)
            self.assertFalse(np.array_equal(result, self.source))
            for call in (masks, depth):
                self.assertEqual(call.call_count, 1)
                self.assertIs(call.call_args.args[0], self.source)

    def test_live_rejects_wrong_maps_and_lru_is_bounded(self):
        renderer, live = PreviewRenderer(scopes=False), PreviewRenderer(live=True)
        args = (None,), self.optics, Retouch(), (), None
        sources = [self.source.copy() for _ in range(5)]
        with patch('tone_relay.lens_analysis.analyze', return_value=self.maps):
            *_, planes = renderer.render(sources[0], *args)
            self.assertIs(live.render(sources[0], *args, cached_ai=planes)[-1]['_lens'], self.maps)
            self.assertNotIn('_lens', live.render(sources[1], *args, cached_ai=planes)[-1])
            changed = Optics(lens=replace(self.s, depth_model='replacement'))
            self.assertNotIn('_lens', live.render(sources[0], (None,), changed, *args[2:], cached_ai=planes)[-1])
            for source in sources[1:]:
                renderer.render(source, *args)
            self.assertLessEqual(len(renderer.lens_cache), 3)
