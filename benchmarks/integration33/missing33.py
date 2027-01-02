"""The models of the new selections missing, at every stage: what the preview, the file and the batch say.

    PYTHONPATH=. python benchmarks/integration33/missing33.py <photo with persons> <store> [<store> ...]

A store is a folder of the model library (`<store>/<family>/<version>/<file>`): with everything, without BiRefNet Lite, without
the scene model, without MobileSAM, with files that are damaged. For each: the selections of a person, a person's part, an
object and a colour as the preview resolves them (what is left out, what is said to be coarser, what is said to be lost) and as
a file does (`require_active`: an error that names the model, never a coarser selection in silence), and the batch's report."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'benchmarks' / 'integration32')]

import numpy as np                                                          # noqa: E402

import one_picture as one                                                   # noqa: E402
from tone_relay import ai_masks, colour_range, model_store, object_select, people_select, scene     # noqa: E402
from tone_relay.batch import process_batch                                  # noqa: E402
from tone_relay.color_gpu import accelerator                                # noqa: E402
from tone_relay.edit_state import EditSettings                              # noqa: E402
from tone_relay.exports import Formats                                      # noqa: E402
from tone_relay.imaging import LightMask, Optics, load_photo                # noqa: E402
from tone_relay.preview import PreviewRenderer                              # noqa: E402


def main(photo, *stores):
    accelerator.set_enabled(False)
    photo = Path(photo).resolve()
    frame = load_photo(photo, 1560).image
    kinds = [people_select.kind_of((.3, .45)), people_select.kind_of((.3, .45), ('hair', 'clothes')), object_select.box_kind((.1, .2), (.5, .9)),
             colour_range.kind_of(colour_range.sample(frame, (.3, .4)), .35), 'subject', 'person', 'sky']
    masks = tuple(LightMask(kind, (.5, .5), (.75, .5), exposure=.8, feather=0.) for kind in kinds)
    former = {}
    for store in stores:
        ai_masks.clear_model_sessions()
        manager = model_store.configure_store(store)
        print(f'\n== {Path(store).name}: scene {scene.model_file() is not None}, fine subject {manager.active("subject").version[:8]}, '
              f'lost {manager.lost(model_store.BIREFNET)}, object {object_select.available()}', flush=True)
        cache = {}
        seen = ai_masks.resolve_ai_mattes(frame, masks, cache, gpu=False)
        for kind in kinds:
            state = 'left out: ' + seen['_failed'][kind] if kind in seen.get('_failed', {}) else 'COARSE' if kind in seen.get('_coarse', ()) else 'fine' if kind in seen else 'NOT THERE'
            lost = ' (said lost)' if kind in seen.get('_lost', ()) else ''
            try:
                file = ai_masks.resolve_ai_mattes(frame, (masks[kinds.index(kind)],), {}, gpu=False, require_active=True)
                wrote = 'written' + (' COARSE' if kind in file.get('_coarse', ()) else '')
                if kind in seen and kind in file and kind in former.get('full', {}) and Path(store).name != 'full':
                    wrote += f', area {float(file[kind].mean()):.3f} (with all models {float(former["full"][kind].mean()):.3f})'
                same = kind in seen and np.array_equal(seen[kind], file[kind])
                wrote += '' if same else ' BUT NOT THE PREVIEW\'S' if kind in seen else ' THOUGH THE PREVIEW LEFT IT OUT'
            except Exception as error:      # noqa: BLE001
                wrote = f'refused: {type(error).__name__} {error}'
            print(f'  {kind[:34]:34} preview: {state}{lost:13} | file: {wrote}', flush=True)
        former[Path(store).name] = {kind: seen[kind] for kind in kinds if kind in seen}
        # the whole way: the settled preview and the batch of a photo nobody opened
        state = EditSettings(optics=Optics(masks=masks[:3]))
        _, _, _, _, mattes = PreviewRenderer(keep_going=True, scopes=False).render(frame, (None, 1., 1., 0., state.grade, None, ()), state.optics, state.portrait, (), None, None,
                                                                                   frame_shape=frame.shape[:2], lens_path=photo, origin=frame)
        print('  preview says:', {name: (sorted(value) if not isinstance(value, dict) else value) for name, value in mattes.items() if name in ('_skipped', '_failed', '_coarse', '_lost')})
        with TemporaryDirectory() as folder:
            result, = process_batch([one.batch_photo(photo, state)], None, destination=folder, suffix='_x', formats=Formats(jpeg=True))
            print('  batch:', 'written' if result.outputs and not result.problems else f'problems {result.problems}', flush=True)


if __name__ == '__main__':
    main(*sys.argv[1:])
