## 3.3 in one tree: features, integration, deep test — integration/3.3 (2027-01-02, Claude, with sub-agents until 18:14)

- Six feature branches, one of repairs after the first run on the hosts and two of deep tests are merged; conflicts only in `desktop.py`, `edit_state.py` and `ui_strings.json`.
- Found by the deep tests and repaired, the ones that matter: a preview cancelled while a person is cut out left the coarser outline for the photo, so screen and file differed; 隱藏全部效果 reached the stored thumbnail, 另存 PNG and 存成範本; Delete asked to delete the photo while a mask or a mask tool was in hand; a damaged mask kind made the whole photo unread.
- Not finished and open points: `integration_33` in `TASK_STATUS.json`.

## 3.2.0: tutorials and pictures in the README, then the draft — integration/3.2 (2027-01-01, Claude)

- README in three languages: 21 sections, 55 pictures of 3.2.0 made by the program itself (`benchmarks/screens32`), the list of known limits brought up to date. Only documents, a tool and the workflow were changed; the program and its tests are those of run 53120802488 (`cf7f2d2`).
- Draft from `release/3.2.0` at the owner's word of 21:46 (Taipei); he publishes.

## 藍柔, 橘柔, 綠柔: three coloured soft filters — integration/3.2 (2027-01-01, Claude, with two agents at the owner's wish)

- Ledger `colour_mist_32`, account in `docs/studio/COLOUR-MIST-3.2.md`. Three more kinds of 光學擴散 that imitate blue, orange and green soft filters, fitted to the maker's public pictures with and without them, and a coloured ring around the sun. Off unless chosen; photos edited before keep every pixel.
- The whole deep test again (INTEGRATION-3.2.md, third round). It explained an intermittent failure on Apple silicon: the photo moved by 3 px when the bottom row's text went from Chinese to Latin; repaired.
- 3.2.0 is held at the owner's word: no package, no draft, no tag.
## 3.2 in one tree: integration and deep test — integration/3.2 (2026-12-31, Claude)

- Ledger `integration_32`, account in `docs/studio/INTEGRATION-3.2.md`. The paused first round (`qa/3.2-state`) taken up: its three branches of repairs merged, its unfinished repair finished with a test (`f7adf9b`), everything it left open looked into.
- 108 edits of 3.1.0: files and thumbnails to the last bit; 13 previews are those of 3.1.1. 120 developed pictures: only OM-3.ORF differs, on purpose. 16 random combinations of 3.2 one picture; 7,200 random steps in the window and 11 closings without a fault.
- Hosts at `adc3568`: Ubuntu, Windows, Intel Mac passed; Apple silicon not run. No package, no release, not in `main`.
## 3.2, room 2: photo management and batches — feature/3.2-library (2026-12-30, Claude, with two agents at the owner's wish)

- Ledger `library_32`. Batch one: the edits of a burst come back after a rename, virtual copies, pasted settings evened out by the faces, filter and order by how photos were taken.
- A photo edited before keeps its record; 3.1.0 and 3.0.1 open the catalog and leave the new tables alone (tried with their own code).
- Batch two: the list of the edit steps and named snapshots, two photos side by side, import from a memory card (nothing on the card is changed, every copy is read back and compared).
- Batch three: albums, rules for photos opened for the first time, similar photos as groups with a mark for eyes that may be shut (off by default), a page the client chooses photos on without a network.
- 14 stored edits (70 readings and pictures) are those of 3.1.0. The whole suite here: only the two tests of `test_half_size_xtrans25` that fail on this machine with 3.1.0 as well.
- To be tried by the owner: evening out by faces and the mark for shut eyes with his own photos, a real card, a real phone. Not in `integration/3.1`, not in `main`, no package.
## 3.2 output: versions, sheets, Photoshop, colour spaces, lenses, Fujifilm settings — feature/3.2-output (2026-12-30, Claude, with two agents at the owner's wish)

- Ledger `output_32`, account in `docs/studio/OUTPUT-3.2.md`. Several versions of a photo in one export, borders, collages, before and after; to Photoshop and back; Display P3 and Adobe RGB; the lens numbers of Olympus and Canon, `.lcp` files, Lensfun and sliders for any lens; colours for new cameras from a data file (none is published); what a Fujifilm camera was set to, and the colours of the camera's JPEG on request.
- Everything new is off until it is chosen; photos edited before keep every pixel. Reports only: wide gamut, larger pictures with a model. Every test passed on Ubuntu, Windows and the Intel Mac (run 52753090319). Not merged, no package, no release.
## 3.2, room 3: persons and picture — feature/3.2-portrait (2026-12-30, Claude, with two agents at the owner's wish)

- Ledger `portrait_32`. First batch: one person of a group photo can be retouched alone (skin, eyes, teeth, make-up, face shape, Portrait V2, match on parts); a pinch on a touchpad zooms and a slide moves the photo; why preview and export of a match on parts differ is known, nothing to repair without moving finished photos.
- More form in a face (a slider under AI 局部壓暗) is in the program since the owner saw the samples; closed eyes are set aside (no photos to test with). The window has a match on parts as the file does, a moment after the preview.
- Second batch: the colours of a character as a template of about 3 KB (hair, skin, clothes; numbers only) for another photo or a whole batch; another sky from a photo of the owner's, with the old light taken out of the edges.
- Third batch: eye shadow, liner, lashes and the colour of the iris, for one eye or one person too; petals, snow, sparks and rain by near and far, all drawn by the program; gaps in another sky by a click; a painted face keeps its skin when a template is laid on.
- Photos edited before keep every pixel. Not merged, no package, no release.

## 3.1.1: faults of 3.1.0, and the numbers of the photo under the histogram — fix/3.1.1 (2026-12-30, Claude, with two agents at the owner's wish)

- Ledger `fixes_311`, account in `docs/studio/FIXES-3.1.1.md`. First batch: ISO, focal length, aperture, shutter, camera and lens under the histogram, read for CR3 too; closing asks about a repair under way; `.ORI` opens; the selected thumbnail keeps its colours; B with several masks takes 22 ms in place of 241; "-4.00 EV" is whole; photos below 8 pixels are exported.
- Photos edited before keep every pixel. Not merged, no package, no release.

## 3.1, all of it in one tree — integration/3.1 (2026-12-29, Claude, with four test agents at the owner's wish)

- Ledger `integration_31_all`. Light part 2, portrait part 2, the settings beside the photo and looking at the eyes are merged; more than twenty faults found and fixed, six of them could lose ratings or edits (all in the settings files, none from the merge).
- 220 stored edits (1474 pictures) and 239 RAW files: no picture changed. Linux, Windows and Intel Mac: every test that ran passed. Apple silicon: not run. RAW samples: tested here only.
- Not in `main`, no package, no release.

## Relighting version 2, stage two — feature/3.1-relight-stage2 (2026-12-29, Claude, with two agents at the owner's wish)

- Ledger `relight_v2_stage2`. Coloured lamps glow in their own colour, halation is a ring in the dark and no longer tints white rooms (`docs/studio/GLOW-V2.md`).
- Creative Rays: three more sliders, those without effect are hidden, small distant subjects are kept, 吸附到最近的亮處. The way to 多光源 is open again (owner).
- Photos edited before keep every pixel until 改用新版光暈 or 保護小主體 is pressed. Not merged, no package, no release.

## 3.1: the settings of a photo are in a file beside it — feature/3.1-sidecar (2026-12-29, Claude)

- Ledger `sidecar_31`. Every edit, rating, flag and label goes into an `.xmp` beside the photo on its own, and that file counts when the folder is opened, also on another computer (`docs/studio/SIDECAR-3.1.md`).
- What Lightroom has put into such a file stays. No photo edited before changes; it gets its file when its folder is opened.
- Found on the way and fixed: settings in a file ExifTool had rewritten were not found; the settings of `A.RAF` were taken for `A.NEF`; a full disk left half-written files behind.
- Not tried with Lightroom itself. Not in `main`, no package, no release.

## 3.1 culling, part A: look at the eyes — feature/3.1-culling-a (2026-12-29, Claude, with two agents at the owner's wish)

- Ledger `culling_a_31`. The grid can show the eye of every photo at 100 % of the camera's JPEG; one key goes to the eye in the single view and stays there from photo to photo, before the RAW is developed; the user can say where the eye is.
- Nothing judges the focus, marks or sorts; no edit, no file is touched; with the modes off nothing is searched.
- 165 photos looked at for the first time with everything fixed: 114 right, 6 wrong, 1 face only, 11 missed, 33 without an eye to find.
- Not in `integration/3.1`, not in `main`, no package.

## 3.1 integration and adaptive colour — integration/3.1 (2026-12-29, Claude, with three test agents at the owner's wish)

- The lens corrections, the first part of the portrait work and version 2 of the lamps are in one branch; eleven faults found and fixed, two of them changed photos edited before (`docs/studio/INTEGRATION-3.1.md`).
- New RAW look 自適應色彩 with a strength: tone and colour chosen for the one photo; to be chosen, no default and no stored photo changes (`docs/studio/ADAPTIVE-COLOUR-3.1.md`).
- Not in `main`, no package, no release.

## 3.1: the lens is corrected in Sony, Nikon Z and Panasonic files — feature/3.1-lens-embedded (2026-12-28, Claude, with agents at the owner's wish)

- Ledger `lens_embedded_31`. The numbers the camera wrote for the lens, also for one of another maker, straighten the picture as the camera's JPEG has it.
- A photo that was edited with 3.0.1 or earlier keeps its picture; the window says so. Fujifilm, Canon and all other files are developed as before, byte for byte.
- Not released, not in `main`; the version number is still that of 3.0.1.

## 3.3 portrait, part 1 — feature/portrait-cosplay (2026-12-28, Claude, with two agents at the owner's wish)

- Ledger `portrait_cosplay`. Stray hair no longer takes walls, trees or props for hair (background changed on 90 unseen photos: 403,477 px -> 4,984 px) and is the same on preview and export; healed spots are the same on both; red-eye, dodge and burn, small faces corrected.
- Photos retouched before keep every pixel until 改用新版人像修飾 is pressed: 450 renders, 0 differ from v3.0.1.
- Not met: 7 of 144 photos still have a wrong stray-hair mark. The owner's own wig photos have not been seen.

## Relighting version 2, stage one — feature/relight-v2 (2026-12-28, Claude, with two agents at the owner's wish)

- Ledger `relight_v2`. The lamps of 多光源 cast shadows, may darken the photo's own light and follow the surface; photos edited before keep every pixel (223 records, 838 pictures against 3.0.1, 0 different).
- The panel is built but its entry stays closed, as 2.3.2 left it, until the owner says otherwise. Stage two waits for his look at the pictures.

## 3.0.1: cameras newer than the decoder — fix/3.0.1-new-cameras (2026-12-27, Claude, with two agents at the owner's wish)

