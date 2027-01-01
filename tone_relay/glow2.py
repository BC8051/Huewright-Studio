"""Glow, version 2 (3.1): coloured lamps glow in their own colour, and halation is a ring as on film.

柔光, 暖色光暈 (and the film panel's 紅色光暈), 多尺度輝光 and 黑柔擴散 are computed here while `Optics.glow_model` is 2.
Version 1 (imaging._spatial_maps, bloom.py, optical_diffusion.py) stays as it was, to the bit, for the photos that have it.
Orton 柔焦 and 微光擴散 are the same in both versions, and so are 藍柔, 橘柔 and 綠柔 (colour_mist.py).

What was wrong with version 1
-----------------------------
A pixel was a source of light by its luminance. Pure red has 21 % of the luminance of white and pure blue 7 %, so a
neon sign, a traffic light or a stage lamp never got past the threshold and had no glow at all; what did glow was white
(柔光), whatever the colour of the lamp. Halation was one blur in one fixed orange that also covered large white
areas with 40 % of its strength.

What counts as a source
-----------------------
Each pixel has a level that is compared with the threshold. For greys, and for colours as pale as skin, it is the
luminance, as in version 1: white lamps, windows and faces glow as much as they did at the same slider. For a strongly
coloured pixel it is its brightest channel, so that a red lamp glows as much as a white one of the same value
(`_levels`). A red dress and a blue sky have such pixels too. So the brightest channel counts only where the channel is
at its end (a lamp clips) or where the pixel is alone in the dark; a dress or a sky is neither.

What the light does
-------------------
The light that is spread has the colour of the source, and is added so that the hue stays where it meets the end of
the range (`_add`): in version 1 a yellow lamp turned by up to 5 degrees under strong glow. For greys this is version 1's sum.

Halation: light passes the emulsion, is reflected by the base of the film and exposes it a second time from behind, the
red-sensitive layer (the lowest) most. Hence orange close to the edge of a clipped source, red farther out; strong for
warm and white light, weak for blue (`_rings`). It is light added to the dark around a source: none over the source
itself and other bright areas, and next to none where the surroundings are bright.

One size for every picture
--------------------------
All maps come from a copy of the photo with 1100 px on the longer side, made from one with 1560 px (the preview's
size): the preview, the 100 % view and the export see the same sources. The copy is averaged in light and not in code
values: a neon tube two pixels wide keeps its light there, in version 1 it sank below the threshold.

Which version a photo has
-------------------------
One photo has one version (`Optics.glow_model`), for its own effects and for the halation of its film look. "Glow" below is
柔光, 暖色光暈, 多尺度輝光, 光學擴散 and a film look with 紅色光暈, each while it is above 0 (a film look also at an amount of 0).

1. A photo without glow has version 1, which is not written into its record: the record, the name of its thumbnail and "not
   edited" are as before. Its first glow, whichever it is and however it came (slider, film look, trial of a film look
   under the pointer), makes it version 2. When the last glow is taken away it is version 1 again.
2. A photo that has glow keeps its version, whatever is added or changed: one of 3.0.1 or earlier stays with version 1, also the
   halation of a film look put on it later, until 改用新版光暈 is pressed (one step, can be undone). One exception, without
   effect on what is there: Orton, 微光擴散, 藍柔, 橘柔 or 綠柔 alone look the same in both, so a first other glow beside them is version 2.
   Another kind of 光學擴散 is no first glow: an older photo's 黑柔擴散 that is made 藍柔 and 黑柔擴散 again looks as it did.
3. A drag is one edit, from where it began: a slider pulled to 0 and up again before it is let go changes no version.
4. Copied settings (`pasted`): glow that stays on the photo keeps its version, and pasted glow is then drawn by that one.
   Where no glow stays, the pasted glow brings its own version along, old or new: it looks as on the photo it came from.
   This holds for 效果 (all sliders above) and 底片風格 (the film look), which are pasted separately or together.
5. Records name the version while it is 2, and `features: {glow: 2}` tells an older build, which then draws version 1. A record that
   names none is version 1. A later version than this build knows is drawn as 2 and reported.
"""
from dataclasses import dataclass, replace
from weakref import ref

import cv2
import numpy as np

from .color import apply_cube, channel_max, channel_min, linear_to_srgb, srgb_to_linear

