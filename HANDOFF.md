# 3.3 in one tree (integration/3.3, 2027-01-02)

- Branch `integration/3.3`, from `release/3.2.0` @ `5e9bb58`. Every feature of 3.3 and both deep tests are merged (list of branches and SHAs: `integration_33` in `TASK_STATUS.json`). Not a release, not in `main`, the version number is still 3.2.0: each waits for the owner's word.
- New: adaptive colour in 設定檔 and its categories; 重設所有設定 on a right click (crop included); filled histograms, 明暗分區 with face ticks, R G B under the pointer; masks on a page of their own with a list that floats or docks; persons and their parts, 所有人, 顏色範圍, 物件 (MobileSAM, on demand from the model library, not bundled); wheel = size, Shift+wheel = feather for every brush.
- Accounts: `docs/studio/*-3.3.md`. An edit of 3.2.0 draws as before in all 28 of 54 records compared. `FEATURES['masks']` is 4: 3.2.0 opens a photo of 3.3, says it was edited by a newer version where it draws differently, and loses the new fields if it saves.
- Hosts: run 53255399815 at `1091ab8` failed on three hosts for the reasons in `SUITE-3.3.md`, repaired; read the run of the branch's head next. A push to the branch cancels a run under way. `fix/*` and `qa/*` do not start the workflow.
- `scripts/audit_sources.py` refuses any tracked file that names a home folder of a user, documents too: run it before each push.
- Late on 2027-01-02 the owner reported five things on 3.2.0 and 3.3: all repaired here, listed under `owner_reports_320`; tests `test_wheel_radial33`, `test_prefetch_retry25`, `test_export_simple25`, `test_qa_window33.BroughtBack`.
- Next: what `integration_33` lists under `open` and `not_checked`; README, Quick Start and tutorial texts and pictures (masks moved); then the owner's trial on his M4 and on Windows.

# 3.2.0: README with tutorials and pictures, then the draft (2027-01-01)

- Owner 21:46 (Taipei): tutorials and screenshots first, then a new draft at once; he presses Publish. Nothing of `tone_relay`, `native_f`, `tests` or `harness` was changed after `cf7f2d2`, the commit of run 53120802488.
- The pictures are made by the program: `benchmarks/screens32/shoot.py OUT LANGUAGE KODAK RAW [scene]`, then `client_page.py CHROME FOLDER...`. The Kodak pictures are not in the repository; the RAW samples come with `scripts/fetch_raw_qa.py` and `fetch_new_cameras.py`; the models of a full package have to be in `tone_relay/assets/models`. About four minutes a language. For a new version: take them again and give the folder its number.
- Next version: in English the range of 光學擴散 says "Fit" (the translation of 全圖 belongs to the zoom button).
- After v3.2.0 is public: README and `docs/readme` to `main`; the update centre against the public release.

# 藍柔, 橘柔, 綠柔 in 3.2; 3.2.0 was held for them (2027-01-01)

