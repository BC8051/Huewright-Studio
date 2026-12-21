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
- `tone_relay/libraw_threads.py`: the one-thread guard for X-Trans steps aside only for a **full-size** develop
  with a LibRaw that carries the marker (`TONERELAY_XTRANS_PARALLEL=0` restores the guard). Windows keeps the PyPI wheel and the guard for now.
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

## Hosted runs

| Run | Commit | Result |
|---|---|---|
| 50813591619 | `35fd249` | both Mac wheel builds stopped at LibRaw's CMake step: RawPy's `setup.py` runs one shell command, and the OpenMP flags contain spaces (fixed: one shell word each) |
| 50815487558 | `939d1cb` | LibRaw built with OpenMP on both Macs; RawPy's own extension did not find `omp.h` (fixed: its folder in `CFLAGS`) |
| 50817388136 | `ef08d27` | **both Mac wheels built and checked** (OpenMP, marker, bundled libomp). Unit tests on the source-built wheel: full-size X-T5 equal on one and on all threads; three findings below |

Timings in run 50817388136 (hosted virtual machines, not the M4):

| Runner | X-T5 LibRaw develop, 1 thread | all threads | Studio full-size develop (2.5.0-dev.1 → this build) |
|---|---|---|---|
| macos-15 (Apple silicon, 3 cores) | 20.5 s | 9.8 s (3 threads) | 22.4 s → 14.4 s |
| macos-15-intel (4 cores) | 34.3 s | 11.3 s (4 threads) | 33.0 s → 11.8 s |
| windows-2022 (official wheel, guard) | 23.2 s | 23.2 s | 26.9 s |

Findings of that run:

1. **The half-size X-Trans develop still races** with the patched LibRaw on several threads (the preview decode
   gave different pixels from run to run; reproduced on Linux: three runs, three results). K1 covered the full-size
   loop only. Half size now stays on one thread with every build (`deterministic(raw, half_size=True)`); it takes a
   fraction of a second. With that, the preview equals the official build's exactly (Linux: `fcdd1943…` both).
2. The 2.4 guard test assumed every LibRaw needs the guard; it now runs with an unmarked LibRaw, and the marked case
   has its own tests.
3. Windows checked the patch out with CRLF line ends, so its SHA-256 did not match the lock; `.gitattributes` keeps
   it byte-exact.

### Run 50822432750 on `fde9805`

- Test jobs: all four passed (505 tests each). With the source-built wheel the unit test's fresh-process check gave
  equal full-size X-T5 pixels on one and on all threads, and three equal half-size runs:

| Runner | X-T5 LibRaw develop, 1 thread → all threads | Studio full-size develop |
|---|---|---|
| macos-15 (Apple silicon, 3 cores) | 18.3 s → 8.7 s | 13.0 s (official wheel in run 50819592743: 23.3 s) |
| macos-15-intel (4 cores) | 23.4 s → 7.8 s | 11.3 s (28.7 s) |
| windows-2022 (official wheel, guard on) | 23.1 s → 23.1 s | 26.9 s |
| ubuntu-24.04 (official wheel, guard on) | 24.4 s → 24.2 s | 26.8 s |

- Packages, checked inside the downloaded package (`packaged_smoke.check_xtrans_threads`): Apple silicon 21.54 s on one
  thread, 8.96 s on three (2.40x), Intel 23.30 s / 10.61 s (2.20x); 3 of 3 parallel runs equal to the serial result
  on both. Both Mac packages passed every other check (workspace exercise, Lens Blur hang sequence: longest stall 0.0 s
  / 0.86 s, LaMa 2.98 s / 5.17 s).
- Windows package: built, but its verification stopped at the LaMa first-use probe (15.35 s against the 15 s limit;
  the same probe gave 14.89 s in run 50819592743 and 13.1–17.7 s before; Windows is unchanged by this work). Only that
  job was re-run: 15.38 s, stopped again. Not re-run a third time: the limit measures a real first-use stall (LaMa's
  session creation keeps the interpreter lock), which has been an open owner decision since 2026-12-20. The
  packaged checks and the workspace exercise before it passed; the steps after it did not run.

Not measured: the M4.

## Not done

- Windows: the official wheel keeps the guard (one thread). Building RawPy there needs its codec stack and MSVC's
  OpenMP; a later step if the Mac result is good.
- Upstream report to LibRaw (the race is in unmodified 0.22.2; the patch is our own code).

## Rollback

`TONERELAY_XTRANS_PARALLEL=0` (one thread again, same pixels), or revert the branch (the lock entry and the Intel
build return to 2.4's).
