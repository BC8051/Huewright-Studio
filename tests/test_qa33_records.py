"""The deep test of 3.3, what is computed and what is stored (docs/studio/QA-RECORDS-3.3.md): one test for each repair."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import zlib

import cv2
import numpy as np

from test_mask_page33 import Page
from tone_relay import colour_template, edit_state, i18n, removal_panel
from tone_relay.color import Color, build_cube
from tone_relay.imaging import LightMask, Optics, render_color

GRADIENT = LightMask('linear', (.1, .5), (.9, .5), exposure=1.5)


def damaged(state, change):
    """The record of `state` with `change(settings)` done to what is stored."""
    whole = json.loads(zlib.decompress(edit_state.encode_state(state)))
    change(whole['settings'])
    return zlib.compress(json.dumps(whole).encode())


class AKindThatIsNoText(unittest.TestCase):
    """Until 3.2.0 a mask whose kind was damaged was left out. With the kinds of 3.3 (a person, a colour, an object) a kind
    that is a list or a table ended the reading of the whole photo (TypeError: unhashable), which then counted as unread."""
    STATE = edit_state.EditSettings(grade=Color(exposure=.7), optics=Optics(masks=(
        LightMask('linear', (.1, .1), (.5, .5), exposure=.4), LightMask('subject', (.5, .5), (.75, .5), exposure=-.3, operation='union', operand='sky'))))

    def test_the_mask_is_left_out_and_the_photo_is_read(self):
        for odd in ([], {}, ['person@0.5,0.5/whole'], {'kind': 'sky'}, 5, None, True, 1.5):
            with self.subTest(kind=odd):
                state = edit_state.decode_state(damaged(self.STATE, lambda data: data['optics']['masks'][0].update(kind=odd)))
                self.assertEqual(state.grade.exposure, .7)
                self.assertEqual([mask.kind for mask in state.optics.masks], ['subject'])

    def test_an_operand_that_is_no_text_is_none(self):
        for odd in ([], {}, ['sky'], 5, None):
            with self.subTest(operand=odd):
                state = edit_state.decode_state(damaged(self.STATE, lambda data: data['optics']['masks'][1].update(operand=odd)))
                self.assertEqual(state.grade.exposure, .7)
                self.assertEqual([(mask.kind, mask.operand) for mask in state.optics.masks], [('linear', ''), ('subject', '')])

    def test_a_component_whose_kind_is_no_text_is_left_out(self):
        part = {'kind': ['radial'], 'mode': 'add'}
        state = edit_state.decode_state(damaged(self.STATE, lambda data: data['optics']['masks'][0].update(parts=[part, {'kind': 'radial', 'mode': 'add'}])))
        self.assertEqual([part.kind for part in state.optics.masks[0].parts], ['radial'])

    def test_what_was_right_is_read_as_before(self):
        state = edit_state.decode_state(edit_state.encode_state(self.STATE))
        self.assertEqual(state.optics.masks, self.STATE.optics.masks)
        record = edit_state.encode_state(state)         # (what was read once is written the same ever after)
        self.assertEqual(edit_state.encode_state(edit_state.decode_state(record)), record)


class HideAllEffectsIsOnlyAWayOfLooking(Page):
    """「隱藏全部效果」 changes nothing of the photo. The frame without the masks' work was kept as the photo's thumbnail (on
    disk too, under the name of its real settings), and the PNG of 另存 PNG was written without the masks' work."""

    def hidden(self, before=lambda: None):
        w = self.w
        for row in (0, 1):
            self.show(row)
            self.put(GRADIENT)
        self.show(0)
        self.open()
        self.pump()
        before()
        self.click(self.place(self.page.list_panel.all_button))
        self.settled()
        self.assertTrue(self.page.all_off)
        plain = render_color(w.current.photo.image, build_cube(), Optics(), use_gpu=False)
        self.assertLessEqual(abs(w.preview_pixels.astype(int) - plain.astype(int)).max(), 1)        # (what is looked at: without)

    def test_the_thumbnail_is_not_taken_from_the_frame_without_the_masks(self):
        w = self.w
        taken = []
        with patch.object(w, '_thumbnail_from_preview', lambda shot, pixels: taken.append((shot, pixels.copy()))):
            self.hidden(taken.clear)
            self.show(1)                                    # the switch stays on for the next photo
            self.settled()
            w._change_photo('exposure', grade=Color(exposure=.2))
            w._queue_preview()
            self.settled()
            self.pump()
            self.assertEqual(taken, [])
            self.click(self.place(self.page.list_panel.all_button))       # shown again: the thumbnail is the photo with its masks
            self.settled()
            self.pump()
        self.assertTrue(taken)
        shot, pixels = taken[-1]
        self.assertIs(shot, w.current)
        without = render_color(shot.photo.image, build_cube(fine=shot.grade), Optics(), use_gpu=False)
        self.assertGreater(abs(pixels.astype(int) - without.astype(int)).max(), 3000)

    def test_the_png_of_the_removal_page_has_what_the_masks_do(self):
        w = self.w
        self.hidden()
        shot = w.current
        h, width = shot.photo.image.shape[:2]
        files = []
        for name in ('hidden.png', 'shown.png'):
            target = Path(self.folder) / name
            w.removal.mask = np.zeros((h, width), np.uint8)         # (what is cut away: a corner)
            w.removal.mask[:8, :8] = 255
            with patch.object(removal_panel.file_dialogs, 'getSaveFileName', lambda *_, **__: (str(target), 'PNG (*.png)')):
                w.removal._export(False)
            self.wait(lambda: target.is_file() and not w.busy_jobs if hasattr(w, 'busy_jobs') else target.is_file(), 'the PNG is written')
            self.pump()
            files.append(cv2.imread(str(target), cv2.IMREAD_UNCHANGED)[..., :3].astype(int))
            if name == 'hidden.png':
                self.click(self.place(self.page.list_panel.all_button))
                self.settled()
                self.assertFalse(self.page.all_off)
        self.assertTrue(np.array_equal(*files))             # the same file, whatever is looked at
        left, right = files[0][:, :files[0].shape[1] // 12].mean(), files[0][:, -files[0].shape[1] // 12:].mean()
        self.assertGreater(abs(right - left), 2000)           # and the gradient is in it

    def test_a_template_is_not_measured_on_the_frame_without_the_masks(self):
        w = self.w
        measured = []
        with patch.object(colour_template, 'measure_each', lambda found, finished, *more: measured.append(finished.copy()) or (((None, {}),), None)):
            self.hidden()
            w._save_template()
            self.pump()
            self.assertEqual(measured, [])
            self.assertIn('隱藏全部效果', i18n.source_text(w.status) if hasattr(i18n, 'source_text') else w.status.text())
            self.assertFalse(w.template_saving)
            self.click(self.place(self.page.list_panel.all_button))
            self.settled()
            w._save_template()
            self.wait(lambda: measured and not w.template_saving, 'the template is measured')
        without = render_color(w.current.photo.image, build_cube(), Optics(), use_gpu=False)
        self.assertGreater(abs(measured[0].astype(int) - without.astype(int)).max(), 3000)          # the finished photo


class AHiddenMaskAndTheOrderOfTheNoiseReduction(unittest.TestCase):
    """Owner, 2027-01-02: left as it is. A photo of 3.1.0 with AI 降噪 and an AI mask has its selections found after the noise
    reduction (`denoise_order` 1). The eye of 3.3 takes the mask away as far as the picture goes, so hiding the only such mask
    and showing it again is a new edit by the rules of denoise_order.py: the photo has the order of 3.2 from then on. Nothing
    changes while the user does not touch the eye, and undo brings back the photo with its number."""
    OLD = Optics(denoise=.5, masks=(LightMask('subject', (.5, .5), (.75, .5), exposure=.6),
                                    LightMask('linear', (.1, .1), (.5, .5), exposure=.3)))

    def test_hidden_and_shown_again_it_has_the_new_order(self):
        from dataclasses import replace
        from tone_relay import denoise_order
        old = self.OLD
        self.assertEqual(old.denoise_order, 1)
        self.assertTrue(denoise_order.mixes(old))
        edited = replace(old, masks=(old.masks[0], replace(old.masks[1], exposure=.5)))
        self.assertEqual(denoise_order.settled(edited, old).denoise_order, 1)           # any other edit: as 3.1.0 made it
        hidden = replace(old, masks=(replace(old.masks[0], hidden=True), old.masks[1]))
        hidden = denoise_order.settled(hidden, old)
        self.assertFalse(denoise_order.mixes(hidden))
        self.assertEqual(hidden.denoise_order, 1)
        shown = replace(hidden, masks=old.masks)
        self.assertEqual(denoise_order.settled(shown, hidden).denoise_order, denoise_order.VERSION)
        self.assertEqual(old.denoise_order, 1)                                          # (undo: the photo as it was stored)

    def test_with_another_ai_mask_beside_it_nothing_changes(self):
        from dataclasses import replace
        from tone_relay import denoise_order
        old = replace(self.OLD, masks=(*self.OLD.masks, LightMask('sky', (.5, .5), (.75, .5), exposure=-.4)))
        hidden = denoise_order.settled(replace(old, masks=(replace(old.masks[0], hidden=True), *old.masks[1:])), old)
        self.assertEqual(hidden.denoise_order, 1)
        self.assertEqual(denoise_order.settled(replace(hidden, masks=old.masks), hidden).denoise_order, 1)


class TheObjectModelIsInNoPackage(unittest.TestCase):
    """MobileSAM comes from the model library on request (owner 2027-01-02): nothing that fills a package may name it."""

    def test_no_package_no_quality_profile_and_nothing_bundled(self):
        from tone_relay import model_store as models
        self.assertIn(models.OBJECT, models.REGISTRY)
        self.assertNotIn(models.OBJECT, models.FULL_PACKAGE_MODELS)
        self.assertFalse(any(models.OBJECT in profile for profile in models.QUALITY_PROFILES.values()))
        self.assertFalse(models.OBJECT.bundled)
        root = Path(__file__).resolve().parents[1]
        for script in ('scripts/build_desktop.py', 'scripts/stage_models.py', 'scripts/stage_test_assets.py'):
            text = (root / script).read_text(encoding='utf-8')
            self.assertFalse(any(word in text for word in ('OBJECT', 'mobilesam', 'MobileSAM', 'mobile_sam')), script)

    def test_the_registry_file_says_what_the_program_checks(self):
        from tone_relay import model_store as models
        root = Path(__file__).resolve().parents[1]
        entry, = (item for item in json.loads((root / 'MODEL_REGISTRY.json').read_text(encoding='utf-8')) if item['family'] == 'object')
        self.assertEqual(entry['version'], models.OBJECT.version)
        self.assertEqual([(file['name'], file['size'], file['sha256'], file['url']) for file in entry['files']],
                         [(file.name, file.size, file.sha256, file.url) for file in models.OBJECT.files])
        self.assertEqual((entry['license'], entry['bundled']), ('Apache-2.0', None))
        self.assertIn('never in a package', entry['installation'])
        self.assertTrue((root / 'tone_relay/assets/LICENSE-MobileSAM.txt').is_file())
        self.assertIn('MobileSAM', (root / 'LICENSES.md').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
