# RAW open without Python's lock (Studio 2.5, 2026-12-22)

Reproduces the folder-browsing freeze from the owner's log (`crash-…-72437.log`, M4, RAF on an external SSD:
47 interface stalls of 1–6.3 s, every stack in a worker inside `rawpy/__init__.py:127 imread` → `open_file`).

RawPy 0.28 calls LibRaw's `open_file` without releasing Python's lock on macOS and Linux (only the Windows branch
has `with nogil`). LibRaw opens an X-T5 RAF with about 600 reads and 900 seeks (6.6 MB). On a warm local disk that
is under a millisecond, so hosted runners never showed it; on a cold or external disk it takes 0.25 s and more,
and the interface thread can run no Python meanwhile.

## Tools

- `slowio.c`: `LD_PRELOAD` shim (Linux) that sleeps `SLOWIO_US` µs in every `read`/`fread`/`fseek` on a file whose
  path contains `/slow/`, a stand-in for a slow disk. Python releases its lock around those calls; LibRaw inside
  an unpatched `open_file` does not.
- `stall_bench.py REPO FOLDER [thumbnail|quick|open]`: the main thread ticks every 5 ms in Python (as Qt's
  interface thread must run Python slots) while a worker runs `thumbnail_photo` (as `desktop._start_thumbnails`),
  `quick_preview` or a bare `open_raw` over every `*.RAF` in FOLDER. Prints the longest gap between ticks.

```bash
gcc -O2 -shared -fPIC -o slowio.so benchmarks/raw_open_gil/slowio.c -ldl
mkdir -p /tmp/bench/slow
for i in $(seq 1 150); do ln -sf "$TR_RAW_QA/X-T5.RAF" /tmp/bench/slow/X-T5_$i.RAF; done
SLOWIO_US=300 LD_PRELOAD=$PWD/slowio.so python benchmarks/raw_open_gil/stall_bench.py . /tmp/bench/slow thumbnail
```

`SLOWIO_US=300` makes LibRaw's `open_file` of the fixture take about 0.5 s, the same as a cold read of the
owner's RAF in the cloud workspace (0.23–0.70 s measured without the shim).

## Results (Linux x86-64, 2 vCPU, CPython 3.13, public X-T5 fixture)

`results-linux-2vcpu.json`. Interface stall = longest gap between 5 ms ticks.

| Path | Before (9c81729) | After |
|---|---|---|
| Folder thumbnails, 150 RAF, simulated latency | 493 ms, 150 of 150 over 250 ms | 8 ms, none |
| Bare open, 40 RAF, simulated latency | 500 ms, 40 of 40 | 6 ms (from memory); 7 ms (patched RawPy, by path) |
| Quick look, 40 RAF, simulated latency | 513 ms, 40 of 40 | 12 ms |
| Folder thumbnails, no simulated latency | 8 ms | 8 ms |

Worker seconds under the shim are not disk throughput: the shim charges per call, so one large Python read of the
whole file costs a single delay. Without the shim, opening from memory costs about 6.5 ms per 43 MB file (warm),
used only where the loaded RawPy is not patched (PyPI wheels on Linux/macOS).

Pixels: thumbnails, quick looks and 1560 px previews of five owner RAF, and full Legacy develops of two of them
(private, not in Git), are identical before and after (sha256), by path, from memory and with the patched RawPy;
the public fixtures are covered by `tests/test_raw_open_gil25.py`.
