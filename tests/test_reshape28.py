"""Studio 2.8.0 QA (2026-12-25): face and body reshaping (`reshape`), on figures built by hand.

The joints are MediaPipe's 33 (11/12 shoulders, 23/24 hips, 25/26 knees, 27/28 ankles), `world` is the model's metric
space (x to the right, y down, z away from the camera). No model runs here, so every case is exact and quick.
"""
import unittest

import cv2
import numpy as np

from tone_relay import reshape
from tone_relay.portrait_pose import BodyPose
from tone_relay.reshape import Reshape, portrait_warp


def figure(*, turn=0., back=False, hips_in_frame=True, shape=(240, 160)):
    """A standing person. `turn`: degrees the torso is turned to the picture's right (90 = profile);
    `back`: seen from behind; `hips_in_frame=False`: a half-length portrait (the hips are placed below the frame,
    as the pose model does, and are not visible)."""
    scale = 1. if hips_in_frame else 2.6
    angle = np.radians(turn)
    half = .10 * np.cos(angle) * scale              # half the shoulder distance as the picture shows it
    side = -1. if back else 1.                      # the person's left shoulder (11) is on the picture's right
    middle, top = .50, .27 if hips_in_frame else .55
    points = np.zeros((33, 2), np.float32)
    points[0] = (middle, top - .11 * scale)
    points[11], points[12] = (middle + side * half, top), (middle - side * half, top)
    points[23], points[24] = (middle + side * .6 * half, top + .25 * scale), (middle - side * .6 * half, top + .25 * scale)
    for joint, (dx, dy) in {13: (.14, .13), 15: (.16, .25), 25: (.06, .43), 27: (.06, .61), 29: (.06, .63), 31: (.07, .65)}.items():
        points[joint] = (middle + side * dx * scale * max(.3, np.cos(angle)), top + dy * scale)
        points[joint + 1] = (middle - side * dx * scale * max(.3, np.cos(angle)), top + dy * scale)
    visible = ((points >= 0) & (points <= 1)).all(axis=1).astype(np.float32)
    world = np.zeros((33, 3), np.float32)
    world[:, 0] = (points[:, 0] - middle) * 1.6
    world[:, 1] = (points[:, 1] - top) * 2.4
    depth = .16 * np.sin(angle) * (1. if back else -1.)
    world[11, 2], world[12, 2] = -depth * side, depth * side
    world[11, 0], world[12, 0] = side * .16 * np.cos(angle), -side * .16 * np.cos(angle)
    height, width = shape
    mask = np.zeros(shape, np.float32)
    size = np.array((width - 1, height - 1), np.float32)
    for a, b, radius in ((11, 23, .09), (12, 24, .09), (11, 12, .05), (23, 25, .05), (24, 26, .05), (25, 27, .04),
                         (26, 28, .04), (11, 13, .035), (13, 15, .03), (12, 14, .035), (14, 16, .03)):
        start, stop = (np.rint(points[i] * size).astype(int) for i in (a, b))
        cv2.line(mask, tuple(map(int, start)), tuple(map(int, stop)), 1., max(2, round(radius * scale * width * 2)))
    cv2.circle(mask, tuple(map(int, np.rint(points[0] * size))), round(.08 * scale * width), 1., -1)
    return BodyPose(points, visible, cv2.GaussianBlur(mask, (0, 0), 1.), visible.copy(), world)


SIZE = np.array((999., 1499.), np.float32)             # a 1000 x 1500 picture


