# 3.1: the three branches of 2026-12-28 in one, and what their tests found

Owner, 2026-12-28 22:28 (Tokyo): integrate all progress and test it for problems and bugs, three agents; 22:36: "make sure there is no bug", and a
new function, adaptive colour (`ADAPTIVE-COLOUR-3.1.md`). Branch `integration/3.1`. Not in `main`, not packaged, not released; the version number is still that of 3.0.1.

| branch | merged at | what |
| --- | --- | --- |
| `feature/3.1-lens-embedded` | da6513f | lens corrections of Sony, Nikon Z, Panasonic files |
| `feature/portrait-cosplay` | a25a996 | retouching method 2 |
| `feature/relight-v2` | 3669887 | lamps of version 2 (their panel stays closed) |
| `feature/adaptive-colour` | | the look 自適應色彩 |

By hand: `edit_state.py` (features, packing of a record), one import in `imaging.py`, the ledgers, the branch list of `qa-28.yml`. `experiment/ipad-port` is
not in it (its record says it never is), nor are the film frame crop and other branches older than 3.0.0 that were left out on purpose.

## Found by the three testers, and fixed

Severity 1: an edit is lost or a file has another picture; 2: wrong on screen; 3: minor. All but the last two came from a single branch and had passed its own tests.

| # | sev | from | what happened | commit |
| --- | --- | --- | --- | --- |
| 1 | 1 | portrait | settings without a retouch, pasted onto a photo of 3.0.1 with healed spots, had the spots filled with the new steps; the other way round new photos got the old steps | b7962a2 |
| 2 | 1 | lens | today's settings, pasted onto a Sony, Nikon or Panasonic photo of 3.0.1 with a same-scene match, switched its lens correction on; the match was refused and its colours were gone | 8bd49f9 |
| 3 | 2 | portrait | healed spots were drawn with the new steps on screen while there was no analysis of the face; the file had the old ones | f537e6b |
| 4 | 3 | portrait | the thumbnail made in the background likewise | f92d13a |
| 5 | 3 | portrait | a photo of 3.0.1 with healed spots only was searched for faces, and its empty portrait offered to the batch | b2be85e, 3877d16 |
| 6 | 3 | lens | a batch export left `lens_kept` out of the settings in a "DNG with RAW" | e4ff7b7 |
| 7 | 3 | portrait | the note and the button 改用新版人像修飾 did not follow a slider pulled to 0 or up again | 4915c0a |
| 8 | 3 | the merge | the lamps' scene was made with the new retouching steps on an older photo, and made twice | 25f3dcf |
| 9 | 2 | 3.0.1 | the repair of a damaged catalog kept a record with damaged bytes although the daily copy had it whole | 65b6553 |
| 10 | 2 | 3.0.1 | in English and Simplified Chinese the button that fetches the model of AI RAW noise reduction did nothing | 44a4751 |
| 11 | 2 | portrait | a RAW exported in a batch without ever being opened was analysed on another frame than in the window: up to 0.5 % of the pixels off by more than 4 of 255 | ba5b8d7 |

Also: the two small networks use half the memory (510 in place of 1157 MB, the same values; a115c4c). `test_lens_records31.Released` runs only with
`TR_RELEASED` and had been failing since the merge (58bf1a3, the test was out of date).

Tests: `test_integration31_records.py`, `test_integration31_pixels.py`, `test_integration31_window.py`, two in `test_catalog_backup30.py`.

## What was tried

On Linux with 2 cores and 8 GB, on the merged tree, 2026-12-28/29:

- **Stored edits (A).** 1500 random records of 3.0.1 on 6 files, 9000 readings; 600 of 3.0.0; 150 random ones of 3.1 through catalog, `.xmp`, renamed and changed
  files, daily copy; 1650 read and written again by 3.0.1; 3680 readings of malformed values; 200 random sequences of 40 to 50 steps. No crash, no lost setting; the
  faults are in the table. 49 pictures of records with two or three features against 3.0.1: 0 different.
