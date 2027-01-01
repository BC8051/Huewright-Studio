# 3.2 in one tree: integration and deep test (integration/3.2, 2026-12-30 and 31)

Ledger `integration_32`. Owner: "現在開始進行整合跟深度測試" (2026-12-31 05:39, Tokyo). No package, no release, no version number, nothing in `main`.

## What is in it

| Merged | At | What |
| --- | --- | --- |
| `fix/3.1.1` | `17626e0` | the fixes, how a photo was taken |
| `feature/3.2-library` | `dd1f30a` | photo management and batches |
| `feature/3.2-output` | `4e7288c` | exports, lens corrections, Photoshop, colours |
| `feature/3.2-portrait` | `e6f34eb` | persons and picture |
| `c873eaa` | | the nine places git does not see (`tests/test_seams32.py`) |
| `qa/records` | `2b8e8d1` | 7 repairs: catalog, `.xmp`, moved photos, card import, client proofs |
| `qa/window` | `efa0fba` | 10 repairs: menus, three languages, the window after Photoshop or a collage |
| `qa/pixels` | `3f05b9e` | 4 repairs: one picture everywhere; tools in `benchmarks/integration32/` |
| `f7adf9b` | | eyes, spots and face form in the file of a photo nobody opened (begun in `0634418`, which is not merged) |
| `4668429` | | eyes on a photo of a few pixels; the test of a file Photoshop is still writing |

The first deep test was paused on 2026-12-31 05:28 (Tokyo); its state is the branch `qa/3.2-state` (records only). What it left open, and what became of it:

| Left open | Outcome |
| --- | --- |
| 1 of 48 random combinations: the file of a photo nobody opened was another one (3.78 of 255) | Cause as written in `0634418`. On two persons with the manual vignetting 7 of 8 random settings differed, up to 62 of 255; with `f7adf9b` 8 of 8 are one file, and 16 new combinations are one picture. Only with something of 3.2 in the edit |
| The window: one photo other from the catalog (22.86 of 255) | the same cause (vignetting, retouching, one person of several, a batch) |
| Previews of old edits r1 23 and 29 "not those of 3.1.1 either" | They are: all 13 previews that differ from 3.1.0 are those of `fix/3.1.1` to the last bit when both run in one boot of one machine (fixes 2-1 and 2-2) |
| 18 records written again are other bytes | All `.cr3` and `.orf`: `frame` 3, and for an edit of before `lens_correction` off with `lens_kept` (room 1, by design). No other record differs |
| Closing while pasted settings are evened out by the faces: 4 waits ran out | Not seen again in 11 runs of `closing.py` (3 of them this case). The machine was shared by three agents then |
| Random use, rounds 4 to 6: `0.0 -> 0`, equal marks | The script of then; the same seeds give no fault now |
| Intel Mac: `test_photoshop32.Watching.test_not_while_it_is_written` | The test held the file open after its last part; the close is one more saving. Test changed, program not |
| Warnings in `eyes.py` on 17 x 31 px and 20000 x 60 px | 3.1.0 as well; the rows without numbers are left out first now |
| `test_eye_view31`, one of two tests fails in turn when the machine is busy | Not looked at again here; the hosts passed it (run 52837905989) |

## Measured (2026-12-31, Linux, 2 cores, both programs in the same boot)

| What | Count | Result |
| --- | --- | --- |
| Edits stored by 3.1.0 (`old_edits.py`, r1 and r2 of `qa/3.2-state`), TIFF, JPEG, thumbnail against 3.1.0 | 108 | 0 differ |
| their settled previews | 108 | 13 differ, each the preview of `fix/3.1.1` |
| RAW files developed, 6 looks, preview size and full size | 15 files, 120 pictures | 112 the same; 8 differ, all OM-3.ORF (its lens is corrected now, on purpose) |
| Random combinations of what 3.2 added (`one_picture.py 16 7`): 100 % view, file, file of a photo nobody opened, three versions at once, side by side | 16 | 16 one picture |
| Random use of the window (`walk.py`), 8 rounds of 300 steps and 12 of 400 | 20 rounds, 7,200 steps | 0 faults |
| Closing during work (`closing.py`), 9 kinds, three answers each | 11 runs | 0 faults |