VERSION = 2
MAPS, SOURCE = 1100, 1560       # longer side of the maps, and of the copy they are averaged from (the preview's size)
LUMA = np.array([.2126, .7152, .0722], np.float32)


# ------------------------------------------------------------------------------------------------ the light
def _reduced(image):
    """The photo at the size of the maps, averaged in light (squares of the code values: close to it, and cheap)."""
    held = _LAST[0]
    if held is not None and held[0]() is image:
        return held[1]
    from .imaging import resize_photo
    small = resize_photo(image, SOURCE)
    if max(small.shape[:2]) > MAPS:
        peak = np.iinfo(small.dtype).max if small.dtype.kind == 'u' else 1.
        light = small.astype(np.float32) * np.float32(1. / peak)
        light = np.sqrt(resize_photo(light * light, MAPS))
        small = np.rint(light * 65535).astype(np.uint16)
    _LAST[0] = ref(image), small
    return small


_LAST = [None]          # (weak reference to the frame, its reduced copy): a drag renders the same frame again and again


def _blur(field, sigma):
    """A Gaussian blur of `sigma` pixels; wide ones on a smaller copy (a blur of 20 px is 16 times cheaper there)."""
    step = 1
    while sigma / (step * 2) >= 4.:
        step *= 2
    if step == 1:
        return cv2.GaussianBlur(field, (0, 0), sigma)
    h, w = field.shape[:2]
    small = cv2.resize(field, (max(1, round(w / step)), max(1, round(h / step))), interpolation=cv2.INTER_AREA)
    small = cv2.GaussianBlur(small, (0, 0), np.sqrt(sigma * sigma - (step * step - 1) / 12.) / step)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)


def _step(start, stop, value):
    """color.smoothstep with fewer copies: a frame of a drag goes through eight of them."""
    t = value * np.float32(1. / (stop - start))
    t -= np.float32(start / (stop - start))
    np.clip(t, 0., 1., out=t)
    square = t * t
    t *= -2.
    t += 3.
    t *= square
    return t


def _times(rgb, weight):
    return cv2.multiply(rgb, cv2.merge((weight, weight, weight)))