- Ledger `new_cameras_301`. 3.0.0 showed the X-E5, GFX100RF, Z50 II, Z5 II, OM-3 and others in wrong colours without a word, the R6 Mark III and V1 in magenta, the A7 V and A1 II with a black margin, and called Sony Compressed HQ and Nikon HE files damaged.
- Colours, black level and picture area of these cameras are in a data file; a camera nobody knows gets the mean of its maker and a note; edits of 3.0.0 move with the frame.
- Sony Compressed HQ and Nikon HE / HE* are unpacked by a helper program; the decoder of every other photo is unchanged.
- Found on the way and fixed: RW2 files of the S1, S1R, S5, G9 and others were refused as cut short; Canon CR3 files with HDR PQ on did not open.
- White dots in an even sky (Legacy, 'standard') are gone, in the photos that had them only (owner 16:01).
- Published by the owner on 2026-12-27 21:44 (v3.0.1 @ 2335b7a); the home page is that of 3.0.1 (main 178992c).

## 2.8.0: the Windows build closed in a file dialog — release/2.8.0 (2026-12-25, Claude)

- Owner's log of 00:08: ledger `windows_dialog_crash_28`. faulthandler answered 910 handled COM exceptions of the native file dialog, walking all Python threads from foreign threads. On Windows it now writes the excepting thread alone; all threads are written for an unhandled exception, with the lock held.
- The cause is the likely one, not a proven one; the two tests that need Windows have not run.

## 2.8.0: masks as in Lightroom, live scopes, export of the selection — release/2.8.0 (2026-12-24 night, Claude)

- Owner's five requests of 23:03 to 23:11 after editing a set with the build: ledger `lightroom_parity_28`.
- A gradient is seen while it is drawn and its handles are moved on the photo; a mask takes components (brush, gradient, AI selection) that are added, subtracted or intersected; there is a mask brush.
- 匯出… exports the selected photos; the scopes follow a drag; 暈影 is 暗角.
- Pushed without `[release-28]`: no package run. The release is on hold until the owner has tried these.

## 2.8.0: the beach ball after a while in the background — release/2.8.0 (2026-12-24, Claude)

- Owner's hang report of 20:34: ledger `stall_watch_hang_28`. The stall watch's faulthandler watchdog deadlocked the interface thread; it is replaced by `ui_watch.Watchdog`, and the background is no stall.
- Found by a sweep on the way and left for a decision: the same ledger entry, `also_found`.

## Release 2.8.0, Build 20810 — release/2.8.0 (2026-12-24, Claude)

- Owner's requests of 19:07 to 19:28 and what was done: ledger `release_28`. Draft only until he says to publish.
- Delete (also: remove from the list, or a filter taking the photo away) went back to the first photo; it goes to the next one, else the one before (`MainWindow._neighbour_row`).
- Untranslated interface text in English and Simplified Chinese; release notes, tutorial, quick start and screenshots of 2.8 in three languages.
- Not in this release: the film-frame crop and auto level of `feature/film-frame-crop-2.8`.

## 2.8 fixes of 2026-12-24 — integrate/2.8-fixes (Claude, with four agents at the owner's wish)

- Owner's decisions and requests of the afternoon: ledger `fixes_28_request`. Five branches from `7783d1e`, merged here.
- One-pass X-Trans develop is the default; JPEG 99 and 100 use scaled standard tables (`onepass_jpeg100_28`).
- AI RAW denoise on screen: the 原圖 side had the step too, so the comparison showed nothing (`raw_denoise_preview_28`).
- Guided Upright lines can be moved and removed singly (`guided_lines_28`); the Distortion slider follows the drag (`live_distortion_28`).
- Background thumbnails for edited photos never shown (`background_thumbs_28`); edited / not edited filter (`edit_filter_28`); the histogram is of the picture as shown (`histogram_shown_28`); a note while both denoisers are on (`denoise_both_note_28`).
- Coloured dots, lateral chromatic aberration, the looks: see `colour_dots_28`, `lateral_ca_28`, `look_tone_28`.
- Whole suite, hosted run: see `fixes_28_integration`.
- The hosted unit run is four processes now (`unit_run_in_parts_28`): the Ubuntu runner was shut down in run 51541762529.

## Version 2.8.0-dev.1, Build 20790 — chore/version-2.8.0-dev.1 (2026-12-24, Claude)

- Owner: the version becomes 2.8 (after 2.5.0-dev.2 had been set the same day). Ledger `version_2_8_0_dev_1`.
- Changed: `tone_relay/__init__.py` and the version the five package checks expect. Names of branches, records and documents written under 2.5 stay.
- Both denoise features stay (owner). Not run: the whole suite at this commit, the hosted package checks.

## 2.5 the AI denoise gives detail back — feature/denoise-detail-2.5 (2026-12-24, Claude)

- Owner: the AI denoise (FFDNet) smears; keep it, with more detail. Ledger `denoise_detail_25` (with the measurements of his three exports).
- `denoise.keep_detail` returns the removed luminance where the cleaned picture has structure and a fine grain elsewhere; `Optics.denoise_detail` (default 0.5; 0 for a record that used the denoise before), slider 細節保留.
- On his night photo at amount 50: lace 72 % of the undenoised fine detail without it, 81 % at 50, 95 % at 100; grain of a flat dark area 5 %, 22 %, 42 %.
- The AI RAW denoise of the other chat is untouched; the owner was asked whether to remove it.

## 2.5 a visible crop tool, geometry and Upright — feature/geometry-2.5 (2026-12-24, Claude)

- Owner: the crop had no button; Lightroom's Geometry is wanted. Ledger `geometry_25`.
- The crop tool is a tool page (rail button, tab, key C). On it: turns and mirrors (Ctrl+[ / ]), straighten, Upright (Auto, Level, Vertical, Full, Guided), Vertical, Horizontal, Rotate, Aspect, Scale, X / Y offset, constrain crop, reset.
- `geometry.py`: one projective transform of the finished picture, before the crop; the canvas draws through it (`Canvas._warp`), exports and thumbnails warp pixels. `upright.py`: lines, meeting points, the camera turn that makes them upright.
- Bug fixed: the window's exports (through `batch.process_batch`) ignored the crop of 8d47822; they apply crop and geometry now.
- Distortion (`feature/geometry-distortion-2.5`): `RawOptions.distortion`, applied by `imaging.load_photo` to the loaded frame of any photo (`geometry.distort`); the photo is loaded again when the slider is let go.
- Not done: editing single Guided lines; a Distortion that follows the drag. Not run: macOS, Windows, real photographs with Upright.

## 2.5 the "edited" badge and the thumbnail of an edited photo — feature/edited-badge-2.5 (2026-12-24, Claude)

- Owner: a small sign on edited photos in the grid and the single view; the thumbnail shows the edit at once and after a restart. Ledger `edited_badge_25`.
- Badge: `photo_grid.EDITED_ROLE` on the item, painted by the grid's `PhotoCells` and the film strip's new `StripCells`. "Edited" is `copy_settings.modified` of the photo's settings.
- Thumbnail: the settled preview of the photo on screen (`_thumbnail_from_preview`), kept per photo in the thumbnail cache with the digest of its settings (`get_look` / `put_look`, `edit_state.look_digest`) and shown by the next session without opening the photo.
- Limit: settings changed without showing the photo (paste onto a selection) give the badge at once and the plain thumbnail until the photo is opened; nothing renders in the background.
- Local: `tests/test_edited_badge25.py` 9 and eighteen neighbouring modules pass. Not run: macOS, Windows.

## 2.5 trial build of 2026-12-24 — trial/huewright-2.5 @ 6333446 (Claude)

- Owner: build the Lightroom keys / crop work and the retouch / AI denoise chat's work together with GitHub Actions; local build commands if the Apple-silicon package is not ready by 07:00 (Taipei). Ledger `trial_build_2026_12_24`.
- Contents: `feature/ai-raw-denoise-2.5` @ `2dc21aa`, `feature/lightroom-keys-2.5` @ `72cb6b2`, `fix/2.5-prefetch-retry` @ `665bd31`, and the package check's Model Library row count (16).
- Run 51421918918: tests pass on all four platforms; Windows_x64 and Mac_Intel packages built and verified; the Mac_AppleSilicon packaging job was cancelled three times for lack of a hosted runner (both reruns used), so that package comes from `scripts/build_trial_mac.sh` on the owner's Mac, unverified.
- Found on the way: the read-ahead's endless retry (see the section below) and `tests/packaged_smoke.py` counting the Model Library's rows.

## 2.5 the read-ahead does not retry a photo that failed — fix/2.5-prefetch-retry (2026-12-24, Claude)

- Found by hosted run 51391853616: `test_smooth_drag25.Editor.test_zoomed_in_effect_drag_shows_full_size_pixels` failed on the Windows and Intel Mac runners. Ledger `prefetch_retry_25`.
- Cause: `_prefetch_neighbours` asked again at once for a neighbour whose load had just failed, without end. Closed windows of earlier test modules did this for photos whose folder was gone and kept the interface thread busy; the editor did the same beside any photo that could not be opened.
- Fix in `desktop.py`: `load_failed` (skipped by the read-ahead; choosing the photo tries again) and `closed` (no read-ahead in a window closed for good).
- Local: drag frames after four photo-loading modules in one process 30-52 ms (130-195 ms before, 23-45 ms alone). `tests/test_prefetch_retry25.py` 3 and eight neighbouring modules pass. Not run: whole suite at this commit, macOS, Windows.

## 2.5 Lightroom's keys and the commands behind them — feature/lightroom-keys-2.5 (2026-12-24, Claude)

- Owner 00:14-00:20 (Taipei): Lightroom's shortcuts should work here, follow Lightroom's ways, all three batches of the plan, Delete exactly as Lightroom. Ledger `lightroom_keys_25`. From `feature/copy-settings-2.5` @ `7fe0bbd`.
- `tone_relay/shortcuts.py`: one table (`COMMANDS`, 42 commands) from which the actions, the menu entries and the overview (`?`) are made; `shortcuts.clashes` lists a key given twice. `MainWindow` gets the commands from the mixin `LightroomCommands`.
- New with the keys: flags (Z / X / U; table `photo_flags`, a filter, a prefix in the list), Delete as in Lightroom (confirmation, then the Deleted list in table `deleted_photos`; restoring; deleting for good moves the file to the system trash after a second question, nothing else touches a file), full screen (F), the photo's information (I), Auto (Shift+A; a histogram rule, not Lightroom's model), Preferences (Ctrl+,), export with the previous settings (Ctrl+E; the dialog moved to Shift+E).
- Checkpoint 2, crop (C): `tone_relay/crop.py` holds the numbers and `crop_tool.py` the bar (aspect, Reset, Cancel, Done; Return / Esc). `EditSettings.crop` is `(left, top, right, bottom)` as fractions of the frame and a window on the finished picture: the canvas shows the window (fit and zoom relative to it; every position the other tools keep stays a whole-frame position), an export cuts it out after `render_color` and before the output size, and copy settings has a `crop` group that is off at first. A record without `crop` opens uncropped; an earlier version ignores the key.
- Also in checkpoint 2: Shift+[ / Shift+] for the selected mask's feather and O for the mask overlay (46 commands).
- Checkpoint 3: an open crop is kept and the tool closed before another photo, the grid, another canvas tool or page, an export, copying settings and undo (`CropCommands._commit_crop`, called from `_cancel_grade_tool`, `_set_gallery`, `_step_history`, `_export`, `_export_batch`, the copy commands). The ratio choice is kept in `crop/aspect` and starts at the photo's own ratio.
- Whole suite at `8d47822`: 77 modules, 790 tests, 43 skipped, 7 not passing, the same seven by name as on the base.
- Not done: rotate and straighten (Ctrl+[ / ]); thumbnails, grid and histogram still show the uncropped photo; Shift+O, versions, stacks, keywords, merge.
- Coordination with the other chats: branch `sync/chatrooms` (rules in its README), this chat's file `chatrooms/lightroom-keys-lens-copy.md`.
- Local: `test_shortcuts25` 28, `test_crop25` 12 and ten neighbouring modules pass. Not run when this was written: whole suite, macOS, Windows (see the ledger for later results).

