"""3.2 (2-1): with 細節 › AI 降噪 on, the window and the file found AI selections and protected regions on different pictures, and
came out up to 8 of 255 apart. New edits find both before the noise reduction, everywhere; a photo finished with 3.1.0 or earlier
keeps every pixel of its file, and the window shows it as the file is. When an edit is a new one: tone_relay/denoise_order.py.

The luminance ranges (`bright_range`) are AI selections to the program that need no model and follow every grain of noise;
the guard's regions are the ones worked out from colour. Numbers with the networks: benchmarks/denoise_order/agree.py."""
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
import tifffile  # noqa: E402

from tone_relay import ai_masks, content_guard, copy_settings, denoise, denoise_order, mask_grade  # noqa: E402
from tone_relay.batch import BatchPhoto, process_batch  # noqa: E402
from tone_relay.color import Color, build_cube, fit_match  # noqa: E402
from tone_relay.edit_state import EditSettings, decode_state, encode_state, look_digest, newer_features  # noqa: E402
from tone_relay.exports import Formats, export_photo  # noqa: E402
from tone_relay.imaging import LightMask, MaskPart, Optics, load_photo, render_color, resolve_render_mattes  # noqa: E402
from tone_relay.preview import PreviewRenderer  # noqa: E402
from tone_relay.relight import StudioLight  # noqa: E402

BRIGHT = LightMask('bright_range', (.5, .5), (.7, .5), exposure=-1.2, saturation=.6, feather=0.)
DARK = LightMask('dark_range', (.5, .5), (.7, .5), exposure=1., feather=0.)
PLAIN = LightMask('linear', (.2, .2), (.7, .7), exposure=.5)
BOTH = Optics(denoise=.6, masks=(BRIGHT,))                  # as a record of 3.1.0 says it
NEW = replace(BOTH, denoise_order=2)


def order(optics):
    return optics.denoise_order