def _around(field, share):
    """The mean of what lies around each pixel, to a distance of `share` of the longer side, on a small copy: it is
    even enough to be brought back to size (`_sized`) after the arithmetic."""
    h, w = field.shape[:2]
    side = max(h, w)
    scale = min(1., 5. / (share * side))
    small = cv2.resize(field, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
    return cv2.GaussianBlur(small, (0, 0), share * side * scale)


def _sized(small, shape):
    return cv2.resize(small, shape[1::-1], interpolation=cv2.INTER_LINEAR)


def _levels(coded, linear, lightness, white):
    """How bright each pixel is as a source: (in code values, in linear light). `coded`: the code value of its brightest
    channel; `lightness`: of its luminance. `white`: the code value the edit gives to white. A film look prints it at .9: a
    lamp at its end is there and not at 1."""
    luma, peak = linear @ LUMA, channel_max(linear)
    # Skin and other pale colours are below .6; a lamp's colour, also that of a tube which is nearly white inside, above.
    lamp = _step(.60, .90, 1. - channel_min(linear) / np.maximum(peak, 1e-4))
    dark = _sized(1. - _step(.06, .22, _around(peak, .06)), luma.shape)
    lamp *= np.maximum(_step(.94, 1., coded / white), dark)
    level = lightness + np.maximum(coded - lightness, 0.) * lamp
    # The rim of a lamp, and most of a thin tube, are pixels it fills only in part. In the dark they count with their
    # neighbour's level: their light is the lamp's.
    level += dark * (cv2.dilate(level, _RIM) - level)
    luma += (peak - luma) * lamp
    luma += dark * (cv2.dilate(luma, _RIM) - luma)
    return level, luma


_RIM = np.ones((3, 3), np.uint8)


def _rings(coded, linear, level, optics, white):
    """The light of halation as (red, green): what is reflected close by and farther out, both after the film's own
    shoulder, and only where the surroundings are dark."""
    side = max(level.shape)
    start = optics.threshold + .55 * (1. - optics.threshold)
    # A lamp is at its end in the picture; a warm one only in red, and its luminance alone would hardly count.
    source = np.maximum(_step(min(start, .97), min(1., start + .14), level / white), _step(.93, 1., coded / white))
    red = linear @ np.array([.80, .18, .02], np.float32) * source
    green = linear @ np.array([.02, .76, .02], np.float32) * source
    near, far = side * (.0010 + .0055 * optics.radius), side * (.0020 + .0170 * optics.radius)
    close = 1. - cv2.exp(-3.5 * _blur(cv2.merge((red, green)), near))
    wide = 1. - cv2.exp(-4.5 * _blur(red, far))
    # Where it is dark. Close by: what is no source itself, or a window would hide its own ring. In the wider part of the
    # picture: everything, since a street in the sun has dark windows and trunks too, and no rings on them.
    luma, rest = linear @ LUMA, 1. - source
    around = _around(cv2.merge((luma * rest, rest)), .05)
    close_by = 1. - _step(.08, .42, around[..., 0] / np.maximum(around[..., 1], .02))
    dark = _sized(close_by, luma.shape) * _sized(1. - .8 * _step(.12, .32, _around(luma, .16)), luma.shape)
    red = (.42 * close[..., 0] + .46 * wide) * dark
    return red, (.13 * close[..., 1] + .02 * wide) * dark


def _add(base, light):
    """`base` with `light` on top, both linear. What the light has in all channels goes on as in version 1 (a screen:
    the hue of what is under it stays). Its colour goes on by one factor for all channels, the room that is left for that
    colour: with a factor for each channel an orange light on an orange lamp turned yellow."""
    white = channel_min(light)[..., None]
    base = base + np.maximum(1. - base, 0.) * white
    colour = light - white
    strength = channel_max(colour)
    room = 1. - channel_max(base * colour) / np.maximum(strength, 1e-6)
    return base + colour * np.maximum(room, 0.)[..., None]


@dataclass
class Fields:
    """The maps of one frame. `apply` adds them to rows of it."""
    optics: object
    light: tuple | None = None      # 柔光 and 多尺度輝光, already multiplied by their sliders: three channels
    ring: tuple | None = None       # halation: red, green
    mist: tuple | None = None       # 黑柔擴散: three channels

    def apply(self, result, shape, y, stop, cols=None, mask=None):
        from .imaging import scale_map

        def rows(planes):
            return np.stack([scale_map(plane, shape, y, stop, cols) for plane in planes], axis=-1)
        if self.ring is not None:
            red, green = (scale_map(plane, shape, y, stop, cols) for plane in self.ring)
            shade = (1. - np.sqrt(np.clip(channel_max(result), 0., 1.))) ** .75 * self.optics.halation
            ring = np.stack((red * shade, green * shade, green * shade * .18), axis=-1)
        if self.light is not None:
            result = _add(result, rows(self.light))
        if self.ring is not None:
            result = result + np.maximum(1. - result, 0.) * ring
        if self.mist is not None:
            shadow_protection = .34 + .66 * np.sqrt(np.clip(result @ LUMA, 0., 1.))
            weight = .8 * self.optics.diffusion_amount * shadow_protection
            if mask is not None:
                weight = weight * np.clip(scale_map(mask, shape, y, stop, cols), 0., 1.)
            result = _add(result, np.clip(rows(self.mist), 0., 1.) * weight[..., None])
        return result


def fields(image, cube, optics, relight=None, parts=None):
    """The maps of version 2 for a frame, or None when no such effect is on. `relight(linear)`: adds the lamps. `parts`: a
    reference match on parts of the person (match_region.RegionPlan): its colours glow too."""
    if not active(optics):
        return None
    from PIL import Image

    def planes(field):
        return tuple(Image.fromarray(channel) for channel in cv2.split(field))
    small = _reduced(image)
    rgb = apply_cube(small, cube) if parts is None else parts.whole(small, cube)
    linear, coded, lightness = srgb_to_linear(rgb), channel_max(rgb), rgb @ LUMA
    if relight is not None:
        linear = np.clip(relight(linear), 0., 1.)
        coded, lightness = linear_to_srgb(channel_max(linear)), linear_to_srgb(linear @ LUMA)
    white = float(np.clip(cube[-1, -1, -1].max(), .6, 1.))
    level, light_level = _levels(coded, linear, lightness, white)
    side = max(level.shape)
    result = Fields(optics)
    spread = None
    if optics.glow:
        presence = _step(min(optics.threshold, .99), min(1., optics.threshold + .21), level)
        sigma = max(.65, side * (.0016 + .016 * optics.radius)) * 2.
        spread = _blur(_times(linear, presence), sigma) * (.32 * optics.glow)
    if optics.bloom:
        bloom = _bloom(linear, light_level, optics) * optics.bloom
        spread = bloom if spread is None else 1. - (1. - spread) * (1. - bloom)
    if spread is not None:
        result.light = planes(np.clip(spread, 0., 1.))
    if optics.halation:
        result.ring = tuple(Image.fromarray(np.maximum(plane, 0.)) for plane in _rings(coded, linear, level, optics, white))
    if optics.diffusion_amount and optics.diffusion_mode == 'black_mist':
        sigma = max(.55, side * (.003 + .030 * optics.diffusion_radius))
        emission = _times(linear, _step(.48, .87, light_level))
        result.mist = planes(.72 * _blur(emission, .75 * sigma) + .28 * _blur(emission, 2.05 * sigma))
    return result


def _bloom(linear, light, optics):
    """bloom.diffuse with the level of `_levels` in place of the luminance."""
    threshold = min(.99, max(.01, optics.bloom_threshold))
    width = max(1e-5, min(min(1., max(0., optics.bloom_knee)) * .25, threshold, 1. - threshold))
    delta = light - threshold
    shoulder = np.clip(delta + width, 0., 2. * width)
    excess = np.maximum(delta - width, 0.) + shoulder ** 2 / (4. * width)
    emitter = _times(linear, excess / np.maximum(light, 1e-6))
    sigma = max(.55, max(light.shape) * (.0012 + .009 * min(1., max(0., optics.bloom_radius))))
    return _blur(emitter, sigma) * .52 + _blur(emitter, sigma * 2.55) * .32 + _blur(emitter, sigma * 5.1) * .16


# ------------------------------------------------------------------------------------------------ the version
def _film(film):
    """Whether the film look has a halation of its own (at an amount of 0 too: it is still on the photo)."""
    return film is not None and film.preset is not None and film.halation > 0


def _light(optics):
    return bool(optics.glow or optics.halation or optics.bloom)


def _own(optics):
    """Whether the two versions draw the photo's own effects differently (the other kinds of 光學擴散 are the same in both)."""
    return _light(optics) or bool(optics.diffusion_amount and optics.diffusion_mode == 'black_mist')


def has_glow(optics, film=None):
    """Whether any effect is on that a version belongs to, in the photo's own settings or in its film look."""
    return _light(optics) or bool(optics.diffusion_amount) or _film(film)


def differs(optics, film=None):
    """Whether the picture depends on the version."""
    return _own(optics) or _film(film)


def former(optics, film=None):
    """Whether the picture is one of version 1: then the window offers 改用新版光暈."""
    return optics.glow_model < VERSION and differs(optics, film)


def active(optics):
    return optics.glow_model >= VERSION and _own(optics)


def without(optics):
    """The rest of the optics, for the code of version 1."""
    if not active(optics):
        return optics
    return replace(optics, glow=0., halation=0., bloom=0.,
                   diffusion_amount=0. if optics.diffusion_mode == 'black_mist' else optics.diffusion_amount)


def settled(optics, film, before, film_before, shown=None):
    """`optics` with the version that belongs to them after an edit (rules 1 to 3 above). `before`, `film_before`: the
    photo as the edit found it; for a drag, as the drag found it. `shown`: the optics just before this step of
    a drag, when they are others."""
    asked = optics.glow_model != (before if shown is None else shown).glow_model        # 改用新版光暈, or its undo in a drag
    if not has_glow(optics, film):
        version = 1
    elif not has_glow(before, film_before):
        version = VERSION
    elif asked:
        version = optics.glow_model
    elif not differs(before, film_before) and (_light(optics) or _film(film)):
        version = VERSION
    else:
        version = before.glow_model
    return optics if version == optics.glow_model else replace(optics, glow_model=version)


def pasted(source, target, optics, film, effects, look):
    """`optics` (what a photo has after a paste) with the version that belongs to them (rule 4). `source`, `target`: the
    two photos' settings; `effects`, `look`: whether the effects and the film look were pasted."""
    stays = (not effects and _own(target.optics)) or (not look and _film(target.film))
    came = (effects and has_glow(source.optics)) or (look and _film(source.film))
    if not has_glow(optics, film):
        version = 1
    else:
        version = source.optics.glow_model if came and not stays else target.optics.glow_model
    return optics if version == optics.glow_model else replace(optics, glow_model=version)
