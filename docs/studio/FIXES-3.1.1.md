# 3.1.1: faults of 3.1.0, and how a photo was taken

Owner, 2026-12-30 09:24 and 09:40 (Tokyo): three chat rooms; this is room 1. Orders: project documents `Huewright_待辦指令_3.1.1_錯誤修正_2026-12-30` and
`Huewright_待辦指令_3.2_三個聊天室_2026-12-30`. Branch `fix/3.1.1` from `integration/3.1` @ `5ee92b5` (the program of `v3.1.0`). Not in `main`, no package, the version
number is still 3.1.0. Two agents worked on it (`wip/3.2-fixes`, `wip/3.2-photo-info`); every change was read before it was merged.

## First batch

| no. | what the user saw | what it was | where |
| --- | --- | --- | --- |
| 3-1 | (asked for) how the photo was taken, under the histogram | ISO, focal length, aperture, shutter in four equal cells; camera, lens and exposure bias below | `capture_line.py`, `capture_info.py` |
| 1-1 | the selected photo in the film strip was dyed blue | the icon had no picture for "selected", Qt made one | `widgets.thumbnail_icon` |
| 1-2 | 暫不支援 .ori | the ending was in no list | `imaging.RAW_EXTS`, `FULL_NAME_XMP`, `adobe.is_camera_raw` |
| 1-3 | a photo of fewer than 8 pixels a side could not be exported with the content guard | the working size was raised to 8, the photo was not | `content_guard.region_planes` |
| 1-4 | "-4.00 EV" was cut | the value column was 58 px in every font | `widgets.Knob.value_width` |
| 1-5 | the window stood still when B was pressed with several masks | the overlay was worked out seven times for one press | `desktop._grade_tint` |
| 1-6 | a repair under way vanished when the window was closed | it was ended like a preview, nobody was asked | `closing.py` |

Also: `file_names.py`, names by a rule, for the export in several versions (3-2) and room 2's import from a card (4-7). Nothing uses it yet.

### How a photo was taken (`capture_info.py`)

- One reader for the lines under the histogram, the information of a photo (I) and the metadata of an export. No Qt, no Pillow, no LibRaw; a few small reads: 0.47 ms in the
  middle and 6.4 ms at most for 19 samples with the system's file cache emptied. The old way took 190 ms in the middle and 850 at most (measured for the order), on the interface thread.
- Against ExifTool 13.71 (`benchmarks/capture_info32/compare.py`): 78 files, no value that differs. **The 171 samples in which the gaps had been counted could not be asked:**
  raw.pixls.us does not answer. Of the kinds named there, four CR3 and two RW2 files were at hand; the notes of Nikon, Pentax, Sony, Olympus and Fujifilm were tried on small files of
  ExifTool's and on copies with the EXIF lens taken out.
- Not read: Canon CRW, Kyocera, the X3F of the SD10. No lens name: Pentax DSLRs and Phase One (the file has a number only, and the list of names is not ours to copy).
- An export of a file that was read whole before is the same to the byte. 12 of the 78 files get metadata they lacked; three (two CR3, one S5 Pro RAF) get the file's own values where LibRaw
  had made some up. The picture is the same in all of them.
- ISO above 65535 is shown as it is; an export writes 65535 and the true number beside it, as EXIF 2.3 asks.

### Closing with a repair under way (`closing.py`)

- Three answers: 等完成後關閉, 停止並關閉, 取消. Waiting ends when the result is applied and stored in the catalog and the `.xmp`. One that fails keeps the window open and says so.
- When the system shuts down nothing is asked: edits are stored before the answer to `commitDataRequest`, the repair is given up. This was tried by calling the slot; no computer was shut down.
- On macOS Qt sends that signal for every quit, Cmd+Q too. The first version of this fix took it for a shutdown and gave the repair (and an export) up without a word; found by reading
  Qt's source the same day, before any trial. `quit_reason.py` asks the Apple event for its reason: only a logout, restart or shutdown closes without a question. To be tried on a Mac.
