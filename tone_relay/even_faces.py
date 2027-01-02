"""Settings pasted onto a set of photos, and then each photo's exposure and white balance corrected so that the faces come
out alike (3.2): docs/studio/EVEN-FACES-3.2.md.

The same settings on ten photos of one shooting still give ten faces of different brightness and warmth, because the
photos were not exposed alike and the camera chose the white balance anew each time. Here each photo is rendered with
the pasted settings as the preview renders it, the skin of its main face is read, and the ordinary sliders are moved
until it reads as the face of the photo the settings came from.

Nobody is recognised, and no colour is taken for the colour skin should have: two readings are compared, whatever they
are. Whether a difference between them is the light's (corrected) or the skin's (paint, make-up, another person: left)
is told from the rest of the photo, which the light changes too and paint does not (`cause`).

`read`    one photo as the preview shows it, and what its main face reads there;
`correct` the settings that bring a photo to another one's reading, or why there are none;
`even`    both for a set, on a worker;
`EvenFaces`  the window's part.
"""
from concurrent.futures import CancelledError
from dataclasses import dataclass, field, fields, replace
import logging
from pathlib import Path
from threading import Event

import cv2
import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMessageBox
from shiboken6 import isValid

from . import colour_range, eyes, eyes_camera, match_region
from .color import (Color, _cube_points, as_float, linear_to_srgb, rgb_to_lab, srgb_to_linear)
from .copy_settings import _same as same
from .edit_state import EditSettings
from .failures import describe
from .geometry import unit_matrix
from .i18n import exec_localized, set_text, set_tooltip, tr
from .imaging import LUMA, kelvin_matrix, load_photo, resize_photo
from .look_thumbnail import _match
from .photo_copies import file_of
from .portrait_landmarks import EYE_OPENINGS, OUTER_LIP
from .reshape import Reshape
from .scene_effects import facing
from .skin_steps import BROWS, FACE_OVAL, NOSTRILS

_LOG = logging.getLogger(__name__)

SIDE = 1560                     # of the frame everything is read on: the editor's preview

# --- the limits (docs/studio/EVEN-FACES-3.2.md says where they come from) ---------------------------------------------
EXPOSURE, UNSURE = 1.5, .7      # stops: a face that is farther off stood in another light, or it is not the same thing;
                                # the second when the two skins may not be the same (paint is lighter or darker as well)
SLIDER = 5.                     # the end of the exposure slider, in stops
MIRED = 65.                     # of a RAW's colour temperature, and what comes to the same on the sliders of a JPEG
WARMTH, TINT = .75, .40         # of `Color.warmth` and `.tint` (1 is the end of the slider)
CLOSE = .008                    # in OKLab: a difference nobody sees between two photos
# How far apart two skins may be in colour and still count as one under two lights when nothing else can be asked: in stops
# (red over green, green over blue; `_tints`), along the line on which the colour of light moves, and across it.
NEAR = .30, .15
LIGHTS_WAY = np.array((.55, .835))      # that line, from shade to lamp light: about the same for skin and for grey
# How alike the colours beside the two faces are (`_moved`). From SAME_PLACE on the photos show one place, and they are a
# witness either way (`cause`); from LIKELY on they may confirm what the face says, not contradict it.
SAME_PLACE, LIKELY = .92, .85
ALIKE = .15                     # the same light, as near as the camera's own white balance keeps it
ONE_SKIN = .60                  # of the face's middle: less of it in one colour is paint, a mask, a hand or hair over it
BLOWN = .35                     # of the face at the end of the range: there is no colour to bring back
BLACK = .012                    # linear light: a face darker than this in the developed photo is noise

DONE, LIGHT_ONLY, NO_FACE, TOO_FAR, FAILED = 'done', 'light', 'no face', 'far', 'failed'
WHY = {                         # why a photo got less than the whole correction: said behind its name
    'grey': '黑白的畫面',
    'pair': '有自己的同場景追色',
    'negative': '底片轉正的照片',
    'skin': '膚色不同（妝、彩繪或另一個人）',
    'unsure': '顏色差別較大，無法確定來自光線還是膚色',
    'look': '兩張照片的調色不同',
    'part': '白平衡差得多，只修正到上限',
    'mixed': '臉上不是同一種膚色（彩繪、面具或遮住）',
    'blown': '臉部過曝',
    'black': '臉部太暗',
    'light': '亮度差太多',
    'end': '曝光度已到滑桿盡頭',
    'missed': '調整後仍不一致',
}


# --- the face --------------------------------------------------------------------------------------------------------

def _seen(point, geometry, crop, size):
    """Whether a place of the frame (fractions) is in the picture as it is turned and cropped."""
    x, y, w = unit_matrix(geometry, *size) @ (*point, 1.)
    if w <= 1e-6:
        return False
    left, top, right, bottom = crop
    return left < x / w < right and top < y / w < bottom


def focus_of(path):
    """The camera's focus point in a photo, or None."""
    picture = eyes_camera.jpeg(path)
    return eyes_camera.look(path, picture).focus if picture is not None else None


