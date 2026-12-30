"""Is a plain edit as fast as with an earlier version?

    python speed.py run <tree> <photo...>                              one line of JSON: seconds and processor seconds of each step, peak memory
    python speed.py compare <earlier tree> <tree> <rounds> <photo...>  the two in turn, one process each; medians

Processor seconds say more than the clock while other programs work beside this one."""
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


def run(tree, *photos):
    sys.path.insert(0, str(Path(tree).resolve()))
    from tone_relay.color import Color, build_cube
    from tone_relay.color_gpu import accelerator
    from tone_relay.edit_state import EditSettings
    from tone_relay.exports import Formats, export_photo
    from tone_relay.imaging import LightMask, Optics, load_photo
    from tone_relay.preview import PreviewRenderer
    from tone_relay.retouch import Retouch
    accelerator.set_enabled(False)
    state = EditSettings(Color(exposure=.3, contrast=.2, highlights=-.3, saturation=.1), Optics(clarity=.2, vignette=-.2, masks=(LightMask('radial', (.4, .4), (.6, .6), exposure=.4),)))
    colour = None, .65, .85, .4, state.grade, None
    found = {}

    def timed(name, do, times=1):
        values = []
        for _ in range(times):
            began, busy = time.perf_counter(), time.process_time()
            result = do()
            values.append((time.perf_counter() - began, time.process_time() - busy))
        found[name] = [median(value[i] for value in values) for i in (0, 1)]
        return result
    for photo in photos:
        name = Path(photo).name
        opened = timed(f'{name} open', lambda: load_photo(photo, 1560, keep_wide=True), 2)
        shape = opened.size[::-1]

        def preview():
            renderer = PreviewRenderer()
            return renderer, renderer.render(opened.image, colour, state.optics, Retouch(), (), None, state.film, frame_shape=shape)[-1]
        renderer, mattes = timed(f'{name} preview', preview, 5)
        live = PreviewRenderer(live=True)
        timed(f'{name} drag frame', lambda: live.render(opened.image, colour, state.optics, Retouch(), (), None, state.film, frame_shape=shape, cached_ai=mattes, base=renderer.base), 15)
        native = timed(f'{name} develop full', lambda: load_photo(photo)).image
        timed(f'{name} 100 % view', lambda: PreviewRenderer(scopes=False).render(native, colour, state.optics, Retouch(), (), None, state.film, frame_shape=shape, origin=opened.image), 2)
        del native
        with TemporaryDirectory() as folder:
            timed(f'{name} export', lambda: export_photo(photo, folder, 'x', Formats(tiff=True, jpeg=True), build_cube(None, .65, .85, .4, state.grade), state.optics, Retouch(), (), None, state=state))
    try:
        import resource
        found['peak of memory, MB'] = [resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1 << 20 if sys.platform == 'darwin' else 1024)] * 2
    except ImportError:                 # (Windows)
        pass
    print(json.dumps(found))


def compare(first, second, rounds, *photos):
    held = {first: [], second: []}
    for number in range(int(rounds)):
        for tree in ((first, second), (second, first))[number % 2]:
            answer = subprocess.run([sys.executable, __file__, 'run', tree, *photos], capture_output=True, text=True, check=True)
            held[tree].append(json.loads(answer.stdout.strip().splitlines()[-1]))
    print(f'{"":36} {"seconds":>17} {"":>7} {"processor seconds":>19}')
    for name in held[first][0]:
        (clock, busy), (clock2, busy2) = ([median(one[name][i] for one in held[tree]) for i in (0, 1)] for tree in (first, second))
        print(f'{name:36} {clock:8.3f} {clock2:8.3f} {100 * (clock2 / clock - 1):+6.0f}% {busy:9.3f} {busy2:9.3f} {100 * (busy2 / busy - 1):+6.0f}%' + ('  <- slower' if busy2 > 1.1 * busy else ''), flush=True)


if __name__ == '__main__':
    (run if sys.argv[1] == 'run' else compare)(*sys.argv[2:])
