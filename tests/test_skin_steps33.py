"""3.3: the skin steps of `Retouch.method` 2 (tone_relay/skin_steps.py). Synthetic faces, no photo and no model.

Each case is a complaint about 3.0.1: spots that look different in the export, beards and moles taken for blemishes,
warm eye corners taken for red eyes, a bright rim round the face from the local dodge, small faces without skin.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import unittest
from unittest import mock

import cv2
import numpy as np

from tone_relay import retouch, skin_steps
from tone_relay.color import linear_to_srgb, srgb_to_linear
from tone_relay.imaging import resize_photo
from tone_relay.portrait_segments import PortraitSegments
from tone_relay.retouch import Analysis, Retouch, Stroke, render_retouch

SKIN = (.80, .62, .52)


def face_row(box=(.2, .15, .6, .7), eyes=((.38, .40), (.62, .40)), nose=(.5, .55), mouth=((.42, .68), (.58, .68))):
    row = np.zeros(15, np.float32)
    row[:4], row[4:8], row[8:10], row[10:14], row[14] = box, np.ravel(eyes), nose, np.ravel(mouth), .95
    return row


def iou(a, b):
    return float((a & b).sum()) / max(1, int((a | b).sum()))


def analysis_of(shape, faces, skin=None):
    h, w = shape
    skin = np.ones((h, w), np.float32) if skin is None else skin.astype(np.float32)
    none = np.zeros((h, w), np.float32)
    return Analysis(np.array(faces, np.float32).reshape(-1, 15), None,
                    PortraitSegments(skin, none, 1 - skin, none, face_skin=skin, body_skin=none, clothes=none),
                    lips=(None,) * len(faces), eyes=((None, None),) * len(faces))


def turned_point(p, turns):
    """Where a point (in fractions) of a photo is after `np.rot90(photo, turns)`."""
    return ((p[0], p[1]), (p[1], 1 - p[0]), (1 - p[0], 1 - p[1]), (1 - p[1], p[0]))[turns]


def grainy_skin(h, w, amount=.02, seed=3):
    """Skin with a grain of pores that is still there in the preview, and finer noise that only the full size has."""
    draw = np.random.default_rng(seed)
    pores = cv2.GaussianBlur(draw.normal(0, 1, (h, w)).astype(np.float32), (0, 0), max(1., w / 1000))
    noise = cv2.GaussianBlur(draw.normal(0, 1, (h, w)).astype(np.float32), (0, 0), .7)
    light = 1 + amount * (pores / pores.std() + noise / noise.std())
    return np.array(SKIN, np.float32) * light[..., None]


def stain(rgb, x, y, radius, stops):
    """Darken a soft round spot by `stops` of red, green and blue light: what blood or pigment does."""
    h, w = rgb.shape[:2]
    reach = int(3 * radius)
    cx, cy = round(x * w), round(y * h)
    part = rgb[cy - reach:cy + reach + 1, cx - reach:cx + reach + 1]
    v, u = np.mgrid[-reach:reach + 1, -reach:reach + 1]
    soft = np.exp(-(u * u + v * v) / (2 * (.6 * radius) ** 2))[..., None].astype(np.float32)
    part[:] = linear_to_srgb(srgb_to_linear(part) * np.exp2(-soft * np.array(stops, np.float32)))


def setUpModule():
    """No model: the contour model takes some of these plain faces for a real one, with contours of its own."""
    patcher = mock.patch.object(skin_steps, '_mesh', lambda frame, face: None)
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


PIMPLE, MOLE = (.12, .65, .60), (1.1, 1.6, 2.6)
CHEEKS = ((.30, .60), (.70, .58), (.31, .54), (.50, .25), (.67, .66))


def photo(rgb):
    return np.rint(np.clip(rgb, 0, 1) * 65535).astype(np.uint16)


def levels(a, b):
    return np.abs(a.astype(np.int32) - b.astype(np.int32)).max(axis=-1) / 257


def fine(image):
    light = image.astype(np.float32)[..., 1] / 65535
    return light - cv2.GaussianBlur(light, (0, 0), 1.6)


class TheExportShowsWhatThePreviewShows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rgb = grainy_skin(4400, 3400)
        for x, y in CHEEKS:
            stain(rgb, x, y, 34, PIMPLE)
        cls.full = photo(rgb)
        cls.preview = resize_photo(cls.full, 1560)
        cls.analysis = analysis_of((900, 695), [face_row()])

    def both(self, cfg, strokes=()):
        found = replace(self.analysis, found={})
        return (render_retouch(self.preview, cfg, strokes, found), render_retouch(self.full, cfg, strokes, found))

    def test_healed_spots_are_the_same_at_both_sizes(self):
        for amount in (.63, 1.):
            preview, export = self.both(Retouch(acne=amount))
            self.assertGreater(np.count_nonzero(levels(preview, self.preview) > 4), 500)            # (something healed)
            self.assertLess(levels(resize_photo(export, 1560), preview).max(), 2.)
        preview, export = self.both(Retouch(acne=1., method=1))                                     # the complaint
        self.assertGreater(levels(resize_photo(export, 1560), preview).max(), 4)

    def test_so_are_strokes_of_the_hand_brush(self):
        strokes = (Stroke('heal', ((.30, .60),), .015, 1.),
                   Stroke('heal', tuple((.2 + .02 * i, .8 + .004 * i) for i in range(20)), .006, .8))
        for analysis in (replace(self.analysis, found={}), None):
            preview = render_retouch(self.preview, Retouch(), strokes, analysis)
            export = render_retouch(self.full, Retouch(), strokes, analysis)
            self.assertGreater(np.count_nonzero(levels(preview, self.preview)), 500)
            self.assertLess(levels(resize_photo(export, 1560), preview).max(), 2.)

    def test_a_healed_spot_keeps_the_grain_of_the_skin(self):
        """3.0.1 left a smooth disc at 100 %."""
        x, y = round(CHEEKS[0][0] * 3400), round(CHEEKS[0][1] * 4400)
        disc, beside = np.s_[y - 14:y + 15, x - 14:x + 15], np.s_[y - 14:y + 15, x + 150:x + 180]
        for amount, method, low, high in ((1., 2, .75, 1.35), (.63, 2, .75, 1.35), (1., 1, 0, .4)):
            _, export = self.both(Retouch(acne=amount, method=method),
                                  () if method == 2 else (Stroke('heal', (CHEEKS[0],), .02, 1.),))
            grain = fine(export)
            self.assertTrue(low <= grain[disc].std() / grain[beside].std() <= high, (amount, method))

    def test_nothing_beside_the_spots_changes(self):
        found = replace(self.analysis, found={})
        export = render_retouch(self.full, Retouch(acne=1.), (), found)
        strokes = skin_steps.blemishes(self.full, found, 1.)
        near = np.zeros(self.full.shape[:2], np.uint8)
        for stroke in strokes:
            cv2.circle(near, (round(stroke.points[0][0] * 3399), round(stroke.points[0][1] * 4399)),
                       round(stroke.radius * 3400) + 8, 1, -1)
        self.assertTrue(np.array_equal(export[near == 0], self.full[near == 0]))

    def test_reducing_undoes_raising(self):
        low = np.random.default_rng(1).random((90, 70, 3)).astype(np.float32)
        for shape in ((297, 231), (360, 280), (100, 78)):
            full = skin_steps._raise(low, (0, 0), low.shape[:2], (0, 0, shape[1], shape[0]), shape)
            back = cv2.resize(full, (70, 90), interpolation=cv2.INTER_AREA)
            self.assertLess(np.abs(back - low).max(), 2e-3, shape)


class WhatIsABlemish(unittest.TestCase):
    def spots(self, rgb, faces=None, **kinds):
        h, w = rgb.shape[:2]
        found = skin_steps.find_spots(photo(rgb), analysis_of((h, w), faces or [face_row()], **kinds))
        return [(x * w, y * h) for x, y, *_ in found]

    def hits(self, spots, places, w=1000, h=1200):
        return [any(np.hypot(a - x * w, b - y * h) < 8 for a, b in spots) for x, y in places]

    def test_pimples_are_found_and_moles_and_paint_are_not(self):
        rgb = grainy_skin(1200, 1000, .01)
        moles, paint = ((.36, .66), (.62, .24)), ((.40, .20),)
        for x, y in CHEEKS:
            stain(rgb, x, y, 8, PIMPLE)
        for x, y in moles:
            stain(rgb, x, y, 7, MOLE)
        for x, y in paint:
            stain(rgb, x, y, 9, (.1, 3.4, 3.2))
        spots = self.spots(rgb)
        self.assertEqual(self.hits(spots, CHEEKS), [True] * len(CHEEKS))
        self.assertEqual(self.hits(spots, moles + paint), [False] * 3)
        self.assertLessEqual(len(spots), len(CHEEKS) + 1)

    def test_a_beard_is_skipped_as_a_whole(self):
        """Stubble is dark without being red; 3.0.1 filled its 35 places with it."""
        rgb = grainy_skin(1200, 1000, .01)
        draw = np.random.default_rng(5)
        for x, y in zip(draw.uniform(.28, .72, 1500), draw.uniform(.70, .83, 1500)):
            stain(rgb, x, y, 2, (.8, 1.3, 1.8))
        beard = lambda spots: sum(y > .70 * 1200 for _, y in spots)                             # noqa: E731
        self.assertEqual(beard(self.spots(rgb)), 0)
        found = analysis_of((1200, 1000), [face_row()])
        _, old = retouch._adjustment_maps(photo(rgb), found, Retouch(acne=1., method=1))
        self.assertGreater(len(old), 10)

    def test_the_limit_follows_the_grain_of_the_skin(self):
        """The same marks: spots on clear skin; on mottled skin they are like the rest of it, and nothing is taken."""
        for amount in (.004, .13):
            rgb = grainy_skin(1200, 1000, .004)
            draw = np.random.default_rng(8)
            blood = cv2.GaussianBlur(draw.normal(0, 1, (1200, 1000)).astype(np.float32), (0, 0), 3)
            rgb[..., 1:] *= np.exp2(amount * blood / blood.std())[..., None]
            for x, y in CHEEKS:
                stain(rgb, x, y, 9, (.05, .48, .44))
            spots = self.spots(rgb)
            if amount < .01:
                self.assertEqual(self.hits(spots, CHEEKS), [True] * len(CHEEKS))
            else:
                self.assertLess(len(spots), 8)

    def test_ears_neck_and_hairline_are_no_place_for_it(self):
        rgb = grainy_skin(1200, 1000, .01)
        outside = ((.12, .45), (.88, .45), (.5, .95), (.10, .52), (.5, .06))
        for x, y in outside:
            stain(rgb, x, y, 8, PIMPLE)
        self.assertEqual(self.spots(rgb), [])

    def test_a_turned_photo_has_the_same_spots(self):
        rgb = grainy_skin(1200, 1000, .01)
        for x, y in CHEEKS:
            stain(rgb, x, y, 8, PIMPLE)
        for turns in range(4):
            turn = lambda p: turned_point(p, turns)                                         # noqa: E731,B023
            corners = [turn(p) for p in ((.2, .15), (.8, .85))]
            low, high = np.min(corners, axis=0), np.max(corners, axis=0)
            face = face_row((*low, *(high - low)), [turn(p) for p in ((.38, .40), (.62, .40))], turn((.5, .55)),
                            [turn(p) for p in ((.42, .68), (.58, .68))])
            turned = np.ascontiguousarray(np.rot90(rgb, turns))
            h, w = turned.shape[:2]
            places = [turn(p) for p in CHEEKS]
            self.assertEqual(self.hits(self.spots(turned, [face]), places, w, h), [True] * len(places), turns)

    def test_no_face_no_spots(self):
        rgb = grainy_skin(600, 500, .01)
        stain(rgb, .5, .5, 8, PIMPLE)
        image = photo(rgb)
        nobody = analysis_of((600, 500), [])
        self.assertTrue(np.array_equal(render_retouch(image, Retouch(acne=1.), (), nobody), image))


def draw_eyes(rgb, pupil, ring=None, at=((.38, .40), (.62, .40)), radius=.022):
    """Open eyes with a brown iris; `pupil` a colour and its share of the iris, `ring` the colour of a lens."""
    h, w = rgb.shape[:2]
    v, u = np.mgrid[:h, :w].astype(np.float32)
    for x, y in at:
        size = radius * w
        away = np.hypot(u - x * w, v - y * h) / size
        opening = np.square((u - x * w) / (2.2 * size)) + np.square((v - y * h) / (1.05 * size)) < 1
        for inside, colour in ((opening, (.86, .82, .80)), (opening & (away < 1), (.30, .19, .12)),
                               (opening & (away < 1.1) & (ring is not None), ring or (0, 0, 0)),
                               (opening & (away < (pupil[1] if ring is None else .4)), pupil[0])):
            soft = cv2.GaussianBlur(inside.astype(np.float32), (0, 0), .03 * size + .4)[..., None]
            rgb += (np.array(colour, np.float32) - rgb) * soft
    return rgb


DARK = ((.05, .04, .04), .4)
GLOW = ((.86, .16, .14), .62)
LENSES = {'red': (.75, .10, .10), 'pink': (.88, .45, .62), 'purple': (.55, .30, .80), 'orange': (.90, .50, .15)}
LIGHTS = {'daylight': (1, 1, 1), 'warm': (1.05, .78, .50), 'red': (1.1, .55, .28)}


class RedEyes(unittest.TestCase):
    def eyes(self, pupil, ring=None, light='daylight', size=(1200, 1000)):
        rgb = draw_eyes(grainy_skin(*size, .006), pupil, ring)
        return photo(linear_to_srgb(srgb_to_linear(rgb) * np.array(LIGHTS[light], np.float32)))

    def corrected(self, image, **cfg):
        return render_retouch(image, Retouch(redeye=1., **cfg), (), analysis_of((600, 500), [face_row()]))

    def test_eyes_that_are_not_red_do_not_change_in_any_light(self):
        for light in LIGHTS:
            image = self.eyes(DARK, light=light)
            self.assertTrue(np.array_equal(self.corrected(image), image), light)

    def test_a_coloured_lens_is_not_a_red_eye(self):
        for name, colour in LENSES.items():
            for light in LIGHTS:
                image = self.eyes(DARK, colour, light)
                self.assertTrue(np.array_equal(self.corrected(image), image), (name, light))
        self.assertFalse(np.array_equal(self.corrected(self.eyes(DARK, LENSES['red']), method=1),
                                        self.eyes(DARK, LENSES['red'])))                            # the complaint

    def test_a_red_pupil_is_made_dark_and_nothing_else(self):
        for light in LIGHTS:
            image = self.eyes(GLOW, light=light)
            result = self.corrected(image)
            v, u = np.mgrid[:1200, :1000]
            for x, y in ((380, 480), (620, 480)):
                away = np.hypot(u - x, v - y) / 22
                pupil = result[away < .5].astype(np.float32) / 65535
                self.assertLess(float(pupil.max()), .25, light)
                self.assertLess(float((pupil[:, 0] - pupil[:, 1]).max()), .05, light)
                image[away < 1] = result[away < 1]
            self.assertTrue(np.array_equal(result, image), light)

    def test_the_export_corrects_what_the_preview_corrects(self):
        full = self.eyes(GLOW, size=(2600, 2100))
        preview = resize_photo(full, 1560)
        found = analysis_of((800, 650), [face_row()])
        a, b = (render_retouch(image, Retouch(redeye=1.), (), found) for image in (preview, full))
        self.assertGreater(np.count_nonzero(levels(a, preview) > 20), 500)
        # (the edge of the pupil lies between the points of the 1250 px map; 3.0.1 has the same there)
        self.assertLess(np.percentile(levels(resize_photo(b, 1560), a)[levels(a, preview) > 0], 95), 12)


class LocalLight(unittest.TestCase):
    """A lit oval on a dark ground: its shade towards the outline is form, the patches on it are uneven light."""

    @classmethod
    def setUpClass(cls):
        h, w = 1200, 1000
        v, u = np.mgrid[:h, :w].astype(np.float32)
        out = np.square((u - 500) / 300) + np.square((v - 600) / 400)
        stops = -1.6 * np.clip(out, 0, 1) ** 3
        cls.shadow, cls.shine = (np.exp(-(np.square(u - x) + np.square(v - y)) / (2 * 22 ** 2))
                                 for x, y in ((420, 760), (590, 700)))
        linear = srgb_to_linear(grainy_skin(h, w, .004)) * np.exp2(stops - .30 * cls.shadow)[..., None]
        linear += (.16 * cls.shine)[..., None]                                                  # (a gloss is white)
        skin = cv2.GaussianBlur((out < 1).astype(np.float32), (0, 0), 3)
        cls.image = photo(linear_to_srgb(linear) * skin[..., None])
        cls.analysis = analysis_of((h, w), [face_row()], skin)
        depth = cv2.distanceTransform(np.uint8(skin > .5), cv2.DIST_L2, 5)
        cls.band, cls.inside = (depth > 3) & (depth < 24), depth > 60

    def stops(self, **cfg):
        maps, _ = retouch._adjustment_maps(self.image, self.analysis, Retouch(**cfg))
        return np.asarray(maps[7])

    def test_no_bright_rim_at_the_outline(self):
        old, new = (self.stops(local_dodge=1., method=method) for method in (1, 2))
        self.assertGreater(old[self.band].mean(), .05)                                              # the complaint
        self.assertLess(new[self.band].mean(), .2 * old[self.band].mean())
        self.assertGreater(new[self.shadow > .9].mean(), .06)
        self.assertLessEqual(np.abs(new).max(), .25)

    def test_burning_keeps_the_colour_of_the_skin(self):
        place = self.shine > .8
        old, new = (render_retouch(self.image, Retouch(local_burn=1., method=method), (), self.analysis)
                    for method in (1, 2))

        def colour(image):
            pixels = image[place].astype(float)
            return float(np.mean(1 - pixels.min(axis=-1) / pixels.max(axis=-1)))

        self.assertLess(new[place].mean(), self.image[place].mean())
        self.assertLessEqual(-self.stops(local_burn=1.).min(), .25)
        self.assertGreater(colour(new), colour(self.image) * 1.05)
        self.assertGreater(colour(new), colour(old) * 1.05)

    def test_zero_is_the_original(self):
        for cfg in (Retouch(local_dodge=0., local_burn=0., redeye=0., acne=0.), Retouch(method=2)):
            self.assertIs(render_retouch(self.image, cfg, (), self.analysis), self.image)


class SmallFaces(unittest.TestCase):
    """A row of heads; the segmentation model saw the first four only, as with the fifth face of a group."""
    TONES = ((.80, .62, .52), (.62, .44, .34), (.36, .24, .18), (.90, .76, .68), (.80, .62, .52), (.40, .27, .20),
             (.70, .69, .70))                                                   # the last one wears a grey mask
    LIGHT = {'daylight': (1, 1, 1), 'warm': (1.05, .78, .50), 'cool': (.78, .95, 1.15), 'dim': (.16, .15, .13)}

    def group(self, light='daylight', wide=60, seen=4):
        h, w = 700, 1560
        rgb = np.full((h, w, 3), (.35, .42, .38), np.float32)
        truth, model, faces = np.zeros((h, w), np.float32), np.zeros((h, w), np.float32), []
        for index, tone in enumerate(self.TONES):
            x, y, tall = 110 + 210 * index, 350, 1.3 * wide
            oval = lambda image, u, v, a, b, colour: cv2.ellipse(                           # noqa: E731,B023
                image, (round(x + u * wide), round(y + v * tall)), (round(a * wide), round(b * tall)), 0, 0, 360,
                colour, -1, cv2.LINE_AA)
            oval(rgb, 0, -.12, .68, .72, (.10, .07, .05))                                   # (hair)
            for image, colour in ((rgb, tone), (truth, 1.), *(((model, 1.),) if index < seen else ())):
                oval(image, 0, 0, .46, .5, colour)
            for eye in (-.2, .2):
                oval(rgb, eye, -.1, .09, .04, (.1, .08, .08))
            place = lambda u, v: ((x + u * wide) / w, (y + v * tall) / h)                   # noqa: E731,B023
            faces.append(face_row(((x - .5 * wide) / w, (y - .5 * tall) / h, wide / w, tall / h),
                                  (place(-.2, -.1), place(.2, -.1)), place(0, .08), (place(-.15, .26), place(.15, .26))))
        rgb += np.random.default_rng(2).normal(0, .006, rgb.shape).astype(np.float32)
        lit = srgb_to_linear(np.clip(rgb, 0, 1)) * np.array(self.LIGHT[light], np.float32)
        return photo(linear_to_srgb(lit)), truth, analysis_of((h, w), faces, model), faces

    def box(self, face, shape):
        h, w = shape
        x0, y0, x1, y1 = np.round((face[:2], face[:2] + face[2:4]) * np.array((w, h))).astype(int).ravel()
        return np.s_[y0:y1, x0:x1]

    def test_the_fifth_face_and_later_ones_get_skin_and_a_mask_does_not(self):
        for light in self.LIGHT:
            for wide in (40, 60, 90):
                image, truth, analysis, faces = self.group(light, wide)
                before = retouch.skin_selection(truth.shape, analysis, 1)
                skin_steps.small_faces(image, analysis)
                skin = retouch.skin_selection(truth.shape, analysis, 2)
                for index, face in enumerate(faces):
                    own, wanted, old = (m[self.box(face, truth.shape)] for m in (skin, truth, before))
                    if index < 4:
                        self.assertTrue(np.array_equal(own, old), (light, wide, index))             # unchanged
                    elif index < 6:
                        self.assertLess(old.max(), .1)
                        self.assertGreater(iou(own > .5, wanted > .5), .65, (light, wide, index))
                    else:
                        self.assertLess(own.max(), .1, (light, wide))
                hair = np.s_[:round(faces[4][1] * 700) - 3, 850:]
                self.assertLess(skin[hair].max(), .3, (light, wide))
                self.assertEqual(skin_steps.faces_without_skin(analysis), 1)
                self.assertTrue(np.array_equal(before, retouch.skin_selection(truth.shape, analysis, 1)))

    def test_the_steps_reach_them_and_only_with_method_2(self):
        image, _, analysis, faces = self.group()
        analysis.person = cv2.resize(analysis.segments.skin, (256, 256))                    # (it misses them too)
        for method in (1, 2):
            changed = levels(render_retouch(image, Retouch(cool_skin=1., method=method), (), analysis), image)
            self.assertGreater(changed[self.box(faces[1], image.shape[:2])].mean(), 2)
            self.assertEqual(changed[self.box(faces[4], image.shape[:2])].mean() > 2, method == 2)

    def test_too_small_or_nobody(self):
        image, truth, analysis, _ = self.group(wide=24)
        self.assertEqual(skin_steps.faces_without_skin(analysis), 0)                                # (not looked at)
        skin_steps.small_faces(image, analysis)
        self.assertEqual(skin_steps.faces_without_skin(analysis), 3)
        self.assertTrue(np.array_equal(retouch.skin_selection(truth.shape, analysis, 2),
                                       retouch.skin_selection(truth.shape, analysis, 1)))
        nobody = analysis_of((700, 1560), [])
        skin_steps.small_faces(image, nobody)
        self.assertEqual(skin_steps.faces_without_skin(nobody), 0)

    def test_a_turned_photo(self):
        image, truth, analysis, faces = self.group()
        for turns in (1, 2, 3):
            turned = np.ascontiguousarray(np.rot90(image, turns))
            turn = lambda p: turned_point(p, turns)                                         # noqa: E731,B023
            rows = []
            for face in faces:
                corners = np.array([turn(face[:2]), turn(face[:2] + face[2:4])])
                low, high = corners.min(axis=0), corners.max(axis=0)
                rows.append(face_row((*low, *(high - low)), [turn(face[a:a + 2]) for a in (4, 6)], turn(face[8:10]),
                                     [turn(face[a:a + 2]) for a in (10, 12)]))
            there = analysis_of(turned.shape[:2], rows, np.rot90(analysis.segments.skin, turns))
            skin_steps.small_faces(turned, there)
            back = np.rot90(retouch.skin_selection(turned.shape[:2], there, 2), -turns)
            for index in (4, 5):
                place = self.box(faces[index], truth.shape)
                self.assertGreater(iou(back[place] > .5, truth[place] > .5), .65, (turns, index))


class FoundOnce(unittest.TestCase):
    def setUp(self):
        rgb = grainy_skin(1900, 1600, .01)
        for x, y in CHEEKS:
            stain(rgb, x, y, 13, PIMPLE)
        self.full = photo(rgb)
        self.preview = resize_photo(self.full, 1560)
        self.analysis = analysis_of((950, 800), [face_row()])

    def test_the_preview_and_the_export_ask_once(self):
        with mock.patch.object(skin_steps, 'find_spots', wraps=skin_steps.find_spots) as find:
            for image in (self.preview, self.full):
                for amount in (.4, .9):
                    render_retouch(image, Retouch(acne=amount), (), replace(self.analysis))     # (as analyze_pose)
        self.assertEqual(find.call_count, 1)

    def test_a_small_drag_frame_is_looked_at_again_on_the_preview(self):
        small = resize_photo(self.full, 520)
        with mock.patch.object(skin_steps, 'find_spots', wraps=skin_steps.find_spots) as find:
            for image in (small, small, self.preview, small, self.full):
                render_retouch(image, Retouch(acne=.8), (), self.analysis)
        self.assertEqual([max(call.args[0].shape) for call in find.call_args_list], [520, 1560])

    def test_two_threads(self):
        alone = [render_retouch(image, Retouch(acne=.8), (), replace(self.analysis, found={}))
                 for image in (self.preview, self.full)]
        for _ in range(3):
            shared = replace(self.analysis, found={})
            with mock.patch.object(skin_steps, 'find_spots', wraps=skin_steps.find_spots) as find, \
                    ThreadPoolExecutor(2) as pool:
                jobs = [pool.submit(render_retouch, image, Retouch(acne=.8), (), shared)
                        for image in (self.preview, self.full)]
                together = [job.result() for job in jobs]
            self.assertEqual(find.call_count, 1)
            for a, b in zip(alone, together):
                self.assertTrue(np.array_equal(a, b))


class TheFormerStepsStay(unittest.TestCase):
    def test_method_1_never_enters_the_new_module(self):
        rgb = grainy_skin(700, 600, .01)
        for x, y in CHEEKS:
            stain(rgb, x, y, 6, PIMPLE)
        image = photo(rgb)
        found = analysis_of((700, 600), [face_row()])
        # (眼白血絲, 臉部立體 and the make-up of the eyes are one step each for photos of both methods: test_eye_veins33.py,
        # test_face_form32.py, test_eye_look32.py)
        names = {field.name for field in retouch.Retouch.__dataclass_fields__.values()} - {'shape', 'v2', 'method', 'eye_veins', 'face_form',
                                                                                        'people', *retouch.EYE_LOOK}
        cfg = Retouch(**{name: .5 for name in names if name != 'flyaway'}, method=1)
        own = {name for name, value in vars(skin_steps).items()
               if callable(value) and getattr(value, '__module__', '') == skin_steps.__name__}
        forbidden = {name: mock.Mock(side_effect=AssertionError(name)) for name in own}
        self.assertIn('blemishes', forbidden)
        with mock.patch.multiple(skin_steps, **forbidden):
            render_retouch(image, cfg, (Stroke('heal', ((.3, .3),), .02, 1.),), found, detect_pose=False)
        self.assertEqual(found.found, {})


if __name__ == '__main__':
    unittest.main()
