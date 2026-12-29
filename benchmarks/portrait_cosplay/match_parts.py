"""The reference match on parts of the person (tone_relay/match_region.py), measured.

    python benchmarks/portrait_cosplay/match_parts.py measure PHOTO ... --references PHOTO ... [--out RESULT.json]
    python benchmarks/portrait_cosplay/match_parts.py time    PHOTO --reference PHOTO [--megapixels 24 40]
    python benchmarks/portrait_cosplay/match_parts.py former  TREE RESULT.json PHOTO PHOTO

`measure`: OKLab distance x100 between the photo and its match at the default strengths. Per part: `change` inside
it, and what the match of the whole photo changes there in 跨場景 (`scene`) and 整體色盤 (`palette`). With a true matte beside
the photo (NNN_a.png, 255 = person): `spill`, the change further than 6 px (of 1560) from every pixel with alpha
of .02 or more, all three parts chosen, mean and 99th percentile; and `edge`: for hair against the background, the
change by alpha (0-.02, -.25, -.5, -.75, -.95, -1) as a share of the change inside the hair. Equal to alpha is right;
above 1 is a rim in a stronger colour than the hair.
`former`: digests of records, previews, drags and exports of matches of the whole photo, for two source trees.
No photo belongs into the repository.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import resource
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import cv2
import numpy as np

TREE = Path(sys.argv[2] if sys.argv[1:2] == ['former'] else Path(__file__).resolve().parents[2]).resolve()
sys.path.insert(0, str(TREE))
from tone_relay.color import Color, Match, as_float, build_cube, fit_match, rgb_to_lab, to_u16      # noqa: E402
from tone_relay.content_guard import ContentGuard                                       # noqa: E402
from tone_relay.edit_state import EditSettings, decode_state, encode_state, look_digest              # noqa: E402
from tone_relay.exports import Formats, export_photo                                    # noqa: E402
from tone_relay.film import Film                                                        # noqa: E402
from tone_relay.imaging import Optics, load_photo                                       # noqa: E402
from tone_relay.preview import PreviewRenderer                                          # noqa: E402
from tone_relay.retouch import Retouch                                                  # noqa: E402

PREVIEW = 1560
STRENGTH = .65, .85, .4
ALPHAS = (0, .02, .25, .5, .75, .95, 1.01)


def edit(match, regions=(), grade=Color(), guard=None):
    return match, *STRENGTH, grade, guard, regions


def picture(image, colour, optics=Optics(), renderer=None, **more):
    renderer = renderer or PreviewRenderer(gpu=False, scopes=False)
    return renderer.render(image, colour, optics, Retouch(), (), None, Film(), **more)


def far_from(mask, pixels):
    return cv2.distanceTransform((~mask).astype(np.uint8), cv2.DIST_L2, 5) > pixels


def grown(mask, side):
    return cv2.dilate(mask.astype(np.uint8), np.ones((side, side), np.uint8)) > 0


def edge_of_hair(change, share, alpha):
    """The change by alpha along the hair that has the background beside it, as a share of the change inside."""
    core = share['hair'] > .95
    others = np.maximum.reduce([share[part] for part in share if part != 'hair'] or [np.zeros_like(alpha)]) > .3
    near = grown(core, 41) & ~grown(others, 15) & grown(~core, 41)
    inside = float(np.median(change[core]))
    bins = [near & (alpha >= low) & (alpha < high) for low, high in zip(ALPHAS, ALPHAS[1:])]
    return [float(change[place].mean() / inside) if place.sum() > 150 else None for place in bins]


def measure(options):
    from tone_relay import match_region as regions
    references = {path: load_photo(path, PREVIEW).image for path in options.references}
    parts_of = {path: regions.Reference((frame,)) for path, frame in references.items()}
    rows = []
    for index, path in enumerate(options.photos):
        others = [name for name in options.references if name != path]
        name = others[index % len(others)]
        photo, reference = load_photo(path, PREVIEW).image, references[name]
        found = regions.on_photo(photo, Retouch(), (), None)
        before = rgb_to_lab(as_float(photo))

        def change(match, chosen=()):
            after = rgb_to_lab(as_float(picture(photo, edit(match, chosen))[0]))
            return np.linalg.norm(after - before, axis=-1) * 100
        scene, palette = (fit_match(photo, reference, mode) for mode in ('scene', 'distribution'))
        match = regions.fit(scene, found, parts_of[name], 'scene')
        whole = {'scene': change(scene), 'palette': change(palette)}
        share = {part: cv2.resize(found.share(part), photo.shape[1::-1]) for part in found.outlines}
        row = {'photo': path.name, 'reference': name.name, 'parts': {}}
        for part in share:
            moved, core = change(match, (part,)), share[part] > .95
            row['parts'][part] = {'change': float(moved[core].mean()), 'area': float(core.mean()),
                                  **{mode: float(whole[mode][core].mean()) for mode in whole}}
            matte = path.with_name(path.stem + '_a.png')
            if part == 'hair' and matte.exists():
                alpha = cv2.resize(cv2.imread(str(matte), 0), photo.shape[1::-1], interpolation=cv2.INTER_AREA) / 255
                row['edge'] = edge_of_hair(moved, share, alpha)
        matte = path.with_name(path.stem + '_a.png')
        if matte.exists():
            alpha = cv2.resize(cv2.imread(str(matte), 0), photo.shape[1::-1], interpolation=cv2.INTER_AREA) / 255
            moved, away = change(match, regions.PARTS), far_from(alpha >= .02, 6)
            row['spill'] = float(moved[away].mean()), float(np.quantile(moved[away], .99))
            row['spill of a whole match'] = float(whole['palette'][away].mean())
        rows.append(row)
        print(json.dumps(row), flush=True)
    summary = {}
    for part in regions.PARTS:
        of = [row['parts'][part] for row in rows if part in row['parts']]
        summary[part] = {'photos': len(of), **{key: round(float(np.nanmedian([item[key] for item in of])), 2)
                                               for key in ('change', 'scene', 'palette')}} if of else None
    spills = np.array([row['spill'] for row in rows if 'spill' in row])
    if len(spills):
        summary['spill'] = {'photos': len(spills), 'mean': spills[:, 0].mean(), 'worst': spills[:, 0].max(),
                            '99th percentile, median and worst': (np.median(spills[:, 1]), spills[:, 1].max())}
        edges = [[np.nan if value is None else value for value in row['edge']] for row in rows if 'edge' in row]
        summary['edge'] = np.nanmean(edges, axis=0).round(2).tolist(), len(edges)
    print(json.dumps(summary, default=float, indent=1))
    if options.out:
        options.out.write_text(json.dumps({'photos': rows, 'summary': summary}, default=float))


def timed(work):
    start = time.perf_counter()
    result = work()
    return result, time.perf_counter() - start


def time_one(path, reference, kind, what, fit):
    """One process per row, so that the peak of the memory is its own."""
    import pickle
    from tone_relay import light_scene, match_region as regions
    chosen = {'one part': ('hair',), 'three parts': regions.PARTS}.get(kind, ())
    small = load_photo(path, PREVIEW).image
    seconds, match = {}, None
    if kind != 'no match' and what == 'screen':
        frame = load_photo(reference, PREVIEW).image
        match, seconds['whole fit'] = timed(lambda: fit_match(small, frame, 'distribution'))
        if chosen:
            where, seconds['reference'] = timed(lambda: regions.Reference((frame,)))
            found, seconds['parts'] = timed(lambda: regions.on_photo(small, Retouch(), (), None))
            match, seconds['fit'] = timed(lambda: regions.fit(match, found, where, 'scene'))
            light_scene.forget()
        fit.write_bytes(pickle.dumps(match))
    elif kind != 'no match':
        match = pickle.loads(fit.read_bytes())
    if what == 'screen':
        settled, live = PreviewRenderer(gpu=False), PreviewRenderer(live=True)
        output, seconds['first preview'] = timed(lambda: picture(small, edit(match, chosen), renderer=settled))
        output, seconds['next preview'] = timed(lambda: picture(small, edit(match, chosen, Color(exposure=.1)), renderer=settled))
        drags = [timed(lambda: picture(small, edit(match, chosen, Color(exposure=.1 + step / 50)), renderer=live, base=settled.base,
                                       cached_ai=output[4], workers=2))[1] for step in range(5)]
        seconds['drag frame'] = float(np.median(drags))
        full = load_photo(path).image
        _, seconds['100 % view'] = timed(lambda: picture(full, edit(match, chosen), origin=small))
    else:
        state = EditSettings(match=match, **({'match_regions': chosen} if chosen else {}))
        with TemporaryDirectory() as folder:
            _, seconds['export'] = timed(lambda: export_photo(path, Path(folder), 'x', Formats(jpeg=True), build_cube(match, *STRENGTH, Color()),
                                                              state=state))
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 if sys.platform != 'darwin' else 1 << 20)
    print(json.dumps({'kind': kind, **{key: round(value, 2) for key, value in seconds.items()}, 'peak MB': round(peak)}), flush=True)


def time_all(options):
    if options.one:
        kind, what, fit = options.one
        return time_one(options.photo, options.reference, kind, what, Path(fit))
    with TemporaryDirectory() as folder:
        source = cv2.imread(str(options.photo))
        for size in options.megapixels:
            scale = (size * 1e6 / (source.shape[0] * source.shape[1])) ** .5
            path = Path(folder) / f'{size:g}.jpg'
            cv2.imwrite(str(path), cv2.resize(source, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC), [cv2.IMWRITE_JPEG_QUALITY, 93])
            for kind in ('no match', 'whole photo', 'one part', 'three parts'):
                for what in ('screen', 'export'):
                    print(f'{size:g} MP', end=' ', flush=True)
                    subprocess.run([sys.executable, __file__, 'time', str(path), '--reference', str(options.reference),
                                    '--one', kind, what, str(Path(folder) / 'fit')], check=True)


def former(options):
    from tone_relay import same_scene
    from tone_relay.lut_input import CubeLook
    from tone_relay.scene_match import combine_scenes, sample_scene
    digest = lambda data: sha256(data if isinstance(data, bytes) else np.ascontiguousarray(data).tobytes()).hexdigest()[:16]    # noqa: E731
    path, frames = options.photos[0], [load_photo(photo, PREVIEW).image for photo in options.photos]
    photo, reference = frames[0], frames[-1]
    axis = np.linspace(0, 1, 17, dtype=np.float32)
    table = (np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1) ** 1.1).astype(np.float32)
    matches = {'none': None, 'scene': fit_match(photo, reference, 'scene'), 'palette': fit_match(photo, reference, 'distribution'),
               'aligned': fit_match(photo, to_u16(as_float(photo)[..., [1, 0, 2]] * .9), 'aligned'),
               'group': fit_match(photo, combine_scenes([sample_scene(frame) for frame in frames], (3, 1)), 'scene'),
               'lut': Match(lut=CubeLook('x', table, np.zeros(3, np.float32), np.ones(3, np.float32))),
               'same scene': same_scene.make_match(same_scene.analyse(photo, (to_u16(as_float(photo) ** 1.2),)))}
    result = {}
    for name, match in matches.items():
        for guard in (None, ContentGuard(neutral=.3))[:1 if match is None else 2]:
            for optics in (Optics(), Optics(glow=.3, clarity=.2, grain=.2, texture=.2, vignette=.2)):
                key = f'{name} {guard is not None} {optics.active}'
                state = EditSettings(Color(exposure=.2), optics, match=match, match_guard=guard)
                record = encode_state(state)
                settled = PreviewRenderer(gpu=False)
                colour = edit(match, grade=state.grade, guard=guard)[:6]
                result[key] = [digest(record), look_digest(state), digest(encode_state(decode_state(record))),
                               digest(picture(photo, colour, optics, settled)[0]),
                               digest(picture(photo, colour, optics, PreviewRenderer(live=True), base=settled.base)[0])]
                with TemporaryDirectory() as folder:
                    files = export_photo(path, Path(folder), 'x', Formats(tiff=True, cube=True), build_cube(*colour[:5]), optics, state=state)
                    result[key] += [digest(load_photo(file).image if str(file).endswith('.tif') else Path(file).read_bytes()) for file in files]
    options.result.write_text(json.dumps(result, indent=1))
    print(len(result), 'edits,', sum(map(len, result.values())), 'digests')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    command = commands.add_parser('measure')
    command.add_argument('photos', type=Path, nargs='+')
    command.add_argument('--references', type=Path, nargs='+', required=True)
    command.add_argument('--out', type=Path)
    command.set_defaults(run=measure)
    command = commands.add_parser('time')
    command.add_argument('photo', type=Path)
    command.add_argument('--reference', type=Path, required=True)
    command.add_argument('--megapixels', type=float, nargs='+', default=(24, 40))
    command.add_argument('--one', nargs=3, help=argparse.SUPPRESS)
    command.set_defaults(run=time_all)
    command = commands.add_parser('former')
    command.add_argument('tree')
    command.add_argument('result', type=Path)
    command.add_argument('photos', type=Path, nargs='+')
    command.set_defaults(run=former)
    options = parser.parse_args()
    options.run(options)


if __name__ == '__main__':
    main()
