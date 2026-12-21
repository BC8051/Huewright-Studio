# 2.5: Fuji X-Trans on every core (option A)

Owner decision, 2026-12-21 21:20 ("那Ａ吧"), after the RAW-open report ([RAW-OPEN-SPEED-2.5.md](RAW-OPEN-SPEED-2.5.md)):
make LibRaw's X-Trans demosaic parallel **and** deterministic by shipping RAW Lab K1's wavefront patch, instead of
switching the default engine.

Branch `feature/xtrans-parallel-2.5`, on top of `feature/raw-open-speed-2.5`. Owner of this task: Claude.

## What was found first

| Package | RawPy build | LibRaw OpenMP | X-Trans demosaic |
|---|---|---|---|
| Mac Apple silicon (2.5.0-dev.1) | PyPI wheel `macosx_11_0_arm64` | **no** (RawPy turns it off on macOS: Apple Clang has no OpenMP) | one core |
| Mac Intel | built from source by `build_intel_rawpy.py` (same setup.py) | no (`'OPENMP': False` in the package log) | one core |
| Windows x64 | PyPI wheel (bundles `vcomp140.dll`) | yes | one core: 2.4's K1 guard (the parallel loop races) |

So on the owner's M4 (ten cores) every Fuji RAW has been demosaiced on one core.

## Change

- `scripts/patches/libraw-0.22.2-xtrans-wavefront.patch`: K1's patch (RAW Lab `experiments/k-native/k1`, unchanged
  logic: tiles in waves `t = 2·i + j`, each wave in parallel, a barrier between waves; equal to the serial loop) plus
  two additions: the schedule is always built (no compiler flag to forget) and the library exports
  `tonerelay_xtrans_wavefront()` (1 with OpenMP, 0 without). Only this patch and its tests were brought over from
  the private RAW Lab repository (owner's go-ahead, 21:20).
- `scripts/build_rawpy_mac.py` (both Mac targets; `build_intel_rawpy.py` now calls it): RawPy 0.28.0 from the
  pinned source, the patch applied to its LibRaw, LLVM OpenMP 19.1.7 built from its pinned release source
  (`libomp.dylib`, bundled by delocate), RawPy's `setup.py` told to use it on macOS. The build is checked before it
  is kept: version, codecs, `OPENMP`, the marker in every bundled LibRaw copy, the bundled `libomp`. Apple silicon
  keeps macOS 13 as its minimum, Intel 14.
- `tone_relay/libraw_threads.py`: the one-thread guard for X-Trans steps aside only when the loaded LibRaw carries
  the marker (`TONERELAY_XTRANS_PARALLEL=0` restores the guard). Windows keeps the PyPI wheel and the guard for now.
- `scripts/build_desktop.py` installs the wheel into both Mac packages; the lock entry is `rawpy_source` (both Mac
  targets; it replaces `rawpy_intel`).
- `tests/packaged_smoke.py`: in each Mac package, X-T5 on one thread and three times on every thread, all equal,
  with timings.

## Evidence so far (Linux, 2 cores; a local build of the same RawPy source with the patch)

| | X-T5 full-size LibRaw develop | RGB16 SHA-256 |
|---|---|---|
| PyPI wheel, one thread (today's result) | 23.9 s | `9d140110d06aa8d4…` |
| patched build, 1 thread | 13.8 s* | `9d140110d06aa8d4…` |
| patched build, 2 threads × 3 | 13.2–14.7 s | `9d140110d06aa8d4…` (all three) |
| unit test, fresh processes: 1 thread / 2 threads | 19.1 s / 11.6 s | equal |

\* that run did not limit the threads (the local build links the system `libgomp`, which the timing script did not
find); the unit test row is the controlled one. Same pixels as the official wheel in every case.

Hosted macOS results: pending (`TASK_STATUS.json` → `xtrans_parallel_25`). Not measured: the M4.

## Not done

- Windows: the official wheel keeps the guard (one thread). Building RawPy there needs its codec stack and MSVC's
  OpenMP; a later step if the Mac result is good.
- Upstream report to LibRaw (the race is in unmodified 0.22.2; the patch is our own code).

## Rollback

`TONERELAY_XTRANS_PARALLEL=0` (one thread again, same pixels), or revert the branch (the lock entry and the Intel
build return to 2.4's).