## 2.5 copy settings by group — feature/copy-settings-2.5 (2026-12-23/24, Claude)

- Owner 23:42 (Taipei): Ctrl C / Ctrl V as in Lightroom, asking which edits to copy. `tone_relay/copy_settings.py`: fifteen groups covering every setting of a photo exactly once (a test holds the lists to the dataclasses), the chooser dialog, and `chosen(source, target, groups)`. Ctrl+C opens the chooser and keeps the choice; Ctrl+V pastes onto the selected photos; Ctrl+Shift+C / Ctrl+Shift+V (everything) stay. A text field with the keyboard keeps both keys for its text. From `fix/2.5-wheel-over-sliders` @ `407a3e0`. Ledger `copy_settings_25`.
- 2026-12-24 00:02 owner, from his own build on the M4: add Lightroom's choice of only what was changed. `copy_settings.modified` and the button 只選有修改的 (checks the groups in which the photo differs from an unedited one).
- `trial/huewright-2.5` points at the tip of the stacked branches for the owner's own Apple-silicon build; it only moves forward.
- Local: whole suite at `2b07587`: 75 modules, 746 tests, 43 skipped, 7 not passing, the same seven as on the base commits (`test_lens_native` 1, `test_smooth_drag25` 6). The chooser's module again at `d38095a`: 23 pass. Not run: macOS, Windows, hosted runners (owner's decision).

## 2.5 the wheel over sliders — fix/2.5-wheel-over-sliders (2026-12-23, Claude)

- Owner 23:39 (Taipei): scrolling a panel changes the sliders the pointer passes over. `widgets.WheelGuard` (application-wide, installed by `MainWindow`): the wheel over a slider, a number field or a drop-down list scrolls the enclosing panel and leaves the value. From `feature/lens-correction-2.5` @ `c9d90a3`. Ledger `wheel_over_sliders_25`.
- Local: 9 new tests, three interface modules pass. Not run: whole suite, macOS, Windows.
- 23:40 owner: he builds the Apple-silicon package on his own Mac (`scripts/build_trial_mac.sh`); no more Actions runs. Run 51370969642, started for `c9d90a3` minutes before, was cancelled.

## 2.5 lens corrections from the RAW file — feature/lens-correction-2.5 (2026-12-23/24, Claude)

- Owner 2026-12-23 22:31-23:03 (Taipei): full-size comparison of his export of a night photo with Lightroom's, then "plan the fixes for the known problems" and "start fixing directly". Record: [LENS-CORRECTION-2.5.md](docs/studio/LENS-CORRECTION-2.5.md); ledger `lens_correction_25`. From `feature/lr-parity-2.5` @ `91ca69c`. **Default pixels change** for camera RAW files that carry lens tables; `off` restores the former pixels.
- Found: the RAF carries the lens's distortion and vignetting tables, also for his Sigma 17-40mm F1.8 (corner at f/1.8: 32 % of the light, drawn 9 % nearer the centre). Lightroom (profile `Camera Settings`, embedded) and the camera apply them; the develop did not. The frames differed by 22 px rms, 50 px at most.
- `tone_relay/lens_profile.py`: reads the tables, applies gain and one bicubic resampling to the linear frame before the tone fit. The meaning of the table was settled by measurement against Lightroom's frame (three readings, three unit radii): by the sensor radius, true = sensor / (1 + d), radius 1 at the corner of the camera's picture; median radial residual 0.0-1.2 px.
- `RawOptions.lens_correction`: `embedded` (default) / `vignetting` / `off`; 細節 › 鏡頭校正. A record saved without it that placed something on the photo (masks, strokes, lights, sampled film base, Lens Blur, Rays, portrait) gets `vignetting`, so nothing moves under what was placed.
- Against Lightroom on that photo: dE00 on 128-px tiles median 0.53 -> 0.44, mean 1.06 -> 0.63, 90th 2.31 -> 1.16; the L difference no longer depends on the distance from the centre. Stage time here 0.86 s (40 megapixels, two threads).
- Not done: lateral chromatic aberration. The file's table gives 0.06-0.42 px for red where the files show 0.6-1.7 px; it needs an estimate from the picture.
- Also measured that evening, not changed yet: JPEG at 100 is twice Lightroom's size because all divisors are 1 (Lightroom's are 1-3); sharpening adds about a fifth to the grain of flat areas; isolated coloured pixels are 2-15 times Lightroom's at the default colour-noise amount; the tone difference to Lightroom at mid-tones ranges from -6 to +5 L over nine photos; one X-Trans pass gives the same grain and detail as three on that photo.
- Local: 26 new tests (both RawPy builds) and the five neighbouring modules pass. Not run: whole suite, hosted runners, packages, M4.

## 2.5 colour noise, hot photosites and the cut at black — feature/raw-colour-noise-2.5 (2026-12-23, Claude)

- Owner's decision 2026-12-22 23:45 after his reports of coloured speckle and bright dots on X-T5 night photos. Record: [RAW-NOISE-2.5.md](docs/studio/RAW-NOISE-2.5.md); ledger `raw_noise_25`. From `fix/2.5-grid-open-raw` @ `b89f9d5`. **Default pixels of the Legacy camera-RAW develop change.**
- Lightroom shows no colour noise on Fuji files even with its reduction at 0 (owner, 00:06; measured: a third of ours on the same X-T5 file, equal to ours on a Sony file): for X-Trans the difference is in the interpolation. LibRaw's is kept; the colour noise is removed after it.
- `tone_relay/raw_clean.py`: hot photosites repaired before the interpolation; values near black raised by a small margin so LibRaw does not cut them, taken off afterwards; colour noise removed at five scales as colour-over-luminance, luminance untouched, the noise level measured on each frame. `RawOptions.colour_noise` (default 0.25, develop dialog). `TONERELAY_RAW_CLEAN=0` restores the former develop.
- Measured on the owner's nine files: fine colour noise 3.2-4.1 -> 0.86-1.02 at ISO 1250 and 1.2-2.1 -> 0.36-0.74 at ISO 125-250 (Lightroom at 25: 0.17-0.89), luminance noise and mean colour unchanged, dE2000 to Lightroom unchanged. About +1 s for the preview's develop and +2.5 s for the full-size one on two cores; not measured on the M4.
- Local: 31 new tests with both RawPy builds; 33 related modules, 343 tests, the same seven not passing as on the base commit. Not run: whole suite, hosted runners, packages, M4.
- 01:14 owner: sliders like Lightroom's. 細節 › 亮度雜訊減少 (0) and 顏色雜訊減少 (25) set `RawOptions.luma_noise` / `colour_noise`; the photo is developed again when a slider is let go, canvas kept. Luminance step: fine luminance noise down 45 / 71 / 85 % at 25 / 50 / 100 on the ISO 1250 file with 95 / 91 / 88 % of strong edges kept. The FFDNet slider measured for comparison: cleaner, but 37 % of strong edges at 25 and 7-9 s per megapixel on CPU. Whole suite at 4c06edf: 605 tests, the 11 not passing identical on the base. The per-camera hot-site list is dropped (owner).
- 01:14 owner on hot pixels: keep the default careful, add a strength like Capture One's. `repair_outliers` rewritten: the ratio rule everywhere (now also against the same colour six sites away, so areas of one strong colour cost nothing), and in dark areas of frames at ISO 800 and up or 1/4 s and longer a rule relative to the noise around the site (8 standard deviations). `RawOptions.hot_pixels` (0.25), 細節 › 熱點去除. ISO 1250 night frame: 403 sites repaired at the default (6 before), a noise-only copy of that frame gives 2-4; low-ISO frames 0-7. Above the default the rule also takes dark texture on low-ISO frames (1-153 sites at 50, almost none at a repeating position), which is why it is off there by default. 0.2-0.4 s on two cores. Tests: test_raw_clean25 42, test_noise_sliders25 4, eleven related modules and qt_smoke pass. The per-camera list of bad sites is dropped (owner, 01:21). Not run: whole suite after this step, hosted runners, packages, M4.
- Hosted (2026-12-22 UTC): run 51103581932 on the base `b89f9d5` passed its four test jobs and built Windows_x64 and Mac_Intel; its Apple-silicon package job was cancelled twice for lack of a hosted macOS arm64 runner (reruns used up). Run 51121075592 (`fe7e968`) lost its Apple-silicon test job the same way and was not rerun (superseded). Run 51132009311 (`54ac46e`): Linux, Windows and Intel Mac tests passed; the Apple-silicon test job was cancelled without a runner on attempts 1 and 2 (18:08, 18:52 UTC), packages skipped; the last rerun, held until 21:18 UTC, was cancelled the same way. Reruns used up; no package of `54ac46e` on any platform; a new run waits for the owner's word.
- Hosted (2026-12-22 23:31 UTC, owner agreed to another run): run 51198382025 on `0e9c2ea` (the code of `54ac46e`). All four test jobs passed; Windows_x64 and Mac_Intel packages built and verified; the Apple-silicon package job was cancelled without a runner at 00:14 and rerun alone at 00:46 UTC.
- 2026-12-23 09:21 (Taipei) owner: can it run on my computer? `scripts/build_trial_mac.sh`: the packaging steps of `beta-24.yml` for Mac_AppleSilicon in the same order (native RAW runtime, RawPy for the Mac, the 1.8.1 seed from the release, models, `build_desktop.py`), with checks for Apple silicon, the Xcode command line tools, Python 3.12, cmake, ninja and pkg-config first; everything stays inside the clone. **Not run on a Mac**: only its flow was run here against stand-in tools and stub build steps. It does not run the workflow's readback checks (`verify_beta_24.py`), so its package is a trial build, not a verified one.
- Hosted (2026-12-23 02:01 UTC): run 51198382025 concluded success on its third attempt: the Apple-silicon package job got a runner on the last rerun and its readback checks passed. Four test jobs and three verified packages for the code of `54ac46e`. The owner is using the Apple-silicon package; his first feedback (10:00 Taipei): colour and detail still behind Lightroom's default, export 5-6 s a photo against 3 s, wants a Lightroom-like export dialog, develop still slow. That work continues on `feature/lr-parity-2.5`.