class ChestOfATurnedHalfLengthPortrait(unittest.TestCase):
    """Owner report: the chest is located at the armpit. Reproduced on a three-quarter portrait cut at the waist
    (p3m_14 of the QA set): with the hips outside the frame the chest was put at the middle of the two shoulder
    points, which lie almost on top of each other at the near shoulder."""

    def test_the_chest_is_below_and_in_front_of_the_shoulders(self):
        pose = figure(turn=70, hips_in_frame=False)
        self.assertFalse(pose.visible(23, 24))
        region = reshape._chest_region(pose, SIZE)
        shoulder = pose.points[[11, 12]].mean(axis=0) * SIZE
        torso = np.linalg.norm(pose.points[[23, 24]].mean(axis=0) * SIZE - shoulder)
        offset = region.center - shoulder
        self.assertGreater(offset[1], .25 * torso)               # at chest height (2.8.0: 0.04 of the torso)
        self.assertGreater(offset[0], .08 * torso)               # on the side the person faces (the picture's right)
        self.assertGreater(region.span, .18 * torso)             # and of the chest's size, not the 2-D shoulder gap

    def test_the_same_person_with_the_hips_in_the_frame_gets_the_same_chest(self):
        cut, whole = figure(turn=70, hips_in_frame=False), figure(turn=70)
        chest = lambda pose: (reshape._chest_region(pose, SIZE).center - pose.points[[11, 12]].mean(axis=0) * SIZE) / (
            np.linalg.norm((pose.points[[23, 24]].mean(axis=0) - pose.points[[11, 12]].mean(axis=0)) * SIZE))
        np.testing.assert_allclose(chest(cut), chest(whole), atol=.08)

    def test_a_person_facing_the_camera_is_as_before(self):
        pose = figure(hips_in_frame=False)
        region = reshape._chest_region(pose, SIZE)
        left, right = pose.points[[11, 12]] * SIZE
        span = np.linalg.norm(left - right)
        np.testing.assert_allclose(region.center, (left + right) / 2 + (0, .36 * 1.17 * span), atol=.5)
        self.assertAlmostEqual(region.span, span, delta=.5)


class BackToTheCamera(unittest.TestCase):
    """胸部豐盈 was offered for a person seen from behind and rounded out the back (aimP_01, aimP_10, p3m_18)."""

    def test_a_back_is_told_from_a_front(self):
        self.assertTrue(reshape.facing_away(figure(back=True)))
        self.assertTrue(reshape.facing_away(figure(back=True, turn=40)))
        self.assertFalse(reshape.facing_away(figure()))
        self.assertFalse(reshape.facing_away(figure(turn=60)))
        self.assertFalse(reshape.facing_away(figure(hips_in_frame=False)))
        self.assertFalse(reshape.facing_away(None))

    def test_bust_fullness_leaves_a_back_alone_and_bust_width_still_works(self):
        back, front = figure(back=True), figure()
        faces = np.empty((0, 15), np.float32)
        self.assertIsNone(portrait_warp((1500, 1000), Reshape(bust=1.), faces, back))
        self.assertIsNotNone(portrait_warp((1500, 1000), Reshape(bust=1.), faces, front))
        self.assertIsNotNone(portrait_warp((1500, 1000), Reshape(bust_width=1.), faces, back))


def turned_over(pose):
    """The same person in a picture turned by 180 degrees."""
    world = pose.world.copy()
    world[:, :2] *= -1
    return BodyPose(1 - pose.points, pose.visibility, np.ascontiguousarray(pose.mask[::-1, ::-1]), pose.presence, world)


class HeadSideOfTheShoulders(unittest.TestCase):
    """脖子寬度, 脖子長度, 肩線高度 and the chest of a half-length portrait took "down" to be the lower side of the
    picture. On a person lying down or upside down (p3m_01 and p3m_03 of the QA set turned by 180 degrees,
    cocoP_35) they worked on the chest side of the shoulders, and the chest was put on the neck."""

    def where(self, pose, **sliders):
        warp = portrait_warp((1500, 1000), Reshape(**sliders), np.empty((0, 15), np.float32), pose)
        size = np.array(warp.offsets.shape[1::-1], np.float32) - 1
        strength = np.hypot(*np.moveaxis(warp.offsets, -1, 0))
        rows, columns = np.nonzero(strength > .5 * strength.max())
        shoulder, nose = pose.points[[11, 12]].mean(axis=0) * size, pose.points[0] * size
        centre = np.array((columns.mean(), rows.mean()))
        return float((centre - shoulder) @ (nose - shoulder) / np.linalg.norm(nose - shoulder) ** 2), warp

    def test_the_neck_is_between_the_shoulders_and_the_head_either_way_up(self):
        for pose in (figure(), turned_over(figure()), figure(hips_in_frame=False), turned_over(figure(hips_in_frame=False))):
            for slider in ('neck', 'neck_length'):
                toward_head, _ = self.where(pose, **{slider: 1.})
                self.assertGreater(toward_head, .15, slider)

    def test_the_shoulder_line_is_raised_toward_the_head(self):
        for pose in (figure(), turned_over(figure())):
            _, warp = self.where(pose, shoulder_line=1.)
            size = np.array(warp.offsets.shape[1::-1], np.float32) - 1
            x, y = np.rint(pose.points[11] * size).astype(int)
            head = (pose.points[0] - pose.points[[11, 12]].mean(axis=0)) * size
            # a backward map: raising the shoulder samples from the side away from the head
            self.assertLess(float(warp.offsets[y, x] @ head), 0)

    def test_the_chest_of_a_half_length_portrait_is_on_the_body_side(self):
        for pose in (figure(hips_in_frame=False), turned_over(figure(hips_in_frame=False))):
            region = reshape._chest_region(pose, SIZE)
            shoulder, nose = pose.points[[11, 12]].mean(axis=0) * SIZE, pose.points[0] * SIZE
            self.assertLess(float((region.center - shoulder) @ (nose - shoulder)), 0)

    def test_an_upright_person_is_as_before(self):
        pose = figure()
        size = np.array((340., 511.), np.float32)
        for slider, expected in (('neck', (0., -1.)), ('shoulder_line', (0., -1.))):
            toward_head, warp = self.where(pose, **{slider: .6})
            self.assertGreater(toward_head, 0)
        down = reshape._toward_feet(pose, pose.points * size, pose.points[[11, 12]].mean(axis=0) * size,
                                    np.array((0., 1.), np.float32))
        np.testing.assert_array_equal(down, (0., 1.))


