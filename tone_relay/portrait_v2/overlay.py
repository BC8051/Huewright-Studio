"""Render analysis layers onto an image (reports, Lab export). The Lab draws the same data interactively."""
import cv2
import numpy as np

from . import face_topology as T, facemesh, surface, wholebody
from .parsing import INDEX

LAYERS = ('boxes', 'ids', 'face_contour', 'face_points', 'face_mesh', 'skeleton', 'silhouette', 'body_regions',
          'skin', 'face_parts', 'hair', 'clothing', 'occlusion', 'influence', 'protected', 'confidence', 'parts')
COLORS = ((66, 135, 245), (245, 130, 48), (60, 180, 75), (230, 25, 75), (145, 30, 180), (70, 240, 240), (240, 50, 230),
          (210, 245, 60), (250, 190, 212), (0, 128, 128))
PART_COLORS = np.array([(0, 0, 0), (255, 220, 120), (255, 170, 90), (90, 160, 255), (120, 230, 120), (40, 170, 60),
                        (200, 255, 150), (80, 210, 120), (230, 255, 200), (150, 230, 170), (255, 120, 120), (220, 60, 60),
                        (255, 170, 200), (230, 100, 160), (160, 90, 220), (120, 60, 180)], np.uint8)


def color(pid):
    return COLORS[(pid - 1) % len(COLORS)]


def _tint(canvas, window, mask, rgb, alpha=.45):
    x0, y0, x1, y1 = window
    region = canvas[y0:y1, x0:x1]
    region[mask] = (region[mask] * (1 - alpha) + np.asarray(rgb, np.float32) * alpha).astype(np.uint8)


def _poly(canvas, pts, rgb, closed, width):
    cv2.polylines(canvas, [np.rint(pts * 8).astype(np.int32)], closed, rgb, width, cv2.LINE_AA, shift=3)


def confidence_color(value):
    value = float(np.clip(value, 0, 1))
    return (int(255 * min(1, 2 - 2 * value)), int(255 * min(1, 2 * value)), 40)


def influence_mask(person, name):
    """Pixels a tool on `name` may move (ellipse from the measured region, clipped to this person)."""
    region = person.regions.get(name)
    if region is None or region.center is None or not region.editable:
        return None
    x0, y0, x1, y1 = person.window
    mask = np.zeros((y1 - y0, x1 - x0), np.uint8)
    angle = float(np.degrees(np.arctan2(region.normal[1], region.normal[0])))
    cv2.ellipse(mask, (int(region.center[0] - x0), int(region.center[1] - y0)),
                (max(2, int(1.25 * region.half_width)), max(2, int(1.25 * region.half_length))), angle, 0, 360, 255, -1)
    return (mask > 0) & (person.mask >= .5) & ~protected_mask(person, name)


def protected_mask(person, name=None):
    """Pixels a body tool must not move: other people, rigid accessories, and arms/hands over the trunk."""
    out = np.zeros(person.mask.shape, bool)
    if person.others is not None:
        out |= person.others
    rigid = person.rigid_accessories
    if rigid is not None:
        out |= rigid
    if name in ('chest', 'waist', 'hips', 'torso') and person.parts is not None:
        out |= np.isin(person.parts, surface.ARMS)
    return out