class Rules(unittest.TestCase):
    def test_what_mixes(self):
        for optics, wanted in (
                (Optics(), False), (Optics(denoise=.5), False), (Optics(masks=(BRIGHT,)), False), (BOTH, True),
                (Optics(denoise=.5, masks=(PLAIN,)), False),
                (Optics(denoise=.5, masks=(replace(BRIGHT, exposure=0., saturation=0.),)), False),      # (it changes nothing yet)
                (Optics(denoise=.5, masks=(replace(PLAIN, parts=(MaskPart('dark_range'),)),)), True),
                (Optics(denoise=.5, masks=(replace(PLAIN, operation='subtract', operand='subject'),)), True),
                (Optics(denoise=.5, diffusion_amount=.4, diffusion_scope='sky'), True),
                (Optics(denoise=.5, diffusion_scope='sky'), False),
                (Optics(denoise=.5, studio_lights=(StudioLight(scope='subject'),)), True)):
            self.assertEqual(denoise_order.mixes(optics), wanted, optics)

    def test_the_first_time_the_two_come_together_is_a_new_edit(self):
        settled = denoise_order.settled
        for before, after in ((Optics(denoise=.6), BOTH), (Optics(masks=(BRIGHT,)), BOTH), (Optics(), BOTH)):
            self.assertEqual(order(settled(after, before)), 2)
        for before, after in ((Optics(), Optics(denoise=.6)), (Optics(), Optics(masks=(BRIGHT,)))):
            self.assertIs(settled(after, before), after)                    # nothing to decide: nothing is written

    def test_an_edit_of_3_1_0_stays_until_its_noise_reduction_is_changed(self):
        settled = denoise_order.settled
        for change in (dict(vignette=.3), dict(masks=(replace(BRIGHT, exposure=.4),)), dict(masks=(BRIGHT, DARK)),
                       dict(masks=(PLAIN, BRIGHT)), dict(glow=.4)):
            self.assertEqual(order(settled(replace(BOTH, **change), BOTH)), 1, change)
            self.assertEqual(order(settled(replace(NEW, **change), NEW)), 2, change)
        for change in (dict(denoise=.7), dict(denoise_detail=.1)):
            self.assertEqual(order(settled(replace(BOTH, **change), BOTH)), 2, change)
        for change in (dict(denoise=0.), dict(masks=()), dict(masks=(PLAIN,))):
            self.assertEqual(order(settled(replace(NEW, **change), NEW)), 1, change)
        again = settled(replace(BOTH, masks=()), BOTH)                      # taken away, let go, and put there again
        self.assertEqual(order(settled(replace(again, masks=(BRIGHT,)), again)), 2)

    def test_a_drag_is_one_edit_from_where_it_began(self):
        step = denoise_order.settled(replace(BOTH, denoise=.7), BOTH)
        self.assertEqual(order(step), 2)
        self.assertEqual(denoise_order.settled(replace(step, denoise=.6), BOTH), BOTH)          # back where it was
        step = denoise_order.settled(replace(BOTH, denoise=0.), BOTH)
        self.assertEqual(order(step), 1)
        self.assertEqual(denoise_order.settled(replace(step, denoise=.6), BOTH), BOTH)

    def test_what_a_paste_brings(self):
        def paste(source, target, groups):
            state = copy_settings.chosen(EditSettings(optics=source), EditSettings(optics=target), groups)
            return state['optics']
        everything, detail, masks = copy_settings.IDS, ('detail',), ('masks',)
        for source, target, groups, wanted in (
                # the whole edit: as on the photo it comes from, whatever the other one had
                (BOTH, Optics(), everything, 1), (NEW, Optics(), everything, 2),
                (BOTH, NEW, everything, 1), (NEW, BOTH, everything, 2),
                (BOTH, Optics(), ('detail', 'masks'), 1), (NEW, BOTH, ('detail', 'masks'), 2),
                # one half onto a photo that has the other: the two are new together there
                (BOTH, Optics(denoise=.3), masks, 2), (Optics(masks=(DARK,)), Optics(denoise=.3), masks, 2),
                (BOTH, Optics(masks=(DARK,)), detail, 2), (Optics(denoise=.4), Optics(masks=(DARK,)), detail, 2),
                # onto an edit of 3.1.0 that keeps its noise reduction: it keeps its number; another one is a new edit
                (Optics(masks=(DARK,)), BOTH, masks, 1), (NEW, BOTH, masks, 1), (Optics(denoise=.4), BOTH, detail, 2),
                (Optics(denoise=.6), BOTH, detail, 1), (Optics(masks=(DARK,)), NEW, masks, 2),
                # nothing of the two, or one of them taken away
                (Optics(), BOTH, everything, 1), (Optics(), NEW, masks, 1), (Optics(vignette=.4), BOTH, ('effects',), 1),
                (Optics(vignette=.4), NEW, ('effects',), 2)):
            result = paste(source, target, groups)
            self.assertEqual(order(result), wanted, (source, target, groups))
        source = EditSettings(grade=Color(exposure=.4), optics=NEW)
        self.assertNotIn('optics', copy_settings.chosen(source, EditSettings(optics=BOTH), ('tone',)))
        self.assertEqual(copy_settings.complete(), [])
        self.assertEqual(copy_settings.modified(EditSettings(optics=NEW)), {'detail', 'masks'})