NO_FACE = np.empty((0, 15), np.float32)
FACE = np.array([[.44, .11, .12, .10, .47, .15, .53, .15, .50, .17, .475, .19, .525, .19, .99]], np.float32)


def field(pose, faces=NO_FACE, segments=None, **sliders):
    warp = portrait_warp((1500, 1000), Reshape(**sliders), faces, pose, segments=segments)
    return None if warp is None else warp.offsets * (np.array(warp.offsets.shape[1::-1], np.float32) - 1)


def least_determinant(offsets):
    dxy, dxx = np.gradient(offsets[..., 0])
    dyy, dyx = np.gradient(offsets[..., 1])
    return float(((1 + dxx) * (1 + dyy) - dxy * dyx).min())


class OneControlDoesNotWeakenAnother(unittest.TestCase):
    """Owner report: sliders sometimes without effect. All controls were added and the sum scaled by its steepest
    spot, so 身高, 腿長 or 胸部豐盈 past about half way scaled every other slider down (to 36 % with 身高 at 100)."""

    def setUp(self):
        self.pose = figure(shape=(256, 171))

    def own_share(self, strong, other, faces=NO_FACE):
        alone = field(self.pose, faces, **{other: .5})
        both = field(self.pose, faces, **{strong: 1., other: .5}) - field(self.pose, faces, **{strong: 1.})
        return float((both * alone).sum() / (alone ** 2).sum())

    def test_other_sliders_keep_their_movement(self):
        for strong in ('height', 'legs', 'bust', 'shoulder_line', 'hip_lift'):
            for other in ('waist', 'arms'):
                self.assertGreater(self.own_share(strong, other), .95, (strong, other))
            self.assertGreater(self.own_share(strong, 'eyes', FACE), .95, strong)

    def test_a_single_control_moves_as_it_did(self):
        size = (512, 341)
        for name in ('height', 'legs', 'bust', 'waist', 'thighs', 'shoulder_line'):
            cfg = Reshape(**{name: 1.})
            grid = reshape._Deformation(*size)
            reshape._body_geometry(grid, self.pose, cfg, None)
            edge = np.minimum(np.minimum(grid.x, grid.size[0] - grid.x), np.minimum(grid.y, grid.size[1] - grid.y))
            border = reshape.smoothstep(0, max(3., min(size) * .045), edge)
            dx, dy = grid.dx * border, grid.dy * border
            slope = max(float(np.max(abs(a) + abs(b))) for a, b in (np.gradient(dx), np.gradient(dy)))
            expected = np.stack((dx, dy), axis=-1) * (.74 / max(.74, slope))
            np.testing.assert_allclose(field(self.pose, **{name: 1.}), expected, atol=1e-4, err_msg=name)

    def test_a_kept_field_is_never_given_to_another_person_value_or_protection(self):
        first = field(self.pose, waist=.5, legs=.3)
        other = figure(turn=30, shape=(256, 171))
        self.assertFalse(np.allclose(field(other, waist=.5, legs=.3), first))
        np.testing.assert_array_equal(field(self.pose, waist=.5, legs=.3), first)
        self.assertGreater(np.abs(field(self.pose, waist=.6, legs=.3) - first).max(), .05)
        np.testing.assert_array_equal(field(self.pose, waist=.5, legs=.3, protect_clothes=False), first)   # no garment here
        np.testing.assert_array_equal(field(self.pose, waist=.5), field(figure(shape=(256, 171)), waist=.5))

    def test_no_combination_folds_the_picture(self):
        rng = np.random.default_rng(28)
        names = [name for name, _ in reshape.FACE_CONTROLS + reshape.BODY_CONTROLS]
        for _ in range(40):
            chosen = rng.choice(names, int(rng.integers(2, 14)), replace=False)
            sliders = {name: (float(rng.choice((-1., 1.))) if name != 'contour' else 1.) for name in chosen}
            offsets = field(self.pose, FACE, **sliders, protect_clothes=bool(rng.integers(2)))
            self.assertTrue(np.isfinite(offsets).all())
            self.assertGreater(least_determinant(offsets), .01, sliders)

    def test_leg_controls_together_still_keep_clear_of_a_garment(self):
        from tone_relay.portrait_segments import PortraitSegments
        pose = self.pose
        shape = pose.mask.shape
        clothes = np.zeros(shape, np.float32)                   # shorts from the hips to the middle of the thighs
        size = np.array(shape[::-1], np.float32) - 1
        top = pose.points[[23, 24]].mean(axis=0)[1] - .03
        bottom = (pose.points[23, 1] + pose.points[25, 1]) / 2
        clothes[round(top * size[1]):round(bottom * size[1]), round(.36 * size[0]):round(.64 * size[0])] = 1.
        clothes *= pose.mask > .5
        blank = np.zeros(shape, np.float32)
        segments = PortraitSegments(blank, blank, 1 - pose.mask, blank, clothes=clothes)
        offsets = field(pose, segments=segments, thighs=1., calves=1., legs=1.)
        self.assertGreater(np.abs(offsets).max(), 2.)           # the bare part of the legs does move
        grid = offsets.shape[:2]
        garment = reshape.protected_clothing(grid, segments, reshape.lower_leg_segments(pose))
        self.assertLess(np.abs(offsets[garment]).max(), .05)    # the garment stays
        y, x = np.mgrid[:grid[0], :grid[1]].astype(np.float32)
        moved = np.hypot(offsets[..., 0], offsets[..., 1]) > .05
        taken = cv2.remap(garment.astype(np.float32), x + offsets[..., 0], y + offsets[..., 1], cv2.INTER_LINEAR)
        self.assertEqual(float(taken[moved].max()), 0.)         # and no moved pixel is taken from it



