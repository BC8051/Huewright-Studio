"""A selection to try in a browser, made of free pictures without the window (3.2, orders 4-11).

    python benchmarks/client32/build.py <folder with pictures> <folder to make it in> [photos] [1000 | 1400 | 2000] [outside]

Then: node benchmarks/client32/try.mjs <the page it names> [folder for screen pictures]. The pictures are used one after the other, each a little
otherwise cropped, until there are as many as asked for; "outside": the pictures lie beside the page, not in it."""
from pathlib import Path
import sys
from time import perf_counter

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tone_relay import client_proof                                             # noqa: E402
from tone_relay.client_proof import Entry, Options, Selections, make           # noqa: E402


def main(source, target, count=24, edge=1400, *more):
    files = []
    for path in sorted(Path(source).iterdir()):
        try:
            with Image.open(path) as image:
                if min(image.size) >= 380 and image.mode in ('RGB', 'L'):
                    files.append(path)
        except OSError:
            continue
    target, count, edge = Path(target), int(count), int(edge)
    target.mkdir(parents=True, exist_ok=True)

    def render(photos, folder):
        results = []
        for number, path in photos:
            with Image.open(path) as image:
                image = image.convert('RGB')
                scale = edge / max(image.size)
                image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)
            out = folder / f'{number}.jpg'
            Image.fromarray(np.roll(np.asarray(image), 11 * number, axis=1)).save(out, quality=96)
            results.append(([out], []))
        return results
    entries = [Entry((n, files[n % len(files)]), files[n % len(files)], 0, files[n % len(files)].stem) for n in range(count)]
    begun = perf_counter()
    made = make(entries, Options('春日棚拍 <b>"A & B"</b>', 'zh-Hant', edge, 'outside' not in more), target, Selections(target / 'selections.sqlite3'), render)
    pictures = sum(path.stat().st_size for path in (made.folder / client_proof.PICTURES).iterdir())
    print(f'{made.count} photos of {edge} px in {perf_counter() - begun:.1f} s: pictures {pictures / 1e6:.1f} MB, page {made.bytes / 1e6:.1f} MB', file=sys.stderr)
    print(made.page)


if __name__ == '__main__':
    main(*sys.argv[1:])