## 2.5 closing the gap to Lightroom's default result (export sheet, speed, look), 2026-12-23

Branch `feature/lr-parity-2.5` from `feature/raw-colour-noise-2.5` @ `86b0d4d`. Record: `docs/studio/LR-PARITY-2.5.md`.

- Owner on the first Apple-silicon package with the noise work: colour and detail still behind Lightroom's default, export 5-6 s a photo against 3, wants a Lightroom-like export dialog beside the classic one, develop still slow.
- Measured on nine of his photos (private): Lightroom's shadows are 2-4 L deeper than ours (ours follow the camera JPEG), our highlights are 3-4 L low and the brightest tones of a low-key photo far short, our chroma is 0.72-0.95 of Lightroom's (the tone curve is applied to luminance only), and Lightroom's default sharpening gives 1.35x the fine contrast at 1-2 px.
- Done: the simple export sheet (`export_simple.py`), the default dialog, with a button to the classic one and back; plain file names; the export of the photo on screen takes the zoomed view's full-size frame instead of developing again; timing lines for exports. Tests: `test_export_simple25` 13, six related window modules and `qt_smoke` pass.
- 10:36 owner: "可以" to a new default look with a switch back (photos already edited change too). `b46396d`: `RawOptions.look` (`'standard'` default; `'camera'` is the rendering up to 2.5.0-dev.1) and `RawOptions.sharpen` (0.4), 細節 › 顯影風格 and 銳利化. Standard: the camera-JPEG curve fitted again to what it gives pixel by pixel (the former look came out 2-13 % darker than the camera in the upper half), a shoulder above the last fitted quantile, a toe, and colour that follows the curve's gain in part with a base saturation of 1.15. **Default pixels of the Legacy camera-RAW develop change.**
- Measured against his Lightroom exports (nine photos, private): median ΔE00 3.22 -> 2.67 (lower in seven, two high-key photos slightly higher), chroma 0.84 -> 0.95 of Lightroom's, shadows +1.70 -> -0.02 L, highlights -1.86 -> -1.14 L; ColorChecker chroma (private check) 0.78 / 0.88 -> 0.93 / 1.03. Sharpening 40 brings the detail of 0.7 / 1.4 / 2.8 px from 1.25 / 1.22 / 1.11 below Lightroom's to 0.99 / 1.04 / 1.03 on three full-size photos (one of them ends above).
- Speed: every develop now logs its stages (`full-size develop ...: unpack, hot pixels, LibRaw, noise, tone fit, tone, sharpen`). Here (two cores, 40 MP, one pass): the standard look with sharpening 18.4-19.9 s against 20.6-22.3 s for the former look without; tone step 2.9 -> 1.0-1.1 s, sharpening 1.8-2.3 -> 0.5-0.6 s as rewritten, tone fit of an upright frame 1.23 -> 0.35 s, noise step 4.7 -> 3.9-4.4 s; noise, tone and sharpening use up to 8 threads (4 before). LibRaw's one-pass X-Trans interpolation is half of it and untouched. **Nothing measured on the M4.**
- A stored same-scene match keeps its digest only under the former look: under the standard look it reports that the RAW settings changed and asks for a new analysis.
- Tests: `test_raw_look25` 34, `test_noise_sliders25` 5, `test_raw_clean25` 42, `test_export_simple25` 13 with both RawPy builds; whole suite 71 modules, 668 tests, 43 skipped, seven failures (one of `test_lens_native`, six of `test_smooth_drag25`) that fail the same way on `86b0d4d`; `qt_smoke --raw` passes.
- Hosted: run 51243336200 on `638df56` succeeded on its first attempt (04:03-05:13 UTC): four test jobs, three packages built and verified; the owner has the Apple-silicon artifact 17627428616.
- 12:41 owner, on the 100 % comparison: false colour on a braided cord. Confirmed: LibRaw's X-Trans interpolation; pixel-scale colour there 3.3 times Lightroom's, and the half-size develop has about twice as much of it as the full-size one. 12:48: "把偽色抑制做進去". `raw_clean.suppress_false_colour` (medians of colour over luminance on textured areas, a luminance-guided smoothing on strongly textured ones, single light or dark pixels protected at full size), `RawOptions.false_colour` (0.5), 細節 › 偽色抑制. The cord: 1.48 -> 0.43 (Lightroom 0.32), luminance untouched, ΔE00 and chroma to Lightroom unchanged over eight photos. Costs: pixel-scale colour edges in textured areas softer (0.81 -> 0.56 of Lightroom's in that crop), 2.3-2.7 s more for a full-size develop on two cores. **Default pixels change again.** A mean-keeping variant was dropped after it turned gold metal pink in the half-size develop. Tests at `4a5095f`: `test_false_colour25` 23 and the three other RAW modules with both RawPy builds; whole suite 72 modules, 691 tests, the same seven failures as before the branch; `qt_smoke --raw` passes.
- Hosted: run 51262918511 on `9bacb34` (false colour): Linux, Windows and Apple-silicon tests passed; the Intel Mac test step was stopped at its 1800 s limit in the last test module without a failing test (1571 s one commit earlier), so no packages. `beta-24.yml`: the limit to 2700 s, the test job to 70 minutes; a new run on that commit.
- Hosted: run 51270034644 on `1879176` succeeded on its second attempt (08:48 UTC): four test jobs and three verified packages for the false-colour code; the owner has the Apple-silicon artifact 17642154101. On the first attempt the Intel Mac runner finished its tests in 1808 s and failed one wall-clock assertion of `test_heif_thumb24` (0.262 s against 0.25 s; untouched code); only that job was rerun and passed.
- Open: the M4's stage lines from the package of run 51270034644; the owner's eye on the look, sharpening 40 and the false-colour step; one-pass X-Trans as default; FP32 and Native F; AI denoise that keeps detail (owner 10:43; the present FFDNet only smooths): candidates, licences and measurements first.

## 2.5 a green X-Trans preview and the photo grid's cells — fix/2.5-grid-open-raw (2026-12-22, Claude)

- Owner reports on the M4 (package of run 51018193978). Record: [GRID-AND-XTRANS-PREVIEW-2.5.md](docs/studio/GRID-AND-XTRANS-PREVIEW-2.5.md); ledger `grid_and_xtrans_preview_25`. From `feature/icon-huewright-2.5` @ `e8c2d8f`.
- **Green preview, right export**: reproduced with the owner's night RAF. LibRaw's half-size X-Trans develop looks for its red/blue fill lattice by pixel value; a dark top-left corner misleads it and one pixel in nine keeps red = blue = 0 over the frame. `libraw_threads._half_size_phase` raises the few corner samples that would read zero for the duration of the develop and puts them back. Other files' previews are bit-identical.
- **Grid**: the stock items were as large as their own picture and caption, pinned to the cell's corner: pictures off centre, captions at two heights, and a cell without a thumbnail answered the pointer on 15 px of text. `tone_relay/photo_grid.py` makes the item the whole cell.
- The double-click that "does nothing" was not reproduced as such: on an item it opened the photo every time here. The dead cell area is fixed; if the application was unresponsive instead, the stall log is needed.
- Zoom speed: options recorded only.
- 23:12-23:20 follow-up: a Compute menu item for the one-pass X-Trans develop (off by default, default pixels unchanged); timing lines for the sharp frame and the warm-up in the session log, because the owner's 5-7 s after zooming cannot be divided from here. Colour noise in dark areas: the develop has no colour noise reduction, Lightroom applies 25 by default (in the owner's sidecars); measured 1.4-4.1 times Lightroom's fine colour noise on the eight exports. Not changed, owner's decision. 6 new tests.
- 23:25 colour noise, source: on the owner's ISO 1250 night RAF every LibRaw interpolation gives the same colour blotches (set by photosite noise), so the interpolation is not at fault; the missing step is colour noise reduction (a colour-only smoothing brings the frame to the camera JPEG's level without touching luminance). Also found: no hot-pixel removal, a noisier half-size preview develop, a slight magenta in the deepest blacks from LibRaw's cut at black. Numbers in the record; nothing changed.
- Local: 27 related modules, 299 tests; the 4 that do not pass fail the same way on the base (models and assets absent here). Not run: whole suite, hosted runners, packages, M4.

## 2.5 new icon — feature/icon-huewright-2.5 (2026-12-22, Claude)

- Owner's choice E: one landscape photo, grey left, graded right; separate drawing for 16 to 32 px. Used in the window, the Mac bundle and the Windows launcher (now compiled from source in the package build). Ledger `icon_huewright_25`.
- Local: 546 tests passed, 45 skipped. Hosted run 51055921474 (86f9b6d): all tests and all three packages passed.

## 2.5 RAW export speed, stage 1: measurement and an opt-in one-pass X-Trans develop — feature/raw-export-speed-2.5 (2026-12-22, Claude)

- Owner report (M4): the same eight X-T5 RAF export in about 6 s from Lightroom and about 23 s from 2.5.0-dev.1 (with the parallel X-Trans build, two parallel jobs). Record: [RAW-EXPORT-SPEED-2.5.md](docs/studio/RAW-EXPORT-SPEED-2.5.md); ledger `raw_export_speed_25`.
- Measured with the product's `export_photo` (`benchmarks/raw_export_speed/stages.py`, Linux 2 vCPU, patched LibRaw): LibRaw's develop is 84 % of a default export and nearly all of that is the three-pass X-Trans interpolation; the colour table stage is skipped without edits and JPEG encoding is about 1 %. The export does run the parallel schedule.
- `TONERELAY_XTRANS_PASSES=1` selects LibRaw's one-pass interpolation for full-size X-Trans develops: export 19.2 s -> 11.0 s here. On the owner's eight photos the finished frames are 50.8-54.1 dB apart (mean dE76 0.15-0.21). **Off by default; default pixels are bit-identical.** The owner decides from 200 % crops.
- Leads for stage 2: the wavefront schedule averages 4.9 tiles a wave on a 40 MP frame, so it cannot fill ten cores; independent tiles remove that limit at the price of a small pixel change (81-83 dB in linear 16 bit), not faster on two cores, unmeasured on more.
- Local: 17 related modules with both RawPy builds, 156 tests, one environment error that the base commit has too. Not run: whole suite, hosted runners, packages, M4.
- 2026-12-22 16:56: `rename/huewright-2.5` @ `3311220` merged into the branch (ledger conflicts only); the measurements above were taken before the merge.
- Hosted run 51018193978 on `015a413`: tests passed on four runners and all three packages verified (Apple silicon on the third attempt; GitHub cancelled the first two before they started for lack of a macOS arm64 runner). These are the first packages named Huewright.

## 2.5 product rename to Huewright — rename/huewright-2.5 (2026-12-22, Claude)