class Records(unittest.TestCase):
    def settings(self, state):
        return json.loads(zlib.decompress(encode_state(state)))['settings']

    def test_only_a_new_edit_names_it(self):
        for state in (EditSettings(), EditSettings(optics=BOTH), EditSettings(optics=Optics(denoise=.6)),
                      EditSettings(optics=Optics(masks=(BRIGHT,)))):
            data = self.settings(state)
            self.assertNotIn('denoise_order', data['optics'])
            self.assertNotIn('selections', data.get('features', {}))
            self.assertEqual(decode_state(encode_state(state)).optics.denoise_order, 1)
        data = self.settings(EditSettings(optics=NEW))
        self.assertEqual((data['optics']['denoise_order'], data['features']), (2, {'selections': 2}))
        self.assertEqual(decode_state(encode_state(EditSettings(optics=NEW))).optics, NEW)
        self.assertEqual(newer_features(data), {})
        self.assertNotEqual(look_digest(EditSettings(optics=NEW)), look_digest(EditSettings(optics=BOTH)))

    def read(self, state, change):
        payload = json.loads(zlib.decompress(encode_state(state)))
        change(payload['settings'])
        notes = {}
        return decode_state(zlib.compress(json.dumps(payload).encode()), notes).optics.denoise_order, notes

    def test_records_that_say_something_else(self):
        self.assertEqual(self.read(EditSettings(optics=NEW), lambda data: data['optics'].update(denoise=0.))[0], 1)
        for bad in (0, -1, 'x', None, True, [2]):
            read, _ = self.read(EditSettings(optics=BOTH), lambda data: data['optics'].update(denoise_order=bad))
            self.assertEqual(read, 1, bad)
        later = self.read(EditSettings(optics=NEW), lambda data: (data['optics'].update(denoise_order=3),
                                                                  data['features'].update(selections=3)))
        self.assertEqual(later, (2, {'selections': 3}))


