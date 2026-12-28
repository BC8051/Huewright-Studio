# Lens corrections of Sony, Nikon Z and Panasonic files (3.1)

Branch `feature/3.1-lens-embedded`, based on `fix/3.0.1-new-cameras` @ `0936279`. Owner, 2026-12-28 11:34 (Taipei):
step 1 of the lens plan (the numbers the RAW file itself carries) goes into 3.1; 11:35: two agents write it, three
agents then test everything. No merge into `main`, no package, no release.

## Rules

1. **An edited photo keeps its picture.** Up to 3.0.1 a Sony, Nikon or Panasonic photo was developed without any lens
   correction although its record says `lens_correction: embedded` (that had no effect). Such a record must not start
   to move the picture. A photo without edits gets the correction.
2. **Fujifilm RAF files and every file of another maker keep every pixel** (SHA-256 against tag `v3.0.1`).
3. The camera's own switch is followed: what the photographer switched off in the camera is not applied by the mode
   `embedded`. The mode `always` applies it all the same.
4. A correction is applied only where it was checked against the camera's own JPEG. What does not pass stays out, and
   the document says so.
5. The preview and the export show the same geometry.
6. No claim beyond what was measured. `支援 X-T6` may not be written.

## Shared interface (changes to it go through the main agent)

| name | meaning | owner |
| --- | --- | --- |
| `lens_profile.MODES` | `('embedded', 'always', 'vignetting', 'off')`; `always` = `embedded` without rule 3 | fixed here |
| `lens_profile.read(path, mode)` | RAF as in 2.5; any other file goes to `lens_makers.read` | data |
| `lens_profile.LensTables` | may get new fields with defaults that leave RAF results untouched | data |
| `lens_makers.info(path)` | `LensInfo` for the window's line under the control | data |
| `frame_change.VERSION` | 2: the record was made by a version that uses the numbers of all makers (1: 3.0.1) | records |
| a record without that mark, edited, for a file that is not a RAF | read as `lens_correction: 'off'` (the same pixels as in 3.0.1, and the window says what is true) | records |

## Stored edits and the window

Every record up to 3.0.1 says `lens_correction: embedded`, also for a Sony, Nikon or Panasonic file, where that did
nothing. The number `frame` in a record says by what version it was made: none = 3.0.0 or earlier, 1 = 3.0.1, 2 = a
version that uses the numbers of all makers (`frame_change.VERSION`).

**Reading a record without `frame` 2** (`edit_state.decode_state` with the photo's path, then `frame_change.keep_lens`):

| the photo | its record | read as |
| --- | --- | --- |
| RAF, JPEG, TIFF, HEIF, DNG, CR2, CR3, CRW | any | what it says; the file is not opened |
| another RAW for which `lens_makers.info` has numbers | not edited | what it says: the correction of 3.1 |
| the same | edited, `embedded` or `vignetting` | `off`, with the note `lens_kept` |
| another RAW without numbers | any | what it says (no mode has an effect) |
| a RAW that cannot be read at this moment | edited | `off`; the file is asked again the next time |

- **Edited** is what the badge on a thumbnail says: `copy_settings.modified` finds a setting that differs from a new
  photo's. A crop alone, a white balance alone, a match, a negative count; a rating, a flag or a label do not (they are
  in tables of their own). The settings are looked at first: the file of an unedited photo is not opened.
- A record without any `frame` goes through `carry_over` first (the margin of 3.0.0), one with 1 does not.
- Written again, the record has `frame` 2, `off` and `lens_kept`. `lens_kept` says that nobody chose this `off`.
- The same holds for every way a record is read: the catalog, the records of renamed and of changed files, the `.xmp`
  beside a RAW, its earlier versions. Settings of Adobe's programs alone (a packet without a record of ours) are no
  edits of an earlier version: such a photo gets the correction. Where our record in the `.xmp` is that of an unedited
  photo and another program changed its values, the two together count as edited.