- Owner decision: ToneRelay collides with an audio streaming app and a guitar-effects editor. The Chinese name 拾色 RAW stays. Record: [RENAME-HUEWRIGHT-2.5.md](docs/studio/RENAME-HUEWRIGHT-2.5.md); ledger `rename_huewright_25`.
- User data locations and file formats are unchanged; DNG files exported under the former name reopen as before. The updater accepts both repository and package names.
- Run 51018193978 passed on four runners and for all three packages (before the update address changed to the renamed repository).

## 2.5 LaMa's session in a helper interpreter — fix/2.5-lama-worker (2026-12-22, Claude)

- First AI repair after launch froze the window while ONNX Runtime created LaMa's session (GIL held: 2.4 s Apple silicon, 6.1 s Intel, up to 17.7 s Windows; the Windows package probe failed on it three times). Record: [LAMA-WORKER-2.5.md](docs/studio/LAMA-WORKER-2.5.md); ledger `lama_worker_25`.
- The session now lives in `tone_relay/lama_worker.py` (same options); `lama._WorkerSession` keeps the session surface, so retries and tests are unchanged; in-process fallback kept.
- Local: longest interface stall during the first repair 10.49 s -> 0.024 s; identical output; total time unchanged. Hosted run 50973133673 (3a6e80b, failed jobs re-run after a runner DNS error and a lens-export timing flake): all tests and all three packages passed; in the packages LaMa holds the lock 0.06 s (Apple silicon), 0.04 s (Intel), 0.01 s (Windows, wall 14.9 s). M4 trial pending.

## 2.5 opening a RAW without holding Python's lock (folder-browsing freeze) — fix/2.5-raw-open-gil (2026-12-22, Claude)

- Owner log (M4, RAF on an external SSD): 47 interface stalls of up to 6.3 s, mostly while folder thumbnails were read; every busy worker was in RawPy's `open_file`. Record: [RAW-OPEN-GIL-2.5.md](docs/studio/RAW-OPEN-GIL-2.5.md); ledger `raw_open_gil_25`.
- Cause: RawPy 0.28 releases the GIL around LibRaw's `open_file` on Windows only; LibRaw opens an X-T5 RAF with ~600 reads and ~900 seeks, slow on a cold or external disk.
- Fix (identical pixels): RAF thumbnails/quick looks from the header JPEG; `open_raw` opens from memory when RawPy holds the lock; the macOS RawPy build carries a one-line `open_file` patch that marks itself.
- Local (Linux, simulated disk latency): longest interface stall 493 ms -> 8 ms for 150 thumbnails; previews and develops bit-identical. Hosted run 50950863280: unit tests passed on four runners; both Mac packages verified with the patched RawPy; the Windows package stopped at the pre-existing LaMa first-use limit (15.7 s). M4 trial pending.

## 2.5 Fuji X-Trans on every core (option A) — feature/xtrans-parallel-2.5 (2026-12-21, Claude)

- Owner decision: ship RAW Lab K1's deterministic parallel X-Trans schedule. Found: the macOS RawPy builds have no OpenMP at all (one core on the M4); Windows has OpenMP but the 2.4 guard keeps X-Trans on one thread. Record: [XTRANS-PARALLEL-2.5.md](docs/studio/XTRANS-PARALLEL-2.5.md); ledger `xtrans_parallel_25`.
- Both Mac packages: RawPy 0.28.0 from source with the patch and LLVM OpenMP 19.1.7; the guard steps aside only for a LibRaw that exports `tonerelay_xtrans_wavefront()`.
- Local (Linux 2 cores): identical pixels to the PyPI wheel; X-T5 LibRaw develop 19.1 s -> 11.6 s.
- Hosted run 50822432750 on `fde9805`: tests passed on four runners; both Mac packages verified (in package: X-T5 21.5 s -> 9.0 s on Apple silicon, 23.3 s -> 10.6 s on Intel, parallel runs equal to serial). Half-size X-Trans was found to race even with the patch and stays on one thread. Windows package verification stopped twice at the pre-existing LaMa first-use limit (15.35 s, 15.38 s > 15 s; Windows unchanged by this work).

## 2.5 opening a RAW: no second develop for a HiDPI view, full size ahead, stall record — feature/raw-open-speed-2.5 (2026-12-21, Claude)

- Owner report (M4): a RAW decodes for 10-15 s when opened and again when zoomed; the application stops while it decodes. Record: [RAW-OPEN-SPEED-2.5.md](docs/studio/RAW-OPEN-SPEED-2.5.md); ledger `raw_open_speed_25`.
- Cause: a HiDPI fit view needs more than the 1560 px preview, so every opened photo was developed again at full size at once (X-T5, 2 cores: 22.7 s after the 2.7 s preview). Fixed by keeping the half-size frame of the preview decode for that view (sharp at 3.0 s instead of 25.6 s; next photo 0.22 s instead of 24.7 s) and developing full size once, in the background, shared with the zoom.
- The stall did not reproduce here. Removed a macOS-only process start from the interface thread (ten `vm_stat` per opened photo); long stalls now write every thread's stack to the session log.
- Local: 497 unit tests / 58 modules passed, none skipped; smokes passed.
- Hosted: run 50819592743 on `a5136b5`, 7 of 7 jobs passed (two earlier runs found a warm-up that gave up for good on the macOS runner, and two test assumptions; record has them).

## 2.5 package verification · fix/2.5-package-smoke (2026-12-20, review candidate — not merged, not released)

Owner Claude (package smoke). Base `integration/studio-2.5` @ `f2b1f62`. Record: [PACKAGE-SMOKE-2.5.md](docs/studio/PACKAGE-SMOKE-2.5.md).
- Package verification stopped in the Lens Blur package smoke on every platform (run 50586018330). Line 68 still expected the 2.4 subject model; the Mac Intel timeout was a product issue: BiRefNet Lite first compiled a Core ML session the strict rule always refuses (67 s Apple Silicon, 205 s Mac Intel).
- BiRefNet now skips Core ML/DirectML unless the experimental Lens Blur GPU switch is on (output unchanged; CUDA still tried). Smoke test checks the 2.5 new-edit defaults and records first analysis time.
- Run 50598172252: all 7 jobs pass, including the never-before-run Creative Rays package smoke and 20303 → 20490 → 20303 upgrade/rollback. First Lens Blur analysis: 9.5 s / 16.7 s / 17.8 s (Apple Silicon / Mac Intel / Windows).
- Not tested: physical M4, RTX 3080.

## 2.5 Portrait V2: sharp drags, fast settle, masks — feature/workspaces-presets-2.5 (2026-12-21, Claude)

- Base `2e25634`. Record: [PORTRAIT-V2-SPEED-2.5.md](docs/studio/PORTRAIT-V2-SPEED-2.5.md).
- Done: V2 drags at the preview's size (was 520 px); one analysis, matting run and repaired background per photo for every frame size; preparation when the tab opens; background repair after the edit is shown; V2 masks on the V2 tab.
- Measured (2 cores, 24 MP portrait, Retina-sized window): first face edit on screen 93.6 s → 0.2 s, sharp full-size frame 1.9 s, repair 32 s on a worker.
- Local: 484 unit tests / 57 modules passed, none skipped; smokes passed.
- Hosted: run 50780557502 on `9dcafee`: 484 tests passed on four runners, three packages built and verified, first attempt. Three earlier runs stopped in the test job (a test error on Windows, then the 600 s harness limit on the Intel Mac; record has the table).

## 2.5 owner feedback on the workspace build — feature/workspaces-presets-2.5 (2026-12-21, Claude)

- Base `dbe7f77`. Record: [EDIT-FEEDBACK-2.5.md](docs/studio/EDIT-FEEDBACK-2.5.md).
- Done: one value column for all sliders; edit page grouped as 設定檔 / 亮度 / 顏色 / 效果 / 細節 / 遮罩 with a 重設 per category; grid double-click opens by photo; preset hover preview; header view switch in both workspaces, edited view first; lamp beam width by slider and by dragging its edge line, plus edge softness.
- Local: 475 unit tests / 56 modules passed, none skipped; smokes passed.
- Hosted: run 50714715214 on `7a0a496`: unit suite passed on four runners; Mac packages verified; the Windows package failed once in the LaMa session probe (17.7 s > 15 s, the open finding of LENS-UI-HANG-2.5) and passed on a re-run of that job (13.0 s). Limit unchanged.

## 2.5 workspaces and preset browser — feature/workspaces-presets-2.5 (2026-12-21, Claude)

- Base `fix/2.5-lens-ui-hang` @ `3f83f27`. Record: [WORKSPACES-PRESETS-2.5.md](docs/studio/WORKSPACES-PRESETS-2.5.md).
- Done: simple / classic workspaces with a stored choice; tool and source rails with own icons; header view switch; header that fits 1030 px in three languages; preset browser with previews on the current photo, source switch, folder import, drag and drop; `.xmp` presets expand to sliders in one undo step; English and Simplified Chinese for every new text.
- Local: 460 unit tests / 55 modules passed, none skipped; qt, colour and removal smokes passed; packaged workspace exercise passed from source in both workspaces; source audit passed.
- Hosted: run 50662705361 on `65a58e6`, 7 of 7 jobs passed (unit suite on four runners, three packages built and verified, workspace exercise passed inside each package). Three earlier runs failed on Windows in the new minimum-window test and were fixed (record has the table).
- Open: owner trial on the M4; real-display appearance; PR shape into `integration/studio-2.5`.

## Lens Blur GPU · 2.4.1 round (feature/lens-blur-gpu-2.4, 2026-12-18, in progress)

- 2026-12-20 Lens Blur unattended follow-up: release prep (hidden failed option, edit feature marker); grain matching opt-in (passes); hair window hidden (gate fail); front objects measured, no automatic change; on-disk analysis cache; blind test 5 sent.

- 2026-12-19 Lens Blur subject selection round 3: candidate 4 (interval ignores thin structures) passes P3M (300 unseen) and regression; opt-in checkbox; default unchanged.

- 2026-12-19 Lens Blur subject selection round 2 (P3M + synthetic + regression): candidate 3 failed P1 and regression, not shipped; default stays candidate 2. See docs/studio/LENS-SELECT2-241.md.

- 2026-12-18 Lens Blur subject-selection round: `subject_select = 2` opt-in. Candidate 1 failed G-H; candidate 2 passes tuning gates. Blind test 3: vs Lightroom 9/8/33 (edges 4–2), registered wins clause fails; vs current 7/8/14. Fresh-photo blind test 4: 8 / 1 / 11, so new edits default to subject_select 2 (BiRefNet ready); existing edits unchanged. See docs/studio/LENS-SELECT-241.md.

- 2026-12-18 Lens Blur edge round: `falloff = 2` opt-in (focal-plane falloff + guided subject matte). Tuning gates all pass; validation E2 halo fails (DSCF0007), so not default. Round-2 blind test: owner prefers current over falloff 2 (12 vs 5); vs Lightroom 8 / 18 / 24 ties. Rejected as default; next bottleneck is subject selection. See docs/studio/LENS-EDGE-241.md.