Four more rounds of `walk.py` were ended by the system for lack of memory while three heavy runs shared 8 GB; they were run again alone and are among the 20.

## Hosts

- Run 52837905989, `adc3568` (the merges, before `f7adf9b` and `4668429`): Ubuntu, Windows and the Intel Mac passed the whole suite. No Apple-silicon host took the job (GitHub ended it after 15 minutes): **not run there**.
- Run 52871438964, `37b850a`: Ubuntu and the Intel Mac passed. Windows failed one test twice (second attempt too): `test_qa32_records.Whose.test_a_place_that_was_given_up_under_another_name_stays_given_up`. The test stored the fingerprints of both frames with the signature of the first, so the second was noted with the number of the first one's file; Windows keeps number and time of creation of a renamed file, so after the exchange that frame counted as the file it was and only one of the two was looked at. Shown on a Windows host with a small run of its own (52909250504, branch `wip/3.2-win-diag`: 3 of 3 not found with the shared signature, 3 of 3 found with each frame's own, the changed test 5 of 5). The program notes each file with its own signature (`moved_photos`); the test is changed, the program is not. Why the same test passed on Windows at `adc3568` is not known.
- The same run on Apple silicon (second attempt; the first found no host): one test failed, `test_stall_watch28.Dog.test_idle_in_the_event_loop_with_nothing_running_is_left_alone`, a test of 2.8 that measures time and was changed twice for this before (`de37c25`, `be9bbae`); nothing of 3.2 is in its way. Not looked into further; the next run tells whether it stays.
- Run 52909855543, `9adc80c` (with the changed test): **all four hosts passed the whole suite** (Ubuntu, Windows, Intel Mac, Apple silicon). The commits after it (`d1987ef`, a test; and the repair of the second round below) are run by the next one.
- `d1987ef` changes the idle test of the watch (Apple silicon, above): cause inferred from the log and a simulation on Linux (a process held from 1.0 s to 1.35 s gives the same outcome in 6 of 300, and in 0 of 150 after), not shown on a Mac.