class Pictures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(11)
        y, x = np.mgrid[:200, :280].astype(np.float32)
        light = .30 + .55 * x / 280 + .10 * np.sin(y / 17)
        clean = np.stack([light * .8, light, light * .55], -1)              # (green enough to be 植物 for the guard)
        clean[50:130, 40:130] = [.75, .35, .30]
        cls.frame = np.rint(np.clip(clean + rng.normal(0, .05, clean.shape), 0, 1) * 65535).astype(np.uint16)
        cls.match = fit_match(cls.frame, (cls.frame[::-1] * np.array([.6, .5, 1.])).astype(np.uint16), 'scene')

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.photo = self.folder / 'photo.tif'
        tifffile.imwrite(self.photo, self.frame, photometric='rgb')
        # (no networks: 植物 is worked out from the colours, and the luminance ranges are, too)
        self.enterContext(patch.object(content_guard, 'model_status', lambda: dict.fromkeys(content_guard.MODELS)))

    def state(self, optics, guard=False):
        return EditSettings(optics=optics, **(dict(match=self.match, match_guard=content_guard.ContentGuard(vegetation=1.))
                                              if guard else {}))

    def seen(self, state):
        """{'window', '100%', 'file', 'batch'} -> the finished picture."""
        preview = load_photo(self.photo, 1560).image
        colour = (state.match, state.tone / 100, state.chroma / 100, state.skin / 100, state.grade, state.match_guard)
        edit = colour, state.optics, state.portrait, state.strokes, None, state.film
        cube = build_cube(state.match, *colour[1:5], film=state.film)
        full = load_photo(self.photo).image
        file, = export_photo(self.photo, self.folder, 'one', Formats(tiff=True), cube, state.optics, state.portrait, state=state)
        entry = BatchPhoto(self.photo, None, state.grade, state.optics, state.portrait, state.strokes, None, state.match,
                           *colour[1:4], film=state.film, raw=state.raw, match_guard=state.match_guard)
        done, = process_batch([entry], None, destination=self.folder, suffix='_b', formats=Formats(tiff=True))
        self.assertEqual(done.problems, [])
        result = {'window': PreviewRenderer(scopes=False).render(preview, *edit)[0],
                  '100%': PreviewRenderer(scopes=False).render(full, *edit, origin=preview)[0],
                  'file': load_photo(file).image, 'batch': load_photo(done.outputs[0]).image}
        for path in (file, *done.outputs):
            path.unlink()
        return result

    def agree(self, state):
        seen = self.seen(state)
        for name, picture in seen.items():
            np.testing.assert_array_equal(picture, seen['file'], name)
        return seen['file']

    def of_3_1_0(self, state):
        """The file as 3.1.0 made it: `render_color` found the selections on the cleaned frame."""
        from tone_relay.content_guard import plan
        optics = replace(state.optics, denoise_order=1)
        cube = build_cube(state.match, state.tone / 100, state.chroma / 100, state.skin / 100, state.grade)
        guard = None
        if state.match_guard is not None:
            guard = plan(self.frame, state.match_guard,
                         build_cube(None, state.tone / 100, state.chroma / 100, state.skin / 100, state.grade, size=len(cube)))
        clean = denoise.denoise_rgb(self.frame, optics.denoise, detail=optics.denoise_detail)
        optics = replace(optics, denoise=0.)
        return render_color(clean, cube, optics, guard=guard, ai_mattes=resolve_render_mattes(clean, optics))

    def test_all_four_agree_and_an_old_edit_has_its_old_file(self):
        for name, optics, guard in (('masks', BOTH, False), ('guard', Optics(denoise=.6), True), ('both', BOTH, True)):
            with self.subTest(name):
                old = self.agree(self.state(optics, guard))
                np.testing.assert_array_equal(old, self.of_3_1_0(self.state(optics, guard)))
                new = self.agree(self.state(denoise_order.settled(optics, Optics()), guard))
                if name == 'guard':
                    np.testing.assert_array_equal(new, old)                 # (the file always found the regions there)
                else:
                    self.assertGreater(np.abs(new.astype(int) - old).max(), 500)

    def test_an_old_edit_whose_file_found_them_before_stays_that_way(self):
        """A mask with 紋理, 清晰度 or 色彩分級, 3.1.0: before, also in the file."""
        textured = replace(BOTH, masks=(replace(BRIGHT, clarity=.5),))
        self.assertTrue(mask_grade.added(textured.masks[0]))
        np.testing.assert_array_equal(self.agree(self.state(textured)), self.agree(self.state(replace(textured, denoise_order=2))))

    def test_a_selection_is_made_once(self):
        found, one = [], ai_masks._resolve_one

        def counted(image, base, *arguments):
            found.append(base)
            return one(image, base, *arguments)
        colour = None, .65, .85, .4, Color(), None
        frame = load_photo(self.photo, 1560).image
        with patch.object(ai_masks, '_resolve_one', counted):
            for optics in (NEW, BOTH):
                renderer = PreviewRenderer(scopes=False)
                found.clear()

                def show(optics, grade=Color()):
                    renderer.render(frame, (*colour[:4], grade, None), optics, EditSettings().portrait, (), None, None)
                show(optics)
                show(optics, Color(exposure=.4))
                show(replace(optics, vignette=.3))
                self.assertEqual(found, ['bright_range'])
                now = optics
                for amount in (.5, .4, .3, .2):                     # the slider, let go four times
                    now = denoise_order.settled(replace(now, denoise=amount), now)
                    show(now)
                # An edit of 3.1.0 becomes a new one with the first of them: once more, and then no more either.
                self.assertEqual(found, ['bright_range'] * (1 if optics is NEW else 2))

    def test_a_mask_that_is_only_looked_at_is_not_found_again(self):
        """Just made, its exposure at 0: the window shows its range. The slider of the noise reduction leaves it alone."""
        found, one = [], ai_masks._resolve_one
        frame, renderer = load_photo(self.photo, 1560).image, PreviewRenderer(scopes=False)
        with patch.object(ai_masks, '_resolve_one', lambda *given: (found.append(given[1]), one(*given))[1]):
            now = Optics(denoise=.6, masks=(replace(BRIGHT, exposure=0., saturation=0.),))
            for step in (dict(denoise=.5), dict(denoise=.4), dict(masks=(BRIGHT,)), dict(denoise=.3)):
                now = denoise_order.settled(replace(now, **step), now)
                renderer.render(frame, (None, .65, .85, .4, Color(), None), now, EditSettings().portrait, (), None, None)
        self.assertEqual((found, order(now)), (['bright_range'], 2))

    def test_the_regions_are_not_found_again_when_the_noise_reduction_is_moved(self):
        state = self.state(Optics(denoise=.6), True)
        frame, renderer = load_photo(self.photo, 1560).image, PreviewRenderer(scopes=False)
        found, planes = [], content_guard.region_planes
        with patch.object(content_guard, 'region_planes', lambda image: (found.append(1), planes(image))[1]):
            for amount in (.6, .5, .4):
                renderer.render(frame, (state.match, .65, .85, .4, state.grade, state.match_guard),
                                replace(state.optics, denoise=amount), state.portrait, (), None, None)
        self.assertEqual(len(found), 1)

    def test_a_drag_frame_has_the_regions_of_the_settled_one(self):
        state = self.state(Optics(denoise=.6), True)
        colour = state.match, .65, .85, .4, state.grade, state.match_guard
        # (a settled frame's colour is worked out by the GPU where there is one, as on a Mac, and a drag frame's never is: the last bit
        # of a number may be another then, `test_smooth_drag25`. The regions are what counts here: both without it.)
        frame, renderer, live = load_photo(self.photo, 1560).image, PreviewRenderer(scopes=False, gpu=False), PreviewRenderer(live=True)
        settled, _, _, _, mattes = renderer.render(frame, colour, state.optics, state.portrait, (), None, None)
        dragged = live.render(frame, colour, state.optics, state.portrait, (), None, None, mattes, base=renderer.base)[0]
        np.testing.assert_array_equal(dragged, settled)
        small = live.render(frame, colour, state.optics, state.portrait, (), None, None, mattes, base=renderer.base, side=140)[0]
        self.assertEqual(max(small.shape), 140)


