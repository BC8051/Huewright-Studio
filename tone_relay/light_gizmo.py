"""Editor-only lighting handles in Qt logical pixels, independent of rendering."""

from dataclasses import dataclass, replace
from math import asin, atan2, cos, degrees, hypot, radians, sin

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen, QPolygonF

from .i18n import tr
from .light_scene import turned_about
from .relight import shaft_entrance_shear, StudioLight

_SHAFT, _SINGLE = -2, -1
_SHADOW = QColor(16, 18, 21, 214)
_GOLD = QColor('#ffca81')
_WHITE = QColor('#fff6e9')
_MINT = QColor('#80e0c4')
_DIAGONAL = 2 ** -.5
_LABELS = {
    'origin': '拖曳光源', 'size': '光源尺寸', 'distance': '燈光距離',
    'azimuth': '光源方向', 'length': '光束終點', 'cone': '聚光角度',
    'spread': '光束擴散', 'density': '散射密度', 'width': '光束寬度',
    'mask_center': '拖曳遮擋區', 'mask_size': '調整遮擋區大小',
}


@dataclass(frozen=True)
class Shown:
    """Positions and directions of a light as the photo is SEEN, and back to how they are stored.

    A light is stored in the frame as it was developed. On a photo that was turned or mirrored the handles were right, but
    the sliders still counted in that frame: 'from the top' was a light from the right. Quarter turns and the mirror only:
    straightening by some degrees and the crop leave the numbers as they are."""
    turns: int = 0          # quarter turns to the right, after the mirror (geometry.Geometry)
    flip: bool = False

    @classmethod
    def of(cls, geometry):
        return cls(geometry.turns % 4, bool(geometry.flip))

    def point(self, x, y):
        if self.flip:
            x = 1. - x
        for _ in range(self.turns):
            x, y = 1. - y, x
        return x, y

    def stored_point(self, x, y):
        for _ in range(self.turns):
            x, y = y, 1. - x
        return round(1. - x if self.flip else x, 6), round(y, 6)

    def angle(self, degree):
        return ((180. - degree if self.flip else degree) + 90. * self.turns) % 360.

    def stored_angle(self, degree):
        degree = degree - 90. * self.turns
        return (180. - degree if self.flip else degree) % 360.

    def moved(self, light, key, value, angle='azimuth'):
        """The fields of `light` to store when the slider of `key` ('x', 'y' or the name of the direction) says `value`."""
        if self == Shown() or key not in ('x', 'y', angle):
            return {key: value}
        if key == angle:
            return {key: self.stored_angle(value)}
        x, y = self.point(light.x, light.y)
        x, y = self.stored_point(value if key == 'x' else x, value if key == 'y' else y)
        return {'x': x, 'y': y}


def _unit(angle):
    return QPointF(cos(radians(angle)), sin(radians(angle)))


def _norm(p):
    return hypot(p.x(), p.y())


def _clip(value, lo=0., hi=1.):
    return min(max(value, lo), hi)


def _pin(point, frame):
    return QPointF(_clip(point.x(), frame.left(), frame.right()), _clip(point.y(), frame.top(), frame.bottom()))


def _distinct_pin(point, frame, previous):
    """Separate controls projected onto the same viewport edge."""
    anchor = _pin(point, frame)
    if all(_norm(anchor - other) >= 24 for other in previous):
        return anchor
    for distance in (26, 47, 68):
        for turn in range(0, 360, 45):
            pos = _pin(anchor + distance * _unit(turn), frame)
            if all(_norm(pos - other) >= 24 for other in previous):
                return pos
    return anchor


def _aux_handle(points, frame, angle, value):
    """Keep the non-geometric controls reachable even at a viewport edge."""
    for turn in (0, 30, -30, 60, -60, 90, -90, 120, -120, 150, -150, 180):
        pos = points['origin'] + _unit(angle + turn) * (36 + 70 * value)
        if frame.contains(pos) and all(_norm(pos - p) >= 24 for p in points.values()):
            return pos
    return _pin(pos, frame)


def _bearing(p):
    return degrees(atan2(p.y(), p.x())) % 360


def _radius(side, size):
    # Ring indicates one third of light falloff radius, a compact control
    # rather than the full reach of the light (which depends on depth).
    return side * (.18 + .90 * size) / 3.