- Run 52933182798, `9a6f7cb` (the last change of the program): Ubuntu, Windows and the Intel Mac passed. Apple silicon found no host twice; the third attempt failed two tests of `test_eye_view31`: `Grid.test_little_is_asked_for_in_advance_and_leaving_stops_it` (3 jobs, 2 allowed) and `Off.test_the_controls_are_only_where_they_belong` (the picture 581 px high, 584 before). These are the two the first round saw fail in turn on a busy machine, with 3.1.0 too. **Open**: not reproduced on a busy Linux machine (3 runs); the second, if it is the program, moves the picture by 3 px while a job runs. Both name the running jobs now (`5cb5444`).
- The owner's M4 (24 GB, macOS 27.3), `scripts/test_on_mac.sh`, `c0c9061`: 3,422 tests in 32 processes in 37 minutes; none ended without a report; one failure, `test_compare32.Window.test_they_are_what_the_single_view_shows` (the full-size frame at 100 % did not come in 120 s). **Open**: alone it passed 5 of 5 there (2.5 s each), and on Linux; its message holds the window's state now (`b3d72e2`). The RAW files of new cameras were not run (raw.pixls.us did not answer).
- Before that run the script was repaired twice for a real Mac: 256 open files of the Terminal and 13 processes ended a process of the tests with 148 threads (Qt could not make a thread's pipe; inferred from the crash report), `af72656`; and a test that ended its helper by `os.abort()` brought up the system's crash window, `c0c9061`.
- The failure of `test_compare32` on the M4 was the test (`0c5bbf0`): it changed turn and crop without giving them to the canvas as the crop tool does, and when the window did that after `actual_size()` the new crop set the view back to fit. Held back on Linux, the same state; on the M4 5 of 5 failed before and 5 of 5 passed after, with the modules of its part before it.
- A guess for the first of the two tests of the eyes, not shown: its limit counts every job of the window, and 3.2 reads the capture data of a folder (`photo_filter`, 60 photos in that test) and stores fingerprints (`moved_photos`) as jobs of their own.
- Run 52983852220, `f4a5723` (the program of `9a6f7cb` with every change of tests and of that script since): **all four hosts passed the whole suite**; Apple silicon found no host at first and passed in the second attempt. The two tests of the eyes did not fail again: seen once (Apple silicon at `9a6f7cb`), cause not known.

## Second round, two test agents (2026-12-31 afternoon, on `9adc80c`)

| What | Count | Result |
| --- | --- | --- |
| Damaged records, `.xmp`, catalogs, kept files (`damaged.py`, `kept.py`) | 11,100 | nothing of another photo lost, no crash |
| Records of 3.1.0 written again (`round_trips.py 420`) | 1,684 | byte for byte |
| Originals (`originals.py 400`, `full`), kills while saving (`killed.py 24`) | 12 photos, 24 kills | no original written; catalog sound |
| 3.1.0 and 3.0.1 open the whole of 3.2, read only and with one edit (`earlier_versions.py`, `mixed_xmp.py`, `older_all.py`) | 27 rows and files | nothing rewritten by opening; only the edited photo differs afterwards |
| 12 modules of records | 377 tests | passed |
| The window with real pixels (`in_window.py 10 3207`) | 10 | 9 one picture; 1 other file from the catalog, 0.04 of 255: repaired here, see below |
| One picture everywhere, mostly RAW (`one_picture.py 16 3207`) | 16 | 16 one picture |
| Odd photos (`odd_photos.py shapes`) | 38 photos, 3,078 steps | no crash; a warning on 9 x 1 px, see Known |
| Three languages at 1030 x 670 (`looks.py`), 8 window modules | 71 views each, 92 tests | no word of another language seen; texts cut: see Known |
| Speed against 3.1.0 (`speed.py`, 2 rounds, a shared machine of 2 cores) | 9 steps | 5 to 12 % slower on most, within what this machine tells apart |

Repaired after it: the window kept the persons found on the frame of before when the manual vignetting changed, while a photo opened with it and the file of one nobody opened look on the frame with it (origin `5acb05a`, feature/3.2-output). The persons are looked for again when the vignetting of the shown frame has changed (`desktop._shade_changed`); test `test_qa32_window.PersonsAfterTheVignettingChanged`, which fails without it. The same keeping across a change of white balance or noise amounts is as in 3.1.0 and is not changed.

## Third round, with the coloured soft filters (2027-01-01)

藍柔, 橘柔 and 綠柔 (`COLOUR-MIST-3.2.md`) were added after the version of 3.2.0 was set (`2233236`) and before anything was packaged, at the owner's word. Tested again:

| What | Count | Result |
| --- | --- | --- |
| Edits stored by 3.1.0 (`old_edits.py`, r2), both programs in one boot | 36 | TIFF, JPEG, thumbnail 0 differ; the previews and records that differ are those of 2026-12-31 to the last one |
| Records of all effects in both versions of glow, against `de951ef` | 54, 482 pictures | 0 differ |
| `one_picture.py 14 2701`, `in_window.py 8 2702` (the filters are drawn at random now) | 14 and 8, 8 and 6 with a filter | all one picture |
| `walk.py` 9101 to 9104, 300 steps | 4 | 1 fault, see below |
| `round_trips.py 420` with 3.1.0 | 420 settings, 1,684 records of 3.1.0 | nothing lost; byte for byte |
| `damaged.py records`, `files` | 1,600 and 1,600 | nothing of another photo lost, no crash |
| `originals.py 160 27` | 12 photos | content and time unchanged |
| `odd_photos.py shapes` | 38 photos, 3,648 steps | the two warnings on 9 x 1 px as before |
| `closing.py`, all kinds | 16 kinds, three answers | 0 faults |

Found and repaired:

- **The photo moved by 3 px when the text in the bottom row went from Chinese to Latin letters.** Chinese text comes from another font and is 3 px higher; on a machine whose
  processor label is not Chinese nothing else held the row. This is what failed `test_eye_view31.Off.test_the_controls_are_only_where_they_belong` now and then on Apple
  silicon (again at `de951ef`, run 53064365659: 581 for 584, with the jobs the test prints since `5cb5444`). `widgets.RowLabel`; the test fails without it.
- `test_eye_view31.Grid.test_little_is_asked_for_in_advance_and_leaving_stops_it` counted every job of the window; it counts the work of the eyes now. That another job was the third one is likely and not shown.
- **On Windows the watch over a photo in Photoshop could make Photoshop's save fail.** It asked for the file's state with `os.stat`, which opens the file there for some 40 µs, and a file
  somebody has open cannot be replaced: 'access denied'. Seen once, `test_photoshop32.Trip.test_it_is_explained_once` on the Windows host (run 53095202234); the same test had passed in
  the four runs before. Shown on a Windows host (branch `wip/3.2-win-diag`): 476 of 4,000 replacements refused with the same error while another process asked by `os.stat` without a pause, none
  while it asked the folder's list (`FindFirstFileW`), none of 16,000 saves with nobody asking; the protection against viruses was off on that host. The program asks every 1.5 s, so it was rare. That the one
  failure came from this is inferred: nothing else of ours opens the file before it is saved. `photoshop._listed`; `test_nobody_is_kept_from_saving` fails with the former way (1,081 of 1,500) and passes with this.
- The case "parts" of `closing.py` had never met what it waits for: its photos were smaller than the preview. With a larger one: 0 faults.

Seen and left: the method of 追色 chosen in its list is no step of the edit, so undo and redo bring back the one the step has; no picture changes by it, and 3.1.0 does the same (walk 9103).

Hosts of this round:

- 53079798754 (`ced4577`) and 53080338508 (`ac919a6`): ended by the next push.
- 53084686715, `b6ad538`: Ubuntu and Apple silicon failed `test_edit_qa28.Messages.test_every_message_is_translated` only (a text `RowLabel` measured with was not one of the translated ones); the other two were ended by the next push.
- 53095202234, `db4444d`: Ubuntu, the Intel Mac and Apple silicon passed the whole suite. Windows failed the one test above.
- **53120802488, `cf7f2d2`: all four hosts passed the whole suite**, at the first attempt. This is the run to name when 3.2.0 is packaged.
- 53118372483 (`wip/3.2-win-diag`, the program before the repair of the watch): 1,000 repetitions of the Photoshop test on a Windows host gave the same refusal once; with an editor that tries again the file was free
  within 60 ms and nobody held it any more. About a dozen repetitions ended because no photo was opened in time, one of them for want of memory: each repetition makes a new window in the same process, and a closed one leaves about 40 MB there
  (60 repetitions here: 615 to 2,585 MB). One window that changes its folder 160 times stays at 243 MB, so this is a matter of the tests.

## Not tested

A real Photoshop, memory card, phone, trackpad, Lightroom; a physical Mac (M4) and an RTX 3080; the owner's photos; packages. The scene and depth models are not in the source package: a sky and a depth made of the picture stand in for them in `one_picture.py` and `old_edits.py`.

## Known, not changed

- A close while pasted settings are evened out by the faces asks under the title 匯出仍在進行: the words are those of an export.
- A heal stroke on a photo of 9 x 1 px warns now and then ('invalid value encountered in cast', `color.to_u16` from `skin_steps` blemish fill) and the value goes into the file; code of before 3.1.0, not run there.
- Cut texts at 1030 x 670: the edit-state choice in the row under the photo ('Edited or N…', 已編輯與未編輯), 'Filter by Tag', the profile choice 'None (original rendering)' in English, one preset name in the rules window in English, 23 px of sideways scroll on the English edit page with every fold open.
- After a change of white balance or noise amounts the window keeps the persons found before (3.1.0 as well).
- An edit of 3.1.0 with the first retouching method is analysed on the full-size frame in a batch and on the preview's in the window, as in 3.1.0: its files stay what they were.

## Reproduce

    python benchmarks/integration32/old_edits.py write <3.1.0 tree> a.json records.json ; ... write <this tree> b.json records.json ; ... compare a.json b.json
    python benchmarks/integration32/old_edits.py develop <tree> out.json <RAW...>
    python benchmarks/integration32/one_picture.py 16 7 out.json <photo...>
    python benchmarks/integration32/walk.py <seed> 400 <RAW...>
    python benchmarks/integration32/closing.py "<kind>"
    cd tests && python -m unittest test_seams32 test_library_seams32 test_qa32_pixels test_qa32_records test_qa32_window test_all_together32

Rollback: revert the merges; 3.1.0 opens the catalog and the `.xmp` as they are.
