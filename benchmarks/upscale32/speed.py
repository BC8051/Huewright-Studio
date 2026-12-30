"""How long the models take on this machine's processor, how much memory they need, and how much they calculate.

    python speed.py <folder with the ONNX files> [tile]

Each model runs in a process of its own (its memory is its own then), the way the program runs its models: onnxruntime on the processor, on
tiles. The time is that of the two processors' work, halved: what another program does at the same moment is not in it. `convert.py` counts the
multiplications, for the estimates of other machines."""
import json
from pathlib import Path
import resource
import subprocess
import sys
from time import perf_counter, process_time

import numpy as np

RUNS = 3


def one(path, tile):
    import onnxruntime as ort
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.add_session_config_entry('session.intra_op.allow_spinning', '0')      # (waiting is no work)
    began = perf_counter()
    session = ort.InferenceSession(path, options, providers=['CPUExecutionProvider'])
    opened = perf_counter() - began
    fixed = session.get_inputs()[0].shape[2]
    tile = fixed if isinstance(fixed, int) else tile
    sample = np.random.default_rng(1).random((1, 3, tile, tile), np.float32)
    times = []
    for _ in range(RUNS):
        began = process_time()
        made = session.run(None, {'input': sample})[0]
        times.append((process_time() - began) / 2)
    print(json.dumps({'tile': tile, 'scale': made.shape[2] // tile, 'open': opened, 'seconds': sorted(times)[RUNS // 2],
                      'memory': (resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before) / 1024}))


def main(folder, tile=256):
    print(f'{"model":46s} {"tile":>5s} {"open s":>7s} {"tile s":>7s} {"s per Mpx in":>13s} {"s per Mpx out":>14s} {"memory MB":>10s}')
    for path in sorted(Path(folder).glob('*.onnx')):
        done = subprocess.run([sys.executable, __file__, '--one', str(path), str(tile)], capture_output=True, text=True)
        if done.returncode:
            print(f'{path.stem:46s} {done.stderr.strip().splitlines()[-1][:120] if done.stderr.strip() else done.returncode}')
            continue
        found = json.loads(done.stdout.strip().splitlines()[-1])
        inside = found['tile'] ** 2 / 1e6
        print(f'{path.stem:46s} {found["tile"]:5d} {found["open"]:7.2f} {found["seconds"]:7.2f} {found["seconds"] / inside:13.1f} '
              f'{found["seconds"] / inside / found["scale"] ** 2:14.1f} {found["memory"]:10.0f}', flush=True)


if __name__ == '__main__':
    if sys.argv[1] == '--one':
        one(sys.argv[2], int(sys.argv[3]))
    else:
        main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 256)