@dataclass
class _Drag:
    target: int
    key: str
    shot: object
    optics: object
    box: QRectF
    start: QPointF
    origin: QPointF
    handle: QPointF
    light: object
    applied: bool = False


class LightGizmo:
    """Paint and hit-test the same projected points; never modify a photo buffer."""

    def __init__(self, editor):
        self.editor = editor
        self.canvas = editor.canvas
        self.panel = editor.studio_controls
        self.drag = None
        self.legacy = False
        self.panel.selection_changed.connect(self._select_studio)
        self.panel.changed.connect(self._select_studio)
        self.panel.show_guides.toggled.connect(self._refresh)
        self.panel.currentChanged.connect(self._refresh)
        self.editor.pages.currentChanged.connect(self._refresh)
        for key, knob in editor.optical_knobs.items():
            if key.startswith('relight'):
                knob.changed.connect(self._select_legacy)

    def _select_legacy(self):
        self.legacy = True
        self._refresh()

    def _select_studio(self):
        self.legacy = False
        self._refresh()

    def _refresh(self):
        self.finish()
        if self.canvas.cursor().shape() == Qt.CursorShape.OpenHandCursor:
            self.canvas.unsetCursor()
        self.canvas.update()

    def _as_drawn(self, light):
        """A lamp of the photo as its handles show it, and back again. The arrow and the cone of a spot, a softbox or a
        ring point where the light falls; version 2 stores where it comes from (light_scene.turned_about)."""
        return turned_about(light) if self.editor.current.optics.light_model != 1 else light

    def _lights(self):
        c, w, p = self.canvas, self.editor, self.panel
        # (`isVisible`: on another page, with the section folded up or the panel put away the photo is seen without them.
        # The handles of Creative Rays go by the same rule, on their own page: the two are never on the photo together.)
        if (c.before.isNull() or c.mode == 'before' or c.pick_color or c.draw_light or c.brush
                or w.pages.currentIndex() != 4 or not p.isVisible() or not p.show_guides.isChecked()
                or not p.isEnabled() or w.current is None or w.current.photo is None):
            return {}, None
        optics = w.current.optics
        if p.currentIndex() == 1:
            if optics.light_shafts.active or (self.drag and self.drag.target == _SHAFT):
                return {_SHAFT: optics.light_shafts}, _SHAFT
            return {}, None
        lights = {i: self._as_drawn(light) for i, light in enumerate(optics.studio_lights)
                  if light.enabled and (p.depth_available or not light.needs_depth)}
        selected = p.selected
        if optics.relight and p.depth_available and 'relight' in w.optical_knobs:
            lights[_SINGLE] = StudioLight(x=optics.relight_x, y=optics.relight_y,
                                          distance=optics.relight_distance, size=optics.relight_radius)
            if self.legacy or not optics.studio_lights:
                selected = _SINGLE
        return lights, selected

    def _geometry(self):
        """Keep off-viewport sources reachable while preserving their photo coordinates."""
        lights, selected = self._lights()
        if not lights:
            return {}, None, {}, None, None
        frame = QRectF(self.canvas.rect()).adjusted(17, 17, -17, -17)
        box = self.canvas.photo_rect()
        side = max(box.width(), box.height())
        origins = {i: self.canvas._view_point((light.x, light.y), box) for i, light in lights.items()}
        pins = {i: _pin(point, frame) for i, point in origins.items()}
        light = lights.get(selected)
        guides = {}
        if light is None:
            return pins, selected, guides, None, None
        origin = origins[selected]
        points = {'origin': pins[selected]}
        axis = _unit(light.azimuth)
        if selected == _SHAFT:
            endpoint = origin + axis * (side * light.length)
            spread = 7 + 69 * light.spread
            if light.parallel:
                offset = _unit(light.azimuth + 90) * (.38 * side * sin(radians(spread)))
                offset += axis * (_norm(offset) * shaft_entrance_shear(light))
                guides['edges'] = ((origin + offset, endpoint + offset), (origin - offset, endpoint - offset))
            else:
                guides['edges'] = tuple((origin, origin + _unit(light.azimuth + sign * spread)
                                          * (side * light.length / cos(radians(spread)))) for sign in (1, -1))
            points['length'] = _distinct_pin(endpoint, frame, points.values())
            first, last = guides['edges'][0]
            points['spread'] = _distinct_pin(first + (last - first) * .44, frame, points.values())
            guides['axis'] = endpoint
            # Width of individual beams and optical density have no direct
            # projection onto the scene. Small screen-space handles control them.
            points['width'] = _aux_handle(points, frame, light.azimuth - 90, light.width)
            points['density'] = _aux_handle(points, frame, light.azimuth + 180, light.density)
            if light.procedural and light.mask_mode != 'none':
                center = self.canvas._view_point((light.mask_x, light.mask_y), box)
                rx, ry = light.mask_rx * box.width(), light.mask_ry * box.height()
                guides['mask'] = center, rx, ry
                points['mask_center'] = _distinct_pin(center, frame, points.values())
                points['mask_size'] = _distinct_pin(center + QPointF(rx, ry) * _DIAGONAL, frame, points.values())
        else:
            if light.kind != 'directional':
                radius = _radius(side, light.size)
                guides['radius'] = radius
                size_angle = light.azimuth + 90 if light.kind != 'point' else 0.
                points['size'] = _pin(origin + _unit(size_angle) * radius, frame)
            if light.kind != 'point':
                length = 62 + 1.6 * light.tilt
                points['azimuth'] = _pin(pins[selected] + axis * length, frame)
                guides['axis'] = origin + axis * length
                if light.kind == 'spot':
                    guides['edges'] = tuple((origin, origin + _unit(light.azimuth + sign * light.cone)
                                              * (length + 34)) for sign in (-1, 1))
                    points['cone'] = _pin(guides['edges'][0][1], frame)
            if light.kind != 'directional':
                points['distance'] = _aux_handle(points, frame, size_angle + 90, light.distance)
        return pins, selected, guides, origin, points

    def handles(self):
        return self._geometry()[-1] or {}

    def _hit(self, pos):
        pins, selected, guides, origin, points = self._geometry()
        choices = [(i, 'origin', pt) for i, pt in pins.items()]
        if points:
            choices.extend((selected, name, point) for name, point in points.items()
                           if _norm(point - points['origin']) >= 16)
        # Prefer current lamp when older settings share exactly the same position.
        choices.sort(key=lambda item: (_norm(pos - item[2]), item[0] != selected))
        for target, key, center in choices:
            if _norm(pos - center) <= (15 if key == 'origin' else 11):
                return target, key, center
        if 'radius' in guides and abs(_norm(pos - origin) - guides['radius']) <= 5:
            return selected, 'size', pos
        return None

    @staticmethod
    def _line(painter, a, b, dashed=False):
        style = Qt.PenStyle.DashLine if dashed else Qt.PenStyle.SolidLine
        for color, width in ((_SHADOW, 2.8), (_GOLD, 1.2)):
            painter.setPen(QPen(color, width, style))
            painter.drawLine(a, b)

    def paint(self, painter):
        pins, selected, guides, origin, points = self._geometry()
        if not pins:
            return
        painter.save()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if 'radius' in guides:
            for color, width in ((_SHADOW, 2.6), (_GOLD, 1.2)):
                painter.setPen(QPen(color, width))
                painter.drawEllipse(origin, guides['radius'], guides['radius'])
        for a, b in guides.get('edges', ()):
            self._line(painter, a, b, True)
        if 'mask' in guides:
            for color, width in ((_SHADOW, 2.8), (_MINT, 1.2)):
                painter.setPen(QPen(color, width, Qt.PenStyle.DashLine))
                painter.drawEllipse(*guides['mask'])
        if 'axis' in guides:
            self._line(painter, origin, guides['axis'])
        for key, point in (points or {}).items():
            if key == 'origin' or _norm(point - points['origin']) < 16:
                continue
            if key in ('density', 'distance', 'width'):
                self._line(painter, points['origin'], point, True)
            painter.setBrush(_GOLD if self.drag and self.drag.key == key else _SHADOW)
            painter.setPen(QPen(_WHITE, 1.4))
            if key in ('mask_center', 'mask_size'):
                painter.setPen(QPen(_MINT, 1.7))
                painter.drawEllipse(point, 6. if key == 'mask_center' else 4.5, 6. if key == 'mask_center' else 4.5)
            elif key in ('azimuth', 'length'):
                vector = _unit(_bearing(point - origin))
                normal = QPointF(-vector.y(), vector.x())
                painter.setBrush(_GOLD)
                painter.setPen(QPen(_SHADOW, 1.5))
                painter.drawPolygon(QPolygonF([point + vector * 9, point - vector * 7 + normal * 7,
                                                point - vector * 7 - normal * 7]))
            elif key == 'distance' or key == 'density':
                painter.drawRoundedRect(QRectF(point.x() - 5, point.y() - 5, 10, 10), 2, 2)
            else:
                painter.drawEllipse(point, 5.5, 5.5)
        for i in sorted(pins, key=lambda index: index == selected):
            point = pins[i]
            active = i == selected
            painter.setPen(QPen(_SHADOW if active else _WHITE, 1.5))
            painter.setBrush(_GOLD if active else _SHADOW)
            painter.drawEllipse(point, 12, 12)
            painter.setPen(_SHADOW if active else _WHITE)
            caption = '✦' if i == _SHAFT else 'S' if i == _SINGLE else str(i + 1)
            place = painter.worldTransform().map(point)
            painter.save()
            painter.resetTransform()                # (a turned or mirrored photo: the number stays upright)
            painter.drawText(QRectF(place.x() - 11, place.y() - 11, 22, 22), Qt.AlignmentFlag.AlignCenter, caption)
            painter.restore()
        if points:
            hit = self._hit(self.canvas.pointer) if self.canvas.pointer is not None else None
            key = self.drag.key if self.drag else hit[1] if hit and hit[0] == selected else None
            if key:
                point = points.get(key, points['origin'])
                caption = tr(_LABELS[key])
                if key == 'origin' and self.drag:
                    light = self._lights()[0][selected]
                    x, y = self.panel.shown.point(light.x, light.y)
                    caption += f'  X {x:.0%}  Y {y:.0%}'
            else:
                point = points['origin']
                caption = (tr('體積光') if selected == _SHAFT else tr('單光源') if selected == _SINGLE
                           else f'{self.panel.light_selection.currentText()} · {self.panel.light_kind.currentText()}')
            max_x = self.canvas.width() - painter.fontMetrics().horizontalAdvance(caption) - 19
            self.canvas._draw_tag(painter, _clip(point.x() + 12, 3, max_x),
                                  point.y() - 38 if point.y() > 41 else point.y() + 15, caption)
        painter.restore()

    def press(self, event):
        if self.drag:
            return True
        if event.button() != Qt.MouseButton.LeftButton or self.canvas.drag_kind is not None:
            return False
        hit = self._hit(event.position())
        if not hit:
            return False
        target, key, point = hit
        if target >= 0:
            self.panel.light_selection.setCurrentIndex(target)
        self.legacy = target == _SINGLE
        light = self._lights()[0][target]
        box = self.canvas.photo_rect()
        origin = self.canvas._view_point((light.x, light.y), box)
        # Clipping moves a visible handle, not its logical location. Measure
        # changes from the unclipped vector so the first move never snaps.
        if key == 'spread':
            start, end = self._geometry()[2]['edges'][0]
            point = start + (end - start) * .44
        elif key == 'cone':
            point = self._geometry()[2]['edges'][0][1]
        elif key == 'azimuth':
            point = self._geometry()[2]['axis']
        elif key == 'origin' and target >= 0 and light.kind == 'directional':
            # A directional emitter is infinitely far away. Drag its source
            # to aim it rather than changing unused position parameters.
            key = 'azimuth'
            point = origin
        elif key in ('density', 'width', 'distance'):
            # These handles are relative to the visible pin even when clipped.
            origin = self.handles()['origin']
        self.drag = _Drag(target, key, self.editor.current, self.editor.current.optics,
                          box, event.position(), origin, point, light)
        self.canvas.setFocus(Qt.FocusReason.MouseFocusReason)
        self.canvas.setCursor(Qt.CursorShape.ClosedHandCursor)
        self.canvas.update()
        return True

    @staticmethod
    def _values(drag, delta):
        key, light, box = drag.key, drag.light, drag.box
        side = max(box.width(), box.height())
        if key == 'origin':
            return {'x': round(_clip(light.x + delta.x() / box.width(), -1., 2.), 2),
                    'y': round(_clip(light.y + delta.y() / box.height(), -1., 2.), 2)}
        if key == 'mask_center':
            return {'mask_x': round(_clip(light.mask_x + delta.x() / box.width()), 3),
                    'mask_y': round(_clip(light.mask_y + delta.y() / box.height()), 3)}
        if key == 'mask_size':
            return {'mask_rx': round(_clip(light.mask_rx + delta.x() / (box.width() * _DIAGONAL), .025), 3),
                    'mask_ry': round(_clip(light.mask_ry + delta.y() / (box.height() * _DIAGONAL), .025), 3)}
        base = drag.handle - drag.origin
        radial = base + delta
        if key in ('distance', 'density', 'width'):
            return {key: round(_clip(getattr(light, key) + (_norm(radial) - _norm(base)) / 70), 2)}
        if key == 'size':
            return {key: round(_clip(light.size + (_norm(radial) - _norm(base)) / (.30 * side)), 2)}
        if key == 'length':
            # A clipped end marker edits the actual endpoint by the pointer delta.
            radial = _unit(light.azimuth) * (side * light.length) + delta
            return {'azimuth': round(_bearing(radial)) % 360,
                    'length': round(_clip(_norm(radial) / side, .05, 3.), 2)}
        if key == 'azimuth':
            return {'azimuth': round(_bearing(radial)) % 360,
                    'tilt': light.tilt or 30.}
        angle = abs((_bearing(radial) - light.azimuth + 180) % 360 - 180)
        if key == 'cone':
            return {'cone': round(_clip(angle, 5., 85.))}
        if light.parallel:
            normal = _unit(light.azimuth + 90)
            offset = abs(QPointF.dotProduct(normal, radial))
            angle = degrees(asin(_clip(offset / (.38 * side))))
        return {'spread': round(_clip((angle - 7) / 69), 2)}

    def _apply(self, drag, optics):
        title = '拖曳光束' if drag.target == _SHAFT else '拖曳光源'
        if self.editor._change_photo(title, gesture=self, optics=optics):
            drag.applied = True
            if drag.target == _SINGLE:
                for key in ('relight_x', 'relight_y', 'relight_distance', 'relight_radius'):
                    self.editor.optical_knobs[key].set_value(getattr(optics, key) * 100)
            else:
                self.panel.display(optics)
            self.editor._queue_preview()

    def move(self, pos):
        drag = self.drag
        if drag is None:
            if not self.canvas.drag_kind and not self.canvas.pick_color and not self.canvas.draw_light:
                if self._hit(pos):
                    self.canvas.setCursor(Qt.CursorShape.OpenHandCursor)
                elif self.canvas.cursor().shape() == Qt.CursorShape.OpenHandCursor:
                    self.canvas.unsetCursor()
            return False
        if (self.editor.current is not drag.shot or (drag.applied and not self._owns_edit())
                or (not drag.applied and self.editor.current.optics is not drag.optics)
                or self.canvas.photo_rect() != drag.box or drag.target != self._lights()[1]):
            self.finish()
            return True
        delta = pos - drag.start
        if _norm(delta) < 2.:
            if drag.applied:
                self._apply(drag, drag.optics)
            return True
        values = self._values(drag, delta)
        if drag.target == _SINGLE:
            options = replace(drag.optics, **{'relight_' + ('radius' if k == 'size' else k): v
                                             for k, v in values.items()})
        elif drag.target == _SHAFT:
            options = replace(drag.optics, light_shafts=replace(drag.light, **values))
        else:
            lights = list(drag.optics.studio_lights)
            if 'azimuth' in values:
                values['azimuth'] = self._as_drawn(replace(drag.light, azimuth=values['azimuth'])).azimuth
            lights[drag.target] = replace(lights[drag.target], **values)
            options = replace(drag.optics, studio_lights=tuple(lights))
        self._apply(drag, options)
        self.canvas.update()
        return True

    def _owns_edit(self):
        return self.editor.drag_edit is not None and self.editor.drag_edit[0] is self

    def release(self, event):
        if self.drag is None:
            return False
        if event.button() == Qt.MouseButton.LeftButton:
            # Where the last move left it. A handle that is let go because a key changes the photo (`Canvas.let_go`)
            # gets a release outside the canvas: taken for a position it threw the lamp into the corner.
            self.finish()
        return True

    def finish(self, *, cancel=False):
        if self.drag is None:
            return
        if self._owns_edit():
            if cancel and self.editor.current is self.drag.shot:
                self._apply(self.drag, self.drag.optics)
            self.editor._finish_drag_edit()
        self.drag = None
        self.canvas.unsetCursor()
        self.canvas.update()