- Owner 09:51 (Tokyo): 3.2.0 is not pushed for now; three coloured soft filters first, then the whole deep test. Ledger `colour_mist_32`, account `docs/studio/COLOUR-MIST-3.2.md`. The packaging run was cancelled: no draft, no tag.
- The maker's pictures the filters were measured on are not in the repository and must not come into it, nor anything made from them. The program names no maker and claims no equality.
- `colour_mist.field` takes the frame as it is at that point (new sky, petals, lamps, parts of a match), at 1100 px out of glow2's copy. Three rules say what is a lamp; change one and look at a bright room, a white page and a blue sky at its end as well (`benchmarks/colour_mist32.py scenes`).
- A line of a row that holds the height of that row is a `widgets.RowLabel`: Chinese text is 3 px higher than Latin.
- A file that another program may be saving is asked for its state with `photoshop._state`, not with `os.stat`, when that is done again and again: on Windows `os.stat` opens it, and a save that replaces it is refused.
- **Apple-silicon hosts**: of 260 jobs between 2026-12-16 and 2027-01-01 that waited for one, the share given up after 15 minutes was 4 % from 12 to 15 h Tokyo time, 16 % to 18 h, 18 % from 9 to 12 h, about 30 % from 18 to 24 h and about 40 % from 0 to 9 h. Push what needs all four hosts between 12 and 18 h (owner's idea, 13:03).
- To package: run 53120802488 at `cf7f2d2` is green on all four hosts (any later change of the program or the tests needs a new one); its number and commit into `release-32.yml`, the owner's word, then a push to `release/3.2.0` with the marker.

# 3.2.0, Build 32000: draft under way (2027-01-01)

- Owner 06:32 (Tokyo): 「你先打草稿」: a draft, not a publication. Ledger `release_320`. Notes `docs/studio/RELEASE-3.2.0*.md`, workflow `release-32.yml` (push to `release/3.2.0` with the marker in the message; makes a draft, never publishes).
- Its job `tested` wants a qa-28 run of this very program that passed on all four hosts: put its number and commit into the workflow first. Apple silicon often finds no host: re-run the failed jobs when the run has ended.

# 3.2 in one tree (integration/3.2, 2026-12-31)

- Ledger `integration_32`, account `docs/studio/INTEGRATION-3.2.md`. The three rooms, `fix/3.1.1` and the repairs of the deep test (`qa/records`, `qa/window`, `qa/pixels` without its last commit) are merged. New work of 3.2 starts from here; a fault is repaired here only.
- What is looked for once for a photo (`skin_steps._found`) is kept by who asks first. The file of a photo nobody opened asks `retouch.look_first` and looks on the window's frame (`look_on`) when the edit has something of 3.2; an edit of 3.1.0 does not come there and keeps every pixel. A new step that is laid on after the reduction for the preview (as the manual vignetting is) belongs into `light_scene.frame` and into `look_first`.
- Compare pictures of two programs only in one boot of one machine: a host with another CPU gives other pixels for the same program.
- Three heavy runs beside each other need more than 8 GB; `old_edits.py` and `one_picture.py` go on where they stopped.
- Not run: Apple silicon (no host took run 52837905989). Rollback: revert the merges.

# Three chat rooms after 3.1.0 (owner 2026-12-30 09:24, Tokyo)

- Orders and who may change which file: project document `Huewright_待辦指令_3.2_三個聊天室_2026-12-30`; the faults in detail: `Huewright_待辦指令_3.1.1_錯誤修正_2026-12-30`.
- Branches, all from `integration/3.1`: `fix/3.1.1` and then `feature/3.2-output` (room 1), `feature/3.2-library` (room 2), `feature/3.2-portrait` (room 3). `qa-28.yml` runs on a push to them; put `[skip ci]` into a checkpoint that needs no hosts.
- Nobody merges another room's branch except `fix/3.1.1`. The integration is a step of its own, at the owner's word.

# 3.2, room 2: photo management and batches (feature/3.2-library, 2026-12-30)

- Ledger `library_32`; accounts in `docs/studio/CATALOG-3.2.md`, `VIRTUAL-COPIES-3.2.md`, `EVEN-FACES-3.2.md`, `FILTER-SORT-3.2.md`, `STEPS-SNAPSHOTS-3.2.md`, `COMPARE-3.2.md`, `CARD-IMPORT-3.2.md`, `ALBUMS-3.2.md`, `OPEN-RULES-3.2.md`, `GROUPS-3.2.md`, `CLIENT-SELECTION-3.2.md`. From `integration/3.1` @ `5ee92b5`, with `fix/3.1.1` merged in.
- **A photo of the list may be a virtual copy**: its `path` is one that cannot exist. Read `shot.file`, show `shot.title`, keep by `shot.path`; outside of the window `photo_copies.file_of(path)`. Nothing of a copy is written beside the photo. `EditStore` refuses a copy's path in the tables of the photos.
- `EditStore.find_moved` asks `moved_search.py`; a new table with records of photos needs its place there, in `_TABLES`, in the repair and with `left_records`.
- A photo and its copies have one source file: results of `process_batch` are matched by their order, not by the file.
- Undo, redo and a click in the list of the steps go through `history_steps._through_steps`; what a step brings with it (renamed photos, copies) belongs in there, once for each step.
- Snapshots: table `photo_snapshots`, `snapshots.py`. The card import has a journal of its own, `<data>/card-import.sqlite3`. **Nothing below the source of an import may be opened for writing** (a test with an audit hook looks).
- While two photos are side by side (`window.compare.on`) `gallery_open` is true and no photo is opened behind it; keys go through `Compare.takes`.
- A menu for one right click takes a menu of the menu bar in with `addAction(menu.menuAction())`, never `addMenu`.
- How photos were taken is kept in `<data>/facts` (`photo_facts.py`); raise `READER` when what is read changes.
- What follows a photo to a new name goes through `followers.py` (snapshots, places in albums, what the rules gave): a new table of that kind is one `Following` and a name in `edit_state._FOLLOWING`, `photo_prints.FOLLOWING` and `RECORDS`.
- In an album `window.folder` is None and `window.album` is set. A photo whose file is not there (`_is_missing`) is asked for nothing: no thumbnail, no data of the camera, no `.xmp`.
- Settings of a photo that has none of its own come from `beside._settings_brought` alone, which also asks the rules. `Edit.drawn` (its thumbnail shows settings), not `Edit.edited`, says whether a thumbnail is to be made of the settings.
- `window.photos` is what is seen; photos folded away in a group are not in it. Something that is done to the whole list asks `groups.asked(shots, title)`.
- Numbers of `Qt.UserRole` for signs in the grid stand in `photo_grid.py` only: two parts had taken the same (`test_library_seams32.Signs`).
- The page for a client may have no address in it and no script but its own; its first lines say so to the browser. Which number is which photo is in `<data>/client-selections.sqlite3` only.
- `process_batch` gives its results in the order of the photos: the page for the client and the copies depend on it.
- **For the integration, what git does not show:** `encode_state(state, path=...)` of room 1 is wanted where virtual copies are stored (`file_of(path)`), in `EditStore.add_snapshot` and in `open_rules.pack`. The last is kept for all photos of one rule (`rule_gifts`): `frame_change.version_for(path)` belongs into that key, or a RAF and a CR3 share one record. New files of the other rooms that read `shot.path` (`fuji_panel`, `lens_panel`, `photoshop_window`, `camera_look`, `parts_final`) must read `shot.file`. `browse_folder`: `_ordered(_with_copies(beside_their_photos(...)))`. Then run `tests/test_library_seams32.py` first.
- Work that goes on by itself and is light uses `_quiet_job`: `_job` makes the thumbnail that is being drawn in the background begin again.
- Tests: an error in a Qt slot is only printed, the test goes on; eight processes beside each other show here what a slow host shows. Before a window is deleted its workers must be done (`let_go` in `tests/test_steps32.py`).
- For the integration: `compare_view.py` has its own answer to the touchpad; room 3 has `touchpad.slide` and `touchpad.pinch` for that.
- Rollback: revert the merges. 3.1.0 opens the catalog as it is; copies, snapshots, albums and rules are then not seen.
# 3.2 output, room 1 (feature/3.2-output, 2026-12-30)

- Ledger `output_32`, account `docs/studio/OUTPUT-3.2.md` (with a table of what is where), `LENS-CORRECTION-3.2.md`, `WIDE-GAMUT-3.2.md`. `fix/3.1.1` is in it.
- An export goes through `exports.export_targets` (one computed picture) and `_write_rendered` (each file). A new step belongs into the first.
- `edit_state.encode_state(state, path=...)`: who stores a record has to say for which photo; `.cr3`, `.orf`, `.ori` get `frame` 3 (`frame_change.version_for`), all others stay 2.
- `lens_checked.CHECKED`: the only lens corrections of 3.2 that are applied unasked. A new line needs a measurement (`benchmarks/lens32/against_jpeg.py`) and, after a release, a new `frame_change.VERSION`.
- `fuji_panel.CameraColours` uses `shot.path`; with the virtual copies of room 2 it has to be `shot.file`. `browse_folder`: both rooms put photos in their place (`photoshop.beside_their_photos`, the copies).
- Not tried: a real Photoshop.
- Where this branch meets the others (tried with `git merge-tree`, 2026-12-30 22:10 Tokyo, nothing merged). The conflicts are lines to be kept from both sides: imports, `FEATURES` and `feature_levels` in `edit_state.py`, the class line of `MainWindow`. **Four things git does not see:**
  - Room 2 has more writers of records (`save_many`, `_of_copies`, `encode_state(state)` in `edit_state.py`; `open_rules.py`; `snapshots`): each needs `path=` of the photo's file, or an edited `.cr3`, `.orf` or `.ori` is taken for one of 3.1 and loses its lens correction.
  - Room 3 moves people and the parts of a match with the frame (`one_person.moved`, `match_region.moved` in `frame_change.moved`): `lens_move.PLACES` needs `portrait` and `match_regions`, or they stay behind when the lens correction changes. The same for the sky if it has places.
  - Room 2's copies: `fuji_panel`, `lens_panel`, `photoshop_window`, `camera_look` read `shot.path`; that has to be `shot.file`.
  - `browse_folder`: `_ordered(_with_copies(beside_their_photos(...)))`.

# 3.1.1, room 1: fixes and how a photo was taken (fix/3.1.1, 2026-12-30)

- Ledger `fixes_311`, account `docs/studio/FIXES-3.1.1.md`. From `integration/3.1` @ `5ee92b5`. The other rooms merge this branch, and only this one.
- How a photo was taken comes from `capture_info` alone: `cached(path)` on any thread but the interface's, `remembered(path)` on that one. Do not read EXIF in another place.
- `imaging.FULL_NAME_XMP` (`.dng`, `.ori`): RAW files whose settings are not in `NAME.xmp`. Ask `adobe.is_camera_raw`, not `RAW_EXTS - {'.dng'}`.
- Closing: `closing.WorkAtClose._may_close`. A new kind of work that must not vanish at the close goes in there. A test that closes a window while a repair runs replaces `window._ask_repairs`.
- The mask overlay is kept by what it shows (`desktop._grade_tint`, two of them). Something new that changes the coverage of a mask must be in `grade_choices.mask_shape`.
- Reproduce, from `tests/`: `python -m unittest test_capture_info32 test_capture_line32 test_closing_repairs32 test_file_names32 test_mask_key32 test_ori32 test_small_photos32 test_strip_selected32 test_value_column32`.
- AI selections and the regions of the content guard are found on the frame before 細節 › AI 降噪, in the window and in the file. A new way to change `optics` goes through `denoise_order.settled` (an edit) or `.pasted`. `Optics.denoise_order` 1 (3.1.0) is not written; 2 stands in the record with `features: {selections: 2}`, which 3.1.0 names as something newer and leaves alone.
- Creative Rays: `PreviewRenderer.render` puts `_rays_waiting` into its mattes when the light is at the preview's quality only; `rays_final.py` works the file's out.
- `cameras.one_colour(raw)`: a sensor without colour filters. A new step of the develop that treats colours must leave it alone.
- On macOS `commitDataRequest` comes with every quit: ask `quit_reason.ordinary()`.
- Tests: the suite counts a skipped test as failed. A test that needs samples, an earlier version or a system is not there without them (`del` at the end of the module). Do not wait with `QTest.qWait` for work on another thread: it takes that thread nearly all of its time.
- Rollback: revert the merges; an edit with `denoise_order` 2 is then exported as 3.1.0 would.

# 3.2, room 3: persons and picture (feature/3.2-portrait, 2026-12-30)

- Ledger `portrait_32`; accounts `docs/studio/PORTRAIT-3.2.md` (overview, touchpad) `docs/studio/PEOPLE-3.2.md`, `COLOUR-TEMPLATES-3.2.md`, `SKY-3.2.md`, `EYE-MAKEUP-3.2.md` and `SCENE-EFFECTS-3.2.md`. From `integration/3.1` @ `5ee92b5`, `fix/3.1.1` merged in.
- Single persons: `Retouch.people`, `Reshape.people`, `PortraitV2.people`, and `'@x,y'` in `EditSettings.match_regions`. Places are in the developed frame (before turns, mirror and crop), as strokes are. Empty: not written. Ask `match_region.who(parts)` and `at(parts, place)`, never read the text yourself.
- Settings of single persons never go to another photo: a new way to copy settings must go through `copy_settings.chosen` or `one_person.on_another`.
- The persons of a photo come from `one_person.of(analysis)` only, so that window and file have the same.
- Two fingers on a touchpad: a new view that zooms asks `touchpad.slide(event)` before it takes a wheel event for a wheel, and `touchpad.pinch(widget, event)` in `event`.
- `benchmarks/portrait_samples/` is not part of the program (samples for the owner). Face Form (`face_form.py`) is.
- Another sky (`sky.py`, `Optics.sky`): a caller of `render_color` gives `sky=`; `exports.py` has its entries (`sky.facing`, `skied`, `sky.plan`). They have to go along when `feature/3.2-output` splits that file. A sky photo that is gone stops an export and says which.
- Petals, snow, sparks and rain (`scene_effects.py`, `Optics.scene_effects`) go beside the sky: `render_color(effects=)`, `scene_effects.facing` (it does `sky.facing` first), `scene_effects.plan`.
- What is kept in the coordinates of the photo goes through `frame_change.moved`; `lens_move.places` of `feature/3.2-output` needs the same at the integration: the `people` of `Retouch`, `Reshape` and `PortraitV2`, the `'@x,y'` of `match_regions`, `sky.places` and `sky.moved`.
- Make-up of the eyes (`eye_look.py`) is not the older slider `eye_makeup`, which stays as it was.
- `parts_final.py` works as `rays_final.py` does: the preview first, the nearer picture behind it. Whoever adds to what a preview is made of has to hand it to both.
- `qa-28.yml` on this branch asks for all four hosts, as the orders say (section 1); the other feature branches keep three.
- Reproduce, from `tests/`: `python -m unittest test_one_person32 test_touchpad32 test_face_form32 test_parts_final32 test_colour_templates32 test_sky32 test_eye_look32 test_scene_effects32`. Rollback: revert the merges; 3.1.0 reads the records and shows everybody alike.

# 3.1.0, Build 31000: published 2026-12-30 (tag v3.1.0 @ 7607cbe). New work starts from `integration/3.1`

- Owner 23:48 (Tokyo): 「現在發佈v3.1吧」. Ledger `release_310`. Notes `docs/studio/RELEASE-3.1.0*.md`, workflow `release-31.yml` (push to `release/3.1.0` with the marker in the message; makes a draft, never publishes).
- Its job `tested` wants a qa-28 run of this very program that passed on all four hosts: put its number and commit into the workflow first.
- The packages are checked with real RAW files of raw.pixls.us. That server has been silent since 2026-12-29 13:00 (Taipei), and was for months in 2024. The fifteen files the hosts need (all CC0) are therefore on the branch `qa/raw-samples` (orphan, 400 MB, nothing of the program; `MIRROR` in `scripts/fetch_raw_qa.py`), asked only when the server is silent, with the same SHA-256. The owner left the choice to us (2026-12-30 01:09, Tokyo). He can delete the branch once 3.1.0 is public; the scripts then ask raw.pixls.us only.

# 3.1, all of it in one tree (integration/3.1, 2026-12-29)

- Ledger `integration_31_all`; account in `docs/studio/INTEGRATION-3.1.md`, second part. Merged at the owner's word (15:38 Tokyo): `feature/3.1-relight-stage2`, `feature/3.1-portrait-stage2`, `feature/3.1-sidecar`, `feature/3.1-culling-a`. **New work starts from here; faults are fixed only here.**
- Open before any package: a run on Apple silicon (`bash scripts/test_on_mac.sh` on the owner's M4, or "Re-run failed jobs"), the tests with RAW samples on the hosts once raw.pixls.us answers, the version number, release notes and README.
- Code that works out the photo's colours for itself must ask the plan of a match on parts (`RegionPlan.whole` or `.mix`): with parts the cube is the edit without the match.
- A new item of a mask goes into `mask_grade.added`: photos with it get their AI mask from the frame before the noise reduction, in the file as in the window.
- `Light.beam_rule` 2 (new lights) gathers a near-parallel beam exactly; rule 1 is P8 to the bit and must stay for stored lights (`tests/test_creative_rays24.py`).
- Rating, label and flag of a photo and its `.xmp` are put together by `sidecar.joined`, each for itself, against what both had when last in step (`Ledger` table `marks`). Never write a mark into a file that was not looked at (`sidecar.unseen`).

# 3.3 portrait, part 2: eye veins, match on parts, mask items (feature/3.1-portrait-stage2, 2026-12-29)

- Ledger `portrait_cosplay_2`; account in the second half of `docs/studio/PORTRAIT-COSPLAY.md`. From `integration/3.1` @ `4653e9e`. Not merged, not packaged. Part 3 is not ordered; stray hair is on hold (owner).
- New fields are left out of a record at their defaults: `Retouch.eye_veins`, `EditSettings.match_regions` (and `Match.parts`), `LightMask.texture`, `.clarity`, `.wheels`. Compare with `benchmarks/portrait_cosplay/former_edits.py` before a change to `imaging.py`, `preview.py`, `exports.py`, `color.py` or `edit_state.py`.
- The colour tuple of `PreviewRenderer.render` has a seventh value, the parts; six still work. With parts the cube given to `render_color` is the edit *without* the match, and `match_region.RegionPlan` lays the match on.
- The parts of a photo come from `match_region.on_photo` only (the shared frame, `light_scene.found`), or preview, 100 % view and file differ. A fit belongs to `Match.parts`; `desktop._fit_parts` makes it part of the step that chose the parts.
- `eye_veins` runs in both retouching methods, from the same `Analysis`.
- The natural portrait stays without the red-eye step (left to the agent by the owner, 2026-12-29).

# 3.1: the settings of a photo beside it (feature/3.1-sidecar, 2026-12-29)

- Ledger `sidecar_31`; account in `docs/studio/SIDECAR-3.1.md`. From `integration/3.1` @ `4653e9e`, not merged back.
- Store edits through `_mark_saved` and marks through `_marks_changed`: the catalog first, then the file (`beside._write_beside`). A place that writes to the catalog by another way leaves the file behind.
- Ask `sidecar.find(photo)` for the file of a photo, never `with_suffix('.xmp')`: that is another photo's for a JPEG and for the second of two RAW files.
- `tr:State` is our record in a file whose Camera Raw settings are ours; `tr:Edits` where they are another program's. Never write both. 3.0.1 knows the first only.
- A window test that looks at what is in the photo folder now finds `.xmp` files there.
- Reproduce, from `tests/`: `PYTHONPATH=.. TR_RAW_NEW=<folder of RAF> python -m unittest test_sidecar31 test_beside31`.
- `qa-28.yml` runs on pushes to this branch, on three hosts (no Apple silicon on feature branches).

# 3.1 culling, part A: look at the eyes (feature/3.1-culling-a, 2026-12-29)

- Ledger `culling_a_31`; account in `docs/studio/CULLING-3.1.md`. From `integration/3.1` @ `4653e9e`. **Part B (the program judges the focus) is set aside by the owner**: no text here may say whether an eye is sharp.
- `eyes_camera.py` reads the camera's JPEG and focus point with small reads, `eyes.py` finds, cuts and keeps (`EyeStore`, `<data>/eyes`, never the catalog), `eye_view.py` is the window (`MainWindow.eyes`); `desktop.py` has only the connections.
- `Found.source` is never 'camera' yet: no RAF with the camera's own eyes was at hand. `python benchmarks/eyes31/camera_faces.py <folder>` prints, for files with people, how far the camera's eyes lie from those found; with a few such lines they can be switched on in `eyes_camera.py`.
- Raise `eyes.VERSION` when the search changes: what was found is searched again, places chosen by the user stay.
- The limits of the search stand on 601 photos looked at one by one (`benchmarks/eyes31/measure.py`); do not tune them to single photos.
- Keys Y, N, Shift+Y are this program's own (Lightroom for the desktop has none there; Lightroom Classic has).
- Reproduce, from `tests/`: `python -m unittest test_eyes31`, `python -m unittest test_eye_view31`. Taking it back: revert the branch; nothing it keeps is read by anything else.

# 3.1 integration: lens, portrait part 1, lamps version 2, adaptive colour (integration/3.1, 2026-12-29)

- Ledgers `integration_31`, `adaptive_colour_31`; accounts in `docs/studio/INTEGRATION-3.1.md` and `docs/studio/ADAPTIVE-COLOUR-3.1.md`. **New work for 3.1 starts from this branch**, not from the three feature branches: the faults found between them are fixed only here.
- A setting that names a method or version (`Retouch.method`, `light_model`, `lens_kept`) goes along wherever settings are copied: `copy_settings.chosen`, `portrait_for`, `BatchPhoto`, `light_scene._content`. That is where all severity 1 faults were.
- `RawOptions.adaptive` (LOOK_FIELDS) is left out of a record at its default; a new develop option must do the same, or the thumbnails and matches of every photo are made again.
- `export_photo` without an analysis looks for people on the window's frame when the retouch is of method 2; method 1 keeps the full-size frame and its pixels.
- Pushes to `integration/3.1` run `qa-28.yml` (tests only). Records alone: `[skip ci]`.

# 3.1: lens corrections from Sony, Nikon Z and Panasonic files (feature/3.1-lens-embedded, 2026-12-28)

- Ledger `lens_embedded_31`; account in `docs/studio/LENS-CORRECTION-3.1.md`. From `fix/3.0.1-new-cameras` @ `0936279` (the program of `v3.0.1`).
- `lens_makers.py` reads the numbers, `lens_profile.py` applies them. What `lens_makers.info` announces is what `read` can give; keep the two in step.
- A record without `frame` 2 is from 3.0.1 or earlier: `frame_change.keep_lens`. **Whoever makes the program read numbers it does not read now (Sony's vignetting, Olympus, Canon) needs `frame` 3 and a rule for those files**, or edited photos move.
- Reproduce, from `tests/`: `PYTHONPATH=.. TR_RAW_LENS=<folder of ARW, NEF, RW2> TR_RELEASED=<tree of v3.0.1> python -m unittest test_lens_makers31 test_lens_records31 test_lens_correction25 test_lateral_ca28`.
- Off for a run: `TONERELAY_LENS_CORR=0`. Taking it back: revert the branch; 3.0.1 reads the records made here.

# 3.3 portrait, part 1: what was wrong with the retouching (feature/portrait-cosplay, 2026-12-28)

- Ledger `portrait_cosplay`; account in `docs/studio/PORTRAIT-COSPLAY.md`. From `fix/3.0.1-new-cameras` @ `0936279`, never from `main`. Part 2 (veins, match on a part, mask items) waits for the owner's yes.
- `Retouch.method` says which steps a photo gets: 1 those of 3.0.1, 2 `stray_hair.py` and `skin_steps.py`. A record without the field is 1 and is written back without it. Build a `Retouch` with `replace`, or hand `method` on; ask `portrait.in_use`, not `!= Retouch()`.
- Anything that changes method 2 after its release needs method 3. Method 1 must keep every pixel: `benchmarks/portrait_cosplay/former_pixels.py`, once with a tree of `v3.0.1`, once with this one.
- What method 2 finds on a photo lies in `Analysis.found`, found on a frame of 1560 px: hand the same `Analysis` to preview, 100 % view and export.
- `frame_change.VERSION` is not touched.
- Reproduce: from `tests/`: `python -m unittest test_portrait_method33 test_stray_hair33 test_skin_steps33`.

# Relighting version 2, stage two: glow and the rays panel (feature/3.1-relight-stage2, 2026-12-29)

- Ledger `relight_v2_stage2`; accounts in `docs/studio/GLOW-V2.md` and `docs/studio/RELIGHT-V2.md`. From `integration/3.1` @ `4653e9e`. Not merged; the owner looks at the pictures before stage three.
- `Optics.glow_model` (1 is not written) covers the photo's own glow AND the halation of its film look. An edit goes through `glow2.settled`, a paste through `glow2.pasted`: a new place that sets glow or a film look must ask one of them.
- Version 1 (`imaging._spatial_maps`, `bloom.py`, `optical_diffusion.py`) must keep every pixel; it sees `glow2.without(optics)`.
- Rays: new fields go into `Scene.more`, beside the scene. 3.0.1 refuses a scene with a field it does not know and draws no rays at all.
- `creative_rays.idle_controls` says which sliders do nothing; the test compares it with the engine for every mode and look.
- `frame_change._rays` must look for the lights in `scene.get('scene', scene)` before `frame` becomes 3.
- `tests/upgrade24_smoke.py` now expects the way to 多光源: against the published 3.0.1 use the script of its own tag.

# Relighting version 2, stage one (feature/relight-v2, 2026-12-28)

- Ledger `relight_v2`; account in `docs/studio/RELIGHT-V2.md`. From `0936279`. In `integration/3.1`; the owner has looked at stage one.
- Version 1 (`relight.py`, no `light_model` in the record) must keep every pixel. Before a change to `imaging.py`, `preview.py`, `exports.py` or `depth.py`: render stored records with this tree and with `v3.0.1`, compare SHA-256.
- Version 2 is `relight2.py`; the depth and the matte come from `light_scene.for_photo` / `for_screen` only, or the preview and the file differ again. The relief always uses the small subject network, a scoped lamp the chosen one.
- `relight2.without_lamps(optics)` is what the code of version 1 may see. A new place that reads `studio_lights` must ask for the version.
- `azimuth` is where the light comes from for every kind in version 2; `light_scene.turned_about` converts (upgrade, handles).
- The panel's entry is open since 2026-12-29 (owner): `studio_controls.ENTRY`; `HUEWRIGHT_RELIGHT_PANEL=0` closes it.
- Rollback: revert the branch commits.

# 3.0.1: cameras newer than the decoder (fix/3.0.1-new-cameras, 2026-12-27)

- Ledger `new_cameras_301`; accounts in `docs/studio/NEW-CAMERAS-3.0.1.md` and `docs/studio/DECODER-3.0.1.md`. From tag `v3.0.0`, never from `main`. Do not reuse or move that tag.
- Every RAW is opened through `imaging.open_raw` (a `cameras.CameraRaw`) and, after `unpack()`, `raw.calibrated(path)`: a new place that opens a RAW must do the same, or it has LibRaw's colours, black level and margin. `imaging._unpacked_raw` does both and goes to the helper for what LibRaw refuses.
- A camera LibRaw knows must keep every pixel. Before a change to `cameras.py` or `cameras.json`: develop known cameras with this tree and with `v3.0.0`, compare SHA-256.
- `assets/cameras.json` is written by `scripts/make_camera_data.py`; raise `VERSION` there when a matrix changes (thumbnails and kept AI RAW results are named by it).
- A stored edit carries `frame: 1`. One without it may be from 3.0.0 and goes through `frame_change.carry_over`; a new setting with coordinates needs a line there.
- The helper: `python scripts/build_raw_unpack.py --check` (each host builds its own; not in the repository). `TONERELAY_RAW_UNPACK=0` turns it off.
- White dots in an even sky (Legacy, look 'standard'): `raw_develop._calm_steps`. Its ranges are wide on purpose, so that preview and export are corrected alike; do not tune them to single files. Reproduce: `test_tone_steps301`; off with `TONERELAY_TONE_STEPS=0`.
- "支援 X-T6" may not be written before a file of one has been seen (owner).
- Packages (owner 19:18): branch `release/3.0.1`, `release-301.yml`, a push with `[release-301]` in its message; it ends in a DRAFT `v3.0.1` with exactly four ZIPs. The suite is not run there: its job `tested` compares the program with the commit of a finished qa-28 run (numbers at the top of the workflow). Published by the owner on 2026-12-27 21:44; `main` has the README of 3.0.1 (178992c), and only that: the source of a release is its tag. Do not move or reuse `v3.0.1`. When no Apple-silicon host took the job: "Re-run failed jobs".
- Reproduce: `python scripts/fetch_new_cameras.py <folder>`, then from `tests/`: `TR_RAW_NEW=<folder> TR_RAW_PACKED=<folder> python -m unittest test_new_cameras301 test_frame_change301 test_camera_window301 test_raw_unpack301`.

# 3.0.0: the release is called 3.0.0, and the classic workspace is gone (wip/integrate-2.8, 2026-12-26)
- Owner, 2026-12-26 10:02-10:04 (Taipei): only the simple workspace stays ("經典的那個反應都不太好"); the release is 3.0.0, not 2.8.0. `2.8.0 · Build 20810` was never published: testers' builds only. Now `3.0.0 · Build 30000`.
- Renamed: `.github/workflows/release-28.yml` -> `release-30.yml` (branch `release/3.0.0`, trigger `[release-30]` in a commit message or a manual run, draft `v3.0.0`), `docs/studio/RELEASE-2.8.0*.md` -> `RELEASE-3.0.0*.md`, `docs/readme/2.8` -> `docs/readme/3.0`, the RAW look "2.8 之前" -> "3.0 之前" (stored as `camera`, unchanged). `qa-28.yml` (tests only, pushes to `wip/integrate-2.8`) keeps its name. Where the sections below say `release-28` or `v2.8.0`, read `release-30` and `v3.0.0`.
- Still paused: no push with `[release-30]`, no draft, no publishing until the owner says so. "Studio 3.0" is NOT the research lines called RAW Engine 3.0, Unified Engine 3.0 or AI Color Matching 3.0 in the project documents; none of them is in this release, and the release notes must not suggest it.
- Workspace: `tone_relay/workspace.py` has the rails only (`MODES`, `DEFAULT_MODE` are gone); `MainWindow` has no `workspace_mode`, `_set_workspace_mode`, `mode_switch`, `mode_actions`, `model_library_button`. The tab row `workspace_tabs` stays, never shown: `self.nav` says which page is open. A stored `workspace/mode` is ignored; the folder panel's state is `workspace/simple/folders`.
- Owner 12-26 18:20, five additions (ledger `release_30`, `owner_1820`):
  - Catalog backups: `EditStore.backup()` is called 8 s after the start from `desktop.main` only (`MainWindow._backup_catalog`, on `save_pool`), so test windows make none. `_repair` calls `_refill`: salvaged rows win, the copy only adds. Reproduce: `test_catalog_backup30`.
  - File windows: every caller goes through `tone_relay/file_dialogs.py` (same names and answers as QFileDialog's static functions). Do not call `QFileDialog.get…` directly: the setting would not reach it. `set_own` also sets `AA_DontUseNativeDialogs` (the colour window). Reproduce: `test_file_dialogs30`.
  - One window: `one_window.OneWindow` (lock file `window.lock` beside `Data`, socket name from that folder). Not used with `TONERELAY_STARTUP_CHECK`. A holder of the lock that does not answer within 5 s is taken for hung and the start goes on; one that was started less than 60 s ago is waited for until then, and one that answers `closing` for up to 90 s, after which this start takes its place. PySide's `QLockFile.getLockInfo()` is `(pid, host, program)`, without Qt's bool. Reproduce: `test_one_window30` (starts real processes).
  - Files changed by another program: `catalog.changed` photos are asked about once a session. **A test whose photo is written again after its edits were stored must replace `window._ask_changed` as it replaces `_alert`**: the question is a modal box, and unanswered it held one part of the unit run for its 25 minutes (run 51936402144, `test_same_scene233`). `_ask_changed` is that seam; `_apply_changed` stores them again, which moves the old record to `unread_edits`. Reproduce: `test_changed_apply30`.
  - XMP versions: `save_raw_sidecar(source, state, history)`; without a history, or when it fails, the `.bak` beside the file is written as before. `XmpHistory.take_in` removes only `<sidecar name>.<8 characters>.bak`. Reproduce: `test_xmp_history30`.
- Unattended unit runs: `harness/tools/verify.py` sets `HUEWRIGHT_MODAL_LIMIT=600` (a question opened through `i18n.exec_localized` that nobody answers is cancelled after ten minutes and named: `UNANSWERED MODAL WINDOW ...`) and runs each part with `-X faulthandler`; a part that ends without unittest's report leaves `ended with code N without a report` and its last 40 lines. Both show up as annotations of the run.
- Release preparation (owner 12-26 22:50: "現在開始準備發佈"): `release/3.0.0` is pushed with `[release-30]` for the packages and the DRAFT. Making it public is a separate yes. A new run of the workflow deletes the earlier draft with everything in it, and makes it again. All four ZIPs come from the workflow (owner 23:42); when no Apple-silicon host took the job, "Re-run failed jobs" builds that ZIP and the source and makes the draft with all four.
- Repairs (owner 12-26 12:00): `MainWindow._prepare_repair` runs in `repair_pool` (a thread of its own) and applies to its `shot` whether or not it is shown; what must hold is `as_asked()` (same file signature and settings), not the count of previews. `RemovalPanel.detached` holds the repairs whose photo or page was left (`_detach`, `_attach` on return, `_ended_away`, `stop_all` at close). LaMa answers are in the content-addressed `repairs-v1` cache, which is why the return to the photo is immediate. Reproduce: `python -m unittest test_removal_resume30` (from `tests/`).
- XMP beside a RAW later than the catalog's record: `adobe.later_sidecar_settings(path, EditStore.saved_at[path])` in `_load_source`, asked by `_tell_sidecar` once a session; "keep" stores the record again so that it is later than the file. `EditSettings` compares by identity: use `says_the_same`. Reproduce: `test_sidecar_differs30`.
- Colours out of range: `color.lab_to_rgb` has two margins on purpose (1e-4 to tell, 1e-6 to stay within); `tests/test_gamut30.py`.
- Removal brush: `removal.encircled` decides what a stroke goes round by its painted width, closes a small gap between its ends, and `removal_panel._edge_point` lets a ring pass the edge of the photo.

# 2.8.0: `faulthandler.enable(all_threads=True)` is not for Windows (release/2.8.0)

- Ledger `windows_dialog_crash_28`. On Windows the handler runs for handled structured exceptions too (a native file dialog raises hundreds). `desktop._enable_crash_log` asks for the excepting thread alone there and `_watch_unhandled` writes all threads at a real crash.
- A session log full of `Windows fatal exception: code 0x8001010e` lines without stacks is the file dialog, not a crash. A crash has `Unhandled Windows exception` after it.
- `tests/test_crash_log28.py` (`Session`) runs on Windows only.

# 2.8.0: masks have components (release/2.8.0)

- Ledger `lightroom_parity_28`. `LightMask.coverage(..., operand=)` takes the second value of `matte_inputs`, which is a tuple (legacy operand, parts' mattes) once a mask has parts: always go through `matte_inputs` (the window: `_light_matte_inputs`, which keeps the softened AI selections during a drag).
- A drag on the photo that changes a mask (drawing, a handle, a brush stroke) is `_light_drag_step` under `self._light_gesture`; `_cancel_grade_tool` undoes one that is in progress and puts the mask brush down (`canvas.brush == 'light'`).
- Reproduce: `python -m unittest tests.test_mask_live28 tests.test_mask_parts28 tests.test_live_scopes28` (from `tests/`, offscreen).
- Rollback: revert the commit; settings written with parts or a brush mask then lose those (an earlier build reads the rest).

# 2.8.0: never `faulthandler.dump_traceback_later` in the editor (release/2.8.0)

- Ledger `stall_watch_hang_28`; the account is the docstring of `tone_relay/ui_watch.py`. Its watchdog thread can spin for ever on macOS and whoever re-arms or cancels it then waits for ever, with the GIL. Use `ui_watch.Watchdog` (or `ui_watch.stacks()`) for stacks; `faulthandler.enable` for crashes is fine.
- `StallWatch` keeps the frame that runs the event loop (`_loop`) to tell an idle interface thread from a held one: compare frames by identity, never by `id()` (a frame object's address is reused at once).
- The other branches (`trial/huewright-2.5`, `feature/film-frame-crop-2.8`) need this commit before their next build.
- Reproduce: `python -m unittest tests.test_stall_watch28 tests.test_ui_watch25 tests.test_raw_open25`.

# Release 2.8.0 (release/2.8.0, from 5256c22)

- Ledger `release_28`. A push with `[release-28]` in its message runs `release-28.yml`, which ends in a DRAFT v2.8.0 (it replaces an older draft, never a published release). Publishing: `gh api -X PATCH repos/BC8051/Huewright-Studio/releases/<id> -F draft=false`, only with the owner's word.
- After publishing: README.md, README.zh-CN.md, README.en.md and docs/readme/2.8 go to `main` (it keeps the Build 20009 source; do not merge the release branch).
- `Fold` headings are whole messages ('▾  效果'), because '效果' alone is the edited view. New interface text needs `en` and `zh-Hans` in ui_strings.json: `tests/test_languages28.py` fails otherwise. Long English widens a panel and cuts its sliders: keep check-box labels under about 40 characters.
- Rollback: revert the commit; no catalog or settings format changed.

# 2.8 fixes of 2026-12-24 (integrate/2.8-fixes -> trial/huewright-2.5)

- Ledger: `fixes_28_request` and the entries it names. Agents' full reports are not in the repository (they contain numbers from private photos only, but live in the work environment); the ledger carries the substance.
- One pass is the X-Trans default (`libraw_threads.xtrans_passes`); `TONERELAY_XTRANS_PASSES=3` or the menu switch gives the former pixels. Kept AI RAW denoise answers are named with the pass count.
- JPEG 99 / 100: `exports.jpeg_tables`. Empty `_JPEG_TOP` to go back.
- 原圖 / 比較 never have the AI RAW denoise (`desktop._comparison_options`); `Edit.compare_options` says what the comparison frame was developed with: compare it before reusing that frame. `Photo.ai_missing` marks a frame developed without the model.
- Guide lines: `Canvas.guides`, `guide_at`, `remove_guide`, signal `guides_edited`; Delete goes through `crop_tool._delete_pressed` while `guide_draw` is on.
- `geometry.redistort` is an on-screen approximation only; nothing stored comes from it.
- Background thumbnails: `look_thumbnail.render`, started from the window's idle looks; anything new that keeps a window busy must count as "not idle" there, and nothing may start once `MainWindow.closed` is set. `TONERELAY_BACKGROUND_THUMBS=0` switches it off.
- The histogram gets the frame through geometry and crop (`_show_histogram`, `_follow_histogram`); scopes still get the whole frame.
- Coloured dots: `raw_clean.LONE`, `NEIGHBOURS`, `REACH`, `_backing`; `LONE = 1` is the former colour-noise step. Lateral CA: `lens_profile.find_fringes` right after LibRaw, handed to `lens_profile.apply(..., fringes)`; mode `embedded` only; `TONERELAY_LENS_CA=0` off; a full-size frame gets 0.7 of the measured line. Keep the luminance held when touching it (two existing luminance tests depend on it).
- Looks: `raw_engine.LOOKS` has five ids ('standard' default, 'scene', 'scene_soft', 'scene_wide', 'camera'); the owner has not chosen a default yet (ledger `look_tone_28`). Switching it means `RawOptions.look`, the selector's order and names, and the default assertions in `test_raw_look25`, `test_noise_sliders25`, `test_scene_look28`; a record without a look must keep decoding to 'standard'. `raw_exposure.lift` reads the RAF's stated exposure.
- Hosted unit run: `beta-24.yml` calls `harness/tools/verify.py --parts 4` (ledger `unit_run_in_parts_28`): as one process the suite outgrew the Ubuntu runner's memory, because closed test windows keep their pictures. Open: let a closed `MainWindow` release its photos, frames and renderers; then one process is possible again.
- Reproduce: `TR_RAW_QA=<fixtures> python -m unittest discover -s tests -p "test_*28.py"`.
- Rollback: revert the merge of the branch concerned; no catalog or settings format changed (new look ids are read as unknown by an older version).

# 2.5 AI RAW noise reduction, plain backdrop, clothes (feature/ai-raw-denoise-2.5) — pushed 2026-12-24, not merged

- From `trial/huewright-2.5` @ `7fe0bbd` with `feature/lightroom-keys-2.5` @ `8d47822` merged; see `TASK_STATUS.json` → `ai_raw_denoise_25`, [AI-RAW-DENOISE-2.5.md](docs/studio/AI-RAW-DENOISE-2.5.md) and [SURFACES-2.5.md](docs/studio/SURFACES-2.5.md).
- The network must see the frame before any other noise step, and its residue must be judged by the noise of its input: `raw_denoise.settle` passes `raw_clean.noise_curves(input)` to `finish(..., curves=)`. Measuring on the answer looks right on a crop and leaves colour mottling on a whole night photo.
- Raise `raw_denoise.RECIPE` when anything between the interpolation and the cached result changes; add a setting to the key in `imaging._develop` when the network's input starts to depend on it.
- `ModelVersion.consent` marks weights whose terms the user has to accept; `ask_consent` guards both ways to the download. Never add such a model to `FULL_PACKAGE_MODELS` or a quality profile.
- `RawOptions.ai_denoise` is the last field; the develop dialog hands `DETAIL_FIELDS` on by position.
- `surfaces` computes on the 1250 px frame `retouch._adjustment_maps` uses and keeps its amount-independent parts on the `PortraitSegments` object.
- Reproduce: `TR_RAW_QA=<fixtures> python -m unittest tests.test_raw_denoise25 tests.test_surfaces25`. The bundled models come from `scripts/stage_test_assets.py`.
- OpenCV 5 breaks `raw_clean.repair_outliers` (`findNonZero` returns another shape); stay on the pinned 4.13.
- Rollback: revert the branch commits. Records keep unknown fields harmlessly: an older version reads the photo without the three settings.

# 2.5 colour noise, hot photosites, cut at black (feature/raw-colour-noise-2.5) — pushed 2026-12-23, not merged

- From `fix/2.5-grid-open-raw` @ `b89f9d5`; see `TASK_STATUS.json` → `raw_noise_25` and [RAW-NOISE-2.5.md](docs/studio/RAW-NOISE-2.5.md). Newest 2.5 line: it contains the grid, green-preview, one-pass switch and timing-line work.
- `raw_develop.develop_camera_raw` calls, in this order: `raw_clean.repair_outliers(raw, hot_pixels)`, `raw_clean.lift_darks(raw, wb_gains, SRGB_TO_PROPHOTO)`, LibRaw, `raw_clean.finish(image, floor, colour_noise, luma=PROPHOTO_LUMINANCE, coarse=3 or 4)`, then the tone curve. Both functions before LibRaw write into the decoder's buffer: one develop per opened RawPy object (a second half-size develop of the same object gives other green values anyway).
- A change to LibRaw's arguments (white balance, highlight mode, output space, black or white level) must be matched in `lift_darks`, which repeats LibRaw's scaling and white-level rule; `tests/test_raw_clean25.WithLibRaw` checks the two against each other through LibRaw.
- The two noise amounts and the hot-pixel strength (`raw_engine.CLEAN_FIELDS`) are RAW options set from the 細節 panel (`MainWindow.noise_knobs`, `_raw_noise_changed`): a change is a develop change, handled like a RAW white-balance change (`_same_frame` keeps the canvas). A new develop setting of that kind must be added to `_same_frame`, to the develop dialog's carried values, to `edit_state.decode_state` and to the fields `same_scene.decode_digest` leaves out at their defaults.
- Colour is smoothed as (channel - luminance) / (luminance + EASE), never as a plain difference; the noise line follows the quiet brightness ranges. Both have a test named after the photo that showed why.
- Reproduce: `TR_RAW_QA=<fixtures> python -m unittest tests.test_raw_clean25`; `python benchmarks/raw_noise/before_after.py out.json <RAW...> [--reference <folder of another converter's JPEGs>]`.
- Export dialogs (2.5): `MainWindow._ask_export` shows `export_simple.SimpleExportDialog` or `desktop.ExportDialog` by the stored `export/interface`; both leave `formats`, `workers`, `converter`, `folder`, `filename`, `take_reference`, `take_portrait` and `switch_to`. A test that patches one of them must select it first. `export_photo(developed=)` may be given the window's full-size frame; it is only read. Record: `docs/studio/LR-PARITY-2.5.md`.
- Looks (2.5, `feature/lr-parity-2.5`): `RawOptions.look` and `sharpen` are develop settings like the noise amounts (`raw_engine.CLEAN_FIELDS`, in field order: the develop dialog hands them on by position). `develop_camera_raw`'s own defaults are the former look without sharpening; `RawOptions` chooses `'standard'` and 0.4. The `'camera'` path (`_tone_curve` without `_refit` and `_shoulder`, `_tone_stripe`, the turned analysis image) is kept as it was on purpose: do not route it through the faster `'standard'` code without the owner, its pixels are the promise of the switch. `same_scene.decode_digest` leaves the look out only while it equals `raw_engine.FORMER_LOOK`.
- Tuning the look: constants at the top of `raw_develop.py` (`TOE`, `SATURATION`, `FOLLOW_DARK` / `FOLLOW_BRIGHT`, `SHADOW_COLOUR`, `SHARPEN_*`). They were set against the owner's Lightroom exports and the ColorChecker files, which are private and not in the repository; the numbers are in `docs/studio/LR-PARITY-2.5.md`. `REFIT_PIXELS` trades the fit's time against its repeatability (1.5 M moved knots by up to 2.4 L).
- False colour (2.5): `raw_clean.suppress_false_colour` works on colour over luminance, like `finish`, and must stay robust rather than mean-keeping: the invented values are large and cut off at the channels' zero, so a mean of them is a wrong colour (a guided smoothing of plain R - Y, B - Y turned gold metal pink in the half-size develop). The full-size and half-size forms differ on purpose (`FALSE_MEDIANS`, the protection of single light or dark pixels); check both when changing either. Its measures, with the private photos they were taken on, are in `docs/studio/LR-PARITY-2.5.md` section 7: a change should be judged on the cord's fine colour and on how much of the other converter's colour edges remain, not on one of them.
- Keys (2.5, `feature/lightroom-keys-2.5`): add a key by adding a row to `shortcuts.COMMANDS` (name, group, title, keys, what it does with the window) and its title to `ui_strings.json`; do not call `setShortcut` elsewhere for a new key. `tests/test_shortcuts25.py` fails when two actions share a key or a title lacks a translation. A single letter never reaches the window while a text field has the keyboard (the field claims it at ShortcutOverride). Deleting: `EditStore.set_deleted` / `deleted`; the only place a file is moved is `LightroomCommands._trash_deleted` (to the system trash, after its own question). `CatalogMark.flag` lives in `photo_flags`, not in `photo_marks`, so earlier versions open the catalog unchanged.
- Edited badge and thumbnails (2.5, `feature/edited-badge-2.5`): every change of a photo's settings must reach `MainWindow._mark_edited` (it does through `_mark_saved`; a new path that sets settings without history has to call it). A thumbnail is tied to the settings it shows by `Edit.thumb_stamp == Edit.edit_stamp`; set an item's icon only together with `thumb_stamp`, and never from a frame that is not the photo's own look (`_own_look`). The kept picture is one file per photo; `look_digest` goes through `decode_state`, so a new setting must survive `decode_state(encode_state(...))` unchanged or its photos lose their kept thumbnails every session.
- AI denoise detail (2.5, `feature/denoise-detail-2.5`): `Optics.denoise_detail` must travel with `Optics.denoise` wherever a denoised frame is cached or compared: use `denoise.denoise_key(optics)`, never `optics.denoise` alone. A new `Optics` field whose default is not 0 needs a rule in `edit_state.decode_state` for records that lack it (here: 0 where the denoise was in use, the default otherwise), or old photos change or count as edited.
- Read-ahead (2.5, `fix/2.5-prefetch-retry`): a load that fails puts the photo in `MainWindow.load_failed`; `_prefetch_neighbours` skips those and does nothing in a window with `closed` set. Anything that starts work on its own (a timer, a single shot) must stop the same way after a failure. When a timing test fails only on the slower hosted runners, first look for work that windows of earlier test modules still do: the hosted job runs every module in one process and `deleteLater` does not remove a closed window there (`/tmp`-style probes used for this are described in the ledger entry `prefetch_retry_25`).
- Crop (2.5, same branch): `EditSettings.crop` is a window on the finished picture, never a change of the frame. Keep it that way: masks, strokes, lights, Lens Blur and Portrait positions are whole-frame fractions and must not be measured from the crop. The only places that use it are `Canvas` (`_window`, `photo_rect`, `image_point`, the clip in `paintEvent`), `exports.export_photo` (`crop_pixels` after `render_color`) and `crop_tool.CropCommands`. Since `feature/geometry-2.5` the window's exports really apply it: they go through `batch.process_batch`, whose `EditSettings` is built by position and had no crop (found 2026-12-24; `BatchPhoto.crop` / `.geometry` carry them now).
- Geometry (2.5, `feature/geometry-2.5`): `EditSettings.geometry` (geometry.py) is one projective transform of the finished picture, applied before the crop: `exports.export_photo` (`apply_geometry`), `_thumbnail_from_preview`, and the canvas, which draws the developed frame through `Canvas._warp()` (a `QTransform`). The tools keep working in the developed frame: `Canvas.photo_rect()` is that frame's place *for the tools*, `frame_rect()` is where the picture is shown, `image_point(widget position)` and `virtual_pos` convert. Anything that paints or hit-tests on the canvas from outside must use `virtual_pos` for pointer positions and paint under `_warp()` (see `removal_panel.RemovalOverlay.paintEvent`, `creative_rays_panel.eventFilter`). The tool is page 8 (`crop_tool.PAGE`); on that page the crop tool is open on whatever photo is shown. Upright (upright.py) writes its result to the sliders. Lightroom's Distortion is not part of that transform: it is `RawOptions.distortion`, applied by `imaging.load_photo` to the loaded frame of every file type (`geometry.distort`), so it changes the frame everything else is measured from; a new `RawOptions` field goes last, into `edit_state.decode_state`'s positional call, and into `raw_engine.FRAME_FIELDS` or `DETAIL_FIELDS` so the same-scene digest of older records holds. Not done: moving or deleting single Guided lines.
- Copy settings (2.5, `feature/copy-settings-2.5`): a setting added to `Color`, `Optics`, `RawOptions` or `EditSettings` must be put into one group of `copy_settings` (`GRADE`, `OPTICS`, `RAW`, `WHOLE`); `tests/test_copy_settings25.py` fails until it is. `MainWindow.clipboard_groups` is None for a copy of everything. The paste keeps its two special cases (a paired colour match stays with its original; Lens Blur settings go through `transfer`) and applies them only when those groups were copied.
- Wheel (2.5, `fix/2.5-wheel-over-sliders`): `widgets.guard_wheel()` installs one `WheelGuard` on the application; a new slider, spin box or combo box needs nothing. To let a control take the wheel again, exclude its class in `WheelGuard.eventFilter`. Test wheel behaviour with `QTest.wheelEvent` on the window: `QApplication.sendEvent` of a wheel event does not travel up the parents.
- Lens corrections (2.5, `feature/lens-correction-2.5`): `lens_profile.read(path, mode)` gives the RAF's own tables, `raw_develop.develop_camera_raw(..., lens=)` applies them after the cleaning steps and before the tone fit. `RawOptions.lens_correction` is the last of `raw_engine.DETAIL_FIELDS` (the six `CLEAN_FIELDS` and this one, in field order; the develop dialog hands them on by position). It is not one of `CLEAN_FIELDS` on purpose: `desktop._clean_amounts` uses those for changes that keep the canvas and the analysis, and this one moves the picture. Reproduce the check against Lightroom with a file of the owner's and Lightroom's export with the lens profile on (his eight exports of 2026-12-22 have it off): phase correlation in windows, see `docs/studio/LENS-CORRECTION-2.5.md`. Rollback: `TONERELAY_LENS_CORR=0`, or `off` per photo. `0xF00F` (lateral chromatic aberration) is read by nobody: the table does not match the files.
- Develop times: `raw_develop.stage_times()` is read once per develop and per thread; a step before the develop adds itself with `note_time`. The session log's `full-size develop` / `preview develop` lines come from `desktop._perf_develop`.
- No hosted Apple-silicon runner: `bash scripts/build_trial_mac.sh` in a clean clone on an Apple-silicon Mac builds `dist/Huewright_<version>_Mac_AppleSilicon.zip` with the workflow's packaging commands (no readback checks). Written 2026-12-23 without a Mac to try it on; keep it in step with the packaging job of `.github/workflows/beta-24.yml`.
- Windows counterpart: `powershell -ExecutionPolicy Bypass -File scripts\build_trial_win.ps1` in a clean clone (ordinary window) builds `dist\Huewright_<version>_Windows_x64.zip` with the packaging steps of `release-28.yml`; it needs git, cmake, MinGW gcc/windres, VS 2022 Build Tools (C++) and Python 3.12. Tried with stand-in tools on Linux only; not yet run on a real Windows PC.
- Hot sites: the dark-area rule runs at the default only when the file says ISO 800 and up or 1/4 s and longer (`raw.other`); a test double without `other` counts as an ordinary frame. The cheap first pass must stay a superset of the exact rules in `verify`; the six-away check is made on candidates, not on the frame.
- Open with the owner: the default strengths on his night folder (M4), speed on the M4, the same steps for the FP32 and Native F engines. Dropped by the owner: a list of repeating hot positions per camera.
- No uncommitted changes after the record commit. Rollback: `TONERELAY_RAW_CLEAN=0` or revert the branch commits.

# 2.5 green X-Trans preview + grid cells (fix/2.5-grid-open-raw) — pushed 2026-12-22, not merged

- From `feature/icon-huewright-2.5` @ `e8c2d8f`; see `TASK_STATUS.json` → `grid_and_xtrans_preview_25` and [GRID-AND-XTRANS-PREVIEW-2.5.md](docs/studio/GRID-AND-XTRANS-PREVIEW-2.5.md).
- Every LibRaw develop must stay inside `libraw_threads.deterministic(raw, half_size=…)`: besides the thread policy it now carries the half-size X-Trans guard. A half-size X-Trans `postprocess` outside it can come out green on a dark-cornered frame.
- The grid's items are painted by `photo_grid.PhotoCells` (installed in `MainWindow.gallery_cells`). An item's rectangle is the grid cell; use `gallery_cells.picture_rect(cell, icon)` for where the picture is. Tests that click an item may click anywhere in its cell.
- Reproduce: `TR_RAW_QA=<fixtures> python -m unittest tests.test_half_size_xtrans25 tests.test_photo_grid25`.
- The one-pass develop has a menu item (Compute menu, setting `raw/xtrans_fast`); `MainWindow._set_xtrans_fast` sets the process variable and drops `full_frames`. `desktop._perf(text)` writes a timing line to the session log; ask the owner for `~/Library/Logs/ToneRelay/crash-*.log` after he zooms, before changing the zoom path.
- Hosted runs 51090057750 and 51095269928 failed only because the Intel Mac unit run reached the 1200 s limit of `harness/tools/verify.py` (no failing test). `beta-24.yml` now gives it 1800 s; `verify.yml` and `release-24.yml` still say 1200 and will meet the same limit on that runner.
- Open with the owner: whether the double-click report was a dead area or an unresponsive window (stall log); the one-pass decision; whether to report the LibRaw fault upstream. Also: a default colour noise reduction for RAW (the develop has none; Lightroom's default is 25).
- No uncommitted changes after the record commit. Rollback: revert the branch commits.

# 2.5 icon (feature/icon-huewright-2.5) — review candidate, 2026-12-22

- On top of `rename/huewright-2.5` @ `8f7d1b5`, with `feature/raw-export-speed-2.5` @ `02a7159` merged; see `TASK_STATUS.json` → `icon_huewright_25`. Newest combined 2.5 line.
- Change the drawing in `release/icons/*.svg`, then run `release/icons/make_icons.py` (CairoSVG, Pillow) and commit the outputs. `tone_relay/assets/icon.png` is a hash-locked former asset and is no longer shown.
- Windows packages now need `gcc` and `windres` on the build host: `build_desktop.build_windows_launcher` compiles `scripts/launcher.c` with the icon.

# 2.5 RAW export speed, stage 1 (feature/raw-export-speed-2.5) — measurement + opt-in switch, packages verified 2026-12-22 (run 51018193978)

- On top of `fix/2.5-lama-worker` @ `e91c356`, with `rename/huewright-2.5` @ `3311220` merged in (2026-12-22); see `TASK_STATUS.json` → `raw_export_speed_25` and [RAW-EXPORT-SPEED-2.5.md](docs/studio/RAW-EXPORT-SPEED-2.5.md).
- A full-size LibRaw develop must take its demosaic argument from `libraw_threads.demosaic_options(raw, half_size=…, algorithm=…)` (a test counts `postprocess` calls against it in `raw_develop.py`, `imaging.py`, `raw_engine.py`). With `TONERELAY_XTRANS_PASSES=1` it selects LibRaw's one-pass X-Trans interpolation; unset, nothing changes.
- Waiting for the owner's decision on one pass. If accepted: make it the default, add the pass count to `same_scene.decode_digest`, changelog line, hosted run (`beta-24.yml` dispatch on the branch).
- Reproduce: `python benchmarks/raw_export_speed/stages.py <X-T5.RAF> --threads 1 2 --passes 3 1`; `TR_RAW_QA=<fixtures> python -m unittest tests.test_raw_export_speed25`. For the parallel rows on Linux put a RawPy built with both patches first on `PYTHONPATH` (see the X-Trans entry below).
- Private comparison crops (owner's photos) are not in Git; `benchmarks/raw_export_speed/passes_compare.py` recreates them from the RAF.
- No uncommitted changes after the record commit. Rollback: revert the branch commits.

# 2.5 product rename: ToneRelay is now Huewright (rename/huewright-2.5) — review candidate, 2026-12-22

- On top of `fix/2.5-lama-worker` @ `e91c356`; see `TASK_STATUS.json` → `rename_huewright_25` and [RENAME-HUEWRIGHT-2.5.md](docs/studio/RENAME-HUEWRIGHT-2.5.md).
- New visible text says Huewright. Do not "finish" the rename in `QSettings`, `setOrganizationName`, `setApplicationName`, the XMP namespace, the bundle identifier or `ToneRelay.py`: those locate users' data or are compiled into the launchers.
- The repositories are now `Huewright-Studio`, `Huewright-RAW-Lab` and `Huewright-Lighting-Lab`. Never create a new repository called `ToneRelay-Studio`; it would end the redirect that installed copies and old links rely on.
- `beta-24.yml` still downloads the published `ToneRelay_1.8.1_*` and `ToneRelay_2.3.3_*` files by their real names.

# 2.5 LaMa worker (fix/2.5-lama-worker) — all packages verified, 2026-12-22 (run 50973133673)

- On top of `fix/2.5-raw-open-gil` @ `03220ac`; see `TASK_STATUS.json` → `lama_worker_25` and [LAMA-WORKER-2.5.md](docs/studio/LAMA-WORKER-2.5.md).
- `lama._open_session` returns a `_WorkerSession` (helper interpreter) or, if that cannot start, an in-process `InferenceSession`. Keep `lama_worker.py` free of editor imports; change its session options together with `_local_session`.
- Other models still create sessions in process (U2-Net, FFDNet, depth, BiRefNet: all under 1 s by default per the probe).

# 2.5 RAW open without the GIL (fix/2.5-raw-open-gil) — Mac packages verified, 2026-12-22 (run 50950863280)

- On top of `feature/xtrans-parallel-2.5` @ `9c81729`; see `TASK_STATUS.json` → `raw_open_gil_25` and [RAW-OPEN-GIL-2.5.md](docs/studio/RAW-OPEN-GIL-2.5.md).
- New code that opens a RAW must go through `imaging.open_raw` (never `rawpy.imread(path)` directly): it opens by path only when `imaging.open_file_releases_gil()` is true (Windows, or the marked macOS build).
- The macOS RawPy build now applies two locked patches: `rawpy_source.patch` (LibRaw X-Trans) and `rawpy_source.open_patch` (RawPy `open_file`). Changing either changes its SHA-256 in `runtime-lock.json`.
- Reproduce the freeze on Linux: `benchmarks/raw_open_gil/README.md` (latency shim + interface-tick probe).

# 2.5 X-Trans on every core (feature/xtrans-parallel-2.5) — Mac packages verified, 2026-12-21 (run 50822432750)

- On top of `feature/raw-open-speed-2.5`; see `TASK_STATUS.json` → `xtrans_parallel_25` and [XTRANS-PARALLEL-2.5.md](docs/studio/XTRANS-PARALLEL-2.5.md).
- `scripts/build_rawpy_mac.py` builds the macOS RawPy wheel (both architectures); `build_intel_rawpy.py` is a wrapper kept for older workflows. Lock: `runtime-lock.json` → `<Mac target>.rawpy_source`; receipt `rawpy-wheel.json`; notices `RawPy_Licenses/`.
- Changing the patch changes its SHA-256 in the lock (the build refuses a mismatch) and needs the determinism check again on every platform.
- Reproduce locally (Linux): unpack the locked RawPy source, `patch -p1` the file into `external/LibRaw`, `pip wheel` it, then `TR_RAW_QA=<fixtures> python -m unittest tests.test_xtrans_parallel25` with that wheel first on `PYTHONPATH`.

# 2.5 opening a RAW (feature/raw-open-speed-2.5) — review candidate, 2026-12-21 (run 50819592743 passed)

- Branch from `feature/workspaces-presets-2.5` @ `b0e0c83`; see `TASK_STATUS.json` → `raw_open_speed_25` and [RAW-OPEN-SPEED-2.5.md](docs/studio/RAW-OPEN-SPEED-2.5.md).
- The window's sharp frame has two levels (`MainWindow.detail_level`): `wide` = `Photo.wide` (half-size Legacy frame, kept only with `load_photo(keep_wide=True)`), `full` = `FullFrame` (shared by the zoom and the background warm-up). Code that drops `detail_source` should also reset `detail_level`.
- Status text that needs available memory on the interface thread: `memory_budget.recent_bytes()`, never `available_bytes()` (a process on macOS).
- (2.8.0: superseded.) `StallWatch(record=...)` no longer arms faulthandler's watchdog; see the section on `faulthandler.dump_traceback_later` at the top. Do not use it anywhere in the application.
- Reproduce: `TR_RAW_QA=<fixtures> python -m unittest tests.test_raw_open25`.
- No uncommitted changes after the checkpoint commit. Rollback: revert the branch commits.

# 2.5 Portrait V2: sharp drags, fast settle, masks (feature/workspaces-presets-2.5) — review candidate, 2026-12-21

- Same branch, on top of `2e25634`; see `TASK_STATUS.json` → `portrait_v2_speed_25` and [PORTRAIT-V2-SPEED-2.5.md](docs/studio/PORTRAIT-V2-SPEED-2.5.md).
- Per-photo state lives on `portrait_v2.studio.Analysis` (`probabilities`, `mattes`, `opacity`, `plates`). Interactive renderers are created with `PreviewRenderer(defer_v2=True)` and show an edit before its background repair; export and batch use the default and wait.
- `matting.combine` works on a reduced grid above a 32 px radius: exported V2 mattes differ from 2.4 by at most 0.035 of 1 (measured on three photos).
- Tests that need the matting network should share one run (`Counted(network=True)` in `tests/test_portrait_v2_speed25.py`); the hosted test job is one process and the network needs gigabytes while it runs.
- The unit suite (484 tests) no longer fits the harness's default 600 s on the Intel Mac runner (510 s in run 50714715214, cut off at 600 s in run 50777557181). `beta-24.yml`, `verify.yml` and `release-24.yml` pass `--timeout 1200`; `lens-blur.yml` (another chat's) still uses the default and will be cut off there.
- No uncommitted changes. Rollback: revert the commits after `2e25634`.

# 2.5 owner feedback on the workspace build (feature/workspaces-presets-2.5) — review candidate, 2026-12-21

- Same branch, on top of `dbe7f77`; see `TASK_STATUS.json` → `edit_feedback_25` and [EDIT-FEEDBACK-2.5.md](docs/studio/EDIT-FEEDBACK-2.5.md).
- Edit page categories are now `profile, light (curve), color (mixer, grading), effects, detail, mask`; `fine_folds['basic']` no longer exists. `MainWindow.GRADE_GROUPS` says which field belongs to which category — add a new edit-page field there or its category reset will not cover it.
- Tests that move the pointer should deliver events to the widget (`tests/test_edit_feedback25.py` `mouse`, `hover_move`): the hosted test job runs every module in one process and another module's window can be under the simulated pointer.
- Creative Rays: `R.beam_width_fields` is the only way the panel sets a lamp's width; `core/` is unchanged.
- No uncommitted changes. Rollback: revert the commits after `dbe7f77`.

# 2.5 workspaces and preset browser (feature/workspaces-presets-2.5) — review candidate, 2026-12-21

- Branch `feature/workspaces-presets-2.5` from `fix/2.5-lens-ui-hang` @ `3f83f27`; see `TASK_STATUS.json` → `workspaces_presets_25` and [WORKSPACES-PRESETS-2.5.md](docs/studio/WORKSPACES-PRESETS-2.5.md).
- What: two switchable workspaces (simple = default, classic = the 2.4 layout; 檢視 › 工作區, `Ctrl+Alt+1/2`), and page 3 rebuilt as a profile / preset browser (preview grid on the current photo, folder import, drag and drop, `.xmp` presets expand to sliders).
- Reproduce: `python -m unittest tests.test_workspaces25 tests.test_ui24_beta2`, `python tests/qt_smoke.py`; packages by dispatching `beta-24.yml` on the branch (artifacts only). Run 50662705361 on `65a58e6` passed all 7 jobs.
- Tests that assume the 2.4 layout must start in the classic workspace (`settings.setValue('workspace/mode', 'classic')`), as `tests/test_ui24_beta2.py` does. `nav.button(n).click()` works in both.
- Integrate: PR into `integration/studio-2.5`. The branch contains `feature/smooth-drag-2.5`, `fix/2.5-package-smoke` and `fix/2.5-lens-ui-hang`.
- No uncommitted changes. Rollback: revert the branch commits; no format or settings migration.

# 2.5 package verification (fix/2.5-package-smoke) — review candidate, 2026-12-20

- Branch `fix/2.5-package-smoke` from `integration/studio-2.5` @ `f2b1f62`; see `TASK_STATUS.json` → `package_smoke_25` and [PACKAGE-SMOKE-2.5.md](docs/studio/PACKAGE-SMOKE-2.5.md).
- Reproduce: dispatch `beta-24.yml` on the branch (artifacts only). Run 50598172252 passed all 7 jobs.
- Integrate: PR into `integration/studio-2.5`. `tools/hair_eval.py`, `tools/select_metrics.py`, `tests/test_edit_features.py` carry the same bytes as `feature/smooth-drag-2.5`, so either merge order is clean apart from the ledger files.
- No uncommitted changes. Rollback: revert the branch commits; no format change.

# Lens Blur GPU · 2.4.1 round (feature/lens-blur-gpu-2.4) — in progress (2026-12-18)

Owner: Claude (Lens Blur GPU). Base `release/2.4.0` @ `e8a00b9`; review by draft PR into `integration/studio-2.4.1` (new, from the same commit). Does not touch the 2.4.0 release, its tag or other chats' branches.

**Unattended follow-up (2026-12-20).** The owner asked for the six follow-ups to be done while away. Defaults are unchanged.
- **Release prep:** the failed falloff option is hidden, and edits that use new lens fields carry `features.lens = 2` and trigger a newer-version notice. The version number waits for the owner's 2.4.1 / 2.5 decision.
- **Grain matching (`grain = 2`):** passes N1–N4 and ships opt-in ([LENS-GRAIN-241.md](docs/studio/LENS-GRAIN-241.md)).
- **Hair protection (`hair = 2`):** narrowly fails one validation gate and the per-photo regression gate, so it is hidden ([LENS-HAIR-241.md](docs/studio/LENS-HAIR-241.md)).
- **Objects in front / railings:** no safe automatic rule, recommendation only ([LENS-FRONT-241.md](docs/studio/LENS-FRONT-241.md)).
- **Analysis disk cache:** export and later sessions skip the models ([LENS-OPS-241.md](docs/studio/LENS-OPS-241.md)).
- **Blind test 5** (grain, hair, thin structures) was sent privately.

**Subject-selection round 3 (2026-12-19, [LENS-SELECT3-241.md](docs/studio/LENS-SELECT3-241.md)):** candidate 4 uses thin-structure pruning only for the focus interval and leaves the mask untouched. All gates pass:
- 300 unseen P3M images: masks identical, fringe unchanged, synthetic cable 96.3 % vs 51.5 %.
- Owner-photo regression: edge drop ≤ .003, and 05518 blur is restored.
Ships opt-in as 「＋對焦不受細長物影響（實驗性）」. New edits keep candidate 2 until a fresh-photo blind test.

**Subject-selection round 2 (2026-12-19, [LENS-SELECT2-241.md](docs/studio/LENS-SELECT2-241.md)):** no new owner photos, so P3M-500-NP (MIT, 200 images, workspace only), synthetic tests, and regression on the owner's 20 photos. Candidate 3 (thin pruning + interval from core) fixed the cable (100 %) but cut real hair (recall .868 → .776) and regressed the fountain edge (.841). It failed and does not ship. Synthetic spill is ~0, so the renderer is not the halo source. P3M confirms candidate 2 as the default (IoU .974 → .994, background kept sharp .049 → .005).

**Subject-selection round (2026-12-18, [LENS-SELECT-241.md](docs/studio/LENS-SELECT-241.md)):** opt-in `LensBlur.subject_select = 2` (BiRefNet Lite + drop components behind the focal plane + guided-matte edge protection; checkbox 「主體選取 v2」, default off). Candidate 1 failed G-H. Candidate 2 passes all tuning gates (edges 1.010 / .993). It regresses on 0027 / 0007 among the 6 already-seen photos (reported only). Blind test 3: vs Lightroom 9 wins / 8 losses / 33 ties (first time ahead; edges 4–2), but the registered "wins ≥ 12" clause fails. vs current on seen photos 7 / 8 / 14 (current preferred on 0027, 0007). Stays opt-in. Fresh-photo validation (4 photos): E1 and G-S pass, G-H not testable, a connected cable under-blurs DSC05518. Deciding blind test 4: candidate 8 / current 1 / 11 ties (edges 3–0), so **new edits now start with subject_select 2** when BiRefNet Lite is installed and fits; existing edits unchanged. Open: cable / leaning wall interval stretch, bright-subject spill, speed on owner hardware 未驗證.

**Edge round (2026-12-18, [LENS-EDGE-241.md](docs/studio/LENS-EDGE-241.md)):** from the owner's blind A/B. New opt-in `LensBlur.falloff = 2` (checkbox 「邊緣保護＋漸進景深（實驗性）」, default off; old edits unchanged). Passed all four pre-registered gates on the 10 tuning photos. On the 6 validation photos E1/T1/S1 pass but **E2 (halo) fails** (DSCF0007 +.061, still +.066 when strength-matched), so it is not the default. Round-2 owner blind test (79 pairs): vs Lightroom 8 wins / 18 losses / 24 ties; vs current 5 / 12 / 12, so **rejected as default** (kept opt-in, off). Root cause: subject selection (mask errors), not the renderer.

**Diagnosis (done first, see [LENS-GPU-241.md](docs/studio/LENS-GPU-241.md)):** in 2.4.0 the bokeh renderer is CPU-only (native C core or OpenCV); the F7 WGSL kernel never entered Studio. Depth tries Core ML (Mac) / DirectML (Windows) then falls back silently; U²-Net-P and MODNet are CPU-only; drag-preview colour is CPU. With the native core, correlation is only 19–40 % of render time (the 78–80 % figure is the OpenCV path), so GPU correlation alone is bounded at ~1.7× (still) / ~1.2× (40 MP). Gates G1–G3 are pre-registered in that file.

Reproduce: `python scripts/fetch_raw_qa.py ../fixtures`; `python scripts/stage_models.py ../models` plus U²-Net-P (`ModelStore(root).install(SUBJECT)`); `PYTHONPATH=. python benchmarks/lens_backend_probe.py prepare ../fixtures/X-T5.RAF ../probe ../models`; `... profile ../probe out.json --sides 520,1560` (add `TONERELAY_LENS_NATIVE=0` for the OpenCV path).

Status at `fc7448f`: opt-in GPU correlation (`tone_relay/lens_gpu.py`, menu 運算 › 鏡頭模糊 GPU 加速（實驗性）, `TONERELAY_LENS_GPU=1`), 後端狀態 panel (`tone_relay/lens_backends.py`), acceptance kit (`scripts/lens_gpu_acceptance.py`, `Run_LensGPU_Acceptance_*`) — software-adapter G1/G3 pass, G2 not-run; M4 / RTX 3080 未驗證. Acceptance build: Actions run 50244292213 (beta-24 workflow dispatched on this branch, `c3f0ac1`, identity 2.4.1-gpu.1 Build 20411). Task A ([LENS-AUTOFOCUS-A.md](docs/studio/LENS-AUTOFOCUS-A.md)): baseline, gates M1–M6 and tuning-set candidate C3 recorded; product change and the single frozen-set validation are next. Local test commands: `PYTHONPATH=. python -m unittest tests.test_lens_gpu tests.test_lens_backends tests.test_lens_panel` (set `TONERELAY_LENS_GPU_ALLOW_CPU=1` to use a software adapter); kit self check: `python scripts/lens_gpu_acceptance.py --models ../models --raw-dir ../fixtures --out ../kit --allow-software`.

**Acceptance build (Actions run 50244292213, success, from `c3f0ac1`, kept until 2027-01-17):**

| Artifact | inner ZIP bytes | inner ZIP SHA-256 | URL |
|---|---:|---|---|
| ToneRelay-2.4.1-gpu.1-Mac_AppleSilicon | 967,891,993 | `ce3a98030b74d44edefaad0952aa9d7f3999527f4c26538d5389b27e9aa6ccbd` | https://github.com/BC8051/ToneRelay-Studio/actions/runs/50244292213/artifacts/17204389915 |
| ToneRelay-2.4.1-gpu.1-Mac_Intel | 958,437,332 | `ec1e6f0d07174adf70f1b131b359a767d909ae686614f450a9072a7bc37a5874` | https://github.com/BC8051/ToneRelay-Studio/actions/runs/50244292213/artifacts/17205593404 |
| ToneRelay-2.4.1-gpu.1-Windows_x64 | 965,005,757 | `27ed37ca75a6d13daf09bfbd2f90954453339a9e46e99675b2471dc37046384a` | https://github.com/BC8051/ToneRelay-Studio/actions/runs/50244292213/artifacts/17205192103 |
| ToneRelay-2.4.1-gpu.1-Source | 248,284,197 | `bdf969408ded4d40cf5926c101ccfb491042ef5b06b360bc8f4f4ccf0545be51` | https://github.com/BC8051/ToneRelay-Studio/actions/runs/50244292213/artifacts/17205765269 |

CI built, re-downloaded, hashed and smoke-tested each app; the kit launcher itself was not run in CI.

**Acceptance build 2.4.1-gpu.3 (Actions run 50272692512, from `09fef26`, kept until 2027-01-17):**

| Artifact | inner ZIP bytes | inner ZIP SHA-256 | status | URL |
|---|---:|---|---|---|
| ToneRelay-2.4.1-gpu.3-Mac_AppleSilicon | 967974801 | `f8316321ec4df7c30d23a41bed2f48b1804746b22399b2f28433cb83e22f5c28` | verified | https://github.com/BC8051/ToneRelay-Studio/actions/runs/50272692512/artifacts/17219444313 |
| ToneRelay-2.4.1-gpu.3-Windows_x64 | 965014431 | `7fc74f11caf8feba23244a3be224cddac65c32871755d62eeba4e093a97d2394` | verified | https://github.com/BC8051/ToneRelay-Studio/actions/runs/50272692512/artifacts/17221076890 |
| ToneRelay-2.4.1-gpu.3-Mac_Intel | – | `None` | verification still running at 11:35 UTC | https://github.com/BC8051/ToneRelay-Studio/actions/runs/50272692512/artifacts/17222361269 |
| ToneRelay-2.4.1-gpu.3-Source | 248319588 | `876ceb0c21ad029fa412347dc8c552c505cbc1bbe35106ea724748edf29a22fc` | built | https://github.com/BC8051/ToneRelay-Studio/actions/runs/50272692512/artifacts/17220462545 |

**Owner rule (2026-12-18):** Lens Blur depth testing (depth, auto focus, Lightroom comparison) uses the owner's own original photos. Those photos stay private: never in this public repository, Actions artifacts, public releases or public pages; only in the working environment, the private Claude project and files sent directly to the owner. The repository records methods, photo IDs and numbers only. Public RAW fixtures remain for GPU/CPU speed and correctness checks.

Lightroom comparison pack (owner upload, private photos): inventoried in the working environment only; never commit those photos or outputs to this public repository.

# Interface hang when Lens Blur starts (fix/2.5-lens-ui-hang) — review candidate, 2026-12-21

Owner: Claude. This branch contains `feature/smooth-drag-2.5` and `fix/2.5-package-smoke`; one PR of it into `integration/studio-2.5` covers all three.

1. Read `docs/studio/LENS-UI-HANG-2.5.md`; ledger `TASK_STATUS.json` → `lens_ui_hang_25`.
2. A hang report (spindump) with the main thread in `take_gil` means a worker keeps Python's global lock in a native call. ONNX Runtime does that for the whole of `InferenceSession` creation: never let a default path attempt a GPU provider that compiles first (Core ML) for a model it will refuse.
3. `tone_relay/ui_watch.py` records every interface stall over 0.75 s with the running jobs (`window.ui_watch.stalls`, log `tone_relay.ui_watch`, `TONERELAY_UI_STALLS=<file>`). In a test run that keeps many windows in one process the file measures the test run, not the editor: use it with one fresh process per check.
4. Package checks: `tests/lens_first_use_package_smoke.py` (the report's sequence), `tests/model_session_probe.py` (seconds per model session and provider); both run from `scripts/verify_beta_24.py`.
5. Open: LaMa first use (2.4–14.4 s with the lock held), about one second during the first preview after start, the experimental Lens Blur GPU switch. Physical M4 / RTX 3080 not run.
6. Rollback: revert the branch.

# Smooth slider drag (feature/smooth-drag-2.5) — review candidate, 2026-12-20

Owner: Claude (smooth drag). Base `integration/studio-2.5` @ `f2b1f62`. Lens Blur is out of scope.

1. `git fetch origin feature/smooth-drag-2.5`; read `docs/studio/SMOOTH-DRAG-2.5.md`; ledger `TASK_STATUS.json` → `smooth_drag_25`.
2. Build the colour core once: `python scripts/build_color_native.py --check` (like the lens and rays cores; git-ignored build product). Without it the NumPy path runs with identical output.
3. Tests: `PYTHONPATH=. QT_QPA_PLATFORM=offscreen python -m unittest tests.test_smooth_drag25`; whole suite one module per process (one process runs out of memory on 8 GB); `tests/qt_smoke.py`, `tests/color22_smoke.py`.
4. Measurements: `benchmarks/smooth_drag25_bench.py REPO PHOTO out.json --knob 曝光度 [--zoom 100]` (`QT_SCALE_FACTOR=2` for HiDPI), `benchmarks/smooth_drag25_stages.py`; raw results in `benchmarks/results/smooth-drag-2.5/`.
5. Where things are: `tone_relay/native/color_core.c`, `color_native.py` (core); `live_view.py`, `desktop.py` `_live_plan` / `_start_live_preview` (which drag frame is made); `preview.py` `BaseFrame`, `render(base=, region=)`; `imaging.py` `render_color(region=)`; `widgets.py` `TileSpec`, `view_tile`, `DetailImage`, `reduced_image`.
6. Hosted CI: dispatch `beta-24.yml` on the branch (`gh api -X POST repos/BC8051/ToneRelay-Studio/actions/workflows/beta-24.yml/dispatches -f ref=feature/smooth-drag-2.5`). Run 50586018330 @ `938e7b7`: tests pass on four runners; the Mac_AppleSilicon package is built; verification stops in `tests/lens_blur_package_smoke.py` line 68 (Lens Blur default changed on the 2.5 line; for the Lens Blur chat). Job logs are readable with `gh api repos/…/actions/jobs/ID/logs`.
7. Open: physical M4 / RTX 3080; owner decisions listed in the record. Integrate through draft PR #22 into `integration/studio-2.5`.
8. Rollback: `TONERELAY_COLOR_NATIVE=0`, or do not merge. No catalog or settings change; exports are bit-identical.

# 2.4.1 known issues (fix/2.4.1-known-issues) — review candidate, 2026-12-20

Owner: Claude (known issues). Base `66fde5a` (v2.4.0). Lens Blur is out of scope (another chat owns `feature/lens-blur-gpu-2.4`).

1. `git fetch origin fix/2.4.1-known-issues`; read `docs/studio/KNOWN-ISSUES-2.4.1.md` and `docs/studio/PORTRAIT-V2-PARSER-2.4.1.md`; ledger `TASK_STATUS.json` → `known_issues_241`.
2. Assets from the v2.4.0 Source.zip (SHA-256 `a5874a84…4784147`), fixtures `python scripts/fetch_raw_qa.py ../fixtures`, optional Portrait V2 research models in `TONERELAY_PORTRAIT_V2_MODELS`.
3. Tests: `PYTHONPATH=. QT_QPA_PLATFORM=offscreen TR_RAW_QA=../fixtures python -m unittest discover -s tests -p 'test_*.py'` (new: `tests/test_known_issues241.py`), `tests/qt_smoke.py`, `tests/color22_smoke.py`. Measurements: `benchmarks/known241_*.py`, raw results in `benchmarks/results/known-issues-2.4.1/`.
4. Open: owner examples for the colour-match negative and for which sliders lag; owner photos for the MediaPipe parser; physical M4 / RTX 3080. Merge only through a reviewed PR into the 2.4.1 integration line.
5. Rollback: revert the branch commits or stay on v2.4.0. No catalog/settings schema change; AI Person masks and eye/mouth effects render differently after the fix.

# ToneRelay Studio 2.4.0 · Build 20410 (release/2.4.0) — release in progress (2026-12-18)

Owner accepted 2.4 on 2026-12-18 and asked for the official release: content = 2.4.0-beta.3 (`e32687f` + docs), only the version identity changes (2.4.0, Build 20410). Lens Blur stays experimental. **Portrait V2 is opt-in in the public release** (owner decision 2026-12-18; some research models are non-commercial research/evaluation only): the tab is shown greyed (「人像 V2（研究・需同意授權）」); clicking it shows every model's terms and source (`PortraitV2Panel.request_consent`); only 「我已閱讀，同意並下載」 writes the `portrait_v2_research.on` flag in the app data folder and starts the download. 「關閉人像 V2（研究）」 or the owner shortcut Ctrl+Alt+Shift+P (Cmd+Option+Shift+P) withdraws it; `TONERELAY_PORTRAIT_V2_RESEARCH=1` also enables it. Next: replace SegFormer-B2 clothes with a clearly licensed parser (project doc `ToneRelay_Portrait_V2_公開版_模型授權與替換計畫`); the Source ZIP still contains the research code. Flow: branch `release/2.4.0` → `.github/workflows/release-24.yml` (test, build, clean-download verify on three platforms, then a DRAFT release only) → owner checks the draft → merge to `main`, tag `v2.4.0`, publish. GPU Lens Blur work goes to 2.4.1 (see project doc `ToneRelay_待辦指令_LensBlur_GPU加速`).

# Resume ToneRelay Studio 2.4.0-beta.3 · Build 20402 (integration/studio-2.4)

Current Beta: [run 50215358370](https://github.com/BC8051/ToneRelay-Studio/actions/runs/50215358370) from `e32687f` — all four test runners and the three native build → download → verify jobs passed; artifacts expire 2027-01-17. Run 50212378614 (`378f850`) lacks the HIF thumbnail fix: do not hand it out.

**Lens Blur is experimental and below Lightroom quality** (owner trial of beta.1, 2026-12-18). Keep the in-app "實驗性" notice; never describe it as Lightroom-level. The next rounds keep strengthening Lens Blur toward Lightroom; see [LENS-BLUR-STATUS.md](docs/studio/LENS-BLUR-STATUS.md).

beta.3 = beta.2 plus edge arrows (left/right/film strip, F7/F8/F6), quick look from the embedded preview while decoding, neighbour prefetch, parallel thumbnails with background fill and the on-disk thumbnail cache (`tone_relay/thumbnail_cache.py`, app data `thumbnails/`). beta.2 (`1cb6428`, run 50209234158) was an intermediate build, not delivered. beta.2 = beta.1 plus the owner's UI round: hideable folder panel (◧ / F7, drag-collapse) and adjustment panel (◨ / F8), reference/LUT block moved into 參考追色, 細部調色 rebuilt in Lightroom Develop order (`tone_relay/panel_widgets.py` Fold/SubHead/Segmented), profile/LUT picker in 基本, quieter style layer in `workspace_style.py`.

Not released. Beta ZIPs live only as GitHub Actions artifacts of `.github/workflows/beta-24.yml` (30 days). Current Beta: [run 50135173826](https://github.com/BC8051/ToneRelay-Studio/actions/runs/50135173826) from `2b6beae`, all three native targets built and verified on hosted runners (artifacts expire 2027-01-16). Do not tag, publish or merge into a `studio/*` or `main` branch without the owner.

1. `git fetch origin integration/studio-2.4` and check `TASK_STATUS.json` → `studio_24` (runs, artifacts, open items). Base is v2.3.3 `548f3a0`.
2. Environment: Python 3.12 + `requirements.txt`; `python scripts/fetch_ci_subject.py`; native cores `python scripts/build_lens_native.py --check` and `python scripts/build_rays_native.py --check` (Windows: MinGW gcc, MSVC fallback). Full local assets: extract `tone_relay/assets/*` from `ToneRelay_2.3.3_Source.zip` (SHA-256 checked against `SOURCE_ASSETS.json`) and `python scripts/stage_models.py <dir>`.
3. Tests: `PYTHONPATH=. QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -p 'test_*.py'`; `python tests/qt_smoke.py`; `python tests/color22_smoke.py`; packaged-style check from source with embedded models: `python tests/studio24_package_smoke.py fixtures/X-T5.RAF out.json`. Portrait V2 render tests need `TONERELAY_PORTRAIT_V2_MODELS` and `TR_RAW_QA`.
4. Rebuild the Beta: push a commit whose message contains `[beta-24]` (or run the workflow manually). `[test-24]` runs the four-runner tests only. Failing tests are printed as job annotations (readable without signing in).
5. Sources: Creative Rays engine provenance `tone_relay/creative_rays/core/VENDOR.md`; Portrait V2 from `research/portrait-engine-v2` @ `0e2954c` (Lab GUI not shipped); Lens/colour PRs #16–#19 merged as listed in `studio_24.integrated`.
6. Rollback: v2.3.3 ZIPs and the pre-upgrade catalog backup (`tests/upgrade24_smoke.py`). Feature switches: `TONERELAY_LENS_NATIVE=0`; Creative Rays and Portrait V2 off per photo; colour features off by default.

# Lens Blur native core candidate (product/lens-native-2.3.3)

1. Base v2.3.3 `548f3a0`. Read `docs/studio/LENS-NATIVE.md`. Build: `python scripts/build_lens_native.py --check` (MSVC is found through vswhere on Windows). Tests: `python -m unittest tests.test_lens_native`; Studio: `OMP_NUM_THREADS=1 QT_QPA_PLATFORM=offscreen python tests/lens_native_studio.py PHOTO MODELS out.json`.
2. Open: package through the release workflow (the desktop builder now compiles the core and records `BUILD_INFO.lens_native`), re-download, and accept on physical M4 and RTX 3080. Keep the PR in draft until then.
3. Rollback: `TONERELAY_LENS_NATIVE=0`, delete `tone_relay/native/lens_core*`, or return to v2.3.3.

# Same-scene color match candidate (product/color-match-same-scene-2.3.3)

Base `548f3a0` (v2.3.3). Owner Claude (AI color matching). Read [the candidate record](docs/studio/COLOR-SAME-SCENE-2.3.3-CANDIDATE.md). Stage the pinned assets from the v2.3.3 Source.zip (verify against SOURCE_ASSETS.json) and the RAW fixtures, then run the unit suite, `tests/color22_smoke.py`, `tests/qt_smoke.py` and `benchmarks/same_scene_repeat_matrix.py`. Review by draft PR into `studio/2.3.3` only; no merge, version bump, packaging or release without the owner. Rollback: toggle off, or v2.3.3.

# Content guard candidate (product/color-match-content-guard-2.3.3)

Base `548f3a0` (v2.3.3). Owner Claude (AI color matching). Read [the candidate record](docs/studio/COLOR-CONTENT-GUARD-2.3.3-CANDIDATE.md). Stage pinned `portrait.onnx` and `skyseg.onnx` from the v2.3.3 Source.zip (verify against SOURCE_ASSETS.json) and the RAW fixtures, then run the unit suite and `benchmarks/content_guard_perf.py`. Independent of the same-scene candidate (PR #16); if both are accepted, the match panel hunks need a small manual merge. Review by draft PR only. Rollback: untick the mode, or v2.3.3.

# Resume ToneRelay Studio 2.3.3 · Build 20303

1. Work from the remote HEAD of `studio/2.3.3`. Scope is the Bayer FP32 preview fix only; research lines stay on their branches.
2. `release-233.yml` runs on a push whose commit message contains `[stage-233]`; with `[draft-233]` it also creates a draft `v2.3.3` from the attested ZIPs. It refuses to touch an existing v2.3.3.
3. Publishing the draft is a separate, owner-approved step. Rollback target: v2.3.2 at `f05168e` with the pre-upgrade catalog and settings backup.
4. Local reproduction: `python scripts/fetch_raw_qa.py ../fixtures`, then `PYTHONPATH=. python benchmarks/raw22.py --revision $(git rev-parse HEAD) --raw ../fixtures/{X-T5.RAF,a7RV-lossless-large.ARW,70D-full.CR2} --report ../raw22.json --legacy --side 1320`.

# Resume ToneRelay Studio 2.3.2 · Build 20302

**Status 2026-12-16:** v2.3.2 is published (2026-12-15) from `f05168e`; see `current_release.published` in TASK_STATUS.json for asset hashes. Open items: physical M4 and RTX 3080 acceptance on the published ZIPs, and a clean re-download check. Do not change this branch for research work.

1. Read AGENTS.md and the 2.3.2 release notes. Work from the exact remote HEAD on `studio/2.3.2` after checking a clean worktree. The published rollback target is `v2.3.0` at `0993c18d616a12d338710dd32d84f76c2177f2c9`.
2. Do not restore lighting or volumetric-ray authoring. Keep nondestructive playback for earlier photographs. Never merge or publish either private research repository or share its history, assets or tests containing private photographs. Scope public RAW Lab integration to the approved completed CPU runtime only; do not promote Metal or experimental quality modes.
3. Deploy only the three complete native platform ZIPs and the rebuildable source ZIP from the same tested SHA. Re-download each file and verify SHA-256, clean launch, RAW preview, editing/export and catalog replay. Record hosted results separately from physical Apple M4 and RTX 3080 acceptance. Leave the stable release untouched while required checks are open.

## Historical 2.3.1 handoff follows

# Resume ToneRelay Studio 2.3.1 · Build 20301

1. Run `git status --short --branch` in any existing checkout. Check the current remote SHA with `git ls-remote origin refs/heads/studio/2.3.1`, fetch `studio/2.3.1` and resume in a clean checkout. Preserve any earlier dirty worktree separately. The initial handoff was `922d801d3fced511f54c07efe3ae839bff557bb7`.
2. Read [AGENTS.md](AGENTS.md), the [2.3.1 engineering record](docs/studio/DEVELOPMENT-2.3.1.md), [release notes](docs/studio/RELEASE-2.3.1.md) and [task status](TASK_STATUS.json). Reproduce licensing, lighting and LaMa checks with the fixture and benchmark commands linked in the engineering record.
3. Use Python 3.12 and `requirements.txt`. Run `scripts/fetch_ci_subject.py`, `harness/tools/verify.py`, `tests/qt_smoke.py` and `tests/color22_smoke.py` with `PYTHONPATH=.` and the offscreen Qt platform for source checks. Use `scripts/fetch_raw_qa.py` and `scripts/stage_models.py` for the pinned fixtures and offline model pack. The runtime seeds and source assets are pinned in `scripts/runtime-lock.json` and `SOURCE_ASSETS.json`.
4. Review the current candidate and CI results in [issue #12](https://github.com/BC8051/ToneRelay-Studio/issues/12). The source commit for a candidate comes from the 2.3.1 packaging run. The `evidence/2.3.1` branch records the downloaded ZIP hashes, tested source, and hosted runner results when they are ready.
5. Complete final-archive hardware acceptance on Apple M4 and RTX 3080. Record the SHA-256 of the ZIP with the bundled validation launcher and check signing and notarization state. Preserve draft status while required checks remain open. Release exactly the three complete platform ZIPs and the one rebuildable source ZIP.

## Recover the shipped 2.3 candidate

For downgrade, reopen `v2.3.0-rc.1` with a copy of the original Build 20300 catalog and settings. Its tag points to `3207ad4fba3358561beeba64c0365b20d090f32f`. [Release artifacts](https://github.com/BC8051/ToneRelay-Studio/releases/tag/v2.3.0-rc.1) · [Build records](https://github.com/BC8051/ToneRelay-Studio/actions/runs/48997444432) · [File hashes](https://github.com/BC8051/ToneRelay-Studio/releases/download/v2.3.0-rc.1/SHA256SUMS.txt) · [2.3 task ledger](https://github.com/BC8051/ToneRelay-Studio/blob/studio/2.3/TASK_STATUS.json)

## Isolated Lens Blur work

Resume only on `feature/231-lens-blur` from a clean fetch. Owner is Codex Lens Blur. Check [scoped handoff](docs/studio/LENS-BLUR-HANDOFF.md) and [evidence](docs/studio/LENS-BLUR-TEST-REPORT.md) before edits. Base is `efdd39fc59dd14e0837b0224196430b6296f400e`. Compare the integration tip and preserve concurrent ledger entries. Use the same Python 3.12 locks, work on a catalog copy and keep model weights outside Git. Review by PR only. Leave release packaging, tags and version decisions to the integration owner.

For this isolated review use [Draft PR #13](https://github.com/BC8051/ToneRelay-Studio/pull/13). Start with [native workflow, installation, review and rollback](docs/studio/LENS-BLUR.md). Application source 8ca614ad1f96cf76a9df3213f77ab8347ffa833b passed the [four-platform matrix](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49057247969). Check the scoped evidence for X-T5 repeatability, fine hair and pending device, Lightroom and physical GPU review. Do not infer release inclusion from this branch.
