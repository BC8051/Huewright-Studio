"""Why the preview and the export of a match on parts of the person differ along the outlines (match_region.py).

    python benchmarks/portrait_cosplay/match_sizes.py PHOTO PHOTO ... [--parts skin hair clothes] [--out RESULT.json]
                                                      [--exports 2] [--pictures FOLDER]

Each photo takes the colours of the next one. Compared are the frame of 1560 px, as the preview colours it, and the
full-size frame, as the export colours it, reduced to 1560 px (area averages, `resize_photo`). Numbers: the share of
all pixels that differ by more than 4 of 255 in a channel, in per cent; no neighbour is looked at, nothing is blurred.

    whole photo         the same match without parts: what reducing after a colour cube costs anyway (the base line)
    parts               the match on the parts
    sampled planes      only the planes of the guided filter are read at the other size: mean of a*r+b*g+c*b+d
    ramp                only the ramp LOW..HIGH is laid on before the reduction instead of after it
    strands             only the hair's own rule for its edge runs at the other size (rest as in the preview)
    shares              all of these: the outline of the export, reduced, in the preview
    colours             the outline is the same, the cubes and the mixing run at the other size (parts minus shares)
    inside a part       the pixels of `parts` that lie wholly inside one (its share above .98 on both sides): no outline there
    parts, twice the size   a preview worked out at 3120 px and then reduced
    no strands          both sides without the rule of the hair's edge; `no shift` both without the shift of its colour

`--exports N`: for the first N photos the preview and the exported file themselves (PreviewRenderer, export_photo), to
show that the numbers above are of the real thing. No photo belongs into the repository.
"""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tone_relay import match_region as regions                                          # noqa: E402
from tone_relay.color import Color, apply_cube, as_float, build_cube, fit_match, smoothstep     # noqa: E402
from tone_relay.imaging import load_photo                                               # noqa: E402
from tone_relay.retouch import Retouch                                                  # noqa: E402

SIDE, STRENGTH, OVER, ROWS = 1560, (.65, .85, .4), 4 / 255, 256


def reduced(picture, size):
    return cv2.resize(picture, size, interpolation=cv2.INTER_AREA)


def linear(outline, image):
    """The part's share before the ramp, of the whole frame."""
    h, w = image.shape[:2]
    planes = [cv2.resize(np.asarray(plane), (w, h), interpolation=cv2.INTER_LINEAR) for plane in outline.planes]
    total = planes.pop()
    for channel, plane in enumerate(planes):
        total += plane * as_float(image[..., channel])
    return total


def ramp(values):
    return smoothstep(regions.LOW, regions.HIGH, values).astype(np.float32)


def shares(outline, image):
    """(share, rim) of the whole frame as the program works them out."""
    h, w = image.shape[:2]
    share, rim = np.zeros((h, w), np.float32), None
    if outline.strands is not None:
        rim = [np.zeros((h, w), np.float32) for _ in range(3)]
    for y in range(0, h, ROWS):
        there = outline.shares(image[y:y + ROWS], (h, w), y, min(h, y + ROWS))
        if there is None:
            continue
        x0, part, edge = there
        share[y:y + ROWS, x0:x0 + part.shape[1]] = part
        for plane, own in zip(rim or (), edge or ()):
            plane[y:y + ROWS, x0:x0 + part.shape[1]] = own
    return share, rim


class Given:
    """An outline whose shares are given: what `RegionPlan.mix` asks of one."""

    def __init__(self, share, rim):
        self.share, self.rim = share, rim

    def shares(self, guide, shape, y, stop):
        return 0, self.share[y:stop], self.rim and [plane[y:stop] for plane in self.rim]


def coloured(image, plan, plain):
    h, w = image.shape[:2]
    out = np.empty((h, w, 3), np.float32)
    for y in range(0, h, ROWS):
        rows = image[y:y + ROWS]
        out[y:y + ROWS] = np.clip(plan.mix(rows, rows, apply_cube(rows, plain), (h, w), y, min(h, y + ROWS)), 0, 1)
    return out


def apart(first, second, where=None):
    over = np.abs(first - second).max(-1) > OVER
    return round(100 * float(over.mean() if where is None else (over & where).mean()), 3)


def with_outlines(plan, given, rims=True):
    layers = tuple((Given(share, rim if rims else None), cube, shift if rims else None)
                   for (share, rim), (_, cube, shift) in zip(given, plan.layers))
    return regions.RegionPlan(layers)


