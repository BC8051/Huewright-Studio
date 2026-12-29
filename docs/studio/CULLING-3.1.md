# Culling, part A: look at the eyes (3.1)

Branch `feature/3.1-culling-a`, from `integration/3.1` @ `4653e9e`. Owner, 2026-12-29 09:23 (Tokyo): go on with it, two
agents. His photos are mostly cosplay portraits; he wants to see quickly whether the eyes are in focus. Part B (the program
judges the focus) is set aside by him (2026-12-28 11:37): **nothing in this part says whether a photo is sharp.**

## What it does

1. The grid can show, in place of the whole photos, the eye of each photo at 100 % of the camera's JPEG, side by side.
2. In the single view one key goes straight to the eye at 100 %; going to the next photo stays on the eye there.
3. Where no eye is found, the camera's focus point is shown, else the middle; the user can say where the eye is.

## Rules

- Nothing changes a photo, an edit or a rating. No mark, no sorting, no sharpness word.
- The window never waits: finding and cutting run on worker threads, what is on the screen first, and stop when it is not
  needed any more. The normal grid, the thumbnails and the opening of photos do not become slower.
- What the camera's JPEG shows is called so: on some cameras it is smaller than the RAW (Fujifilm X-T5: 4416 x 2944 of
  7728 x 5152), and a slight blur can be invisible in it.
- No new model. No claim beyond what was measured.

## Who writes what

| part | files | agent |
| --- | --- | --- |
| finding, cutting, keeping | `eyes.py` (interface below, fixed), new `eyes_camera.py`, `tests/test_eyes31.py` | engine |
| grid, single view, keys, texts | `desktop.py`, `photo_grid.py`, `shortcuts.py`, new `eye_view.py`, `ui_strings.json`, `tests/test_eye_view31.py` | window |

The interface is the text of `tone_relay/eyes.py` at the first commit of this branch.

## The window

`tone_relay/eye_view.py` (`MainWindow.eyes`); `desktop.py` has only the connections. Two modes, both off at the start:

| | grid, eyes only (`eyes.only`) | single view at the eye (`eyes.single`) |
| --- | --- | --- |
| opened | 只看眼睛 beside the photo count, Y, the tool search | Y from the normal single view |
| shows | per cell the eye at 100 % of the camera's JPEG, one JPEG pixel on one screen pixel at every screen scale; the whole photo small at the lower left; name, stars, flag and "edited" badge as ever; the number of faces when there are several | the photo from the camera's JPEG with the eye in the middle; 50, 100, 200 % (wheel, Ctrl+= and Ctrl+-, buttons; the step stays from photo to photo); drag to move; the small whole picture with the part that is shown (a click goes there); stars, flag, name, which of how many |
| left | Y, the button | Y, Esc, Space, D, G, 回到照片, or a tool of the panel |

- **Keys**: Y, N (next face), Shift+Y (the developed photo at 100 % at the same place, also from the grid and the normal single
  view). None of the three has a meaning in Lightroom for the desktop (Adobe's list, copy of 2026-12-27). In Lightroom
  *Classic*, whose keys this program does not follow, Y and Shift+Y compare before and after and N is the survey view. All other keys do what they do elsewhere.
- **Cells**: three sizes (190 x 143, 260 x 195, 400 x 300), kept as `grid/eye_size`; the normal grid keeps its own cells and
  painter (`photo_grid.PhotoCells`), `EyeCells` is put in its place only while the mode is on.
- **Words**: 對焦點, 沒有找到眼睛, 沒有相機 JPEG, 找不到檔案, 無法讀取, 尋找眼睛…. The caption of the single view is 相機 JPEG 100% with
  the size of that JPEG, and the size of the RAW when it is larger (known once the photo was opened).
- **Where the eye is, said by hand**: 眼睛在這裡 in the menu of a cell, of the eye view and of the photo in the normal view;
  Alt and a click, or 設定位置 and a click, in the eye view. 重新尋找 takes it back. It goes to `EyeStore.choose` / `forget` and
  nowhere else: no edit, no history entry, nothing in the catalog.
- **Turns**: quarter turns and the mirror of the photo's own geometry are applied to what is shown; crop, straightening and all
  other edits are not.
- **Developed at the same place**: the position goes through `eyes.find_in` on the developed preview (the lens correction moves
  it by up to a few hundredths: `developed_place`; what is farther off is another face and is not followed), then through the
  photo's geometry and crop. An eye outside the crop: said in the status line, and the crop's middle is shown.

### Work in the background

- A pool of its own: half of the processors, one thread at least and three at most. At most one job more than threads is handed
  to it; everything else is chosen when a job ends, so what is wanted *then* comes next. No photo file is opened and nothing is
  decoded on the interface thread.
- Grid: the cells in view in reading order, then the rest of the filtered list in the direction of scrolling, then the other
  way. Pictures of cells: 96 MB; beyond three quarters of that the photos out of view are only searched, not cut, and scrolling
  drops the pictures farthest away.
- Single view: this photo, the next three in the direction of travel, the one before; the small whole picture of each; and once
  the user stays 350 ms, the whole JPEG for dragging (up to 128 MB, else piece by piece). 96 MB for the pieces.
- Opening (the small develop of the normal view) starts after those 350 ms too, and only while fewer than two photos are
  being opened: before, and in the normal view still, every photo that is passed is queued. No full-size develop starts while
  the eye is shown (`_queue_detail`, `_warm_full` ask for the canvas), and nothing is read ahead for a user who is flipping.
- Leaving a mode, another folder or filter, removing a photo and closing set the jobs' `stop`; `find` asks for it between its
  steps. What a stopped job brings is not taken.
- `EyeStore` lies in `<data>/eyes`, beside `thumbnails`; it is made by the first worker that needs it.

### Measured (Linux, two processors shared with the other agent's work: one worker thread)

200 links to 75 public RAW files of many makers, no people in them, so that the search goes through all its steps; two runs, the
engine at a137025 and d22f793:

| | |
| --- | --- |
| first eye after the key | 0.8 s |
| the nine cells in view | 7.8 and 7.1 s |
| the whole folder searched | 80 and 86 s and what went before, some 0.5 s a photo (photos with a face: 12 in 3.2 s) |
| the end of a folder that was searched already | at once |
| longest turn of the event loop: cells fill; the user scrolls; the rest of the folder | 12 and 18 ms; 30 and 56 ms; 16 and 32 ms |
| next photo at its eye, one a second | median 87 and 65 ms (30 of them the key's own step), 125 ms at most |
| next photo as soon as the last one was there, faster than the search | median 142 and 105 ms, 665 ms at most |
| 50 steps without waiting | 1.8 and 1.2 s; 2 jobs and no develop waiting then; the last photo's eye 1 and 0.1 s later |
| longest turn of the event loop while flipping | 76 and 94 ms, when a photo is opened (normal view, unchanged program: 53 to 136 ms) |
| the interface thread's own time of one step | 10 to 11 ms in the eye view; 10 to 11 ms in the normal view, 10 ms there without this change |

### Tests

`tests/test_eye_view31.py`, from `tests/`: `PYTHONPATH=.. QT_QPA_PLATFORM=offscreen python -m unittest test_eye_view31`. The engine is a
stand-in there whose pictures have their position written into every pixel. One window serves all tests of a class: a window that
was closed keeps about 110 MB until the process ends (so did it before this change).

### Limits

- The photo's information (I) is not shown over the eye view.
- N does nothing in the grid: a cell shows the main face.
- A photo whose JPEG has another picture than its RAW (a camera's crop modes) is looked at as the JPEG has it; Shift+Y then
  relies on `find_in`.
