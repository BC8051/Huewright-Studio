"""Do the window, the 100 % view, the file and the file of a photo that was never opened agree, with 細節 › AI 降噪 on (3.2, 2-1)?

    python benchmarks/denoise_order/agree.py <tree> <out.json> [--order 1] <photo...>

For each photo and each edit (AI masks, the content guard, both, a lamp on the subject): greatest and mean difference between every
two of the four, in 1/255, the time of the settled preview, and how often a network that selects was run. `--order 1`: the edit as
3.1.0 made it (a tree that has no `Optics.denoise_order` knows no other). The files' SHA-256 are kept to compare two trees.
A photo of at most 1560 px is best: the window's frame is then the file's. The slider is moved three times ('slider s': one of
them), as an edit in the window: an edit of 3.1.0 becomes a new one with the first. `--times`: only the times, of the window and
of the 100 % view (first, and after a move of the slider), for photos of many megapixels; no files.
"""
import argparse
from dataclasses import fields, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('tree')
    parser.add_argument('out')
    parser.add_argument('photos', nargs='+')
    parser.add_argument('--order', type=int, default=2)
    parser.add_argument('--times', action='store_true')
    options = parser.parse_args()
    sys.path.insert(0, str(Path(options.tree).resolve()))
    import tone_relay
    assert Path(tone_relay.__file__).resolve().is_relative_to(Path(options.tree).resolve()), tone_relay.__file__
    import numpy as np
    from tone_relay import ai_masks, content_guard
    from tone_relay.batch import BatchPhoto, process_batch
    from tone_relay.color import build_cube, fit_match
    from tone_relay.edit_state import EditSettings
    from tone_relay.exports import Formats, export_photo
    from tone_relay.imaging import LightMask, Optics, load_photo
    from tone_relay.preview import PreviewRenderer
    ordered = any(item.name == 'denoise_order' for item in fields(Optics))
    if ordered:
        from tone_relay import denoise_order
    runs, one = [0], ai_masks._resolve_one

    def counted(image, base, *arguments, **named):
        runs[0] += base not in ('bright_range', 'dark_range')
        return one(image, base, *arguments, **named)
    ai_masks._resolve_one = counted

    def edits(frame):
        subject = LightMask('subject', (.5, .5), (.7, .5), exposure=1.1, feather=0.)
        sky = LightMask('background', (.5, .5), (.7, .5), exposure=-.9, feather=0.)
        bright = LightMask('bright_range', (.5, .5), (.7, .5), exposure=-.8, saturation=.5, feather=0.)
        masks = Optics(denoise=.6, masks=(subject, sky, bright), **({'denoise_order': options.order} if ordered else {}))
        match = fit_match(frame, np.clip(frame[::-1].astype(np.float32) * (1.1, .8, .6), 0, 65535).astype(np.uint16), 'scene')
        guard = content_guard.ContentGuard(neutral=.3)
        return {'ai masks': EditSettings(optics=masks),
                'content guard': EditSettings(optics=Optics(denoise=.6), match=match, match_guard=guard),
                'both': EditSettings(optics=masks, match=match, match_guard=guard)}

    def picture(path):
        return load_photo(path).image

    result = {}
    for photo in map(Path, options.photos):
        preview = load_photo(photo, 1560)
        full = load_photo(photo).image
        for name, state in edits(preview.image).items():
            colour = (state.match, state.tone / 100, state.chroma / 100, state.skin / 100, state.grade, state.match_guard)
            edit = colour, state.optics, state.portrait, state.strokes, None, state.film
            renderer = PreviewRenderer(scopes=False, keep_going=True)
            runs[0], began = 0, perf_counter()
            seen = {'window': renderer.render(preview.image, *edit, frame_shape=preview.size[::-1])[0]}
            settled, opened = perf_counter() - began, runs[0]
            runs[0], began = 0, perf_counter()
            now = state.optics
            for amount in (.5, .4, .3):                     # the slider of the noise reduction, let go three times
                moved = replace(now, denoise=amount)
                now = denoise_order.settled(moved, now) if ordered else moved
                renderer.render(preview.image, colour, now, *edit[2:], frame_shape=preview.size[::-1])
            slider, again = (perf_counter() - began) / 3, runs[0]
            if options.times:
                row = {'settled s': round(settled, 2), 'runs': opened, 'slider s': round(slider, 2), 'slider runs': again}
                view = PreviewRenderer(scopes=False, keep_going=True)
                for step, optics in (('100% s', state.optics), ('100% slider s', now)):
                    runs[0], began = 0, perf_counter()
                    view.render(full, colour, optics, *edit[2:], frame_shape=preview.size[::-1], origin=preview.image)
                    row[step], row[step.replace(' s', ' runs')] = round(perf_counter() - began, 2), runs[0]
                result[f'{photo.name} | {name}'] = row
                print(photo.name, '|', name, row, flush=True)
                continue
            seen['100%'] = PreviewRenderer(scopes=False, keep_going=True).render(
                full, *edit, frame_shape=preview.size[::-1], origin=preview.image)[0]
            with TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                cube = build_cube(state.match, *colour[1:5], film=state.film)
                files = export_photo(photo, folder, 'one', Formats(tiff=True), cube, state.optics, state.portrait, state=state)
                seen['file'] = picture(files[0])
                entry = BatchPhoto(photo, None, state.grade, state.optics, state.portrait, state.strokes, None, state.match,
                                   *colour[1:4], film=state.film, raw=state.raw, match_guard=state.match_guard)
                done, = process_batch([entry], None, destination=folder, suffix='_b', formats=Formats(tiff=True))
                if done.problems:
                    raise SystemExit(done.problems)
                seen['batch'] = picture(done.outputs[0])
            row = {'settled s': round(settled, 2), 'runs': opened, 'slider s': round(slider, 2), 'slider runs': again,
                   'file sha': sha256(seen['file'].tobytes()).hexdigest()[:16],
                   'batch sha': sha256(seen['batch'].tobytes()).hexdigest()[:16]}
            names = list(seen)
            for index, first in enumerate(names):
                for second in names[index + 1:]:
                    if seen[first].shape != seen[second].shape:
                        continue
                    apart = np.abs(seen[first].astype(np.float32) - seen[second].astype(np.float32)) / 257
                    row[f'{first} / {second}'] = [round(float(apart.max()), 2), round(float(apart.mean()), 4)]
            result[f'{photo.name} | {name}'] = row
            print(photo.name, '|', name, row, flush=True)
    Path(options.out).write_text(json.dumps(result, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