- **A later version that reads numbers this one does not** (`info` said there were none) has the same problem again: it
  needs `frame` 3 and a rule for the files it adds.

**What is stored under a name taken from the develop settings:**

| | depends on the lens mode by | what was done |
| --- | --- | --- |
| a same-scene match | `same_scene.decode_digest` in its evidence | `with_lens` takes the digest along: what held holds, what was refused stays refused |
| the kept thumbnail of an edited photo | `edit_state.look_digest` | the name of a photo with `off` is the one 3.0.1 gave it, the picture is found again; one with a correction has a name of its own, so that a picture without it is never shown for it |
| results of the AI RAW noise reduction | not at all: the network has the frame before the lens step | nothing |
| depth, subject, faces, repairs | the pixels they were made from | nothing: the pixels are the same |
| the frames in memory (`decoded_options`, `FullFrame`, the comparison side) | the whole `RawOptions` | nothing |
| the guard of a match (`content_guard`) | not at all | nothing |

Found on the way, in 3.0.0 and 3.0.1: a same-scene match on a photo whose develop settings are not the plain ones was
refused as "decode-changed" as soon as the program was started again. A stored 0.0 is read as 0, and the digest is taken
from the text of the numbers. A match that holds when it is stored now holds when it is read
(`edit_state.digest_as_read`). A record of 3.0.1 in which it was refused stays as it was: its picture is without it.

**Copying.** With the group 細節與 RAW 顯影 the lens mode goes along as before, with two exceptions
(`copy_settings._keeps_lens`): an `off` with `lens_kept` is not handed on (pasted onto a RAF, or onto a new photo of the
same camera, it would switch a correction off that nobody asked to switch off); and a photo with `lens_kept` on which
something is placed that stays there (a mask, a stroke, a light, a crop) does not take over a plain `embedded`, which
would move the picture under it. A mode chosen for the source (`always`, `vignetting`, `off` by hand) always goes along.

**Back to 3.0.1.** It reads a record with `frame` 2 and keeps all edits in it. `always` is a word it does not know: it
reads `embedded`, or `vignetting` when something is placed on the photo. On the files of the new makers neither has an
effect there. On a RAF with placed things `vignetting` leaves out the distortion.

**The window** (編輯 › 細節 › 鏡頭校正): four entries. The line under them comes from `Photo.lens`, which is read with
the photo on the worker that develops it: the lens and what is corrected, what the camera had switched off and which
entry applies it all the same, that a RAW has no such data that can be read, or that an older edit was kept. Nothing for a JPEG, a TIFF
or a DNG, and nothing with the engines FP32 and Native F, which do not correct the lens. `imaging._develop` does not ask
for the tables of a DNG. A change of the mode moves the picture and not what is placed on it, as before.

Both sides of the trial in the dialog RAW 顯影與底片轉正 have the photo's own mode now: the film base is sampled on the
left side and read from the frame on the right.

Tests: `tests/test_lens_records31.py`, with records written by the released 3.0.1 and 3.0.0
(`tests/fixtures/records-before-31.json`). With `TR_RELEASED=<source tree of 3.0.1>` that version reads what this one
writes, in a process of its own.

Measured with the first commit of the reading half (`51be249`) in a scratch copy, previews of 1200 px, SHA-256 against
the released 3.0.1: a record of 3.0.1 with an exposure of +0.5 or with the mode `vignetting` gives the same pixels on
A7 V, A7R V, Z 50, S1 II, X-T5, R6 III, OM-3, D850 and Q2 (DNG) files; an unedited record gives other ones on the Z 50 and
the S1 II only (both Sony files say that their camera had the distortion switched off). `lens_makers.info` takes .2 to .6 ms
a file (87 ARW, NEF and RW2 files, in the system's cache); reading 99 old edited records with their files took 1.9 ms each the first
time and .5 ms the second.
