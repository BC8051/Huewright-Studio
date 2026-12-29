"""Part 2 of the portrait work in one photo: 眼白血絲, the match on parts of the person, and the masks' 紋理, 清晰度 and 色彩分級."""
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import tifffile  # noqa: E402

from test_match_region33 import MODELS, PERSON, recoloured  # noqa: E402
from tone_relay import copy_settings, light_scene, match_region  # noqa: E402
from tone_relay.color import Color, GradeWheel, build_cube, fit_match  # noqa: E402
from tone_relay.content_guard import ContentGuard  # noqa: E402
from tone_relay.edit_state import EditSettings, decode_state, encode_state, look_digest  # noqa: E402
from tone_relay.exports import Formats, export_photo  # noqa: E402
from tone_relay.imaging import LightMask, MaskPart, Optics, load_photo  # noqa: E402
from tone_relay.preview import PreviewRenderer  # noqa: E402
from tone_relay.retouch import Retouch, analyze  # noqa: E402

WHEELS = GradeWheel(200., .5, .1), GradeWheel(), GradeWheel(30., .4), GradeWheel(300., .2)
MASKS = (LightMask('radial', (.5, .4), (.8, .7), exposure=.2, texture=.5, clarity=-.4),
         LightMask('subject', (0., 0.), (1., 1.), exposure=0., wheels=WHEELS, parts=(MaskPart('linear', 'subtract', (.5, .2), (.5, .8)),)))
RETOUCH = Retouch(smooth=.4, redness=.3, eye_veins=1., eye_white=.3)


@MODELS
class Together(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        small = load_photo(PERSON).image
        cls.full = cv2.resize(small, (2300, 2300), interpolation=cv2.INTER_CUBIC)
        cls.reference = recoloured(small)

    def state(self, frame, analysis):
        parts = match_region.on_photo(frame, RETOUCH, (), analysis)
        match = match_region.fit(fit_match(frame, self.reference, 'scene'), parts, match_region.Reference((self.reference,)), 'scene')
        return EditSettings(Color(exposure=.2), Optics(masks=MASKS, clarity=.2, glow=.2), portrait=RETOUCH, match=match, tone=80,
                            chroma=90, skin=30, match_guard=ContentGuard(strength=.9, hair=.2), match_regions=('hair', 'skin'))

    def test_the_100_percent_view_is_the_export(self):
        from tone_relay.color_gpu import accelerator
        self.addCleanup(accelerator.set_enabled, accelerator.enabled)
        accelerator.set_enabled(False)          # (compared with a render on the CPU: the graphics device is a code of 16 bits off)
        with TemporaryDirectory() as folder:
            source = Path(folder) / 'photo.tif'
            tifffile.imwrite(source, self.full, photometric='rgb')
            frame = load_photo(source, light_scene.SIDE).image
            analysis = analyze(frame)
            state = self.state(frame, analysis)
            read = decode_state(encode_state(state))
            self.assertEqual(encode_state(decode_state(encode_state(read))), encode_state(read))
            self.assertEqual(look_digest(read), look_digest(state))
            colour = read.match, .8, .9, .3, read.grade, read.match_guard, read.match_regions
            view = PreviewRenderer(gpu=False, scopes=False).render(
                load_photo(source).image, colour, read.optics, read.portrait, (), analysis, read.film, origin=frame)[0]
            for name, known in (('open', analysis), ('never', None)):
                made = export_photo(source, Path(folder), name, Formats(tiff=True), build_cube(*colour[:5]), read.optics, read.portrait,
                                    (), known, state=read)
                file = load_photo(next(path for path in made if str(path).endswith('.tif'))).image
                self.assertLessEqual(np.abs(file.astype(int) - view).max(), 1, name)

    def test_each_goes_where_its_group_goes(self):
        source = EditSettings(optics=Optics(masks=MASKS), portrait=RETOUCH, match=fit_match(self.full[::8, ::8], self.reference, 'scene'),
                              match_regions=('hair',))
        for group, there in (('match', lambda s: s.match_regions == ('hair',)), ('portrait', lambda s: s.portrait.eye_veins == 1.),
                             ('masks', lambda s: s.optics.masks == MASKS)):
            pasted = replace(EditSettings(), **copy_settings.chosen(source, EditSettings(), (group,)))
            self.assertTrue(there(pasted), group)
            self.assertFalse(any(other(pasted) for name, other in (
                ('match', lambda s: s.match_regions), ('portrait', lambda s: s.portrait.eye_veins), ('masks', lambda s: s.optics.masks))
                if name != group), group)


if __name__ == '__main__':
    unittest.main()
