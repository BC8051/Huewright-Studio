"""Colour-match (追色) benchmark:   python run.py BRANCH_WORKTREE [--quick] [--name NAME] [--photos a,b] [--looks x,y]

Runs the program's real match of the given worktree (batch.process_batch -> color.build_cube -> imaging.render_color,
the same calls the window makes) on photos whose references carry a KNOWN look, and prints how much of that look
arrived. See README.md for the meaning of every column. Results are also written to results/NAME.json.
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common as C  # noqa: E402

CASES = ('same', 'crop', 'other')
STEP = 3            # scores are measured on every third pixel of the 768 px photo (a cube acts per pixel)
DRIFT_LOOKS = ('identity', 'warm_teal', 'faded_matte', 'film_portra400', 'black_white')


def knob_range(text, title, fallback):
    found = re.search(r"Knob\('%s',\s*(-?\d+),\s*(-?\d+),\s*(-?\d+)" % title, text)
    return tuple(int(v) for v in found.groups()) if found else fallback


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('worktree')
    parser.add_argument('--quick', action='store_true', help='6 photos instead of 16')
    parser.add_argument('--name')
    parser.add_argument('--photos')
    parser.add_argument('--looks')
    parser.add_argument('--modes', help='comma list; default: every mode of MATCH_MODES in desktop.py')
    parser.add_argument('--no-drift', action='store_true')
    parser.add_argument('--budget', type=float, default=0, help='seconds: stop after the photo that passes it, keep the result, exit 3; run again to continue')
    parser.add_argument('--no-precise', action='store_true', help='skip the same-photo checkbox route (half of the run time)')
    parser.add_argument('--render', choices=('program', 'own'), default='program',
                        help="program: imaging.render_color applies the cube (needs a slot); own: the cube the program built is "
                             "applied by this benchmark's trilinear lookup (no window, no render: numbers only)")
    args = parser.parse_args()
    tree = Path(args.worktree).resolve()
    sys.path.insert(0, str(tree))
    import subprocess
    commit = subprocess.run(['git', '-C', str(tree), 'rev-parse', '--short', 'HEAD'], capture_output=True, text=True).stdout.strip()
    dirty = bool(subprocess.run(['git', '-C', str(tree), 'status', '--porcelain', '-uno'], capture_output=True, text=True).stdout.strip())
    name = args.name or f'{tree.name}-{commit}{"-dirty" if dirty else ""}'

    from tone_relay import batch, color, imaging
    from tone_relay.edit_state import EditSettings
    from tone_relay.retouch import Retouch
    assert Path(color.__file__).resolve().is_relative_to(tree), 'tone_relay was not imported from the worktree'
    desktop = (tree / 'tone_relay' / 'desktop.py').read_text(encoding='utf-8')
    block = re.search(r'MATCH_MODES\s*=\s*\[(.*?)\n\]', desktop, re.S)
    modes = re.findall(r"\(\s*'[^']*'\s*,\s*'([a-z_0-9]+)'", block.group(1)) if block else ['scene', 'distribution', 'aligned']
    if args.modes:
        modes = args.modes.split(',')
    defaults = EditSettings()
    tone_knob = knob_range(desktop, '亮度匹配', (0, 100, defaults.tone))
    chroma_knob = knob_range(desktop, '色彩匹配', (0, 100, defaults.chroma))
    strengths = {'default': (defaults.tone / 100, defaults.chroma / 100, defaults.skin / 100),
                 'full': (tone_knob[1] / 100, chroma_knob[1] / 100, 0.)}
    info = dict(worktree=str(tree), commit=commit, dirty=dirty, modes=modes, default_mode=defaults.match_mode,
                defaults=dict(tone=defaults.tone, chroma=defaults.chroma, skin=defaults.skin), render=args.render,
                knobs=dict(tone=tone_knob, chroma=chroma_knob), quick=args.quick)
    print(f'# {name}: modes {modes}, default mode {defaults.match_mode}, defaults tone/chroma/skin '
          f'{defaults.tone}/{defaults.chroma}/{defaults.skin}, slider ranges {tone_knob[:2]} {chroma_knob[:2]}', flush=True)

    photos = args.photos.split(',') if args.photos else (C.SET['quick'] if args.quick else list(C.SET['photos']))
    looks = args.looks.split(',') if args.looks else C.SET['looks']
    cubes = {look: C.look_cube(look) for look in looks}
    images = {}

    def image(key):
        if key not in images:
            images[key] = C.read16(C.ROOT / 'photos' / f'{key}.png')
        return images[key]

    def blank(path, pixels, mode):
        return batch.BatchPhoto(Path(path), pixels, color.Color(), imaging.Optics(), Retouch(), (), None, None,
                                *strengths['default'], match_mode=mode)

    def fit(source, source_path, reference, mode, precise=False):
        """The program's batch match of one photo. -> (Match or None, status text, forced strength, seconds)."""
        photo = blank(source_path, source, mode)
        same = batch.SameSceneBatch(images=(reference,)) if precise else None
        template = batch.BatchReference(reference, mode, photo, *strengths['default'], same_scene=same)
        start = time.perf_counter()
        result = batch.process_batch([photo], template)[0]
        seconds = time.perf_counter() - start
        if result.problems:
            return None, 'refused: ' + '; '.join(result.problems), None, seconds
        status = (result.match_p1 or {}).get('status') if precise else 'ok'
        return result.fit, status, result.strength, seconds

    def render(pixels, match, strength):
        cube = color.build_cube(match, *strength)
        if args.render == 'own':
            return C.to_u16(C.apply_lut(pixels / 65535., np.asarray(cube, np.float32)))
        return np.asarray(imaging.render_color(pixels, cube, use_gpu=False))

    rows = []
    target = HERE / 'results' / f'{name}.json'
    partial = HERE / 'results' / f'{name}.part.json'
    if args.budget and partial.exists():
        rows = json.loads(partial.read_text())['rows']
    finished = {row['photo'] for row in rows}
    started = time.perf_counter()
    pending = [key for key in photos if key not in finished]
    for key in list(pending):
        if args.budget and time.perf_counter() - started > args.budget:
            break
        pending.remove(key)
        meta = C.SET['photos'][key]
        source = image(key)
        path = C.ROOT / 'photos' / f'{key}.png'
        small = np.ascontiguousarray(source[::STEP, ::STEP])
        s_lab = C.lab(small / 65535.).reshape(-1, 3)
        skin = None
        if 'skin_share' in meta:
            import cv2
            alpha = cv2.imread(str(C.ROOT / 'photos' / f'{key}.alpha.png'), cv2.IMREAD_GRAYSCALE)[::STEP, ::STEP] / 255.
            skin = C.skin_mask(small / 65535., alpha).ravel()
        masks = C.regions(s_lab, skin)
        other = image(meta['other'])
        for look in looks:
            table = cubes[look]
            t_lab = C.lab(C.apply_lut(small / 65535., table)).reshape(-1, 3)
            references = {'same': C.to_u16(C.apply_lut(source / 65535., table)),
                          'crop': C.to_u16(C.apply_lut(C.crop_of(source) / 65535., table)),
                          'other': C.to_u16(C.apply_lut(other / 65535., table))}

            def measure(match, strength):
                out = render(small, match, strength) if match is not None else small
                out = out / 65535. if out.dtype == np.uint16 else out
                return C.scores(s_lab, t_lab, C.lab(out).reshape(-1, 3), masks)

            for case in CASES:
                reference = references[case]
                for mode in modes:
                    base = dict(photo=key, group=meta['group'], look=look, case=case, mode=mode)
                    try:
                        match, status, _, seconds = fit(source, path, reference, mode)
                    except Exception as error:      # a crash of the branch is a result, not a reason to stop
                        match, status, seconds = None, f'error: {type(error).__name__}: {error}', 0.
                    if match is None:
                        rows.append(dict(base, strength='-', status=status, seconds=seconds))
                        continue
                    for label, strength in strengths.items():
                        try:
                            rows.append(dict(base, strength=label, status='ok', seconds=seconds,
                                             scores=measure(match, strength)))
                        except Exception as error:
                            rows.append(dict(base, strength=label, status=f'refused: {error}', seconds=seconds))
                    if skin is not None:
                        try:
                            rows.append(dict(base, strength='full+skin100', status='ok', seconds=seconds,
                                             scores=measure(match, (*strengths['full'][:2], 1.))))
                        except Exception as error:
                            rows.append(dict(base, strength='full+skin100', status=f'refused: {error}', seconds=seconds))
                    if (not args.no_drift and mode != 'aligned' and case in ('same', 'other')
                            and (look in DRIFT_LOOKS or 'MBMATCH_SET' in __import__('os').environ)):
                        # applied twice: the first result becomes the original and the same reference is matched again
                        try:
                            strength = strengths['default']
                            first_full = render(source, match, strength)
                            first_small = np.ascontiguousarray(first_full[::STEP, ::STEP])
                            again, status2, _, _ = fit(first_full, path, reference, mode)
                            second = render(first_small, again, strength) if again is not None else first_small
                            a = C.lab(first_small / 65535.).reshape(-1, 3)
                            b = C.lab((second / 65535.) if second.dtype == np.uint16 else second).reshape(-1, 3)
                            twice = C.scores(s_lab, t_lab, b, {'all': masks['all']})['all']
                            rows.append(dict(base, strength='default x2', status=status2 if again is None else 'ok',
                                             drift=float(C.de00(a, b).mean()), scores={'all': twice}, seconds=0.))
                        except Exception as error:
                            rows.append(dict(base, strength='default x2', status=f'refused: {error}', seconds=0.))
                if case in ('same', 'crop') and not args.no_precise:
                    base = dict(photo=key, group=meta['group'], look=look, case=case, mode='precise')
                    try:
                        match, status, forced, seconds = fit(source, path, reference, 'scene', precise=True)
                    except Exception as error:
                        match, status, forced, seconds = None, f'error: {type(error).__name__}: {error}', None, 0.
                    if status == 'identity':
                        rows.append(dict(base, strength='own', status=status, seconds=seconds, scores=measure(None, None)))
                    elif status == 'same-scene-paired':
                        rows.append(dict(base, strength='own', status=status, seconds=seconds,
                                         scores=measure(match, forced or strengths['full'])))
                    else:       # falls back to the ordinary match (measured above)
                        rows.append(dict(base, strength='own', status=str(status), seconds=seconds))
        print(f'  {key} done, {time.perf_counter() - started:.0f} s', file=sys.stderr, flush=True)

    info['seconds_total'] = time.perf_counter() - started
    (HERE / 'results').mkdir(exist_ok=True)
    if pending:
        partial.write_text(json.dumps(dict(info=info, rows=rows)))
        print(f'{len(pending)} photos left: run the same command again', flush=True)
        sys.exit(3)
    partial.unlink(missing_ok=True)
    target.write_text(json.dumps(dict(info=info, rows=rows)))
    import report
    print(report.text(dict(info=info, rows=rows)))
    print(f'\nwritten: {target}   ({info["seconds_total"]:.0f} s)')


if __name__ == '__main__':
    main()
