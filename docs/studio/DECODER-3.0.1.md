# 3.0.1, part 2: Sony Compressed HQ and Nikon HE / HE*

Branch `wip/3.0.1-decoder` from `fix/3.0.1-new-cameras` @ `aa486f9`, with that branch's commits up to `fd40813`
merged in. 2026-12-27. Task brief: section 4 of the 3.0.1 instruction, with its sections 6 and 7 as constraints.

## Answer

3.0.1 can open these files on all three systems without changing any other photo, by design B: RawPy and its LibRaw
0.22.2 stay exactly as they are, and a small separate program built from LibRaw's development version unpacks the
sensor's data of the files 0.22.2 refuses. Design A, the development version in place of 0.22.2, does not meet the
owner's conditions.

| Condition | A: replace LibRaw | B: helper |
| --- | --- | --- |
| fixed commit and hash | yes | yes: `a8f6488f…`, archive SHA-256 `7e01918f…` |
| what is replaced is self-built on every platform | RawPy on Windows and Linux too (not done) | yes: the helper, one script, four hosts. RawPy is not replaced, so Windows keeps the official 0.28.0 package |
| X-Trans patch and its determinism test | patch does not apply; see below | LibRaw 0.22.2 and its patch untouched; the test passes on both Macs |
| cameras that are right keep their pixels | **no**: 0.85 % of an X-T5's full-size pixels differ | yes: 170 of 170 develops are the same bytes |
| and their picture area | **no**: R10, R50, R6 Mark II, R50 V change | yes |

### What A changes (measured, LibRaw's own programs built from both sources, same machine)

129 files of cameras 0.22.2 knows, 42 newer ones; everything a develop takes from LibRaw after `unpack()` compared.

- Known cameras: 124 files open in both. The unpacked data are the same in all 124, and the values in 119. Picture
  area: R10 and R50 6000 x 4000 becomes 6048 x 4020, R6 Mark II 3743 x 2495 becomes 3782 x 2516 (masks, crops and brush
  strokes of old edits would move). Black level: R50 and R6 Mark II by one count. Colours: OM-1 Mark II, G97.
- X-Trans at full size (X-T5, three passes): 0.85 % of the pixels differ, 0.003 % by more than 1/255, at most 3.8/255 (the
  discussion measured 0.88 % and 19.7/255 with its settings). The development version writes the result into a second
  frame, where 0.22.2 writes into the one it reads. That also ends the race our patch is for: one and two threads give the
  same bytes. So A would need no redone patch, but it cannot give today's pixels either.
- Its Nikon decoder has memory errors on damaged files (below). In A they happen inside the editor.

## How B works

```
photo --RawPy/LibRaw 0.22.2--> opens and unpacks: as before, nothing else runs
              |
              refuses it, and raw_container.packing() says 'sony-hq' or 'nikon-he'
              v
      raw_unpack (own process, LibRaw development version): file in on stdin, the sensor's data out on stdout
              v
      the photo's own bytes + the unpacked data behind them, three entries of the sensor directory changed (memory only)
              v
      RawPy/LibRaw 0.22.2 opens that as the uncompressed file the camera could have written
```

- `tone_relay/native/raw_unpack.cpp`: the helper, about 1 MB, one thread, no other library. It decodes only with
  LibRaw's `sony_arw6_load_raw` and `nikon_he_load_raw` and refuses any other packing. It opens no file, cannot write one
  (macOS, Linux), ends after 120 s of processor time (macOS, Linux) and turns a crash into exit code 6 without a dialog.
- `tone_relay/raw_unpack.py`: runs it (one at a time, ended after 120 s) and builds the file in memory.
- `tone_relay/imaging.py`, `_unpacked_raw`: the only hook, reached after `LibRawFileUnsupportedError` or
  `LibRawDataError`. Because the rest of the file is the camera's, black level, white balance, matrix, picture area, lens
  data, exposure and preview come from where they come from in every other file of that camera, part 1 included.
- The picture of such a file is always compared with the camera's JPEG (`cameras.agreement`, limit 0.80), because the
  decoders are unreleased ones. One that shows something else is refused.
- Fallback: helper missing, switched off (`TONERELAY_RAW_UNPACK=0`), failing, too slow or giving another size: part 1's
  message and the camera's JPEG.
- `native_f`: its own LibRaw cannot unpack these files either; the preview is made with FP32 and an export says so.