- **Pixels (B).** 49 records, 219 renders against 3.0.1 or the feature's own branch, SHA-256: 0 different. Everything at once on a NEF, an RW2 and a
  JPEG: 100 % view = export (JPEG: see below). 16 odd files. 45 random changes, each state drawn again in a new process: none stale. Missing and damaged models. 20 exports in
  a row: no growth. An S1 II export costs 9.7 CPU seconds in 3.0.1, 10.0 here without the features, 18.5 with all.
- **Window (C).** 120 combinations of work under way and an action, closing during each of 10; random operation with four seeds (three to the end of 300 steps, one stopped by
  the memory limit after 200); 532 checks of controls and notes; a session of 76 steps undone and redone; 100 switches; three languages at 1030 x 670.

- **Final code (`a115c4c`).** The comparison of B repeated: 53 records, 252 renders against 3.0.1 and the feature branches, 0 different.
  Hosted run 52327765716 (`qa-28.yml`, the whole suite): ubuntu-24.04, windows-2022 and macos-15-intel passed. **macos-15 (Apple silicon) has not run**: five
  attempts between 2026-12-28 15:38 and 20:25 UTC, each ended by GitHub after 15 minutes without a host. Each feature branch had passed there on its own; the merged tree, the fixes and the
  adaptive look have not. Before any package: "Re-run failed jobs" of that run.

## Known, not changed

- In 3.0.1 already: with AI noise reduction and an AI subject mask together the preview makes the mask before the noise reduction, the export after it (275 pixels of a 640 px photo by more than 4 of
  255, 7.5 at most). A change would move finished photos. A damaged face or portrait model shows OpenCV's own error text. Creative Rays: "-4.00 EV" is cut by a pixel or two.
- One photo has one `Retouch.method`: a retouch pasted onto a photo whose healed spots stay takes its method along, so the spots may change (owner's decision).
- 3.0.1 drops `lens_kept` when it writes a record of 3.1 again; the picture stays right, the line under 鏡頭校正 loses its reason.
- 改用新版人像修飾 is offered by the settings, also where no face is found and nothing would change; it has no frame, 改用新版打光 has one.
- A lamp added in the first 5 seconds after the start gets 使用 AI 深度 off (the panel is closed).
- Four scenes of lamps are kept, about 65 MB each; going round five photos with new lamps makes each again.

## Not tested

A physical Mac or Windows machine, a GPU, packages; Portrait V2, Lens Blur and AI RAW noise reduction with their models in combination; "DNG with RAW" opened again; files of 60 MP and
more in the window; the owner's own photos.

# Second part: the four branches of 2026-12-29

Owner, 2026-12-29 15:38 (Tokyo): integrate in this chat and test in depth, four agents. Merged into this branch, in this order:

| branch | commit | what |
| --- | --- | --- |
| `feature/3.1-relight-stage2` | `4acc43f` | glow version 2, the rays panel, the way to 多光源 |
| `feature/3.1-portrait-stage2` | `551a3ae` | eye veins, match on parts, mask items |
| `feature/3.1-sidecar` | `c62f0f3` | the settings beside the photo |
| `feature/3.1-culling-a` | `84af13a` | looking at the eyes |

What the merge itself had to decide:

- **Glow of version 2 and the match on parts.** `glow2.fields` works out the colours of the photo itself; with a match on parts the cube it gets is the
  edit *without* the match. It now asks the plan (`RegionPlan.whole`), as the maps of version 1 do: matched hair or clothes glow in their matched colour.
- `render_color`: the maps of version 1 get the parts, those of version 2 are taken out first; a mask that changes detail only (`LightMask.lights` false) does not
  start the light stage.
- `FEATURES`: masks 3, glow 2, match 2, eye_veins 1 together.
- `_marks_changed` writes beside the photo and tells the eye view; `_change_photo` keeps the notes of glow and the turn of the eye view.

Tests of this: `test_integration31_all.py`.