def main_face(image, focus=None, seen=lambda _point: True, check=lambda: None):
    """The contour points (478 x 2, pixels of `image`) of the main face, or None when there is none that is certain.

    The rule is the one of 只看眼睛 (`eyes._ranked`), the same for the photo the settings come from and for the others: the
    face the camera focused at (`focus`), else one above the focus point, else the largest, one near the edge of the
    picture counted less. A face outside of the crop (`seen`) does not count, nor a small bystander."""
    small = eyes._eight_bits(image)
    height, width = small.shape[:2]
    for brighter in (False, True):
        if brighter:                    # (far underexposed: the detector gets it as it would have been exposed)
            top = float(np.percentile(srgb_to_linear(as_float(small[::4, ::4])), 98))
            if not 0 < top < .35:
                return None
            table = linear_to_srgb(np.minimum(srgb_to_linear(np.arange(256) / 255) * .8 / top, 1)) * 255
            small = np.rint(table).astype(np.uint8)[small]
        found = eyes._known_faces(eyes._shrunk(small, eyes.SEARCHED), small, focus, check)
        for known in found:
            middle = known.row[:2] + known.row[2:4] / 2
            if not seen(middle):
                continue
            face = eyes.Face((*known.row[:2], *(known.row[:2] + known.row[2:4])))
            if len(known.points) and known.sure >= eyes.SURE and eyes._is_meant(face, focus, (width, height)):
                return known.points[:, :2] * (width, height)
            return None                 # (the main one is not certain: not somebody else's face in its place)
    return None