Owner Claude (Lens Blur GPU). Base `release/2.4.0` @ `e8a00b9`; draft PR #21 into `integration/studio-2.4.1`.
- Diagnosis: the bokeh renderer in 2.4.0 is CPU-only. With the native core, convolution is 19–40 % of render time, so GPU convolution alone is bounded at ~1.2–1.7×. Gates G1–G3 were pre-registered before any GPU number ([LENS-GPU-241.md](docs/studio/LENS-GPU-241.md)).
- Added (off by default): wgpu correlation (Metal / D3D12 / Vulkan) with row bands, out-of-memory and device-loss fallback, self test and cancel; 後端狀態 panel; physical-hardware acceptance kit with Mac / Windows launchers in the package; acceptance build identity 2.4.1-gpu.1 Build 20411.
- Evidence: software adapter only (G1 max 1 code at 520, 1560 and 40 MP). M4 and RTX 3080 are 未驗證.
- Task A ([LENS-AUTOFOCUS-A.md](docs/studio/LENS-AUTOFOCUS-A.md)): the owner's catalog shows 6 of 10 photos manually adjusted. Root cause: the focus interval centres on the nearest subject peak (outstretched hands, props, railing), so faces fall outside it. Candidate C3 on the tuning set: lower-bound error vs manual +.18–.32 → ≤ .01, head blur 91–100 % → ~3 %. Frozen set unopened; no product change yet.
- Lightroom pack: inventoried privately; photos never committed.
- Hardware (gpu.1):
  - RTX 3080: G1 and G3 pass, G2 fails → GPU off.
  - M4: wgpu never started (Rubicon-ObjC missing from the Mac runtime).
  - Both: ONNX GPU sessions refused by the strict CPU-node rule.
  - Fixed in gpu.2 and gpu.3.
- CPU round ([LENS-CPU-241.md](docs/studio/LENS-CPU-241.md)): bit-identical rewrites, plus parallel tiles sized by free memory. On 2 vCPU, 40 MP goes from 22.6 s to 12.7 s; the owner accepted the memory trade-off.
- Task A: auto_focus 2 is in the product (opt-in). Frozen validation passed M1–M5 and failed M6 on one photo, so it stays opt-in.

## Interface hang when Lens Blur starts · fix/2.5-lens-ui-hang (2026-12-21, review candidate — not merged, not released)

Owner Claude. Contains `feature/smooth-drag-2.5` (`d942c17`) and `fix/2.5-package-smoke` (`96d2205`). Verified commit `a2bd5f8`, Actions run 50645687948 (all 7 jobs passed). Record: [LENS-UI-HANG-2.5.md](docs/studio/LENS-UI-HANG-2.5.md).
- Owner hang report (M4, 2026-12-20 23:06): Lens Blur switched on during the first preview; window unresponsive for more than 31 s. Spindump: main thread waiting for the global lock; worker in ONNX Runtime session creation → Core ML compile of BiRefNet Lite (the binding keeps the lock for the whole creation).
- Fix: `50f0610` from the package-smoke branch (BiRefNet Lite no longer attempts Core ML / DirectML by default; output unchanged).
- Sweep: stall watch in every editor window (`ui_watch.py`), the report's sequence as a packaged check, a probe of every model session the app creates by itself. Packaged results: report sequence stalls 0 / 1.1 / 1.2 s (Apple silicon / Windows / Intel) against a 67–205 s compile before.
- Open findings: LaMa first use keeps the lock 2.4 / 14.4 / 6.1 s (same mechanism, not changed: owner decision); about one second during the first preview after start; the experimental Lens Blur GPU switch still compiles with the lock held.
- Package verification completed on all three targets for the first time with the smooth-drag changes; the colour core is active inside each package. Not run: physical M4, RTX 3080.

## Smooth slider drag · feature/smooth-drag-2.5 (2026-12-20, review candidate — not merged, not released)

Owner Claude (smooth drag). Base `integration/studio-2.5` @ `f2b1f62`; code checkpoint `938e7b7`. Record: [SMOOTH-DRAG-2.5.md](docs/studio/SMOOTH-DRAG-2.5.md).
- Owner report: dragging is not as smooth as Lightroom; the picture loses resolution, is resized and re-renders. Reproduced: 520 px / 17³ drag frames (0.59, 0.295 on 2×, 0.067 at 100 % source px per screen px), 3–16 / 255 change at release, progress row resizing the canvas.
- Done: native colour core in C (cube lookup 202 → 13 ms at 1560 px, bit-identical); drag frames rendered from the settled base frame at device pixels (cube-only edits exact; effects at full preview size, zoomed in as a region of the full-size frame equal to the settled render); fixed progress-row height; device-pixel tiles; `channel_min/max` (RAW decode 70D 5.2 → 2.8 s, identical output).
- Result on Linux 2 vCPU: resolution 1.0 in fit and 100 % views, change at release 0, one canvas size, release → sharp on a 2× display 5.3 → 1.0 s. Frame rate here is lower than before (exposure 34 → 20 fps) because frames are 3–200× larger; M4 not measured.
- Tests: 440 in per-module processes on the development machine. GitHub Actions run 50586018330 @ `938e7b7`: 440 tests passed on ubuntu-24.04, macos-15, macos-15-intel and windows-2022; `color_core` built and self-tested on each. Two earlier runs failed on test expectations and on a Pillow import in the packaging self test (both fixed; record in SMOOTH-DRAG-2.5.md).
- Packages: Mac_AppleSilicon, Windows_x64 and Mac_Intel artifacts built (run 50586018330). All three verifications stop in `tests/lens_blur_package_smoke.py`: line 68 on Apple silicon and Windows (expects the 2.4.0 depth / subject versions; 2.5 defaults to subject selection v2), line 62 timeout on Mac_Intel (BiRefNet session start 3 min 25 s against a 150 s wait). Not changed here: Lens Blur chat. The checks after it, including the in-package colour core assertion, did not run on any target.
- Outside this task, needed for CI: home paths in `tools/hair_eval.py` / `tools/select_metrics.py` moved to environment variables (source audit), sqlite connection closed in `tests/test_edit_features.py` (Windows).
- Not run: physical M4, RTX 3080.
- Open: owner trial on the M4; owner decision on C ports that are not bit-reproducible (cube build, sRGB / Lab maths); GPU cube vs native core on real hardware.

## 2.4.1 known issues · fix/2.4.1-known-issues (2026-12-20, review candidate — not merged, not released)

Base `release/2.4.0` = `66fde5a` (v2.4.0). Owner list re-checked on 2.4 and fixed where reproduced. Full record: [KNOWN-ISSUES-2.4.1.md](docs/studio/KNOWN-ISSUES-2.4.1.md); parser candidate: [PORTRAIT-V2-PARSER-2.4.1.md](docs/studio/PORTRAIT-V2-PARSER-2.4.1.md).

- Colour match "second time turns negative": not reproduced (23 editor steps, CPU and GPU LUT path; batch twice). Regression tests pin repeat identity and a monotone neutral axis.
- Eye/mouth masks: feature effects now use Face Mesh contours or roll-aware ellipses (eye IoU 0.133 → 0.699, mouth 0.356 → 0.666 under 0–35° roll).
- Distant people: AI Person adds tiled passes of the same model (recall at 110 px 0.15 → 0.92, 60 px 0 → 0.65; spill 1.2 → 1.5 %).
- Lag: Portrait V2 live/settled caches no longer clear each other (each new slider 10–11 s → 0.2 s). Other >1 s items recorded (RAW Kelvin 4 s, AI denoise 10 s, stray hair 12–60 s on 2 vCPU).
- Pollution: Portrait V2 drag preview used the previous photo's analysis (matched by aspect ratio); now by frame identity. Content-guard plan no longer keyed by id().
- Body sliders: covered thighs/calves are frozen by clothes protection; the panel now names the held sliders.
- SegFormer licence: optional parser on the bundled Apache-2.0 MediaPipe model (`TONERELAY_PORTRAIT_V2_PARSER=mediapipe`); not good enough to become the default yet.
- Linux 2 vCPU: 349 unit tests OK in two processes (2.4.0 baseline 337 OK in the same environment), qt_smoke, color22_smoke. No physical M4 / RTX 3080, no native Mac/Windows run.

## Studio 2.4.0-beta.3 · Build 20402 (2026-12-18, Beta in Actions artifacts — not a release)

