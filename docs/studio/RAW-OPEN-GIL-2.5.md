# 2.5: opening a RAW without holding Python's lock (folder-browsing freeze)

Branch `fix/2.5-raw-open-gil` from `feature/xtrans-parallel-2.5` @ `9c81729` (it needs that branch's macOS RawPy
source build). Owner: Claude, 2026-12-22. Ledger: `TASK_STATUS.json` → `raw_open_gil_25`.

## Report and evidence

Owner, 2026-12-22 00:07 (MacBook Pro M4, 2.5.0-dev.1 package with the stall recorder of `raw-open-speed-2.5`,
RAF on a Thunderbolt 4 external SSD): the application froze again and again. The session log
(`~/Library/Logs/ToneRelay/crash-…-72437.log`, private, kept out of Git) has

- 47 interface stalls, 102.6 s in total, the longest 6.3 s; 37 of them while folder thumbnails were read
  (`_start_thumbnails.read`, folders of 131-184 photos), the rest while a photo was opened
  (`_load_source.read`, `_warm_full.work`, `_show_quick_look.read`);
- 14 thread dumps (stalls over 2 s). The interface thread sat in Qt's event loop (`desktop.py:5900 main`) in 13 of
  them. The busy worker was inside `rawpy/__init__.py:127 imread` in 15: from `thumbnail_photo` (12),
  `_read_studio_raw` (2) and `quick_preview` (1).

## Cause

`rawpy/__init__.py:127` is `d.open_file(path)`. In RawPy 0.28.0's `_rawpy.pyx`, `open_file` wraps LibRaw's
`open_file` in `with nogil` in its Windows branch only; on macOS and Linux it keeps Python's lock for the whole call.
`open_buffer`, `unpack`, `unpack_thumb` and `dcraw_process` all release it.

LibRaw reads an X-T5 RAF in 601 reads and 933 seeks (6.6 MB) while it opens it (strace, Linux). Warm, that is under
a millisecond, which is why hosted runners and the test machine never froze. Cold, in this workspace, it took
0.23-0.70 s per file; on the owner's external disk, longer. The interface thread needs the lock for every Python
slot, so the window stopped once per photo.

## Change (identical pixels)

1. `imaging.raf_preview_jpeg`: RAF thumbnails and quick looks take the camera JPEG from the RAF header
   (offset and length at 0x54/0x58, magic checked, bounds checked, JPEG start checked). The bytes are LibRaw's
   `extract_thumb` result for these files (checked on the public X-T5 fixture and five owner RAF). Anything
   unusable falls back to LibRaw as before.
2. `imaging.open_raw`: when the loaded RawPy does not release the lock in `open_file`
   (`imaging.open_file_releases_gil()`), the file is read into memory (Python releases the lock for the read) and
   LibRaw parses that copy through `open_buffer` (lock released). The bytes stay referenced by the returned object
   (`_HeldRaw`) for as long as it lives, because RawPy drops its own reference after `unpack()` while LibRaw can still
   read the buffer (for example `extract_thumb` after a develop). Windows (already releasing) and the patched macOS
   build open by path as before. `TONERELAY_RAW_OPEN=path|buffer` forces either.
3. macOS RawPy build (`scripts/build_rawpy_mac.py`): `scripts/patches/rawpy-0.28.0-open-file-nogil.patch` adds
   `with nogil` around LibRaw's `open_file` in the non-Windows branch and marks the module
   (`rawpy._rawpy.TONERELAY_OPEN_FILE_NOGIL`). Locked by SHA-256 in `runtime-lock.json`
   (`<Mac target>.rawpy_source.open_patch`); the wheel check refuses a build without the mark; the patch ships in
   `RawPy_Licenses/` and is listed in `LICENSES.md`.
4. `tests/packaged_smoke.py` `check_raw_open`: in the macOS packages the mark must be present; on macOS and Windows
   `open_file_releases_gil()` must be true. `beta-24.yml` prints the mark next to the LibRaw diagnostics.

## Evidence (Linux x86-64, 2 vCPU, CPython 3.13)

Benchmark: `benchmarks/raw_open_gil/` (LD_PRELOAD latency shim + interface-tick probe; results JSON and README).
With 300 µs per `fread`/`fseek` LibRaw's `open_file` of the X-T5 fixture takes about 0.5 s, like the cold reads above.

| Path | Before (9c81729) | After |
|---|---|---|
| Folder thumbnails, 150 RAF | longest interface stall 493 ms; 150 of 150 over 250 ms | 8 ms; none |
| Bare `open_raw`, 40 RAF | 500 ms; 40 of 40 | 6 ms (from memory); 7 ms (patched RawPy built here, by path) |
| Quick look, 40 RAF | 513 ms; 40 of 40 | 12 ms |
| PyPI RawPy forced to open by path | — | 537 ms (the mechanism, for contrast) |

Pixels: thumbnails, quick looks and 1560 px previews of five owner RAF and full Legacy develops of two are
bit-identical before/after, by path, from memory and with the patched RawPy (sha256; private files, hashes in
the working notes). Public fixtures: `tests/test_raw_open_gil25.py`.

The patched RawPy (this patch only) was built from the locked 0.28.0 source on Linux and passes
`tests.test_raw_open_gil25`; the macOS build applies the same patch in CI.

Cost: where RawPy is not patched (PyPI wheels on Linux; macOS only if the source build were missing), opening from
memory reads the whole file (about 6.5 ms per 43 MB warm) and holds it while the RAW object lives.

## Hosted run 50950863280 (e688724)

- Unit tests passed on ubuntu-24.04, macos-15, macos-15-intel and windows-2022.
- Both macOS RawPy wheels were built with the patch and checked for the mark; the macOS runners report
  `open_file without the GIL True`.
- Packages: Mac_AppleSilicon and Mac_Intel verified (`RAW open: LibRaw parses files without holding the GIL (patched
  RawPy)`, upgrade and rollback passed). Windows_x64: the RAW open check passed (upstream RawPy); verification then
  stopped at the pre-existing LaMa first-use probe (15.7 s > 15 s), as in runs 50822432750 and 50819592743.

## Not verified

- The owner's M4 with the external SSD (the decisive check: browse a folder of 130+ RAF; the session log should
  have no stall records).
- Windows is unchanged in behaviour (upstream already released the lock); its other stalls (LaMa first use) remain.
- The main-thread `_fit_header` frame in one dump and the "first preview about 1 s" stall are separate, still open.

## Rollback

`TONERELAY_RAW_OPEN=path` restores opening by path; reverting the branch restores the RawPy build without the
second patch (the X-Trans patch is unaffected).