class FaceOfAHeadThatLies(unittest.TestCase):
    """The detector finds a face at any roll since 2.8.1; the chin and jaw sliders then pulled at the nose."""

    @staticmethod
    def turned(face, quarters):
        """The detector's row for the picture turned `quarters` times to the left (np.rot90)."""
        x, y, w, h = face[0, :4]
        points = face[0, 4:14].reshape(5, 2)
        for _ in range(quarters):
            x, y, w, h = y, 1 - x - w, h, w
            points = np.column_stack((points[:, 1], 1 - points[:, 0]))
        return np.array([[x, y, w, h, *points.ravel(), face[0, 14]]], np.float32)

    def test_the_face_sliders_follow_the_head(self):
        for slider in ('chin', 'jaw', 'cheeks', 'smile', 'head', 'face_length', 'eyes'):
            def moved(quarters):
                warp = portrait_warp((1000, 1000), Reshape(**{slider: .8}), self.turned(FACE, quarters), None)
                offset = warp.offsets
                return np.rot90(np.hypot(offset[..., 0], offset[..., 1]), -quarters)
            upright = moved(0)
            for quarters in (1, 2, 3):
                with self.subTest(slider=slider, quarters=quarters):
                    self.assertLess(np.abs(moved(quarters) - upright).max(), .08 * upright.max())


if __name__ == '__main__':
    unittest.main()