Hosted: [run 50215358370](https://github.com/BC8051/ToneRelay-Studio/actions/runs/50215358370) from `e32687f` succeeded — tests on ubuntu-24.04, windows-2022, macos-15, macos-15-intel; Apple Silicon, Intel Mac and Windows x64 ZIPs built, downloaded back and verified. No physical M4 / RTX 3080.

Owner follow-up (10:28): the right panel and the bottom film strip should also fold away; preview loading takes 30–60 s on the owner's machine.
- Edge arrows on the photo area hide/show folder list, adjustment panel and film strip (F7/F8/F6, View menu, persisted).
- Loading: quick look from the camera's embedded JPEG while the decode runs; next/previous photo decoded in the background after the current preview is ready; thumbnails in up to 3 workers, visible first, then the whole folder while idle; on-disk thumbnail cache keyed by path, size, mtime and side; HEIF stored thumbnails when decodable.
- Linux 2 vCPU, 40 mixed photos: quick look 0.4 s, X-T5 decode 2.9 s, step to the prefetched next photo 0.02 s; all 40 thumbnails 3.1 s cold / 1.2 s cached (before: only the visible ones were ever loaded). The owner's 30–60 s case was not reproduced here (single RAW previews take 1.2–3.5 s on this host); needs the owner's folder type, file count, RAW engine setting and Mac model.
- Owner clarification (10:53): the slow case is the grid view. Cause: every HEIF/HIF thumbnail did a full HEVC decode (0.52 s for a 12 MP Sony HIF) on one thread. `tone_relay/heif_thumb.py` reads the camera's embedded JPEG (HEIF `thmb` jpeg item or EXIF IFD1) by walking the HEIF boxes: 0.013 s, letterbox cropped, orientation from irot/imir, checked against the primary's aspect; otherwise the verified decoder. Grid with 400 mixed RAF/ARW/CR2/HIF: first screen (30) 5.9 s → 2.5 s, all 400 in 30 s (beta.1 only ever loaded the visible ones). No FUJIFILM HIF sample available; untested on Fuji HIF structure.
- Kill switch: `TONERELAY_PREFETCH=0` disables neighbour prefetch.
- 333 unit tests, 0 failed, 0 skipped, run as two processes (225 + 108) because the single-process suite exceeds this sandbox's 7 GB (≈3.6 GB resident before the Portrait V2 test, which adds ≈3.9 GB; same with prefetch off). qt_smoke, color22_smoke, packaged_smoke from source.

Intermediate beta.2 (`1cb6428`, run 50209234158) superseded before delivery.

### beta.2 contents

Owner trial of beta.1: everything acceptable except Lens Blur. This round is UI only, plus the Lens Blur status.

- Lens Blur declared **experimental, below Lightroom quality**: notice in the 鏡頭模糊 page and tab tooltip, [LENS-BLUR-STATUS.md](docs/studio/LENS-BLUR-STATUS.md), Beta notes. Next step: keep strengthening Lens Blur toward Lightroom (F9 subject protection, depth edges, transitions, Lightroom-referenced comparisons).
- Folder panel hides with ◧, 檢視 › 顯示照片資料夾 or F7, and can be dragged closed; adjustment panel with ◨ / F8. Persisted.
- Reference photo / LUT block moved from the left rail into the 參考追色 page (collapsible).
- 細部調色 follows Lightroom's Develop panel order and grouping: 基本 (設定檔, 白平衡, 色調, 外觀), 色調曲線, 混色器 (色相/飽和度/明亮度/全部), 顏色分級, 細節, 效果 (裁切後暈影, 顆粒), 遮罩. Collapsible groups with double-click reset. ToneRelay's own drawing; no Adobe artwork.
- Profiles/LUTs/presets can be applied from 細部調色 › 基本 › 設定檔 with an amount slider.
- Quieter professional style layer (flat tabs, thin sliders, visible check boxes, denser type).
- Linux: 322 unit tests OK, Qt smoke OK.

## Studio 2.4.0-beta.1 · Build 20400 (2026-12-18, Beta in Actions artifacts — not a release)

Branch `integration/studio-2.4` from v2.3.3 `548f3a0`. Owner request: integrate every line's latest product-ready work into 2.4 and deliver a trial build without publishing.

- Merged product candidates: Lens Blur F7 native core (PR #18), same-scene colour match (PR #16), content guard (PR #17), P4 style-learning engine (PR #19, not wired). Colour features stay off by default.
- Creative Rays P8 as a Studio tool (`tone_relay/creative_rays`, panel `creative_rays_panel.py`): bit-identical to the P8 engine with P8 presets; per-light CIE Kelvin slider and quick values, colour wheel / RGB / HEX, explicit P8 Kelvin+gel mode, up to four lights with canvas handles. Native C core built per host (`scripts/build_rays_native.py`).
- Lens Blur from the F8 review: foreground/background blur, focus transition, low-confidence depth hatch. Defaults unchanged.
- RAW Lab K1: X-Trans LibRaw decode on one OpenMP thread (determinism).
- Portrait V2 (Lab 1.1.0 engine) as a sliders-only tab in 人像修飾; research weights downloaded with consent.
- Order and colour contract: [STUDIO-2.4-PIPELINE.md](docs/studio/STUDIO-2.4-PIPELINE.md). Trial notes: [BETA-2.4.md](docs/studio/BETA-2.4.md). Ledger: `TASK_STATUS.json` → `studio_24`.
- Linux 2 vCPU: 318 unit tests (0 failed, 17 skipped), Qt and colour smokes, 40 MP X-T5 Rays+Lens export 63 s / 2.8 GiB. Hosted CI [run 50135173826](https://github.com/BC8051/ToneRelay-Studio/actions/runs/50135173826) from `2b6beae`: four-runner tests pass (322, 0 skipped); Apple Silicon, Intel Mac and Windows x64 Beta ZIPs built, downloaded back and verified (launch, RAW, Lens Blur, Creative Rays + Lens Blur 40 MP export, 2.3.3 upgrade/rollback). No physical M4 / RTX 3080.

## Lens Blur native CPU core candidate (2026-12-17, not a release)

Branch `product/lens-native-2.3.3` from v2.3.3. Dependency-free C core from F7 (`tone_relay/native/lens_core.c`) with ctypes binding, AVX2/NEON dispatch, self test, per-render cancellation and automatic fallback to the original code. RGB16 within 1 code of the original in unit tests, Studio preview and a full X-T5 40 MP export; hosted CI passes on five runners. Not yet built into packaged ZIPs or accepted on physical M4 / RTX 3080. See `docs/studio/LENS-NATIVE.md`.

# ToneRelay Studio development progress

The project uses isolated, remote feature branches and an integration branch. Each feature checkpoint records its GitHub commit in [TASK_STATUS.json](TASK_STATUS.json). See the [handoff](HANDOFF.md) to recover after interruption.

## Candidate: same-scene precise color match (on 2.3.3, not released)

- Branch `product/color-match-same-scene-2.3.3` from published `548f3a0`. Research toggle in the reference match panel, off by default. Ports AI Color Matching P1 route-3 (`tone_relay/same_scene.py`), stores evidence in `EditSettings.match_p1`, keeps the cube in `match.lut`.
- Linux (CPython 3.12, 2 vCPU): 198 unit tests (19 new), color and Qt smokes, harness verify pass. 132/132 parity with the research route. Repeat matrix and RAW/JPEG same-photo checks pass. Native platforms not run.
- Evidence: [candidate record](docs/studio/COLOR-SAME-SCENE-2.3.3-CANDIDATE.md).

## Candidate: soft style suggestion with content guard (on 2.3.3, not released)

- Branch `product/color-match-content-guard-2.3.3` from published `548f3a0`. Optional mode in the reference match panel, off by default, labelled as a soft suggestion (not a precise match). Ports the frozen P2 candidate (`tone_relay/content_guard.py`, `render_color(guard=...)`).
- Linux (CPython 3.12, 2 vCPU): 193 unit tests (14 new), color and Qt smokes pass; parity with the research render (max 36/65535); 61 MP guarded render 31.4 s, 2.07 GiB. Native platforms not run.
- Evidence: [candidate record](docs/studio/COLOR-CONTENT-GUARD-2.3.3-CANDIDATE.md).

## 2.3.3 Build 20303

- Branch `studio/2.3.3` from published `f05168e`. Only change: FP32 2×2 Bayer preview registration (`tone_relay/raw_engine.py`, +3 regression tests), ported from `research/raw-bayer-preview-parity` `29d49bf`.
- Linux (CPython 3.12, 2 vCPU): 179 unit tests, Qt and color smoke tests pass. raw22 at 1320 px: Sony a7R V 28.48 → 43.63 dB, Canon 70D 31.21 → 42.75 dB, X-T5 and all Legacy unchanged; all six full-size pixel hashes identical to 2.3.2.
- Upgrade replay from source: 2.3.2 seed → 2.3.3 upgrade → 2.3.2 rollback passed. Packaged native checks run in `release-233.yml`.
- Known change: at fit-to-screen size the FP32 Bayer preview no longer reflects the RAW noise slider; full-size still applies it.
- Physical M4 and RTX 3080 not tested; publication approved by the owner with GitHub Actions as the test platform.
- Release audit scope (owner decision, 2026-12-16): `release-233.yml` screens the full history of the release commit only. A research branch (`research/lens-blur-f6`) pushed a hard-coded sandbox path that failed the repository-wide scan; that branch is not part of this release.

## 2.3.2 Build 20302

- Base: public 2.3 `0993c18d616a12d338710dd32d84f76c2177f2c9`. Editor checkpoint `e235b1be7ec489e3462ba7ee324f37846005d18d`: 170 source unit tests and offscreen Qt passed on Linux; these are not final ZIP checks.
- Source branch `studio/2.3.2` removes lighting authoring, keeps legacy replay, and adds closed-loop object selection. Only completed RAW Lab CPU functionality is in release scope; the private RAW Lab repository remains private.
- Keep final build receipts linked from the release. Do not reuse the editor-only checkpoint as evidence for the integrated native runtime.
- **Published 2026-12-15 09:50 (UTC+8)** as [v2.3.2](https://github.com/BC8051/ToneRelay-Studio/releases/tag/v2.3.2) from `f05168e`, marked latest, not a prerelease. The four asset SHA-256 values on the release match the hosted-verified candidate hashes. Hosted native acceptance passed. Physical Apple M4 and RTX 3080 acceptance was not run, and no clean re-download after publication is recorded. Mac builds are ad hoc signed, not notarized. The owner approved publishing with these checks open; this does not waive the requirement for later releases. Ledger synced 2026-12-16.

## 2.3.1 Build 20301

The remote head at handoff was `922d801d3fced511f54c07efe3ae839bff557bb7`. Development resumed from a clean checkout on `studio/2.3.1`. The earlier worktree still contains the modified engineering note, hardware validator, package smoke test and local model link. Its lighting feature worktree contains the original untracked benchmark and note. The new checkout carries reviewed versions of the benchmark, validation and package test changes. The model path is recreated with digest-verified assets.

| Verification | Remote checkpoint | Result |
| --- | --- | --- |
| Procedural shafts | [10294ed](https://github.com/BC8051/ToneRelay-Studio/commit/10294ed5a7bbff899e8a95b8b92b7aaf37d48415) | 29 lighting tests, including Qt canvas edits and 16-bit TIFF |
| LaMa failure and retry | [a74e774](https://github.com/BC8051/ToneRelay-Studio/commit/a74e7743aa1a653a9486182c1bd6c6d79eb6c8ba) | Both failures reproduced in Build 20300. 22 scoped tests and the pinned Compact and FP32 Qt repair tests passed. |
| Basic canvas lights | [f9b9fad](https://github.com/BC8051/ToneRelay-Studio/commit/f9b9fad89a05a7e8306b09d9de32003e6a8ea25b) | 30 integrated lighting tests passed. Model-free light drag and TIFF, optional depth and prior settings were exercised. |
| Update and profile replay | `studio/2.3.1` | The update-policy, release and validation suites passed. Build 20300 saved the profile, Build 20301 replayed it, and Build 20300 reopened the backup. Prior light output, film favorites, ratings, tags, model selection and the update channel were retained. |

See the [engineering record](docs/studio/DEVELOPMENT-2.3.1.md) and [candidate tracker](https://github.com/BC8051/ToneRelay-Studio/issues/12) for final-archive evidence. Physical GPU acceptance and signing status belong to the candidate's test index. The Build 20300 archive and profile backup provide rollback.

Linux integration passed 138 source tests with zero skips, the offscreen RAW editor run, the color-matching smoke, the packaging smoke executed from source with the locked weights, and Build 20300 profile upgrade and rollback. The original 2.3 GitHub assets matched the three pinned migration inputs. Native launcher and exact GitHub ZIP verification are run separately at the candidate commit.

## 2.3.0 Build 20300

The verified starting point is [2.2.0 RC 1](https://github.com/BC8051/ToneRelay-Studio/releases/tag/v2.2.0-rc.1) at `b4abf23158211f372497d688ac3bdf03abd508ff`. The 2.3 integration branch is [studio/2.3](https://github.com/BC8051/ToneRelay-Studio/tree/studio/2.3). The repository is public. Existing release tags remain the rollback points.

| Track | Owner | Remote branch | Validation planned |
| --- | --- | --- | --- |
| Editor and integration | root | `studio/2.3` | Keyboard navigation, trilingual UI, edit state and native package integration |
| Canvas light handles | gizmo | `feature/23-gizmo` | Qt pointer input, coordinate mapping and undo/redo |
| Volumetric lighting | shafts | `feature/23-shafts` | Real photo render and export differences |
| Removal workspace | removal | `feature/23-removal` | Confirmation, painted regions, candidate protection and 16-bit compositing |
| Local people inference | people | `feature/23-people` | Actual model inference, multi-instance masks and annotated examples |
| Update notifications | updates | `feature/23-updates` | Version channels, deferred checks, offline and rate limiting |
| Verification and packaging | release | `feature/23-release` | Public-source audit, ZIP re-extraction, platform receipt and manifest verification |

The v2.2 base was cloned from GitHub and its release commit matched. SHA-256-pinned X-T5, a7R V, 70D and two HEIF fixtures were staged. The Linux test environment was installed from `requirements.txt`. The 2.3 source and feature checkpoints were preserved on GitHub before packaging.

## Verified feature checkpoints

| Task | GitHub checkpoint | Scope of validation |
| --- | --- | --- |
| light-handles | [35dddcda00](https://github.com/BC8051/ToneRelay-Studio/commit/35dddcda006484bd58b4c2459bd09da2b033389f) | 4 Qt tests × scale 1, 1.5 and 2; EXIF, pan, 100%, history and exact TIFF |
| light-shafts | [5caac024b9](https://github.com/BC8051/ToneRelay-Studio/commit/5caac024b93975da8427ef41cd28d1972487f9c8) | 18 lighting tests and five real-image TIFF comparisons |
| removal-studio | [da8fdd95a9](https://github.com/BC8051/ToneRelay-Studio/commit/da8fdd95a912e347998441976d9d1a0969ab6280) | 7 tests, real two-person confirmation and MODNet Qt; full 40/61 MP masked regions |
| people-models | [8a06c90f9b](https://github.com/BC8051/ToneRelay-Studio/commit/8a06c90f9bedb891542080fd13dbbb055eb6f790) | 16 annotated real photos, 22/77 matches at mask IoU ≥ 0.5; 8 model-library tests |
| github-updates | [ac895a9740](https://github.com/BC8051/ToneRelay-Studio/commit/ac895a9740738e28cd18ae92e7d36ec13de5108d) | 11 scoped tests, public API live 200/304 and Qt offline replay |
| release | [2ff878d0d2](https://github.com/BC8051/ToneRelay-Studio/commit/2ff878d0d2f26dd359caf59fd8af2173536ed456) | 4 release audit tests, 2 Git history tests, scripted native workflows and provenance |
| device-validation | [aa9a0ad37e](https://github.com/BC8051/ToneRelay-Studio/commit/aa9a0ad37eb138ab7ebf0ec9f49a858a8d4a2e10) | 6 validation tests, local CPU Qt and real-data tests |
| portrait-alpha | [53cad8ab14](https://github.com/BC8051/ToneRelay-Studio/commit/53cad8ab14df0b6495dc06ebe30a350ef9b86e47) | Actual 12 MODNet FP32 CPU runs with repeated exact output; optional installer/import Qt proof |
| restoration-study | [83f1d431c6](https://github.com/BC8051/ToneRelay-Studio/commit/83f1d431c65a2a570559c5eeeb6cbe45f65d040d) | 20 actual region/legacy cases, exterior passed; mixed structural quality |

Linux integration passed 113 unit tests, interactive Qt checks and the packaged test suite run directly from source with pinned weights. The native packaging jobs report their own evidence for the actual extracted ZIPs. Physical GPU validation is open.

The first hosted source run treated the geometry suite's asset-dependent skip as a blocked result. The follow-up puts that check in the package test suite and makes the demo image and real depth weights mandatory there. The clean source suite still exercises gizmo geometry, serialization and undo/redo. See the [first source run](https://github.com/BC8051/ToneRelay-Studio/actions/runs/48996524767) and [Linux short stress report](https://github.com/BC8051/ToneRelay-Studio/blob/98cb6cfaf560f90e60224c26e40c716774133886/docs/studio/QA-2.3-LINUX.md).

The first Apple Silicon package run reached the complete-source check and rejected the source ZIP because its manually maintained root-file list omitted the new checkpoint documents. The fix stages the exact Git tree and verifies each tracked blob before packaging. A local ZIP rebuild and fresh extraction preserved all checkpoint files and 320 pinned assets. [First package run](https://github.com/BC8051/ToneRelay-Studio/actions/runs/48996524837)

## Published 2.3.0 RC 1

[GitHub release](https://github.com/BC8051/ToneRelay-Studio/releases/tag/v2.3.0-rc.1) · [Source verification](https://github.com/BC8051/ToneRelay-Studio/actions/runs/48997444472) · [Native release workflow](https://github.com/BC8051/ToneRelay-Studio/actions/runs/48997444432) · [Final archive test report](https://github.com/BC8051/ToneRelay-Studio/releases/download/v2.3.0-rc.1/RELEASE_TEST_REPORT.md) · [SHA-256 checksums](https://github.com/BC8051/ToneRelay-Studio/releases/download/v2.3.0-rc.1/SHA256SUMS.txt)

The release tag targets `3207ad4fba3358561beeba64c0365b20d090f32f`. Linux, Apple Silicon, Intel Mac and Windows x64 completed 115 source tests per runner with zero skips. All three re-extracted desktop ZIPs completed the native launcher, real RAW and HEIF input, lighting drag and export, individual people selection and local LaMa removal, model switching, undo/redo and clean close checks. The GitHub publication job verified the uploaded ZIP digests against the three runner manifests.

The [Linux short acceptance results](https://github.com/BC8051/ToneRelay-Studio/blob/98cb6cfaf560f90e60224c26e40c716774133886/docs/studio/QA-2.3-LINUX.md) cover a generated 500-photo catalog, a canceled RAW batch, and 180.05 seconds of repeated editing. Physical M4 and RTX 3080, 100 distinct RAW exports and the 120-minute run remain pending. [PR #11](https://github.com/BC8051/ToneRelay-Studio/pull/11) is a draft. This ledger update changes documentation only.

## Lens Blur · Codex · feature/231-lens-blur

Each row records the last verified remote SHA before the work in that row. Resolve the current tip with `git ls-remote origin refs/heads/feature/231-lens-blur`.

- From `efdd39fc59dd14e0837b0224196430b6296f400e` — Verified branch, dependency locks, pinned U²-Net-P, depth FP32 and three RAW fixture digests. Reviewed Adobe control contracts and model terms. Next step — Implement independent CPU optics and synthetic contract tests.

- From `6f10f7a9d6690a3f0977241e534446e4f77f61d3` — 11 standalone optics, focus, brush and tile tests passed on Linux CPU. Next step — Integrate pinned local inference, preview, edit replay and full export.

- From `b146f9a062dc261fec9d4b0e7582124d6f110e4a` — 16 Lens Blur tests passed and FP32 plus U²-Net-P CPU inference ran on a locked portrait. Next step — Connect Qt controls, image gestures and selective batch sync. Verify hardware independently.

- From `0c1ff523baff71acb5d17161dcf3deeff5e878d6` — 3 Qt Lens Blur and 5 existing light gizmo tests passed offscreen. UI tests inject deterministic maps. Next step — Check full RAW, refine soft edges on real photos, verify the source matrix and publish PR evidence.

- From `b0eabc168020cea162ea9d7399a313f2bf8a3c69` — 157 Linux tests, RAW Qt and color smokes passed. Three RAW to 16-bit TIFF exports preserved source SHA-256. Draft PR #13. Next step — Address soft-edge and performance limitations, repeat measurements and run the hosted matrix.

- From `8c7d9583bf7954a11c1d581270e98486e596ed3a` — 21 lens tests passed. Verified optional MODNet and revised shoulder interval. Real people, LaMa Compact and FP32 repair smoke passed. Next step — Repeat RAW and licensed photos on this source. Run native matrix and inspect edge failures.

- From `d5d47936f407b6bbc632c45b2d20396147b888d7` — Validated pinned actions, branch scope, read-only permissions and four runner configuration. Next step — Inspect workflow results and collect licensed visual evidence. Hosted runners cannot close physical gates.

- From `a7fe8d8bd9851908c50dd63f3ddce229f1d8bf27` — Four hosted jobs passed at a7fe8d8. Verified RGB16 digests for seven photos and reran three native-size RAW exports. Documented antler and fine hair defects. Next step — Verify real Qt catalog and batch parity. Improve cancellation and backlit edges.

- From `ee9d09d5225b793973b2f866bc428b69592059f1` — Offline Qt with three pinned models passed. Two preview and batch pairs matched exactly after catalog reopen. Source hashes unchanged. Next step — Improve strand support and export cancellation. Repeat hosted QA after source changes.

- From `e01c2ae2b382f8e1f4860b58304bedd684ba2e0a` — 22 Lens tests passed. Seven RGB16 proofs rerun and checked. More backlit strands survive at 100 percent. Antler tips still need refinement. Next step — Check live cache, export cancellation and scope of independent light masks before final regression run.

- From `19f0dab8f3ada13cc423386364467fe060390bb4` — 26 Lens tests passed. Real Qt reopen and TIFF parity repeated. Checked manual antler refinement, stale live data and single export cancellation. Next step — Review full regressions, hosted checks, evidence, integration and rollback. Physical device and Lightroom review remain open.

- From `8ca614ad1f96cf76a9df3213f77ab8347ffa833b` — 164 tests with zero skips, four hosted jobs, X-T5 Qt, color and combined six-format checks passed. Recorded CPU timing and unchanged hashes on three cameras. Next step — Isolate observed X-T5 RGB variability. Remaining local diagnostic tests/lens_blur_repeat.py compares frozen RGB with repeated RAW decode.

- From `40794c85b13a29fc21c97b114dfd824af78694b5` — X-T5 varied before Lens Blur at four OpenMP threads. One-thread pair matched. Fixed RGB gave identical inference and rendered hashes at both settings. No RAW engine changes. Next step — Keep PR 13 in draft for matched Lightroom and device reviews. Verify remaining edge, stress and packaging cases with the integration owner.

### 2.3 final distribution checkpoint
- Baseline: studio/2.3.1 at efdd39fc59dd14e0837b0224196430b6296f400e and Lens Blur PR #13 through 411ae27c76771ba9171b75a2253ca4937aa966f3. Candidate: studio/final-2.3.
- User accepted the Lens Blur visual result and requested ToneRelay Studio 2.3. The compatible GitHub tag is v2.3.0, Build 20301; the public release title uses 2.3. No preview profile, no export/cache preference changes.
- The candidate workflow stages exactly four ZIPs in a new draft, verifies re-downloaded contents on the three hosted native runners, tests Lens Blur on pinned RAW and checks the genuine Build 20300 upgrade/rollback. Prior drafts, the RC and its tag are not changed by this workflow.
- Do not confuse hosted native verification with Apple M4 or RTX 3080 device acceptance or Developer ID notarization. The candidate workflow never publishes. Record the exact commit and receipts in the evidence branch and issue #12.