def measure(path, other, chosen, pictures=None):
    full, small = load_photo(path).image, load_photo(path, SIDE).image
    reference = load_photo(other, SIDE).image
    size = small.shape[1::-1]
    whole = fit_match(small, reference, 'distribution')
    match = regions.fit(whole, regions.on_photo(small, Retouch(), (), None), regions.Reference((reference,)), 'scene')
    found = regions.on_photo(small, Retouch(), (), None)
    cube, plain = build_cube(whole, *STRENGTH, Color()), build_cube(None, *STRENGTH, Color())
    row = {'photo': path.name, 'megapixels': round(full.shape[0] * full.shape[1] / 1e6, 1),
           'reduced photo': apart(as_float(small), reduced(as_float(full), size)),
           'whole photo': apart(np.clip(apply_cube(small, cube), 0, 1), reduced(np.clip(apply_cube(full, cube), 0, 1), size))}
    cubes = regions.cubes(match, chosen, *STRENGTH, Color())
    plan = regions.plan(found, cubes, plain)
    there = [outline for outline, *_ in plan.layers]
    names = [part for part in cubes if part in found.outlines]
    preview, export = coloured(small, plan, plain), reduced(coloured(full, plan, plain), size)
    row['parts'] = apart(preview, export)
    larger = load_photo(path, 2 * SIDE).image
    row['parts, twice the size'] = apart(reduced(coloured(larger, plan, plain), size), export)
    del larger
    own, big = [shares(outline, small) for outline in there], [shares(outline, full) for outline in there]
    down = [(reduced(share, size), rim and [reduced(plane, size) for plane in rim]) for share, rim in big]
    row['shares'] = apart(coloured(small, with_outlines(plan, down), plain), preview)
    row['colours'] = apart(coloured(small, with_outlines(plan, down), plain), export)
    # The ramp and the planes: for all parts, on the outline before the strands.
    before = [linear(outline, small) for outline in there]
    after = [linear(outline, full) for outline in there]
    bare = with_outlines(plan, [(ramp(plane), None) for plane in before], False)
    row['sampled planes'] = apart(coloured(small, with_outlines(plan, [(ramp(reduced(plane, size)), None) for plane in after], False), plain),
                                  coloured(small, bare, plain))
    late = [reduced(ramp(plane), size) for plane in after]
    row['ramp'] = apart(coloured(small, with_outlines(plan, [(plane, None) for plane in late], False), plain),
                        coloured(small, with_outlines(plan, [(ramp(reduced(plane, size)), None) for plane in after], False), plain))
    if any(rim is not None for _, rim in own):
        mixed = [(plane if rim is None else share, rim) for plane, (share, rim) in zip([ramp(p) for p in before], down)]
        plainly = [(plane if rim is None else share, rim) for plane, (share, rim) in zip([ramp(p) for p in before], own)]
        row['strands'] = apart(coloured(small, with_outlines(plan, mixed), plain), coloured(small, with_outlines(plan, plainly), plain))
        row['no shift'] = apart(coloured(small, with_outlines(plan, own, False), plain),
                                reduced(coloured(full, with_outlines(plan, big, False), plain), size))
    row['no strands'] = apart(coloured(small, bare, plain),
                              reduced(coloured(full, with_outlines(plan, [(ramp(plane), None) for plane in after], False), plain), size))
    # Where it is, and how the outline itself differs.
    over = np.abs(preview - export).max(-1) > OVER
    inside = [(share > .98) & (other > .98) for (share, _), (other, _) in zip(own, down)]
    row['inside a part'] = apart(preview, export, np.any(inside, axis=0)) if inside else 0.
    row['of these'] = {part: round(100 * float((over & (np.maximum(share, other) > .02)).mean()), 3)
                       for part, (share, _), (other, _) in zip(names, own, down)}
    row['mean step in the outline'] = {part: round(float(np.abs(share - other)[(share > .02) & (share < .98)].mean()), 3)
                                       for part, (share, _), (other, _) in zip(names, own, down)}
    if pictures is not None:
        sheet = [preview, export, np.repeat(np.minimum(np.abs(preview - export).max(-1, keepdims=True) * 8, 1), 3, -1)]
        cv2.imwrite(str(pictures / f'{path.stem}.jpg'), (np.hstack(sheet)[..., ::-1] * 255).round().astype(np.uint8))
    return row


def real(path, other, chosen):
    """The window's frame and the file."""
    from tone_relay.edit_state import EditSettings
    from tone_relay.exports import Formats, export_photo
    from tone_relay.film import Film
    from tone_relay.imaging import Optics
    from tone_relay.preview import PreviewRenderer
    small, reference = load_photo(path, SIDE).image, load_photo(other, SIDE).image
    whole = fit_match(small, reference, 'distribution')
    match = regions.fit(whole, regions.on_photo(small, Retouch(), (), None), regions.Reference((reference,)), 'scene')
    shown = PreviewRenderer(gpu=False, scopes=False).render(small, (match, *STRENGTH, Color(), None, chosen), Optics(), Retouch(), (),
                                                            None, Film())[0]
    state = EditSettings(match=match, tone=65, chroma=85, skin=40, match_regions=chosen)
    with TemporaryDirectory() as folder:
        file, = export_photo(path, Path(folder), 'x', Formats(tiff=True), build_cube(whole, *STRENGTH, Color()), state=state, light_frame=small)
        written = load_photo(file).image
    return apart(as_float(shown), reduced(as_float(written), small.shape[1::-1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('photos', type=Path, nargs='+')
    parser.add_argument('--parts', nargs='+', default=regions.PARTS, choices=regions.PARTS)
    parser.add_argument('--exports', type=int, default=0)
    parser.add_argument('--pictures', type=Path)
    parser.add_argument('--out', type=Path)
    options = parser.parse_args()
    chosen, rows = regions.clean(options.parts), []
    for index, path in enumerate(options.photos):
        other = options.photos[(index + 1) % len(options.photos)]
        row = measure(path, other, chosen, options.pictures)
        if index < options.exports:
            row['window and file'] = real(path, other, chosen)
        rows.append(row)
        print(json.dumps(row), flush=True)
    names = [name for name in rows[0] if isinstance(rows[0][name], float) and name != 'megapixels']
    summary = {name: {'median': float(np.median(values := [row[name] for row in rows if name in row])), 'most': max(values)} for name in names}
    print(json.dumps(summary, indent=1))
    if options.out:
        options.out.write_text(json.dumps({'photos': rows, 'summary': summary}, indent=1))


if __name__ == '__main__':
    main()