def draw(rgb, photo, layers, *, selected=None, tool=None, scale=1.):
    """Return an RGB uint8 copy of `rgb` with the requested layers. `tool` limits control points to one feature."""
    canvas = rgb.copy()
    layers = set(layers)
    width = max(1, int(round(max(canvas.shape[:2]) / 700 * scale)))
    people = [p for p in photo.people if selected is None or p.id == selected]
    for p in people:
        c = color(p.id)
        if p.mask is not None:
            if 'silhouette' in layers:
                contours, _ = cv2.findContours((p.mask >= .5).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE,
                                               offset=(p.window[0], p.window[1]))
                cv2.drawContours(canvas, contours, -1, c, width, cv2.LINE_AA)
            if 'parts' in layers and p.parts is not None:
                x0, y0, x1, y1 = p.window
                seen = p.parts > 0
                canvas[y0:y1, x0:x1][seen] = (canvas[y0:y1, x0:x1][seen] * .45 + PART_COLORS[p.parts[seen]] * .55).astype(np.uint8)
            for layer, mask, tint in (('skin', p.skin, (255, 200, 150)), ('hair', p.hair, (160, 90, 255)),
                                      ('clothing', p.clothing, (60, 200, 255)), ('occlusion', p.others, (255, 60, 60))):
                if layer in layers and mask is not None:
                    _tint(canvas, p.window, mask, tint)
            if 'protected' in layers:
                _tint(canvas, p.window, protected_mask(p, tool), (255, 40, 40), .5)
            if 'influence' in layers and tool:
                area = influence_mask(p, tool)
                if area is not None:
                    _tint(canvas, p.window, area, (60, 255, 120), .5)
        if 'boxes' in layers:
            x0, y0, x1, y1 = map(int, p.box)
            cv2.rectangle(canvas, (x0, y0), (x1, y1), c, width, cv2.LINE_AA)
        if 'ids' in layers:
            x0, y0 = map(int, p.box[:2])
            label = f'#{p.id} {p.confidence:.2f}'
            cv2.putText(canvas, label, (x0 + 3, y0 + 9 * width + 6), cv2.FONT_HERSHEY_SIMPLEX, .45 * width, (0, 0, 0), 3 * width, cv2.LINE_AA)
            cv2.putText(canvas, label, (x0 + 3, y0 + 9 * width + 6), cv2.FONT_HERSHEY_SIMPLEX, .45 * width, c, width, cv2.LINE_AA)
        if 'skeleton' in layers and p.keypoints is not None:
            ok = p.keypoint_scores >= surface.MIN_SCORE
            for a, b in wholebody.SKELETON:
                if ok[a] and ok[b]:
                    cv2.line(canvas, tuple(map(int, p.keypoints[a])), tuple(map(int, p.keypoints[b])), c, width + 1, cv2.LINE_AA)
            for i in range(23):
                if ok[i]:
                    fill = confidence_color(p.keypoint_scores[i]) if 'confidence' in layers else (255, 255, 255)
                    cv2.circle(canvas, tuple(map(int, p.keypoints[i])), 2 * width + 1, fill, -1, cv2.LINE_AA)
                    cv2.circle(canvas, tuple(map(int, p.keypoints[i])), 2 * width + 1, (0, 0, 0), 1, cv2.LINE_AA)
        if 'body_regions' in layers:
            for name, region in p.regions.items():
                if tool and name != tool and not name.endswith(tool):
                    continue
                if region.center is None:
                    continue
                rc = confidence_color(region.confidence) if 'confidence' in layers else ((80, 255, 120) if region.editable else (255, 80, 80))
                for edge in (region.left_edge, region.right_edge):
                    if edge is not None and len(edge) > 1:
                        _poly(canvas, edge, rc, False, width)
                center = tuple(map(int, region.center))
                if name in ('chest', 'waist', 'hips') or tool:
                    cv2.drawMarker(canvas, center, rc, cv2.MARKER_CROSS if region.editable else cv2.MARKER_TILTED_CROSS, 8 * width, width + 1, cv2.LINE_AA)
                    cv2.putText(canvas, name, (center[0] + 5 * width, center[1] - 3 * width), cv2.FONT_HERSHEY_SIMPLEX, .38 * width, (0, 0, 0), 2 * width + 1, cv2.LINE_AA)
                    cv2.putText(canvas, name, (center[0] + 5 * width, center[1] - 3 * width), cv2.FONT_HERSHEY_SIMPLEX, .38 * width, rc, width, cv2.LINE_AA)
        face = p.face
        if face is not None:
            mesh = face.mesh[:, :2]
            if 'face_parts' in layers:
                masks, origin, _ = facemesh.semantic_masks(face, rgb, None if p.parsing is None else (p.parsing, p.window[:2]))
                h, w = masks['face'].shape
                view = canvas[origin[1]:origin[1] + h, origin[0]:origin[0] + w]
                for name, tint in (('face_skin', (255, 190, 140)), ('left_brow', (120, 70, 20)), ('right_brow', (120, 70, 20)),
                                   ('left_sclera', (255, 255, 255)), ('right_sclera', (255, 255, 255)), ('left_iris', (40, 120, 255)),
                                   ('right_iris', (40, 120, 255)), ('lips', (230, 40, 90)), ('teeth', (255, 255, 120)),
                                   ('nose', (255, 150, 60)), ('occlusion', (255, 0, 0))):
                    m = masks[name] > 127
                    view[m] = (view[m] * .5 + np.asarray(tint, np.float32) * .5).astype(np.uint8)
            if 'face_mesh' in layers:
                for x, y in mesh:
                    cv2.circle(canvas, (int(round(x)), int(round(y))), max(1, width - 1), (255, 255, 255), -1, cv2.LINE_AA)
            if 'face_contour' in layers:
                for name, region in facemesh.regions(face).items():
                    if name in ('forehead', 'left_cheek', 'right_cheek', 'left_under_eye', 'right_under_eye', 'upper_lip',
                                'lower_lip', 'nose', 'philtrum', 'left_eye_bag', 'right_eye_bag', 'left_upper_lid',
                                'right_upper_lid', 'left_lower_lid', 'right_lower_lid'):
                        continue
                    rc = c if region['editable'] else (150, 150, 150)
                    _poly(canvas, region['points'], rc, region['kind'] == 'polygon', max(1, width - 1))
            if 'face_points' in layers:
                names = T.GROUPS.get(tool) if tool in T.GROUPS else [n for g in T.GROUPS.values() for n in g]
                for name in names:
                    side = name.split('_')[0] if name.startswith(('left_', 'right_')) else None
                    hidden = side is not None and face.visibility[side] < .35
                    index = T.POINTS[name]
                    fill = (150, 150, 150) if hidden else confidence_color(face.confidence) if 'confidence' in layers else (255, 235, 60)
                    if f'face/{index}' in p.corrections:
                        fill = (60, 200, 255)
                    cv2.circle(canvas, tuple(map(int, np.rint(mesh[index]))), width + 1, fill, -1, cv2.LINE_AA)
                    cv2.circle(canvas, tuple(map(int, np.rint(mesh[index]))), width + 1, (0, 0, 0), 1, cv2.LINE_AA)
    return canvas
