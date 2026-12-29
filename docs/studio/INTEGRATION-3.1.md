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

## Found by the four testers, and fixed

Severity: 1 loses data, changes finished photos or crashes; 2 a wrong result; 3 cosmetic. None came from the merge itself.

| # | sev | from | what the user saw | commit |
| --- | --- | --- | --- | --- |
| 1 | 1 | settings files | opening a folder was enough: a photo with a flag of 3.0 only, and Lightroom's stars and label in its `.xmp` became 0 and nothing | 81d841a |
| 2 | 1 | settings files | a photo rated before its file was looked at, or marked on both computers: the marks given elsewhere were gone | 81d841a |
| 3 | 1 | settings files | a label with a control character made the whole `.xmp` unreadable, Lightroom's edits in it included | 59755f6 |
| 4 | 1 | settings files | our settings in a file that cannot be read: opened as unedited without a word, then written over | 780a285 |
| 5 | 1 | settings files | a folder renamed while open: the older `.xmp` came along, later edits stayed out of sight under the old path | 6c8305c |
| 6 | 1 | settings files | rated, then a slider pulled within half a second: the half-way value went into the `.xmp` | 988821d |
| 7 | 2 | settings files | a file saved over by 3.0.1; a rating changed elsewhere with the same size and whole quarters of an hour apart; a photo renamed with and later without its file; one odd file hiding those of its folder | c2f9526, 70407c4, 0aa2b68, 1029c47 |
| 8 | 2 | 3.0.1 | a photo replaced by another picture, then Ctrl+Z: the former picture's settings were stored for the new one | 0bbead2 |
| 9 | 2 | 3.0.1 | Creative Rays: a slider moved while depth or subject were looked for left the preview without them (up to 60 of 255 off) | 8ef1e32 |
| 10 | 2 | portrait 2 | 眼白血絲 on a photo never opened, in a batch: the eyes were looked for on another frame than the window's | cd418d3 |
| 11 | 2 | culling and removal page | Delete in the eye view took away a repair region chosen before, not the photo | 7379b6f |
| 12 | 2 | merge | glow of version 2 did not see the match on parts | d3670d9 |
| 13 | 2 | portrait 2 on a rule of 3.0.1 | noise reduction and an AI mask with 紋理 or 清晰度: window and file differed (up to 25 of 255, 3 % of the pixels by more than 4) | 5ae8ed8 |
| 14 | 2 | settings files | a folder of 2500 photos held the window for .3 s, one changed on another computer for seconds | 849c9e4, 4b3b23e |
| 15 | 3 | culling, lamps, depth | memory that was kept for good: the eyes' pictures (up to 290 MB), scenes of lamps, 220 MB of the depth model | 29a3160, 48a91dc, 91136f0 |
| 16 | 3 | several | the note 改用新版光暈 late after a film look on several photos; the longest key command cut off; an eye store thrown away for a file name that is no UTF-8; two tools with two names each | fa207a2, 13687e8, dc2b34c |
| 17 | 2 | 3.0.1 (2.4) | 創意光束, 頂部光柱 with its presets: small white dots where the beam begins, in the preview and in the file, others in each (up to 200 of 255) | 6ad1900 |
| 18 | 2 | 3.0.1 | the photo moved by 5 px (8 on a Mac) whenever the busy bar in the status row came or went: the bar was higher than the row. Seen on Apple silicon as a test of the eye view that met the moment; 916bfd0 (the row under the eye view measured when it is shown) was a guess at the cause and did not help there | with `test_the_photo_keeps_its_place_while_there_is_work` |

13: the window finds what an AI mask selects before the noise reduction, the file after it (known since the first part, "Known, not changed"). Finished photos keep that. A
mask with 紋理, 清晰度 or 色彩分級 did not exist before 3.1: with one of those the file now finds it where the window does (`render_color`, `mask_grade.added`).

