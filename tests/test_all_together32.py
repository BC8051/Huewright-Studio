"""Everything of 3.2's portrait part in one photo: retouching of one person, form in the face, eye make-up, a colour template, another
sky, petals. The record keeps it, and the 100 % view, the file, and the file of a photo nobody opened are one picture."""
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import tifffile  # noqa: E402

from test_match_region33 import MODELS, PERSON, recoloured  # noqa: E402
from test_sky32 import new_sky  # noqa: E402
from tone_relay import colour_template, light_scene, match_region, model_store, one_person, scene_effects, sky, sky_store  # noqa: E402
from tone_relay.color import Color, build_cube  # noqa: E402
from tone_relay.color_gpu import accelerator  # noqa: E402
from tone_relay.edit_state import EditSettings, decode_state, encode_state, look_digest  # noqa: E402
from tone_relay.exports import Formats, export_photo  # noqa: E402
from tone_relay.imaging import Optics, load_photo, resize_photo  # noqa: E402
from tone_relay.preview import PreviewRenderer  # noqa: E402
from tone_relay.retouch import Retouch, analyze  # noqa: E402

LOOK = dict(eye_shadow=.7, eye_liner=.6, eye_lashes=.5, iris_tint=.6, face_form=.7)


@MODELS
class Together(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.addCleanup(setattr, model_store, '_STORE', model_store.store())
        model_store.configure_store(self.folder / 'data' / 'models')
        self.addCleanup(accelerator.set_enabled, accelerator.enabled)
        accelerator.set_enabled(False)          # (compared with a render on the CPU: the graphics device is a code of 16 bits off)
        cv2.imwrite(str(self.folder / 'sky.png'), new_sky()[..., ::-1])

        # The scene and the depth are given: their models are not in the source package. The sky is a band at the top.
        def area(image, known=None, progress=None):
            small = resize_photo(image, sky.WORK)
            share = np.zeros(small.shape[:2], np.float32)
            share[:round(.12 * len(share))] = 1.
            return sky.Area(small, share)

        def near(image):
            h, w = image.shape[:2]
            return scene_effects.Scene((h, w), np.repeat(np.linspace(0, 1, h, dtype=np.float32)[:, None], w, 1), 'depth', .6, ())
        for target, name, value in ((sky, 'look', area), (scene_effects, 'look', near)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_view_file_and_a_photo_nobody_opened(self):
        small = load_photo(PERSON).image
        source = self.folder / 'photo.tif'
        tifffile.imwrite(source, cv2.resize(small, (2300, 2300), interpolation=cv2.INTER_CUBIC), photometric='rgb')
        frame = load_photo(source, light_scene.SIDE).image
        analysis = analyze(frame)
        found = match_region.on_photo(frame, Retouch(), (), analysis)
        other = recoloured(small)
        template = colour_template.Template('角色', colour_template.measure(match_region.on_photo(other, Retouch(), (), None), other))
        grade = Color(exposure=.1)
        place = one_person.of(analysis, frame).persons[0].place
        plain = Retouch(smooth=.3)
        portrait = one_person.kept(plain, place, replace(one_person.seen(plain, place), **LOOK))
        state = EditSettings(grade, Optics(glow=.2, sky=sky_store.add(self.folder / 'sky.png').edit(),
                                           scene_effects=replace(scene_effects.start('petals'), amount=.6)),
                             portrait=portrait, match=colour_template.fit(template, found, grade), tone=80, chroma=90, skin=30,
                             match_regions=match_region.PARTS)
        read = decode_state(encode_state(state))
        self.assertEqual(encode_state(decode_state(encode_state(read))), encode_state(read))
        self.assertEqual(look_digest(read), look_digest(state))

        def view(settings):
            colour = settings.match, .8, .9, .3, settings.grade, settings.match_guard, settings.match_regions
            return colour, PreviewRenderer(gpu=False, scopes=False).render(
                load_photo(source).image, colour, settings.optics, settings.portrait, (), analysis, settings.film, origin=frame)[0]
        colour, whole = view(read)
        for name, known in (('open', analysis), ('never', None)):
            made = export_photo(source, self.folder, name, Formats(tiff=True), build_cube(*colour[:5]), read.optics, read.portrait,
                                (), known, state=read)
            file = load_photo(next(path for path in made if str(path).endswith('.tif'))).image
            self.assertLessEqual(np.abs(file.astype(int) - whole).max(), 1, name)
        # Each of them is in that picture.
        for name, without in (('person', replace(read, portrait=plain)), ('template', replace(read, match=None, match_regions=())),
                              ('sky', replace(read, optics=replace(read.optics, sky=sky.SkyEdit()))),
                              ('petals', replace(read, optics=replace(read.optics, scene_effects=scene_effects.EffectEdit())))):
            less = view(without)[1]
            self.assertGreater((np.abs(whole.astype(int) - less).max(-1) > 4 * 257).mean(), .0005, name)


if __name__ == '__main__':
    unittest.main()