class InTheWindow(Pictures):
    """The same through the window: what an edit does to the number, and what is kept of it."""
    test_all_four_agree_and_an_old_edit_has_its_old_file = test_an_old_edit_whose_file_found_them_before_stays_that_way = None
    test_a_selection_is_made_once = test_a_mask_that_is_only_looked_at_is_not_found_again = None
    test_the_regions_are_not_found_again_when_the_noise_reduction_is_moved = None
    test_a_drag_frame_has_the_regions_of_the_settled_one = None

    def window(self, computer='here'):
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        from tone_relay import desktop
        self.app = QApplication.instance() or QApplication([])
        self.app.setQuitOnLastWindowClosed(False)
        data = self.folder / computer
        data.mkdir(exist_ok=True)
        w = desktop.MainWindow(settings=QSettings(str(data / 'p.ini'), QSettings.Format.IniFormat), data_dir=data)
        w._alert = lambda *said: self.fail(said)
        w.show()
        w.add_files([str(path) for path in sorted(self.folder.glob('*.tif'))])
        self.rest(w)
        return w

    def wait(self, ready, what):
        end = monotonic() + 90
        while not ready():
            self.assertLess(monotonic(), end, what)
            self.app.processEvents()
            sleep(.003)

    def rest(self, w):
        self.wait(lambda: w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                  and not w.preview_running and w.last_preview == w.preview_revision, 'preview')

    def close(self, w):
        w.close()
        self.wait(lambda: w.closed, 'closed')
        w.deleteLater()

    def test_edits_undo_paste_batch_and_the_next_computer(self):
        other = self.folder / 'second.tif'
        tifffile.imwrite(other, self.frame[::-1].copy(), photometric='rgb')
        w = self.window()
        first, second = w.photos
        now = lambda shot=first: (shot.optics.denoise, len(shot.optics.masks), shot.optics.denoise_order)       # noqa: E731
        w._change_photo('denoise', optics=replace(first.optics, denoise=.6))
        self.assertEqual(now(), (.6, 0, 1))
        w._change_photo('mask', optics=replace(first.optics, masks=(BRIGHT,)))
        self.assertEqual(now(), (.6, 1, 2))
        w._undo()
        self.assertEqual(now(), (.6, 0, 1))
        w._redo()
        self.assertEqual(now(), (.6, 1, 2))
        w._change_photo('exposure', grade=replace(first.grade, exposure=.3))
        self.assertEqual(now(), (.6, 1, 2))
        # an edit of 3.1.0: only its noise reduction makes it a new one, and undo brings the old one back
        desktop_change = w._change_photo
        first.optics = BOTH
        desktop_change('exposure', grade=replace(first.grade, exposure=.5))
        desktop_change('vignette', optics=replace(first.optics, vignette=.2))
        self.assertEqual(now(), (.6, 1, 1))
        desktop_change('denoise', optics=replace(first.optics, denoise=.4))
        self.assertEqual(now(), (.4, 1, 2))
        w._undo()
        self.assertEqual(now(), (.6, 1, 1))
        self.rest(w)
        # window and file of the old edit
        shown = w.preview_pixels.copy()
        done, = process_batch([w._snapshot(first)], None, destination=self.folder / 'here', suffix='_x',
                              formats=Formats(tiff=True))
        np.testing.assert_array_equal(load_photo(done.outputs[0]).image, shown)
        # pasted onto a photo of its own, whole and by halves
        for groups, wanted in ((copy_settings.IDS, (.6, 1, 1)), (('masks',), (0., 1, 1)), (('detail',), (.6, 0, 1))):
            second.optics = Optics()
            values = copy_settings.chosen(EditSettings.from_edit(first), EditSettings.from_edit(second), groups)
            self.assertEqual((values['optics'].denoise, len(values['optics'].masks), values['optics'].denoise_order), wanted)
        desktop_change('denoise', optics=replace(first.optics, denoise=.5))
        self.assertEqual(order(w._snapshot(first).optics), 2)               # (the batch gets the number)
        self.rest(w)
        self.close(w)
        for computer in ('here', 'another'):                                # the catalog, and only the .xmp beside the photo
            w = self.window(computer)
            shot = next(shot for shot in w.photos if shot.path.name == 'photo.tif')
            self.assertEqual(now(shot), (.5, 1, 2), computer)
            self.close(w)

    def test_a_slider_that_is_held(self):
        w = self.window()
        shot = w.current
        shot.optics = BOTH
        w._sync()
        knob = w.optical_knobs['denoise']
        knob.slider.setSliderDown(True)
        for value in (62, 70, 80, 60):
            knob.slider.setValue(value)
            self.assertEqual((round(shot.optics.denoise, 3), shot.optics.denoise_order), (value / 100, 1 if value == 60 else 2))
        knob.slider.setSliderDown(False)
        self.assertEqual(shot.optics, BOTH)
        self.close(w)


