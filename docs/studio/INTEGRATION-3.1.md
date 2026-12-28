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

Tests: `test_integration31_records.py`, `test_integration31_pixels.py`, `test_integration31_window.py`, two in `test_catalog_backup30.py`.
