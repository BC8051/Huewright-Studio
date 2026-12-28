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