**Sony's scale.** The packing holds the data at twice the units of the camera's other files, with black at 1024 where
the file's own tag says 512. LibRaw's development version gives them white level 39002, "it would be great to get it via
metadata", which would show them 0.26 stop darker than lossless files. Measured on three pairs of one scene: where the two
camera JPEGs have the same tone, the packed data are 1.95, 1.98 and 1.98 times the lossless ones. They are halved (halves
to the even number) and cut at 16383. A file whose black level is not twice its tag's is refused, not guessed at.

## Build and test

```
python scripts/build_raw_unpack.py --check              # any of the three systems; 0.5 to 2 minutes
python tests/raw_unpack_smoke.py fixtures-packed --files all --damage 60 --report report.json
python -m unittest tests.test_raw_unpack301             # with TR_RAW_PACKED=fixtures-packed for the real photos
```

Compilers: MSVC on Windows (as for the Lens Blur core), clang on macOS, g++ on Linux. The build is reproducible on one
machine (the same SHA-256 twice on Linux). `build_desktop.py` builds the helper for every package and records it in
`BUILD_INFO.json`; `tests/packaged_smoke.py` runs it from the extracted package; `qa-28.yml` builds it; and
`fetch_raw_qa.py` fetches two of its files, so the unit run develops them. `.github/workflows/decoder-301.yml` is a
tests-only workflow for this branch.

## Results

### Files (Linux, two shared processors; the photos are CC0, raw.pixls.us)

| File | Sensor | Open and unpack | Lossless sibling | Helper's memory | Agreement | a, b (sibling) |
| --- | --- | --- | --- | --- | --- | --- |
| A7 V Compressed HQ | 7040 x 4688 | 1.13 s | 0.60 s | 499 MB | 0.998 | 2.95 (2.94) |
| A7 V Compressed | 7040 x 4688 | 1.13 s | 0.60 s | 499 MB | 0.998 | 2.78 (2.94) |
| A7 V Compressed HQ, APS-C | 4640 x 3088 | 0.49 s | 0.28 s | 255 MB | 0.997 | 3.47 (3.45) |
| Z50II HE | 5600 x 3728 | 0.70 s | 0.30 s | 284 MB | 0.977 | 2.76 (2.71) |
| Z5II HE, DX | 4000 x 2672 | 0.39 s | 0.15 s | 179 MB | 0.966 | 6.27 (7.94) |
| Z6III HE, DX | 4000 x 2672 | 0.27 s | none here | 178 MB | 0.987 | 4.36 |
| Z6III HE, 1:1 | 4048 x 4040 | 0.44 s | none here | 238 MB | 0.989 | 3.97 |
| Z8 HE* | 8280 x 5520 | 1.23 s | none here | 557 MB | 0.986 | 4.43 |
| Z9 HE or HE* | 8280 x 5520 | 1.23 s | none here | 558 MB | 0.994 | 4.35 |
| Z f HE or HE* | 6064 x 4040 | 0.66 s | none here | 322 MB | 0.976 | 4.59 |

(HE or HE* as far as the archive says; it does not say it for every file.) Where there is a lossless sibling the
picture has its size, part 1's cut of the A7 V to 7028 x 4688 included.

Agreement is `cameras.agreement` with the camera's JPEG; a, b is the mean distance of Lab a and b to it at 96 x 64. The
developed pictures and 100 % crops beside the lossless files were also looked at: no seams between tiles, no shift, no
false colour that the lossless file does not have.

### Hosts