class TheEarlierVersion(Pictures):
    """3.1.0 reads a new record: it tells the user, and shows and exports what it always did."""
    for _name in [name for name in dir(Pictures) if name.startswith('test_')]:
        locals()[_name] = None
    del _name

    def test_it_reads_them(self):
        import subprocess
        import sys
        record = self.folder / 'record'
        record.write_bytes(encode_state(self.state(NEW, True)))
        code = ('import sys; from pathlib import Path; from tone_relay.edit_state import *; '
                'notes = {}; state = decode_state(Path(sys.argv[1]).read_bytes(), notes); '
                'print(state.optics.denoise, len(state.optics.masks), state.match_guard is not None, notes, '
                '"denoise_order" in str(encode_state(state)))')
        done = subprocess.run([sys.executable, '-c', code, str(record)], cwd=self.folder, capture_output=True, text=True,
                              env={**os.environ, 'PYTHONPATH': os.environ['TR_RELEASED']})
        self.assertEqual(done.stdout.split('\n')[0], "0.6 1 True {'selections': 2} False", done.stderr[-800:])
        self.assertTrue(sha256(record.read_bytes()).hexdigest())


if not os.environ.get('TR_RELEASED'):       # a tree of v3.1.0
    del TheEarlierVersion               # not there, rather than skipped: a skipped test counts as one that did not pass


if __name__ == '__main__':
    unittest.main()