17: the light was gathered along the whole way to a source eleven picture widths away, with the samples of each pixel moved at random; the lamp is a small spot on that way, a few pixels met it by
chance, and the division by the envelope made them full white. New lights (`Light.beam_rule` 2) are gathered up to the lamp only and without the random shift, which makes the three passes
the exact integral, and the light comes up over the length of the lamp. Preview against file, pixels more than 4 of 255 apart: 3.2 % before, .1 % now. The other six modes are the same to the bit.
A light that a photo has already keeps its picture (rule 1, P8 to the bit); 重設創意光束, another 模式 or a new light brings the new rule. Earlier versions read such a light and draw it as before.

## What was tried (second part)

Linux, 2 cores, 8 GB, four testers at once; numbers of the merged tree of 2026-12-29.

- **Stored edits.** By SHA-256: preview, two kinds of drag, region, 100 % view, TIFF, JPEG, on 13 photos (RAF, ARW, NEF, CR3, RW2, DNG, HEIF, JPEG, TIFF). 121 records of 3.0.1, 811 pictures: 0
  different; 99 records of 4653e9e, 663 pictures: 0 different. After the last two fixes the 46 of them with noise reduction or rays again, 285 pictures: 0 different.
  Three thumbnails with a same-scene match differ from 3.0.1, which refused its own match after a restart.
- **Files.** 239 RAW files and 117 odd ones (cut, damaged, empty, 1x1, 30000 px wide, CMYK, palette ...) against 4653e9e: preview, thumbnail and camera JPEG the same, 0 different, no crash.
- **Records.** 400 random ones with every new setting through catalog, daily copy and `.xmp`: 0 differences; 3000 malformed records and 3000 files: nothing reaches the user; 27 forms of other
  programs' files: every foreign value kept or the file left alone; killed six times while writing: 0 damaged files; 2500 photos; two computers, renames and moved folders in 16 random sessions.
- **Window.** 10 sessions of 300 random steps, 25 checks each: no exception, no wrong record; 14 kinds of work under way x 9 actions; 65 keys in 12 modes; three languages in three sizes; the
  data folder of 3.0.1 opened by this tree: 6 edited photos to the bit.
- **Suite here.** 165 modules, all passed, those with RAW samples included (raw.pixls.us was silent all day, so no host had them).
- **Hosts.** Run 52581920874 of 0306e1e: ubuntu-24.04, windows-2022 and macos-15-intel passed everything, the tests with RAW samples included (three of the new cameras' tests need files that the
  hosts do not fetch and are skipped; they ran here); macos-15 (Apple silicon) 2259 tests, one failure: fault 18, repaired after it. The run of the final commit is the one named in
  `release-31.yml`, which makes no draft before all four have passed. Earlier: run 52531056214 of 9ef4aaf (macos-15: the same failure); run 52551779488 of 8bfd67d, one failure on Linux and
  Windows (a test that wrote a new light as an old record). raw.pixls.us was silent from 2026-12-29 on: the hosts took the same files from the branch `qa/raw-samples`.
  `scripts/test_on_mac.sh` runs the same on a Mac of one's own.
- **Speed** (two to three rounds only): no difference beyond the noise for stepping, preview, 100 % view and export; the new glow drags at 41 ms a frame (73 before); a folder of 2500 photos is listed .2 to
  .3 s later than in 3.0.1 (the look for settings files).
- **Memory.** 900 random steps: 1.25 to 1.75 GB in use, no growth after step 300. The 3.5 to 4 GB of the process on Linux are more than half memory its allocator keeps.

## Known, not changed (second part)

- The content guard on a picture of less than 8 pixels a side: the export stops with a message.
- Noise reduction with the content guard of a match, and with AI masks of light alone: the file differs from the window as in 3.0.1.
- A RAW with one channel (monochrome cameras) and `.ORI` do not open, as before. Key B with several masks holds the window for .3 to .7 s, as before.
- Two marks given on two sides: the later one counts; Lightroom's file only shows when it was last written. The one that lost is among the earlier XMP versions, to be had with 另存為 XMP 檔 only.

## Not tested (second part)

Lightroom itself, a physical Mac or Windows machine, a GPU, the owner's own photos, real veins or wigs in the window.