Run [52061000474](https://github.com/BC8051/Huewright-Studio/actions/runs/52061000474) at `d9fb783`, all four jobs
passed. Seconds of the helper alone, for the 14 MP A7 V file and the two 11 MP Nikon files:

| Host | Compiler, size | Seconds | Memory | Damaged copies: refused, unpacked, crash caught |
| --- | --- | --- | --- | --- |
| ubuntu-24.04 | g++, 1.03 MB | 0.48, 0.27, 0.26 | 179 to 227 MB | 101, 79, 2 |
| windows-2022 | MSVC, 1.02 MB | 0.74, 0.44, 0.44 | 176 to 227 MB | 101, 79, 2 |
| macos-15 (Apple silicon) | clang, 0.73 MB | 0.40, 0.23, 0.27 | 178 to 349 MB | 103, 79, 0 |
| macos-15-intel | clang, 0.81 MB | 0.68, 0.45, 0.41 | 177 to 287 MB | 101, 79, 2 |

Earlier runs: 52057624588 passed on all four; 52059485123 failed: the new check of the exit codes left out code 3, a
division by zero on Windows was not caught yet (both fixed in `d9fb783`), and the Intel Mac's download of a RawPy source
timed out. The Macs run with the RawPy built from source as in the packages, and `tests/test_xtrans_parallel25.py` passes
there (7 tests each).

The sensor data of the three files are the same bytes on all four hosts, in every run, and with the six files on Linux
also with two threads (tried in a prototype; the helper uses one).

### Every other photo

The branch with the helper against `689d57a` without it, SHA-256 of the 16-bit picture, size and white balance:

- previews with the Legacy engine: 36 of 36 samples and 120 of 120 files of cameras 0.22.2 knows are identical; the ten
  packed files are the only ones that open in addition. (Four `.ori` files and an EOS R8 file open in neither tree.)
- full size, Legacy and FP32: 14 of 14 identical (A7 V lossless, Z50II, Z5II and Z5II DX lossless, X-T5, 70D, a7R V).

This was run before part 1's later commits (`f76c907` to `fd40813`) were merged in, and not again after; the hook and
`raw_unpack.py` are the same since. The merged tree ran `test_new_cameras301`, `test_frame_change301`,
`test_camera_window301` and `test_raw_unpack301` on Linux with the photos: 75 tests, 73 passed, 2 skipped. The whole test
suite has not run with the helper on any host yet; `qa-28.yml` does that once this branch is merged.

### Damaged files

- Helper: 60 damaged copies of each file (20 cut short, 40 with 1 to 200 flipped bits) on every host: none ran on, none
  ran longer than 1.8 s, no exit code but the listed ones.
- Editor (`load_photo`, 92 copies): the program went on after each. All 30 cut copies are reported as damaged. Of the 60
  with flipped bits 45 were shown (0 to 2.8 % of the picture visibly off), 15 were refused, and so was the one that crashes
  the decoder.
- Sanitizer build (g++ 13, address and undefined behaviour), 1,350 damaged copies: in `nikonhe.cpp` a division by zero
  (slice height 0, line 2751), a read past a table (line 342) and a `memcmp` with a length from the file (line 1285).
  Nothing was found in `sony_arw6.cpp` (450 copies). No write outside a buffer was seen. These are errors of the development version, unreported so
  far; the owner may want to tell LibRaw. They are why the helper is a separate program.

## Limits

- Cameras: Sony A7 V (all three files in the archive); Nikon Z8, Z9, Z f, Z6III, Z50II, Z5II (one or two files each). The
  Nikon ZR is in the decoder's list, but there is no file of it. Other cameras of these packings stay unsupported.
- All samples are at ISO 64 to 220: no high ISO was tried. None is turned upright; with the orientation tag of two files
  changed by hand (A7 V HQ in APS-C, Z6III HE, 90° each way) the pictures are turned as they should be. The tag is read by the
  same code as in every other file of the camera.
- A file whose data are damaged but of full length, and that the helper refuses, gets part 1's sentence for a whole file in a
  packing this version cannot unpack, not the one for a damaged file.
- Not tested on the owner's M4 or on a physical Windows PC, and not from a finished package.
- "Camera RAW copy as DNG" in the export window checks its result against RawPy's data and refuses these files, as
  before.
- Opening such a file takes about twice as long as a lossless one (table above), again for each develop. The helper needs
  up to about 560 MB while it runs, and the file with the unpacked data (120 MB for a Z8) stays in the editor's memory
  until the develop is done. Only one helper runs at a time.
- `LibRaw` prints "data corrupted at …" on stderr for a Z50II or Z5II file before the helper takes over, as in part 1.
- Seen on the way, not part of this work: an EOS R8 file (`raw.pixls.us`, CR3) ends in `NotImplementedError: thumb type: 4`
  in 3.0.0 and here. And the 'standard' look gives the sky of `Z5II-DX-lossless.NEF` and its HE sibling
  white speckles. LibRaw's develop is smooth there; the steep step is in the curve fitted to the JPEG. 3.0.0 has it on the
  lossless file too, and FP32 does not have it.

## Rollback

`TONERELAY_RAW_UNPACK=0` (or deleting `tone_relay/native/raw_unpack`) gives part 1's behaviour at once. In the source,
reverting the commits of this branch removes it; nothing is stored in edits or in the catalog.
