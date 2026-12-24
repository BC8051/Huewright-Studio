"""Studio 2.8 (2026-12-24): the picture frame of a film scan is found and the crop put on it; Auto straighten.

Owner: he photographs his own film, 135 and 120, and wants the scan cut to the picture alone by a function of its
own beside the crop, as precisely as possible, with the usual frame sizes of both films; and Lightroom's Auto for
the straighten angle.

The scans here are drawn, with a frame whose corners are known: film base, holder, sprocket holes, neighbouring
frames, markings in the rebate, a lean, the lens's blur and falloff, grain. No photograph of anybody's film is in
the repository; how the detector does on real scans is not known from these tests.
"""
import json
import os
from dataclasses import replace
from math import cos, radians, sin
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import crop, film_frame, geometry as geo, i18n  # noqa: E402
from tone_relay.geometry import Geometry  # noqa: E402


def picture(width, height, seed, dark=None):
    """A picture with large and small structure (linear, 0 to 1); `dark`: deep shadow along that side."""
    rng = np.random.default_rng(seed)
    image = cv2.resize(rng.random((max(2, height // 60), max(2, width // 60), 3)).astype(np.float32), (width, height),
                       interpolation=cv2.INTER_CUBIC)
    image = .15 + .6 * np.clip(image, 0, 1)
    for _ in range(14):                                         # blocks with straight sides, like buildings
        x, y = rng.integers(0, width), rng.integers(0, height)
        w, h = rng.integers(width // 12, width // 3), rng.integers(height // 12, height // 3)
        image[y:y + h, x:x + w] = image[y:y + h, x:x + w] * rng.uniform(.4, 1.5) + rng.uniform(-.1, .1)
    image = np.clip(image + rng.normal(0, .02, image.shape).astype(np.float32), .02, .95)
    if dark:
        shade = np.ones((height, width), np.float32)
        if dark == 'l':
            shade[:, :int(width * .22)] = 0
        elif dark == 'r':
            shade[:, -int(width * .22):] = 0
        elif dark == 't':
            shade[:int(height * .22)] = 0
        else:
            shade[-int(height * .22):] = 0
        image = image * cv2.GaussianBlur(shade, (0, 0), width * .03)[..., None]
    return image


def scan(frame=(36, 24), film='negative', lean=1.3, fill=.72, seed=1, neighbours=True, dark=None, holder=True,
         upright=False, size=(1200, 800), blur=1.2, noise=.004, offset=(.01, -.015)):
    """A drawn film scan: (uint16 RGB, the frame's corners in pixels: top left, top right, bottom right, bottom left).

    `frame`: the picture on the film in millimetres (long, short); 24 mm high film has sprocket holes. `film`:
    'negative' (orange base, the picture inverted), 'positive' (a negative already inverted: black base), 'slide'.
    `upright`: the strip runs down the scan. A positive `lean` turns the film to the right."""
    width, height = size
    big = 2                                                     # drawn at twice the size
    rng = np.random.default_rng(seed + 100)
    frame_w, frame_h = (frame[1], frame[0]) if upright else frame
    scale = fill * min(width / frame_w, height / frame_h) * big
    fw, fh = frame_w * scale, frame_h * scale
    canvas_w, canvas_h = int(width * big * 1.5), int(height * big * 1.5)
    cx, cy = canvas_w / 2, canvas_h / 2
    base = {'negative': (.82, .52, .30), 'positive': (.012, .012, .012), 'slide': (.008, .008, .008)}[film]
    light, black = (.97, .97, .97), (.004, .004, .004)
    image = np.empty((canvas_h, canvas_w, 3), np.float32)
    image[:] = black if holder else light
    small = frame[1] in (24, 18)                                # 135
    half = (35 if small else 61.5) / 2 * scale
    if upright:
        image[:, int(cx - half):int(cx + half)] = base
    else:
        image[int(cy - half):int(cy + half)] = base
    along, across = (5.5 * scale, (9 if small else 4.5) * scale)   # the holder's opening beyond the frame
    open_w, open_h = (fw + across, fh + along) if upright else (fw + along, fh + across)
    opening = np.zeros((canvas_h, canvas_w), bool)
    opening[int(cy - open_h / 2):int(cy + open_h / 2), int(cx - open_w / 2):int(cx + open_w / 2)] = True
    if small:                                                   # sprocket holes
        for k in range(-12, 13):
            for side in (-1, 1):
                a, b = k * 4.75 * scale + .6 * scale, side * 14.1 * scale
                x, y, w, h = (cx + b, cy + a, 2.8 * scale, 1.98 * scale) if upright else (cx + a, cy + b, 1.98 * scale, 2.8 * scale)
                cv2.rectangle(image, (int(x - w / 2), int(y - h / 2)), (int(x + w / 2), int(y + h / 2)), light, -1)

    def place(x, y, seed, dark):
        inside = picture(int(round(fw)), int(round(fh)), seed, dark)
        if film == 'negative':
            inside = np.array(base, np.float32) * (1 - inside) ** 1.1 * .98
        else:
            inside = inside * (.9 if film == 'positive' else .85) + base[0]
        x, y = int(round(x - fw / 2)), int(round(y - fh / 2))
        x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + inside.shape[1], canvas_w), min(y + inside.shape[0], canvas_h)
        if x1 > x0 and y1 > y0:
            image[y0:y1, x0:x1] = inside[y0 - y:y1 - y, x0 - x:x1 - x]
        return x, y, inside.shape[1], inside.shape[0]

    gap = (2 if small else 6) * scale
    if neighbours:
        for k in (-1, 1):
            place(cx + (0 if upright else k * (fw + gap)), cy + (k * (fh + gap) if upright else 0), seed + 50 + 7 * k, None)
    x, y, w, h = place(cx, cy, seed, dark)
    corners = np.array([[x, y], [x + w, y], [x + w, y + h], [x, y + h]], float) - .5      # the edges lie between pixels
    for k in range(10):                                         # markings in the rebate
        beside = (1 if k % 2 else -1) * ((fw if upright else fh) / 2 + .45 * scale * (1 if small else 2.2))
        at = (cx + beside, cy + rng.uniform(-fh / 2, fh / 2)) if upright else (cx + rng.uniform(-fw / 2, fw / 2), cy + beside)
        colour = tuple(value * .55 for value in base) if film == 'negative' else (.25, .2, .1)
        cv2.putText(image, f'{rng.integers(1, 37)}A', (int(at[0]), int(at[1])), cv2.FONT_HERSHEY_SIMPLEX,
                    .012 * scale * (1 if small else 2), colour, max(1, int(.05 * scale)))
    if holder:
        image[~opening] = black
    c, s = cos(radians(lean)), sin(radians(lean))
    turn = np.array([[c, -s], [s, c]])
    middle = np.array([width * big / 2 + offset[0] * width * big, height * big / 2 + offset[1] * height * big])
    matrix = np.hstack((turn, (middle - turn @ np.array([cx, cy]))[:, None]))
    out = cv2.warpAffine(image, matrix, (width * big, height * big), flags=cv2.INTER_LINEAR,
                         borderMode=cv2.BORDER_CONSTANT, borderValue=black if holder else light)
    truth = ((corners + .5) @ turn.T + matrix[:, 2]) / big - .5
    out = cv2.resize(cv2.GaussianBlur(out, (0, 0), blur * big), (width, height), interpolation=cv2.INTER_AREA)
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    out = out * (1 - .06 * (((xx - width / 2) / (width / 2)) ** 2 + ((yy - height / 2) / (height / 2)) ** 2))[..., None]
    out += np.random.default_rng(seed + 5).normal(0, noise, out.shape).astype(np.float32) * np.sqrt(np.maximum(out, .01)) * 4
    return np.round(np.clip(out, 0, 1) * 65535).astype(np.uint16), truth


def miss(found, truth, image):
    """The largest distance of a found corner from the true one, as a share of the frame's short side."""
    corners = np.array(found.corners) * (image.shape[1], image.shape[0]) - .5
    short = min(np.hypot(*(truth[1] - truth[0])), np.hypot(*(truth[3] - truth[0])))
    return float(np.hypot(*(corners - truth).T).max() / short)


class Frames(unittest.TestCase):
    """The detector on drawn scans. The limit .15 % of the frame's short side is 8 pixels of a 40 megapixel scan
    whose frame fills the height; the measured misses are .01 to .06 %."""

    def check(self, kind, lean, limit=.0015, **options):
        image, truth = scan(lean=lean, **options)
        found = film_frame.find(image, kind)
        self.assertIsNotNone(found, (kind, options))
        self.assertLess(miss(found, truth, image), limit, (kind, options, found))
        self.assertAlmostEqual(found.angle, lean, delta=.03)
        return found

    def test_a_135_negative_between_its_neighbours_with_holes_and_holder(self):
        for kind in ('auto', '135'):
            found = self.check(kind, 1.3)
            self.assertEqual(found.kind, '135')
            self.assertAlmostEqual(found.ratio, 1.5, delta=.01)
            self.assertEqual(found.placed, '')
            self.assertGreater(found.score, .8)

    def test_the_same_film_inverted_and_a_slide_and_a_scan_on_a_light_table(self):
        self.check('auto', -.8, film='positive', seed=4)
        self.check('auto', .6, film='slide', seed=5)
        self.check('auto', .9, seed=7, holder=False)

    def test_a_strip_that_runs_down_the_scan_and_one_that_leans_far(self):
        self.check('auto', 1.9, seed=6, upright=True, size=(800, 1200))
        self.check('66', 7.5, frame=(56, 56), seed=20, fill=.6)
        self.assertAlmostEqual(self.check('auto', 0., seed=19).angle, 0., delta=.02)

    def test_the_frames_of_120_film(self):
        for kind, frame, seed, more in (('645', (56, 41.5), 12, {}), ('66', (56, 56), 13, {}), ('67', (69.5, 56), 15, {}),
                                        ('69', (84, 56), 16, {}), ('612', (112, 56), 17, {'fill': .8, 'neighbours': False}),
                                        ('617', (168, 56), 18, {'fill': .85, 'neighbours': False, 'size': (1500, 750)})):
            with self.subTest(kind=kind):
                found = self.check(kind, -1.1, frame=frame, seed=seed, film='negative' if seed % 2 else 'positive', **more)
                self.assertEqual(found.kind, kind)
                self.assertAlmostEqual(found.ratio, frame[0] / frame[1], delta=.012)

    def test_the_half_frame_and_the_wide_frame_of_135(self):
        self.check('135half', .7, frame=(24, 18), seed=10, upright=True, size=(800, 1200))
        self.check('135pan', -.5, frame=(65, 24), seed=11, fill=.8, neighbours=False)

    def test_without_a_format_the_proportions_found_name_the_nearest(self):
        found = self.check('auto', -1.2, frame=(56, 56), seed=13)
        self.assertEqual(found.kind, '66')
        self.assertEqual(film_frame.nearest(1.24)[0], '67')
        self.assertEqual(film_frame.nearest(2.7)[0], '135pan')

    def test_the_holders_opening_around_the_frame_is_not_taken_for_it(self):
        # (A holder is black around bright film base, the base bright around the negative picture: the opening is the
        # best supported rectangle of such a scan, and the frame the one of the other polarity inside it.)
        image, truth = scan(lean=-2.3, seed=1032, fill=.62, neighbours=False)
        found = film_frame.find(image, 'auto')
        self.assertLess(miss(found, truth, image), .0015)
        self.assertAlmostEqual(found.ratio, 1.5, delta=.01)

    def test_a_side_in_deep_shadow_is_placed_by_the_chosen_format(self):
        """Shadow against the rebate leaves no edge on that side: with the format chosen, the side is where the
        proportions put it, and the result says which side that was."""
        for side, film, seed in (('l', 'positive', 8), ('t', 'negative', 9), ('r', 'negative', 31)):
            with self.subTest(side=side):
                image, truth = scan(lean=1.1, film=film, seed=seed, dark=side)
                found = film_frame.find(image, '135')
                self.assertIsNotNone(found)
                self.assertEqual(found.placed, side)
                self.assertLess(found.sides['ltrb'.index(side)], .2)
                self.assertLess(miss(found, truth, image), .012)        # the format's own tolerance is in this one

    def test_a_chosen_format_refuses_a_frame_of_other_proportions(self):
        image, _ = scan(frame=(56, 56), seed=13, lean=.5)
        found = film_frame.find(image, '617')
        self.assertTrue(found is None or abs(np.log(found.ratio / 3.)) <= film_frame.FAR)

    def test_no_frame_in_pictures_without_one(self):
        rng = np.random.default_rng(3)
        self.assertIsNone(film_frame.find(rng.integers(0, 65535, (500, 700, 3), dtype=np.uint16)))
        self.assertIsNone(film_frame.find(np.full((500, 700, 3), 30000, np.uint16)))
        self.assertIsNone(film_frame.find(np.tile(np.linspace(0, 255, 700).astype(np.uint8)[None, :, None], (500, 1, 3))))
        self.assertIsNone(film_frame.find(np.zeros((40, 50, 3), np.uint8)))
        with self.assertRaises(ValueError):
            film_frame.find(np.zeros((500, 700, 3), np.uint8), '4x5')

    def test_eight_bit_scans_and_grey_ones_are_read_as_well(self):
        image, truth = scan(lean=.9, seed=3)
        small = (image >> 8).astype(np.uint8)
        self.assertLess(miss(film_frame.find(small, '135'), truth, small), .002)
        grey = small.mean(axis=2).astype(np.uint8)
        self.assertLess(miss(film_frame.find(grey, '135'), truth, grey), .002)

    def test_the_list_of_formats_has_135_and_120_with_their_proportions(self):
        ratios = {key: ratio for key, _, ratio in film_frame.FORMATS}
        self.assertEqual(list(ratios), ['auto', '135', '135half', '135pan', '645', '66', '67', '68', '69', '612', '617'])
        self.assertIsNone(ratios['auto'])
        self.assertEqual((ratios['135'], ratios['66'], ratios['69'], ratios['612'], ratios['617']), (1.5, 1., 1.5, 2., 3.))
        self.assertAlmostEqual(ratios['645'], 56 / 41.5)
        self.assertAlmostEqual(ratios['67'], 69.5 / 56)
        self.assertTrue(all(ratio >= 1 for ratio in ratios.values() if ratio))


class Cut(unittest.TestCase):
    """From a found frame to the photo's geometry and crop."""

    def setUp(self):
        self.image, self.truth = scan(lean=2.2, seed=2)
        self.found = film_frame.find(self.image, '135')
        self.height, self.width = self.image.shape[:2]

    def picture_of(self, g, window):
        return crop.crop_pixels(geo.apply_pixels(self.image, g), window)

    def rim(self, cut):
        """The share of the outermost two pixels all round a cut picture that is film base (bright orange)."""
        edge = np.concatenate([cut[:2].reshape(-1, 3), cut[-2:].reshape(-1, 3), cut[:, :2].reshape(-1, 3), cut[:, -2:].reshape(-1, 3)])
        return float(np.mean((edge[:, 0] > .74 * 65535) & (edge[:, 2] < .34 * 65535) & (edge[:, 2] > .2 * 65535)))

    def test_the_cut_picture_is_the_frame_turned_upright(self):
        g, window = film_frame.cut(self.found, Geometry(), self.width, self.height)
        self.assertAlmostEqual(g.angle, -2.2, delta=.03)        # the film leans to the right: the picture is turned left
        cut = self.picture_of(g, window)
        frame_w = np.hypot(*(self.truth[1] - self.truth[0]))
        frame_h = np.hypot(*(self.truth[3] - self.truth[0]))
        margin = film_frame.INSET * frame_h
        self.assertAlmostEqual(cut.shape[1], frame_w - 2 * margin, delta=2.5)
        self.assertAlmostEqual(cut.shape[0], frame_h - 2 * margin, delta=2.5)
        self.assertLess(self.rim(cut), .01)                     # no rebate left at the rim
        # ... and nothing of the picture given away: without the margin the cut is the frame to the pixel
        g, window = film_frame.cut(self.found, Geometry(), self.width, self.height, margin=0.)
        whole = self.picture_of(g, window)
        self.assertAlmostEqual(whole.shape[1], frame_w, delta=1.5)
        self.assertAlmostEqual(whole.shape[0], frame_h, delta=1.5)
        wider = self.picture_of(g, (window[0] - .01, window[1] - .01, window[2] + .01, window[3] + .01))
        self.assertGreater(self.rim(wider), .5)                 # one hundredth further out is rebate all round

    def test_without_straightening_the_crop_is_the_upright_rectangle_inside_the_frame(self):
        g, window = film_frame.cut(self.found, Geometry(), self.width, self.height, straighten=False)
        self.assertEqual(g, Geometry())
        cut = self.picture_of(g, window)
        self.assertLess(self.rim(cut), .01)
        frame_h = np.hypot(*(self.truth[3] - self.truth[0]))
        self.assertLess(cut.shape[0], frame_h - 20)             # 2.2 degrees cost the corners

    def test_turns_and_the_mirror_stay_and_everything_that_resamples_is_set_back(self):
        before = Geometry(turns=1, flip=True, vertical=30., rotate=4., scale=120., x=10., upright='auto',
                          guides=(((.1, .1), (.1, .9)), ((.9, .1), (.9, .9))), constrain=True)
        g, window = film_frame.cut(self.found, before, self.width, self.height)
        self.assertEqual((g.turns, g.flip, g.constrain), (1, True, True))
        self.assertEqual((g.vertical, g.rotate, g.scale, g.x, g.upright, g.guides), (0., 0., 100., 0., 'off', ()))
        cut = self.picture_of(g, window)
        self.assertLess(self.rim(cut), .01)
        frame_w = np.hypot(*(self.truth[1] - self.truth[0]))
        self.assertAlmostEqual(cut.shape[0], frame_w - 2 * film_frame.INSET * np.hypot(*(self.truth[3] - self.truth[0])), delta=2.5)

    def test_the_inset_moves_every_side_by_a_share_of_the_short_side(self):
        corners = np.array([[10., 20.], [310., 20.], [310., 220.], [10., 220.]])
        np.testing.assert_allclose(film_frame.inset(corners, .01), [[12, 22], [308, 22], [308, 218], [12, 218]])
        np.testing.assert_allclose(film_frame.inset(corners, 0.), corners)


class Aspects(unittest.TestCase):
    def test_the_crop_tool_offers_the_proportions_of_film_frames(self):
        offered = {round(value, 4) for _, value in crop.ASPECTS if isinstance(value, float)}
        for ratio in (1.5, 1., 4 / 3, 7 / 6, 2., 3., 65 / 24):
            self.assertIn(round(ratio, 4), offered)
            self.assertIn(round(1 / ratio, 4), offered)
        self.assertEqual(crop.ASPECTS[:9], (('原始比例', 'original'), ('自由', None), ('1 : 1', 1.), ('4 : 5', .8), ('5 : 4', 1.25),
                                            ('3 : 2', 1.5), ('2 : 3', 2 / 3), ('16 : 9', 16 / 9), ('9 : 16', 9 / 16)))


class Words(unittest.TestCase):
    def test_every_new_text_is_in_both_other_languages(self):
        import tone_relay.crop_tool as tool
        catalog = json.loads(Path(i18n.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        texts = ['自動拉直', '底片自動裁切', '片幅', '內縮', '同時拉直片格', '偵測底片並裁切', '照片已經是水平的。', tool.FILM_HINT,
                 tool.FILM_SEARCHING, tool.FILM_FOUND, tool.FILM_FOUND + tool.FILM_PLACED,
                 tool.FILM_FOUND + tool.FILM_PLACED + tool.FILM_CHOOSE, tool.FILM_MISSING, *tool.FILM_SIDES.values(),
                 *(title for _, title, _ in film_frame.FORMATS if any('\u3400' <= c <= '\u9fff' for c in title)),
                 *(title for title, _ in crop.ASPECTS if any('\u3400' <= c <= '\u9fff' for c in title))]
        for text in texts:
            for language in ('en', 'zh-Hans'):
                self.assertTrue(catalog[language].get(text), (language, text))
        said = tool.FILM_FOUND.format(kind='135 全片幅 36×24', ratio='1.499', angle='+1.30') + tool.FILM_PLACED.format(side='左邊')
        i18n.set_language('en')
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        self.assertEqual(i18n.tr(said), 'Frame found: 135 full frame 36×24, proportions 1.499, leaning +1.30°. '
                                        'The left side has no clear edge; it was placed by the proportions of the format.')


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        cls.scan, cls.truth = scan(lean=1.6, seed=2)

    def wait(self, predicate, message, seconds=120):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def settled(self):
        w = self.w
        self.wait(lambda: (w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                           and not w.preview_running and w.last_preview == w.preview_revision), 'settled preview')

    def setUp(self):
        import tone_relay.desktop as desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.settings = QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat)
        self.w = w = desktop.MainWindow(settings=self.settings, data_dir=folder.name)
        self.messages = []
        w._alert = lambda title, error: self.fail(f'{title}: {error}')
        message = w._message
        w._message = lambda text, *rest: (self.messages.append(text), message(text, *rest))[1]
        w.resize(1300, 850)
        w.show()
        self.addCleanup(self.close_window)
        Image.fromarray((self.scan >> 8).astype(np.uint8)).save(self.folder / 'film.png')
        Image.fromarray(np.random.default_rng(2).integers(40, 200, (400, 600, 3), dtype=np.uint8)).save(self.folder / 'plain.png')
        w.add_files([str(self.folder / 'film.png'), str(self.folder / 'plain.png')])
        self.settled()
        w.list.setCurrentItem(next(shot for shot in w.photos if shot.path.name == 'film.png').entry)
        self.wait(lambda: w.current is not None and w.current.path.name == 'film.png', 'the scan')
        self.settled()
        self.shot = w.current
        w.key_actions['crop'].trigger()
        self.app.processEvents()
        self.assertIsNotNone(w.canvas.crop_edit)

    def close_window(self):
        w = self.w
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def search(self):
        w = self.w
        w.film_button.click()
        self.assertFalse(w.film_button.isEnabled())             # one search at a time
        self.assertEqual(w.film_note.text(), '正在尋找片格的邊緣…')
        self.wait(lambda: w.film_job is None, 'the search')
        self.app.processEvents()

    def frame_box(self, g):
        """The true frame as a window on the output of the geometry `g` (fractions)."""
        height, width = self.scan.shape[:2]
        matrix, (out_w, out_h) = geo.matrix(g, width, height)
        points = np.column_stack((self.truth + .5, np.ones(4))) @ matrix.T
        points = points[:, :2] / points[:, 2:]
        xs, ys = np.sort(points[:, 0]), np.sort(points[:, 1])
        return xs[:2].mean() / out_w, ys[:2].mean() / out_h, xs[2:].mean() / out_w, ys[2:].mean() / out_h

    def test_the_section_is_on_the_crop_page_with_the_formats_of_both_films(self):
        w = self.w
        self.assertEqual([w.film_kind.itemData(row) for row in range(w.film_kind.count())],
                         [key for key, _, _ in film_frame.FORMATS])
        self.assertEqual(w.film_kind.currentData(), 'auto')
        self.assertEqual(w.film_inset.value / w.film_inset.divisor, .4)            # per cent of the short side
        self.assertTrue(w.film_straighten.isChecked())
        self.assertTrue(w.film_button.isVisibleTo(w) and w.level_button.isVisibleTo(w))
        self.assertTrue(w.film_note.isHidden())

    def test_the_button_puts_the_straighten_angle_and_the_crop_on_the_frame(self):
        w, shot = self.w, self.shot
        self.search()
        self.assertAlmostEqual(shot.geometry.angle, -1.6, delta=.05)
        draft = w.canvas.crop_edit                              # the tool is open: the box is there to be adjusted
        box = self.frame_box(shot.geometry)
        margin = film_frame.INSET * (box[3] - box[1])
        for found, true, inwards in zip(draft, box, (1, 1, -1, -1)):
            self.assertAlmostEqual(found, true + inwards * margin, delta=.003)
        self.assertIsNone(w.canvas.crop_ratio)                  # the frame's own proportions: the tool holds none
        self.assertIn('找到片格：135 全片幅 36×24', w.film_note.text())
        self.assertRegex(w.film_note.text(), r'傾斜 \+1\.(5[89]|6[012])°')
        self.assertFalse(w.film_note.isHidden())
        self.assertTrue(w.film_button.isEnabled())
        self.assertEqual(self.messages[-1], w.film_note.text())
        # Done keeps it: the photo has the crop, and its export is the frame.
        w._finish_crop(True, leave=True)
        self.assertEqual(shot.crop, crop.valid(draft))
        self.assertEqual(self.settings.value('film_crop/kind'), 'auto')
        # One step back takes the crop away, another the angle.
        w.undo_action.trigger()
        self.app.processEvents()
        self.assertEqual(shot.crop, crop.FULL)

    def test_the_choices_are_kept_and_used(self):
        w, shot = self.w, self.shot
        w.film_kind.setCurrentIndex(w.film_kind.findData('135'))
        w.film_inset.set_value(20)                              # 2 per cent
        w.film_straighten.setChecked(False)
        self.search()
        self.assertEqual(shot.geometry.angle, 0.)               # not turned
        draft = w.canvas.crop_edit
        box = self.frame_box(Geometry())
        self.assertGreater(draft[0], box[0] + .012)             # 2 per cent of the short side, and the lean's corners
        self.assertLess(draft[2], box[2] - .012)
        self.assertEqual((self.settings.value('film_crop/kind'), int(self.settings.value('film_crop/inset')),
                          self.settings.value('film_crop/straighten')), ('135', 20, 'false'))

    def test_a_photo_without_a_frame_is_left_as_it_is_and_says_so(self):
        w = self.w
        w.list.setCurrentItem(next(shot for shot in w.photos if shot.path.name == 'plain.png').entry)
        self.wait(lambda: w.current.path.name == 'plain.png', 'the other photo')
        self.settled()
        self.app.processEvents()
        shot = w.current
        self.assertTrue(w.film_note.isHidden())                 # nothing has been said about this photo
        self.search()
        self.assertEqual((shot.geometry, shot.crop), (Geometry(), crop.FULL))
        self.assertIn('找不到片格的邊緣', w.film_note.text())

    def test_a_search_that_ends_on_another_photo_changes_nothing(self):
        w, shot = self.w, self.shot
        other = next(item for item in w.photos if item.path.name == 'plain.png')
        w.film_button.click()
        w.list.setCurrentItem(other.entry)
        self.wait(lambda: w.film_job is None and w.current is other, 'the search and the other photo')
        self.settled()
        self.app.processEvents()
        self.assertEqual((shot.geometry.angle, shot.crop), (0., crop.FULL))
        self.assertEqual((other.geometry, other.crop), (Geometry(), crop.FULL))
        self.assertTrue(w.film_note.isHidden())
        self.assertTrue(w.film_button.isEnabled())

    def test_auto_straighten_puts_the_level_of_the_photos_lines_on_the_angle(self):
        w, shot = self.w, self.shot
        from tone_relay.upright import solve
        level = solve(shot.photo.image, 'level')
        self.assertIsNotNone(level)
        w.level_button.click()
        self.app.processEvents()
        self.assertAlmostEqual(shot.geometry.angle, level['rotate'], places=6)
        self.assertAlmostEqual(shot.geometry.angle, -1.6, delta=.15)    # the film's edges are this scan's long lines
        self.assertEqual((shot.geometry.rotate, shot.geometry.upright), (0., 'off'))
        self.assertAlmostEqual(w.geometry_knobs['angle'].value / 10, round(shot.geometry.angle, 1), places=6)
        # The crop stays inside the turned picture, as with the slider.
        inside = geo.constrained(w.canvas.crop_edit, shot.geometry, *w._frame())
        np.testing.assert_allclose(inside, w.canvas.crop_edit, atol=1e-9)

    def test_a_closed_window_takes_no_result(self):
        w, shot = self.w, self.shot
        w.film_button.click()
        w.close()
        self.wait(lambda: not w.jobs and not w.isVisible(), 'closing')
        self.app.processEvents()
        self.assertEqual((shot.geometry.angle, shot.crop), (0., crop.FULL))


if __name__ == '__main__':
    unittest.main()