def _skin_places(shape, points, most=4000):
    """Row and column of up to `most` pixels in the middle of the face, off the eyes, brows, lips, nostrils and the edge."""
    low, high = np.floor(points.min(axis=0)).astype(int) - 2, np.ceil(points.max(axis=0)).astype(int) + 3
    x0, y0, x1, y1 = max(0, low[0]), max(0, low[1]), min(shape[1], high[0]), min(shape[0], high[1])
    if x1 - x0 < 8 or y1 - y0 < 8:
        return np.empty(0, int), np.empty(0, int)
    local = points - (x0, y0)
    oval = local[list(FACE_OVAL)]
    middle = oval.mean(axis=0)
    across = float(np.ptp(oval[:, 0]))
    mask = np.zeros((y1 - y0, x1 - x0), np.uint8)

    def fill(outline, scale, value):
        outline = np.asarray(outline, np.float32)
        centre = outline.mean(axis=0)
        cv2.fillPoly(mask, [np.round(((outline - centre) * scale + centre) * 16).astype(np.int32)], value, shift=4)
    cv2.fillPoly(mask, [np.round(((oval - middle) * .86 + middle) * 16).astype(np.int32)], 1, shift=4)
    for ring in EYE_OPENINGS:
        fill(cv2.convexHull(local[list(ring)].astype(np.float32))[:, 0], 1.9, 0)
    fill(cv2.convexHull(local[list(OUTER_LIP)].astype(np.float32))[:, 0], 1.25, 0)
    for ring in (*BROWS, *NOSTRILS):
        outline = cv2.convexHull(local[list(ring)].astype(np.float32))
        cv2.fillPoly(mask, [np.round(outline * 16).astype(np.int32)], 0, shift=4)
        cv2.polylines(mask, [np.round(outline * 16).astype(np.int32)], True, 0, max(1, round(.03 * across)), shift=4)
    rows, columns = np.nonzero(mask)
    step = max(1, len(rows) // most)
    return rows[::step] + y0, columns[::step] + x0


def _tints(linear):
    """Colour without brightness: stops of red over green and of green over blue. A change of the light's colour is the
    same step here for every surface, however bright."""
    logs = np.log2(np.maximum(linear, 0) + np.float32(.0015))
    return np.stack((logs[..., 0] - logs[..., 1], logs[..., 1] - logs[..., 2]), axis=-1)


def _one_skin(values):
    """(which of the pixels, linear, belong to the skin, their share): hair, glasses, a gloss and paint differ in colour."""
    tints = _tints(values)
    kept = np.ones(len(values), bool)
    for _ in range(4):
        middle = np.median(tints[kept], axis=0)
        away = np.linalg.norm(tints - middle, axis=1)
        reach = float(np.clip(2.5 * 1.4826 * np.median(away[kept]), .22, .45))
        kept = away < reach
        if kept.sum() < 12:
            break
    return kept, float(kept.mean())


def _band(lightness):
    """The pixels a face is read from: from just below the middle of its lightnesses to below its highlights. The shadow
    side of the nose and of the head lies under it, a gloss above."""
    low, high = np.quantile(lightness, (.35, .80))
    return (lightness >= low) & (lightness <= high)


def _mean(values):
    """Lightness, a and b (OKLab) a face reads: the mean of the pixels in the band."""
    lab = rgb_to_lab(np.asarray(values, np.float32))
    return lab[_band(lab[:, 0])].mean(axis=0).astype(np.float64)


BINS, SPAN = 60, 3.             # of the colours of the rest of a photo, in stops either way
REACH = 12                      # bins the light may have moved them, either way


def _rest(image, points):
    """The colours of the photo beside its main face (`_tints`) and how light they are, in stops: what the light changes too."""
    small = resize_photo(image, 260)
    height, width = small.shape[:2]
    scale = width / image.shape[1]
    linear = srgb_to_linear(as_float(small)).reshape(-1, 3)
    low, high = points.min(axis=0) * scale, points.max(axis=0) * scale
    reach = .25 * (high - low)
    rows, columns = np.divmod(np.arange(height * width), width)
    beside = ((columns < low[0] - reach[0]) | (columns > high[0] + reach[0]) | (rows < low[1] - reach[1])
              | (rows > high[1] + reach[1]))
    usable = beside & (linear.max(axis=1) < .96) & (linear.min(axis=1) > .004)
    linear = linear[usable]
    return np.column_stack((_tints(linear), np.log2(linear @ LUMA))).astype(np.float32)


def _spread(tints):
    counts = np.histogram2d(tints[:, 0], tints[:, 1], bins=BINS, range=((-SPAN, SPAN),) * 2)[0].astype(np.float32)
    counts = cv2.GaussianBlur(counts, (0, 0), 1.2)
    return np.sqrt(counts / max(float(counts.sum()), 1e-6))


def _brighter(source, target, light):
    """By how many stops the place beside the face got more light in `target`, its colours having moved by `light`; None when
    that cannot be told. The same colour is taken for the same thing in both."""
    def cells(rest, by):
        place = np.floor((rest[:, :2] - by) / .1).astype(int)
        keys = place[:, 0] * 1000 + place[:, 1]
        order = np.argsort(keys, kind='stable')
        names, starts, counts = np.unique(keys[order], return_index=True, return_counts=True)
        return {name: (float(np.median(rest[order[a:a + n], 2])), n) for name, a, n in zip(names, starts, counts) if n >= 25}
    one, other = cells(source.rest, 0.), cells(target.rest, light)
    both = [(other[name][0] - one[name][0], min(one[name][1], other[name][1])) for name in one.keys() & other.keys()]
    if sum(count for _, count in both) < 1500:
        return None
    steps, counts = np.array(sorted(both)).T
    share = np.cumsum(counts) / counts.sum()
    low, middle, high = (float(steps[np.searchsorted(share, q)]) for q in (.25, .5, .75))
    return middle if high - low < .8 else None


def _moved(source, target):
    """(by how much the colours beside the face have moved from one photo to the other, in stops; how alike they are then,
    0 to 1)."""
    if min(len(source.rest), len(target.rest)) < 400:
        return np.zeros(2), 0.
    wide = cv2.copyMakeBorder(_spread(target.rest), *(REACH,) * 4, cv2.BORDER_CONSTANT, value=0)
    alike = cv2.matchTemplate(wide, _spread(source.rest), cv2.TM_CCORR)
    # (of two answers about as good the smaller step)
    away = np.hypot(*np.mgrid[-REACH:REACH + 1, -REACH:REACH + 1])
    row, column = np.unravel_index(np.argmax(alike - .002 * away), alike.shape)
    return np.array((row - REACH, column - REACH)) * (2 * SPAN / BINS), float(alike[row, column])


def cause(source, target):
    """(what the difference in colour between two faces comes from, as far as it can be told: 'light', 'skin' or 'unsure'; how the
    colour of the light has moved).

    The rest of the photo is the witness. When it shows the same place, its colours say how the light (or the camera's
    white balance) has changed, and the face must have moved with them; when it has not, or has moved by itself, the face is
    another one: paint, make-up, somebody else. With another background there is no witness, and only a small difference
    counts as light."""
    apart = target.tint - source.tint
    light, alike = _moved(source, target)
    # (what is orange already moves less than what is grey: a fifth of the way is allowed for)
    together = np.linalg.norm(apart - light) <= .12 + .20 * np.linalg.norm(light)
    if alike >= SAME_PLACE or alike >= LIKELY and together:
        return 'light' if together else 'skin', light
    along = float(apart @ LIGHTS_WAY)
    across = float(apart[0] * LIGHTS_WAY[1] - apart[1] * LIGHTS_WAY[0])
    return 'light' if abs(along) <= NEAR[0] and abs(across) <= NEAR[1] else 'unsure', light


# --- reading a photo -------------------------------------------------------------------------------------------------

@dataclass
class Reading:
    """The main face of a photo. `why`: '' when it can be used, else what is the matter with it. `mixed`: less than
    `ONE_SKIN` of it has one colour; what is read is the largest part that has."""
    why: str = ''
    mixed: bool = False
    exposure: float = 0.                    # of the settings it was read with
    skin: np.ndarray | None = None          # lightness, a, b (OKLab) as the photo is shown with its settings
    tint: np.ndarray | None = None          # colour in the developed photo, before any grade (`_tints`)
    plain: np.ndarray | None = None         # `skin` of that
    rest: np.ndarray | None = None
    points: np.ndarray | None = None


@dataclass
class Shown:
    """A photo as the preview shows it with some settings."""
    path: Path
    settings: EditSettings
    photo: object = None                    # imaging.Photo of `settings.raw`, `.negative`
    raw: object = None                      # the options it was developed with (another Kelvin is tried)
    renderer: object = None
    colour: object = None                   # the match that is drawn: `look_thumbnail._match` reads the file for it
    analysis: object = None
    places: tuple = ()
    face: object = None                     # its contour points
    step: object = field(default=lambda *_: None)


def _measured(settings):
    """The settings a photo is read with: its own, without what costs a network run or minutes and cannot make a face
    lighter, darker or of another colour (the blur of what is behind it, noise reduction, grain), and without a change
    of shape, which would move the skin off the places it is read at."""
    optics = settings.optics
    optics = replace(optics, denoise=0., grain=0., lens=replace(optics.lens, enabled=False) if optics.lens.enabled else optics.lens)
    film = settings.film
    if getattr(film, 'grain', 0.):
        film = replace(film, grain=0.)
    return replace(settings, optics=optics, film=film, portrait=replace(settings.portrait, shape=Reshape()),
                   raw=replace(settings.raw, ai_denoise=0.) if settings.raw.ai_denoise else settings.raw)


def _develop(shown, raw):
    shown.raw = raw
    shown.step('顯影照片…')
    shown.photo = load_photo(shown.path, SIDE, raw_options=replace(raw, ai_denoise=0.), negative=shown.settings.negative,
                             progress=lambda *_: shown.step(''))


def _render(shown, grade):
    """The frame with `grade`, by the preview's own renderer; what does not depend on the grade is kept in it."""
    from .preview import PreviewRenderer
    settings = shown.settings
    if shown.renderer is None:
        shown.renderer = PreviewRenderer(scopes=False, gpu=False, keep_going=True)
        shown.colour = _match(shown.path, settings)
        if settings.portrait.in_use:
            from .retouch import analyze
            shown.step('分析人物…')
            shown.analysis = analyze(shown.photo.image)
    portrait = settings.portrait if shown.analysis is not None else replace(type(settings.portrait)(), v2=settings.portrait.v2,
                                                                          method=settings.portrait.method)
    colour = (shown.colour, settings.tone / 100, settings.chroma / 100, settings.skin / 100, grade, settings.match_guard,
              settings.match_regions)
    optics = colour_range.on_frame(facing(settings.optics, settings.geometry), shown.raw or settings.raw, settings.negative,
                                   colour_range.as_shot_of(shown.photo), file_of(shown.path))
    return shown.renderer.render(shown.photo.image, colour, optics, portrait, tuple(settings.strokes),
                                 shown.analysis, settings.film, frame_shape=shown.photo.size[::-1], lens_path=file_of(shown.path),
                                 progress=lambda *_: shown.step(''))[0]


def _skin(shown, grade):
    return _mean(as_float(_render(shown, grade)[shown.places]))


def read(path, settings, held=None, focus=None, step=lambda *_: None):
    """(`Reading`, `Shown`) of the photo at `path` with `settings`. `held`: its `Photo` when the window has it developed with
    just these settings. `step` is told what is going on, and may raise to stop it."""
    settings = _measured(settings)
    shown = Shown(Path(path), settings, step=step)
    if held is not None:
        shown.photo = held
    else:
        _develop(shown, settings.raw)
    image = shown.photo.image
    size = image.shape[1], image.shape[0]
    step('尋找臉…')
    points = main_face(image, focus, lambda point: _seen(point, settings.geometry, settings.crop, size), lambda: step(''))
    if points is None:
        return Reading('face'), shown
    rows, columns = _skin_places(image.shape, points)
    if len(rows) < 40:
        return Reading('face'), shown
    values = srgb_to_linear(as_float(image[rows, columns]))
    blown = float((values.max(axis=1) > .965).mean())
    if blown > BLOWN:
        return Reading('blown', points=points), shown
    kept, share = _one_skin(values)
    if share < .25:
        return Reading('mixed', points=points), shown
    shown.places = rows[kept], columns[kept]
    shown.face = points
    values = values[kept]
    lit = values[_band(rgb_to_lab(linear_to_srgb(values))[:, 0])]
    if float(np.median(lit @ LUMA)) < BLACK:
        return Reading('black', points=points), shown
    step('套用設定…')
    return Reading('', share < ONE_SKIN, settings.grade.exposure, _skin(shown, settings.grade), np.median(_tints(lit), axis=0).astype(np.float64),
                   _mean(linear_to_srgb(values)), _rest(image, points), points), shown


# --- the correction --------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Outcome:
    """What came of one photo. `grade`, `kelvin`: what it gets, None where nothing changes."""
    state: str
    why: str = ''
    grade: Color | None = None
    kelvin: int | None = None               # of a RAW (`RawOptions.wb_kelvin`: 0 is the camera's own)
    before: float | None = None             # lightness of the face with the pasted settings, and with these
    after: float | None = None
    error: str = ''


def _kelvin(shown):
    """The colour temperature a RAW is developed at now when its slider is the one of the white balance (the window shows it in
    place of the warmth: `MainWindow._sync`), else None."""
    wb = shown.photo.as_shot_wb
    if wb is None or not wb.adjustable:
        return None
    return shown.settings.raw.wb_kelvin or wb.kelvin


def _stored(shown, kelvin):
    """As the slider stores it (`MainWindow._kelvin_changed`)."""
    return 0 if kelvin == shown.photo.as_shot_wb.kelvin else int(kelvin)


class _Model:
    """What the face would read with other sliders, worked out on its pixels alone. It is right about how far a slider moves
    it; where it stands is measured (`offset`), so that lamps, masks and vignettes on the face are counted as they are."""

    def __init__(self, shown, grade, kelvin, measured):
        settings = shown.settings
        match = shown.colour
        if settings.match_regions and match is not None:
            match = match_region.match_of(match, 'skin') if 'skin' in settings.match_regions else None
        film = settings.film
        self.values = as_float(shown.photo.image[shown.places])
        self.linear = srgb_to_linear(self.values)
        self.kelvin = kelvin
        self.fixed = (match, match.lut if match is not None else None, settings.tone / 100, settings.chroma / 100,
                      settings.skin / 100, film)
        self.flags = match is not None and bool(settings.tone or settings.chroma), film is not None and film.active
        self.offset = np.zeros(3)
        self.offset = measured - self.face(grade, kelvin)

    def face(self, grade, kelvin):
        values = self.values
        if kelvin is not None and kelvin != self.kelvin:
            matrix = kelvin_matrix(self.kelvin, kelvin)
            values = linear_to_srgb(np.clip(self.linear @ matrix.T, 0, 1)).astype(np.float32)
        match, lut, tone, chroma, protect, film = self.fixed
        return _mean(_cube_points(values, match, lut, tone, chroma, protect, film, grade, *self.flags, True)) + self.offset


@dataclass(frozen=True)
class _Sliders:
    """Exposure, white balance and tint as numbers of about the same size. The white balance of a RAW is counted in mired: the
    same step is the same change of colour at 3000 K and at 8000 K."""
    grade: Color
    kelvin: int | None

    def moved(self, by):
        exposure, warm, tint = by
        grade = replace(self.grade, exposure=float(np.clip(round(self.grade.exposure + exposure, 2), -SLIDER, SLIDER)) + 0.,
                        tint=float(np.clip(round(self.grade.tint + tint, 2), -1, 1)) + 0.)
        if self.kelvin is None:
            return replace(grade, warmth=float(np.clip(round(self.grade.warmth + warm, 2), -1, 1)) + 0.), None
        if not round(warm * 100):
            return grade, self.kelvin
        kelvin = 1e6 / np.clip(1e6 / self.kelvin - warm * 100, 1e6 / 15000, 1e6 / 2000)
        return grade, int(round(kelvin / 10) * 10)


def _solved(model, sliders, start, target, colour):
    """The step of the sliders after which the model reads `target` (Newton's rule on three numbers; on the brightness
    alone without `colour`)."""
    by = np.array(start, np.float64)
    free = (0, 1, 2) if colour else (0,)
    steps = .05, .04, .04
    limits = np.array((EXPOSURE * 1.2, (MIRED / 100 if sliders.kelvin else WARMTH) * 1.2, TINT * 1.2))
    for _ in range(8):
        now = model.face(*sliders.moved(by))
        away = target - now
        away = away if colour else away[:1]
        if np.abs(away).max() < CLOSE / 4:
            break
        slopes = []
        for index in free:
            other = by.copy()
            other[index] += steps[index] if by[index] < limits[index] - steps[index] else -steps[index]
            change = (model.face(*sliders.moved(other)) - now) / (other[index] - by[index])
            slopes.append(change if colour else change[:1])
        slopes = np.stack(slopes, axis=1)
        step = np.linalg.lstsq(slopes.T @ slopes + np.eye(len(free)) * 1e-6, slopes.T @ away, rcond=None)[0]
        by[list(free)] += np.clip(step, -.8, .8)
        by = np.clip(by, -limits, limits)
    return by


def _bounded(by, sliders):
    """The step with its white balance held to the limits."""
    warm = MIRED / 100 if sliders.kelvin else WARMTH
    return np.array((by[0], np.clip(by[1], -warm, warm), np.clip(by[2], -TINT, TINT)))


def _grey(reading):
    """A black and white look: the photo has colour, the picture made of it has none."""
    return np.hypot(*reading.skin[1:]) < .012 < .02 < np.hypot(*reading.plain[1:])


def _colour_kept(source, target, shown):
    """What about the photos themselves leaves the colour as it is, or ''."""
    settings = shown.settings
    if _grey(source) or _grey(target):
        return 'grey'
    if settings.match_p1 is not None and settings.match_p1.get('status') == 'same-scene-paired':
        return 'pair'                       # (made for this photo as it was developed, and switched off by another develop)
    if settings.negative.mode != 'off':
        return 'negative'                   # (its white balance is the film base's)
    return ''


def correct(source, target, shown):
    """`Outcome` for a photo that reads `target` (`shown`: from `read`) and is to read as `source`."""
    settings = shown.settings
    sliders = _Sliders(settings.grade, _kelvin(shown))
    before = float(target.skin[0])
    if source.mixed != target.mixed:
        return Outcome(TOO_FAR, 'mixed', before=before)
    same, light = cause(source, target) if not source.mixed else ('mixed', None)
    if same == 'skin':
        # Paint is lighter or darker than skin as well as of another colour: how much light this photo lacks is told by the
        # place around the face, not by the other face.
        stops = _brighter(source, target, light)
        lacks = None if stops is None else source.exposure - target.exposure - stops
        if lacks is None or abs(lacks) > EXPOSURE or abs(settings.grade.exposure + lacks) > SLIDER:
            return Outcome(TOO_FAR, 'skin', before=before)
        grade, _ = sliders.moved((lacks if abs(lacks) >= .05 else 0., 0., 0.))
        if grade == settings.grade:
            return Outcome(LIGHT_ONLY, 'skin', before=before, after=before)
        return Outcome(LIGHT_ONLY, 'skin', grade, before=before, after=float(_skin(shown, grade)[0]))
    most = EXPOSURE if same == 'light' else UNSURE
    why = _colour_kept(source, target, shown) if same == 'light' else same
    model = _Model(shown, settings.grade, sliders.kelvin, target.skin)
    by, now, short = np.zeros(3), target.skin, False
    grade, kelvin = settings.grade, sliders.kelvin
    for _ in range(3):                      # the model's answer is rendered and read; what it missed is asked for again
        if np.abs((source.skin - now)[:1 if why or short else 3]).max() < CLOSE:
            break
        wanted = _solved(model, sliders, by, source.skin, not why)
        held = wanted if why else _bounded(wanted, sliders)
        if np.abs(held - wanted).max() > 1e-9:
            if np.linalg.norm(target.tint - source.tint) < ALIKE:
                why, held = 'look', by * (1, 0, 0)      # (the light was the same: the colour was graded otherwise)
            wanted = _solved(model, sliders, held, source.skin, False)      # (the brightness, for the colour it gets)
            wanted[1:] = held[1:]
            short = not why
        if abs(wanted[0]) > most + 1e-9:
            return Outcome(TOO_FAR, 'unsure' if most < EXPOSURE else 'light', before=before)
        if abs(settings.grade.exposure + wanted[0]) > SLIDER + .005:
            return Outcome(TOO_FAR, 'end', before=before)
        former, by = (grade, kelvin), wanted
        grade, kelvin = sliders.moved(by)
        if (grade, kelvin) == former:
            break
        if kelvin != former[1]:
            _develop(shown, replace(settings.raw, wb_kelvin=_stored(shown, kelvin)))
        now = _skin(shown, grade)
        model.offset += now - model.face(grade, kelvin)
    left = np.abs(source.skin - now)
    if left[0] > .02 or not why and not short and left[1:].max() > .02:
        return Outcome(TOO_FAR, 'missed', before=before)
    return Outcome(LIGHT_ONLY if why else DONE, why or ('part' if short and left[1:].max() > CLOSE else ''),
                   grade if grade != settings.grade else None,
                   _stored(shown, kelvin) if kelvin != sliders.kelvin else None, before, float(now[0]))


# --- a set -----------------------------------------------------------------------------------------------------------

def _why_not(reading):
    return Outcome(NO_FACE if reading.why == 'face' else TOO_FAR, reading.why)


def even(source, targets, focus=focus_of, report=lambda *_: None, cancelled=lambda: False):
    """Bring the photos `targets`, a list of (path, settings, `Photo` or None), to the face of `source`, one of these too.

    (its `Reading`, the outcomes in the order of the targets). When the source has no face that can be used there are no
    outcomes; after `cancelled` there are those of the photos that were finished. `report`(number done, path, what is
    being done with it)."""
    def one(number, path, settings, held):
        def step(what):
            if cancelled():
                raise CancelledError('stopped')
            if what:
                report(number, path, what)
        step('')
        return read(path, settings, held, focus(path), step)

    try:
        reading = one(0, *source)[0]
    except CancelledError:
        return None, []
    outcomes = []
    if reading.why:
        return reading, outcomes
    for number, target in enumerate(targets):
        try:
            mine, shown = one(number, *target)
            outcomes.append(_why_not(mine) if mine.why else correct(reading, mine, shown))
        except CancelledError:
            break
        except Exception as error:          # noqa: BLE001 - one photo that cannot be read does not keep the others waiting
            _LOG.warning('Faces made even: %s failed: %s', Path(target[0]).name, error)
            outcomes.append(Outcome(FAILED, error=describe(error)))
    return reading, outcomes


# --- the window ------------------------------------------------------------------------------------------------------

SETTING = 'copy/even_faces'
TITLE = '貼上時依每張的臉微調'
HINT = ('貼上之後，把每張照片的臉和來源照片的臉比較，自動修正曝光度和白平衡。數值寫在一般的滑桿上，可以再改；'
        '按一次復原，貼上和微調一起退回。')
NO_FACE_IN_SOURCE = '來源照片沒有找到臉，設定會照原樣貼上，不會微調。'


def _signed(value, digits=0):
    return f'{value:+.{digits}f}'.replace('-', '−')


def told(outcome, settings, as_shot=None):
    """What was done to a photo, in a line for the user."""
    parts = []
    if outcome.grade is not None:
        now, was = outcome.grade, settings.grade
        for title, change, digits in (('曝光度', now.exposure - was.exposure, 2), ('暖度偏移', (now.warmth - was.warmth) * 100, 0),
                                      ('色調', (now.tint - was.tint) * 100, 0)):
            if round(change, digits):
                parts.append(f'{tr(title)} {_signed(change, digits)}')
    if outcome.kelvin is not None:
        was = settings.raw.wb_kelvin or as_shot
        parts.append(f'{tr("色溫")} {f"{was} → " if was else ""}{outcome.kelvin or as_shot} K')
    if not parts and outcome.state in (DONE, LIGHT_ONLY):
        parts.append(tr('本來就一致，沒有改動'))
    if outcome.why in WHY:
        parts.append(tr(WHY[outcome.why]))
    if outcome.error:
        parts.append(tr(outcome.error))
    return ' · '.join(parts)


COUNTED = ((DONE, '{count} 張已依臉微調'), (LIGHT_ONLY, '{count} 張只調整了亮度'),
           (NO_FACE, '{count} 張沒有找到臉，設定照原樣貼上'), (TOO_FAR, '{count} 張差太多，請自己看'),
           (FAILED, '{count} 張無法分析，設定照原樣貼上'), ('changed', '{count} 張在分析時又改過，沒有微調'))
HEADINGS = {DONE: '已依臉微調', LIGHT_ONLY: '只調整了亮度', NO_FACE: '沒有找到臉', TOO_FAR: '差太多，請自己看',
            FAILED: '無法分析', 'changed': '在分析時又改過'}


class EvenFaces:
    """Part of the main window."""
    even_faceless = None                    # the copied settings whose photo is known to show no face

    def _even_on(self):
        return self.settings.value(SETTING, False, type=bool)

    def _build_even_action(self):
        self.even_action = QAction(TITLE, self)
        self.even_action.setCheckable(True)
        self.even_action.setChecked(self._even_on())
        set_tooltip(self.even_action, HINT)
        self.even_action.toggled.connect(self._set_even)
        return self.even_action

    def _set_even(self, on):
        self.settings.setValue(SETTING, bool(on))
        self.even_action.setChecked(bool(on))
        if on and self.settings_clipboard is not None:
            self._even_look()

    def _even_focus(self):
        """Where the main face is said to be: by the user (眼睛在這裡), else by the camera."""
        store, signatures = self.eyes.store(), {file_of(path): shot.signature for path, shot in self.photo_index.items()}

        def focus(path):
            try:
                kept = store.get(file_of(path), signatures.get(path))       # (a virtual copy: its photo's)
            except Exception:               # noqa: BLE001 - the store is a help, not a condition
                kept = None
            return kept.point if kept is not None and kept.source == 'user' else focus_of(file_of(path))
        return focus

    def _even_offer(self, dialog):
        """The choice in the dialog that asks what to copy; with it on, whether the photo shows a face is said there."""
        dialog.offer_even(TITLE, HINT, self._even_on())
        shot = self.current
        if shot is None or shot.photo is None:
            return
        asked = []

        def look(on):
            if not on:
                dialog.even_note.hide()
                return
            dialog.even_note.show()
            if asked:
                return
            asked.append(True)
            self._even_find(shot, lambda found: set_text(dialog.even_note, '找到來源照片的臉。' if found else NO_FACE_IN_SOURCE)
                            if isValid(dialog) else None)
        dialog.even.toggled.connect(look)
        look(dialog.even.isChecked())

    def _even_find(self, shot, then):
        image, focus = shot.photo.image, self._even_focus()
        path, geometry, crop = file_of(shot.path), shot.geometry, shot.crop

        def find(_):
            return main_face(image, focus(path), lambda place: _seen(place, geometry, crop, image.shape[1::-1])) is not None

        self._job(find, lambda found, error: None if error else then(found), busy=False)

    def _even_look(self):
        """Settings were copied to be pasted by the face: say now when their photo has none."""
        copied, shot = self.settings_clipboard, self.photo_index.get(self.lens_copy_source)
        if not self._even_on() or shot is None or shot.photo is None:
            return

        def found(face):
            if not face and self.settings_clipboard is copied:
                self.even_faceless = copied
                self._message(NO_FACE_IN_SOURCE)
        self._even_find(shot, found)

    def _even_out(self, step):
        """Settings were pasted onto the selected photos (`step`: the entry in the history, None when they had them
        already): bring their faces to the one of the photo the settings came from. It becomes part of that step."""
        source = getattr(self, 'lens_copy_source', None)
        copied = self.settings_clipboard
        targets = [shot for shot in self._selected_photos() if shot.path != source]
        if not self._even_on() or source is None or copied is None or not targets:
            return
        if self.even_faceless is copied:
            self._message(f'已貼上 {len(targets)} 張照片的設定；來源照片沒有找到臉，沒有微調')
            return
        from .batch import BatchProgress
        from .desktop import BatchActivity
        settings = {shot: EditSettings.from_edit(shot) for shot in targets}
        held = lambda shot: (shot.photo if shot.photo is not None                                   # noqa: E731
                             and shot.decoded_options == (shot.raw, shot.negative) else None)
        origin = self.photo_index.get(source)
        first = file_of(source), copied, (origin.photo if origin is not None and origin.photo is not None
                                 and origin.decoded_options == (copied.raw, copied.negative) else None)
        work = [(file_of(shot.path), settings[shot], held(shot)) for shot in targets]      # (a copy has no file of its own)
        cancel, focus = Event(), self._even_focus()
        progress = BatchActivity(self, '依每張的臉微調', len(targets), cancel)
        self.batch_cancel, self.batch_progress = cancel, progress

        def run(report):
            def say(number, path, what):
                report(BatchProgress(number, f'{number + 1}/{len(work)} · {path.name}\n{what}' if path != first[0]
                                     else f'{path.name}\n{what}'))
            return even(first, work, focus, say, cancel.is_set)

        def completed(result, error):
            self.batch_job = self.batch_cancel = self.batch_progress = None
            progress.hide()
            progress.deleteLater()
            if error:
                self._sync()
                self._alert('依臉微調失敗', error)
                return
            reading, outcomes = result
            applied = self._even_apply(step, [(shot, settings[shot], outcome) for shot, outcome in zip(targets, outcomes)])
            self._sync()
            if applied and self.current is not None:
                self._queue_preview(1)
            self._even_tell(reading, targets, settings, outcomes, applied)

        self.batch_job = self._job(run, completed)
        self._sync()
        # (one photo is done in a moment: no window that comes and goes)
        QTimer.singleShot(600 if len(targets) == 1 else 200, self,
                          lambda: progress.show() if self.batch_progress is progress else None)

    def _even_apply(self, step, results):
        """Give the photos their corrections, as part of the step that pasted the settings. Those that got other settings
        meanwhile keep them. Returns the photos that got theirs."""
        from .desktop import PhotoChange
        history = self.undo_history
        place = next((index for index, entry in enumerate(history) if entry is step), None)
        if step is not None and place is None:
            return set()                    # (the paste was taken back)
        later = {change.shot for entry in list(history)[place + 1:] for change in entry.changes
                 if change.after.keys() - {'catalog_mark'}} if step is not None else set()
        done, changes = set(), []
        for shot, settings, outcome in results:
            if (outcome.state not in (DONE, LIGHT_ONLY) or shot in later or not self._is_listed(shot)
                    or not all(same(getattr(shot, item.name), getattr(settings, item.name)) for item in fields(settings))):
                continue
            done.add(shot)
            values = {'grade': outcome.grade} if outcome.grade is not None else {}
            if outcome.kelvin is not None:
                values['raw'] = replace(shot.raw, wb_kelvin=outcome.kelvin)
            if values:
                self._invalidate_match(shot)
                changes.append(PhotoChange.apply(shot, **values))
        changes = [change for change in changes if change is not None]
        if not changes:
            return done
        self._finish_drag_edit()
        if step is None:
            self._record_edit('依每張的臉微調', changes)
            return done
        own = {change.shot: change for change in step.changes}
        for change in changes:
            mine = own.get(change.shot)
            if mine is not None:
                for name, value in change.before.items():
                    mine.before.setdefault(name, value)
                mine.after.update(change.after)
        added = tuple(change for change in changes if change.shot not in own)
        if added:
            history[place] = replace(step, changes=(*step.changes, *added))
        self._mark_saved([change.shot for change in changes])
        self._sync_history()
        self._reload_changed_development(changes)
        return done

    def _even_tell(self, reading, targets, settings, outcomes, applied):
        if reading is not None and reading.why:
            self._message(f'已貼上 {len(targets)} 張照片的設定；來源照片沒有找到臉，沒有微調' if reading.why == 'face'
                          else f'來源照片的臉無法比較（{tr(WHY[reading.why])}），設定照原樣貼上')
            if reading.why == 'face':
                self.even_faceless = self.settings_clipboard
            return
        rows = {}
        for shot, outcome in zip(targets, outcomes):
            state = outcome.state if outcome.state not in (DONE, LIGHT_ONLY) or shot in applied else 'changed'
            as_shot = getattr(getattr(shot.photo, 'as_shot_wb', None), 'kelvin', None)
            rows.setdefault(state, []).append(' · '.join(part for part in (shot.title, told(outcome, settings[shot], as_shot))
                                                         if part))
        lines = [tr(text.format(count=len(rows[state]))) for state, text in COUNTED if state in rows]
        left = len(targets) - len(outcomes)
        if left:
            lines.append(tr(f'另有 {left} 張尚未分析，設定照原樣貼上'))
        if len(targets) == 1:
            row = next(iter(rows.values()), [''])[0]
            self._message(' · '.join(part for part in (lines[0], row) if part))
            return
        self._message(tr('已貼上，並依每張的臉微調') if not left else tr('已停止依臉微調'))
        box = QMessageBox(QMessageBox.Icon.Information, '依每張的臉微調', '\n'.join(lines), parent=self)
        box.setInformativeText('按一次復原，貼上和微調一起退回。')
        box.setDetailedText('\n\n'.join('\n'.join((f'【{tr(HEADINGS[state])}】', *rows[state]))
                                        for state, _ in COUNTED if state in rows))
        box.addButton('知道了', QMessageBox.ButtonRole.AcceptRole)
        exec_localized(box)
