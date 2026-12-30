"""角色色彩範本 (tone_relay/colour_template.py): how near a photo comes to the colours of a template.

    python colour_templates.py pairs  FOLDER A>B ...   a template of photo A laid on photo B (two real photos), names without ending
    python colour_templates.py lights FOLDER A ...     a template of A laid on A itself in six other lights, also with only the
                                                       upper or the lower half of the costume in the frame: the truth is known
    python colour_templates.py beside FOLDER A ...     same-coloured background and dress: what is said, and what is true

Distances are OKLab x 100, at the strengths of a new edit (65/85/40) and at full strength (100/100/0). Of hair and skin: between the
median colours. Of clothes, whose median jumps from one material to another with the framing: from each material to the nearest
colour of the template, by its share; the median beside it. Photos are not part of the program."""
import json
from pathlib import Path
import sys

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tone_relay import colour_template as T, match_region as M  # noqa: E402
from tone_relay.ai_masks import _resized, _u2net  # noqa: E402
from tone_relay.color import (apply_cube, as_float, build_cube, lab_to_rgb, linear_to_srgb, rgb_to_lab, srgb_to_linear,  # noqa: E402
                              to_u16)
from tone_relay.imaging import load_photo  # noqa: E402

USUAL, FULL = (.65, .85, .4), (1., 1., 0.)
LIGHTS = {'tungsten': ((1.35, 1., .55), 0), 'shade': ((.72, 1., 1.45), 0), 'green lamps': ((.9, 1.12, .85), 0),
          '1 stop dark': ((1, 1, 1), -1.), '0.7 bright': ((1, 1, 1), .7), 'tungsten, dark': ((1.35, 1., .55), -.8)}


def laid(found, match, parts, strengths):
    plain = build_cube(None, *strengths)
    return np.clip(M.plan(found, M.cubes(match, parts, *strengths), plain).whole(found.picture, plain), 0, 1)


def lab(picture, own):
    return rgb_to_lab(as_float(picture)[own])


def distance(picture, own, like, theirs, part):
    first, second = lab(picture, own), lab(like, theirs)
    median = float(np.linalg.norm(np.median(first, 0) - np.median(second, 0)))
    if part != 'clothes':
        return [median * 100]
    mine, palette = T.Palette.of(first), T.Palette.of(second)
    near = np.sqrt(((mine.colours[:, None] - palette.colours) ** 2).sum(-1)).min(1) @ mine.shares
    return [float(near) * 100, median * 100]


def pairs(folder, names):
    looks = {}

    def look(name):
        if name not in looks:
            looks[name] = M.look(load_photo(next(folder.glob(name + '*')), 1560).image)
        return looks[name]
    rows = []
    for pair in names:
        first, second = map(look, pair.split('>'))
        template = T.Template('x', T.measure(first, first.picture))
        match = T.fit(template, second)
        parts = tuple(item.part for item in match.parts)
        done = {'before': second.picture, 'usual': laid(second, match, parts, USUAL), 'full': laid(second, match, parts, FULL)}
        row = {part: {name: [round(v, 2) for v in distance(picture, second.core(part), first.picture, first.core(part), part)]
                      for name, picture in done.items()} for part in parts}
        rows.append((pair, row))
        print(json.dumps({'pair': pair, **row}), flush=True)
    for part in M.PARTS:
        values = np.array([[row[part][name][0] for name in ('before', 'usual', 'full')] for _, row in rows if part in row])
        worse = [pair for pair, row in rows if part in row and row[part]['usual'][0] > row[part]['before'][0]]
        print(part, len(values), 'mean', values.mean(0).round(2), 'median', np.median(values, 0).round(2), 'most', values.max(0).round(2), 'worse:', worse)