- A test that closes a window while a repair runs must replace `window._ask_repairs`.

### `.ORI` (the single frame beside a high resolution shot)

- `P1.ORI` keeps its settings in `P1.ORI.xmp`, always: `P1.xmp` is the `.ORF`'s in every program. Tried with a CC0 `.ORF` under the other ending; no camera-made `.ORI` was at hand here.

### B with several masks

- 24 million pixels, ten masks, medians of ten on two cores: a new brush mask 241 → 22 ms, B again 69 → 12 ms, undo 74 → 31 ms (`benchmarks/masks32/mask_key.py`). The overlay is the same in every pixel.

### The lines under the histogram and the fonts of the hosts

The first hosted run (52663158061, `12a1c69`) found what Linux had not shown: on macOS the lines were 1 to 3 pixels too low for their letters, and with letters as wide as those of the Windows
host the four values lay over one another. The height now comes from the letters that are drawn; where the four do not fit they get smaller together, down to 9 pixels, then they are cut.

### Tests of the first batch

- Nine new test modules (`tests/test_*32.py`). Those about old behaviour were run on the program of 3.1.0 first and failed there.
- Stored edits: 14 random records, 70 results (record, thumbnail name, preview, drag frame, file) with this tree and with `v3.1.0`: 0 differ. The content guard: 64 planes and four exports, 0 pixels differ.
- Not tried: an `.ORI` made by a camera; DNGLab or Adobe's converter with an `.ORI` (a stand-in was used); a real shutdown of Windows; logging out of macOS, where Qt may not send
  `commitDataRequest` and the question would then come up.

## Second batch

| no. | what the user saw | what it was | where |
| --- | --- | --- | --- |
| 2-1 | with 細節 › AI 降噪 and an AI mask or 柔和風格建議 the file was not what the window had shown | the two looked for the selection on different frames, before and after the noise reduction | `denoise_order.py`, `preview.py` |
| 2-2 | light beams in the window differed from the file (forest, smoke) | the window solves the light on 1024 px, the file on 1600 px | `rays_final.py`, `creative_rays` |
| 2-4 | a RAW of a black-and-white sensor did not open | LibRaw gives one channel, three were expected | `cameras.one_colour`, `raw_develop.py` |
| room 2 | photos of a burst whose names were exchanged got each other's AI RAW noise reduction | the result was kept by path, size and time | `raw_denoise.names`, `thumbnail_cache.py` |
| room 2 | after the first right click on a photo the menu no longer followed the selection (since 3.0.1) | the menu took the submenu of the ratings along when it was deleted | `desktop._photo_context_menu` |

- **2-1.** Window, 100 % view, export and the batch export of a photo never opened are the same in every pixel. An edit of 3.1.0 keeps its file to the bit (`Optics.denoise_order` 1, not
  written); the window now shows that file, so the *window* of such a photo may look a little different from before. A new edit, or one whose noise reduction is changed, has 2.
- **2-2.** The file is not changed. The window shows its own quality first and the file's as soon as it is worked out behind it; any change ends that work. The 100 % view has it from the
  start. With AI noise reduction the window also solved the light on another frame than the file; it no longer does.
- **2-4.** R = G = B in every pixel, in both engines. Made after the DNG standard and tried on files written for the test; no file of a camera was at hand, so the program says 可以嘗試開啟 and
  names no camera. The sixteen RAW samples here, five develops each: 80 pictures, SHA-256 as in 3.1.0.

## The hosts

| run | commit | ubuntu-24.04 | windows-2022 | macos-15-intel | macos-15 |
| --- | --- | --- | --- | --- | --- |
| 52708940566 | e212724 | passed | 2 tests | 1 test | passed |
| 52729052820 | 9c9e4dc | passed | passed | passed | no machine was given; asked for again |

The two on Windows: that host has no fonts, Qt says -1 for the size of its letters, and the values were cut where they should have become smaller. It can be had on
Linux with `FONTCONFIG_FILE` pointing to a configuration without fonts (found by room 2). The one on the Intel Mac: a test read the status line after another note had come.