def lights(folder, names):
    rows = {}
    for name in names:
        photo = M.look(load_photo(next(folder.glob(name + '*')), 1560).image)
        template = T.Template('x', T.measure(photo, photo.picture))
        for light, (gains, stops) in LIGHTS.items():
            rgb = linear_to_srgb(np.clip(srgb_to_linear(as_float(photo.picture)) * np.array(gains, np.float32) * 2 ** stops, 0, 1))
            other = M.Parts(photo.outlines, to_u16(rgb))
            for framing in ('whole', 'upper half', 'lower half'):
                cores = {part: photo.core(part) for part in M.PARTS if photo.core(part) is not None}
                if framing != 'whole':
                    if 'clothes' not in cores:
                        continue
                    ys = np.flatnonzero(cores['clothes'].any(1))
                    half = np.zeros_like(cores['clothes'])
                    half[np.s_[:(ys[0] + ys[-1]) // 2] if framing[0] == 'u' else np.s_[(ys[0] + ys[-1]) // 2:]] = True
                    cores['clothes'] &= half
                    if cores['clothes'].sum() < 300:
                        continue
                seen = Seen(other, cores)
                match = T.fit(template, seen)
                for part, own in cores.items():
                    if framing != 'whole' and part != 'clothes':
                        continue
                    pixels, goal = other.picture[own][::7][:, None], lab(photo.picture, own)[::7]
                    made = [rgb_to_lab(as_float(pixels))[:, 0]]
                    made += [rgb_to_lab(np.clip(apply_cube(pixels, M.cubes(match, (part,), *s)[part]), 0, 1))[:, 0] for s in (USUAL, FULL)]
                    rows.setdefault((part, framing), []).append([100 * float(np.linalg.norm(v - goal, axis=1).mean()) for v in made] + [f'{name} {light}'])
    for key, values in rows.items():
        numbers = np.array([value[:3] for value in values])
        worse = [value[3] for value in values if value[1] > value[0] + .2]
        print(*key, len(values), 'mean', numbers.mean(0).round(2), 'median', np.median(numbers, 0).round(2), 'most', numbers.max(0).round(2), 'worse:', worse)


class Seen:
    """The parts of a photo in another light and frame: where they are is known from the photo itself."""

    def __init__(self, parts, cores):
        self.picture, self.outlines, self.cores = parts.picture, {part: parts.outlines[part] for part in cores}, cores

    def core(self, part):
        return self.cores.get(part)


def painted(picture, where, goal):
    """The picture with the colours of a region (0..1) round another one; its light and dark stay, weaker."""
    colours = rgb_to_lab(as_float(picture))
    own = where > .5
    if own.sum() < 500:
        return None
    middle = np.median(colours[own], 0)
    colours[..., 0] = np.clip(goal[0] + .7 * (colours[..., 0] - middle[0]), 0, 1)
    colours[..., 1:] = goal[1:] + .35 * (colours[..., 1:] - middle[1:])
    return to_u16(as_float(picture) * (1 - where[..., None]) + np.clip(lab_to_rgb(colours), 0, 1) * where[..., None])


def beside(folder, names):
    """The background, then the dress, painted in the colour of a part, and a template of quite another colour laid on hair and
    clothes. True: from 2 % of a part on that lies on the wall, or 3 % on the other part, where it did not lie before. A photo as it is
    has no truth of its own: what is said there has to be looked at."""
    counts = {}
    for name in names:
        photo = M.look(load_photo(next(folder.glob(name + '*')), 1560).image)
        picture = photo.picture
        were = {part: photo.share(part) > .5 for part in photo.outlines}
        subject = _resized(_u2net(picture, 'subject'), picture.shape[1::-1])
        person = np.maximum(subject, np.max([photo.share(part) for part in photo.outlines], 0))
        wall = np.clip(1 - cv2.dilate(person, np.ones((3, 3))) * 1.3, 0, 1)
        versions = {'as it is': picture}
        for part in ('hair', 'clothes'):
            core = photo.core(part)
            if core is not None:
                goal = np.median(lab(picture, core), 0)
                versions[f'wall like {part}'] = painted(picture, wall, goal)
                if part == 'hair' and 'clothes' in photo.outlines:
                    versions['dress like hair'] = painted(picture, photo.share('clothes'), goal)
        for version, changed in versions.items():
            if changed is None:
                continue
            found = M.look(changed) if version != 'as it is' else photo
            parts = tuple(part for part in ('hair', 'clothes') if part in were and part in found.outlines and found.core(part) is not None)
            if not parts:
                continue
            turned = rgb_to_lab(as_float(changed))
            pale = np.hypot(turned[..., 1], turned[..., 2])[..., None] < .05
            turned[..., 1:] = np.where(pale, (.08, -.08), -turned[..., 1:])
            measured = T.measure(found, to_u16(np.clip(lab_to_rgb(turned), 0, 1)))
            said = {}
            for part in parts:              # one after the other: the wig alone, the costume alone
                match = T.fit(T.Template('x', {part: measured[part]}), found)
                said.update(T.beside(found, match, (part,), USUAL))
            row = {}
            for part in parts:
                now = found.share(part) > .5
                new = now & (cv2.dilate(were[part].astype(np.uint8), np.ones((11, 11), np.uint8)) == 0)
                other = were.get('clothes' if part == 'hair' else 'hair', np.zeros_like(now))
                row[part] = {'on the wall': round(float((new & (person < .4)).sum() / now.sum()), 3), 'on the other': round(float((new & other).sum() / now.sum()), 3)}
            print(json.dumps({'photo': name, 'version': version, **row, 'said': {key: round(value, 3) for key, value in said.items()}}), flush=True)
            if version == 'as it is':
                key = version, 'said: ' + ('nothing' if not said else 'edge' if set(said) == {'edge'} else 'spilt')
            elif version == 'dress like hair':
                key = version, 'spilt' if any(values['on the other'] >= .03 for values in row.values()) else 'not spilt', 'said' if 'edge' in said else 'not said'
            else:
                key = 'wall', 'spilt' if any(values['on the wall'] >= .02 for values in row.values()) else 'not spilt', 'said' if set(said) - {'edge'} else 'not said'
            counts[key] = counts.get(key, 0) + 1
    for key, count in sorted(counts.items()):
        print(*key, count)


if __name__ == '__main__':
    {'pairs': pairs, 'lights': lights, 'beside': beside}[sys.argv[1]](Path(sys.argv[2]), sys.argv[3:])
