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

## Tried on the merged tree (main agent, 2026-12-29)

60 public RAW files of six makers in the real window, offscreen, two processors, one worker thread: the twelve cells in view 5.8 s,
the rest of the folder 13.8 s; no photo file, rating, flag or history entry changed. With the modes off the program is as fast as
`integration/3.1` @ `4653e9e` (two runs each: list 0.03 to 0.05 s, one step through the photos 30 to 57 ms in both, settled after
11.1 to 11.4 s before and 11.4 to 11.7 s now). Found on the way and corrected, as old as 3.0.1: going back to a photo that was
loaded while it was only passed left 解碼來源照片… in the status line.

## Finding the eyes

`eyes.py` (the search, the pieces, the store) and `eyes_camera.py` (what the camera wrote). No new model: the face detector
and the contour model are the two that the retouching uses already (`face.onnx`, `face_mesh_v2.onnx`). Machine of all times
below: 2 cores of a virtual server; a real computer is faster.

### What the camera wrote

The JPEG and the focus point are read from the file's own directories: 0.2 to 0.6 ms for both. LibRaw is not asked for the
JPEG (it reads the whole file for it: 0.1 to 1.9 s). For 183 of 187 sample files the bytes, the size and the orientation are
the same as LibRaw's; a Sigma X3F is not read, and three have no JPEG in either way (a Hasselblad .fff, a Sigma fp, the R8's
CR3 with HDR PQ). A file without a JPEG of at least 640 pixels has no picture here (`find` and `crop` give None).

How the focus points were checked: the point was drawn on the camera's own JPEG and looked at, for files of raw.pixls.us
(CC0). Only points off the middle prove anything. About half of the pictures are sharp from front to back and show no more
than that the place makes sense; in the others the point lies on what is sharp before a blurred ground.

| maker | read | files with a point | looked at, off the middle | what they show |
| --- | --- | --- | --- | --- |
| Fujifilm | 0x1023, pixels of the JPEG in the RAF | 121 of 126 | 16 models | as said above, also for photos taken upright (X-H2 turned right, X-A3 and X100VI turned left) |
| Sony | 0x2027 with its own size | 116 of 177 | 15 models | the same; the one upright file has its point in the middle, so turning is taken from the other makers' rule |
| Canon | 0x0026 / 0x003C; of several points in focus the one in their middle | 142 of 170 | 15 models | the same, one of them upright (EOS R10) |
| Nikon Z | 0x00B7 versions 03xx, 04xx, where the camera names a place | 43 of 49 | Z 6, Z 7, Z 7II, Z fc, Z 9, Z 30 | the same, the Z 30 upright |
| Panasonic | 0x004D, fractions | 359 of 404 | 14 models | the same; the upright files have their point in the middle |
| Olympus, OM | 0x0305, fractions | 36 of 81 | 11 models | the same; no upright file |

Left out: **the faces and eyes the cameras write.** Fujifilm's are in 0x4100 to 0x4203, but not one of the 126 RAF files that
could be read has any, the photos with a free licence that were reachable had lost their maker's notes, and Wikimedia Commons
did not answer. So `source` is never 'camera' yet. `benchmarks/eyes31/camera_faces.py <folder>` prints for the owner's own
files how far the camera's eyes lie from those the program finds; with a few such lines they can be switched on. Also left
out: the grid of points that a Nikon names when it names no place (6 of the 49 Z files, among them the Z 8 sample), Nikon's
and Sony's SLRs, Sony's enciphered fields, the focus point in HEIF files.

A focus point is where the camera's frame was. With manual focus it says nothing about the focus.

### The search

1. The JPEG in full up to 36 MP, by halves above; searched at about 1600 pixels.
2. The detector at 320 and 640 pixels; at 1280 when there is no face, or none where the focus point is; at seven other angles
   when there is still none.
3. Every place it names is looked at again, by itself and large enough, at three sizes. A face is what gets .84 or more as
   the middle score (.76 when the contour model does not deny it). A head that lies is taken for an upright one too, with
   the eyes in the wrong place: so the seven other angles are tried unless the contour model is very sure.
4. The contour model gives the eyelids; it looks twice, the second time through a window laid by its first answer. Where it is
   not sure of the face, its eye has to agree with the detector's. No agreement: the middle of the face, no eye.
5. Which eye: the detector is shown each half of the face alone, the other black. It knows half a face about as well as a
   whole one, but not a half with hair, a hand or a patch over the eye, nor the far side of a turned head. When both do
   equally well: the one that is seen wider.
6. The main face: the one the focus point is on; else the one with the point on the body below it; else the largest, near the
   edge counted less. A face smaller than 8 % of the picture with the focus point elsewhere is a bystander (somebody behind a
   figure in a helmet): the answer is then the focus point, `source` 'focus', and the faces are listed all the same.

### How often it is right

Looked at one by one, on contact sheets (`benchmarks/eyes31/measure.py`). *Right*: the point is on an eye that shows, open or
closed, or on the dark glass in front of it. *Wrong*: on something else, or on a bystander. *Face only*: the middle of a face
whose eye was not told. *Missed*: an eye shows, nothing was found. *Nothing to find*: backs, silhouettes, full masks, eyes
under a hand or a helmet, no people; the answer was 'none'.

The first set was used to set the limits, the second to find faults (heads askew, the halves of a face), so their counts
flatter the program. **The third is the honest one:** 165 photos nobody had looked at, taken when everything stood. Two of its
six wrong ones were heads askew with a good reading at hand that was not chosen; that was mended afterwards (116 right, 4
wrong now, and no photo of the other sets got worse). The conventions were looked at once.

| photos | | right | wrong | face only | missed | a mask, a print, an animal | nothing to find |
| --- | --- | --- | --- | --- | --- | --- | --- |
| first set (limits) | 149 | 96 | 4 | 0 | 8 | 1 | 40 |
| second set (faults) | 247 | 161 | 6 | 2 | 21 | 1 | 56 |
| **third set (first look)** | **165** | **114** | **6** | **1** | **11** | **2** | **31** |
| conventions, cosplay | 40 | 26 | 5 | 0 | 2 | 1 | 6 |

So of the places it names 95 of 100 are right, and of the photos with an eye to see it finds it in 86 of 100 (third set).

By what the photo was picked for (first, second and convention sets; words of its description, so a kind also holds photos
without that):

| kind | photos | right | wrong | face only | missed |
| --- | --- | --- | --- | --- | --- |
| face, portrait | 26 | 22 | 1 | 0 | 0 |
| glasses, sunglasses | 22 | 18 | 1 | 0 | 0 |
| eyes closed | 19 | 16 | 0 | 0 | 2 |
| from the side, looking away | 26 | 15 | 1 | 1 | 4 |
| lying, upside down | 32 | 22 | 2 | 0 | 3 |
| hair, hand, cloth over the face or an eye | 38 | 23 | 0 | 0 | 5 |
| paint, masks | 26 | 17 | 0 | 0 | 5 |
| wigs, coloured hair, costumes, crowns | 64 | 52 | 2 | 0 | 0 |
| helmets, veils | 18 | 7 | 0 | 0 | 3 |
| several people | 29 | 19 | 0 | 1 | 1 |
| whole figures | 54 | 39 | 0 | 0 | 2 |
| from behind, nobody named | 42 | 7 | 3 | 0 | 4 |
| cosplay at conventions | 40 | 26 | 5 | 0 | 2 |

- 500 photos without people: a face in 1, and that is a dog's eye.
- Three of the five wrong ones at conventions have the main figure in a helmet and a bystander behind; with a camera's focus
  point (these files had lost it) rule 6 is for them. It was only tried on made files.
- One photo has a real eye patch: the other eye. Red contact lenses, painted faces and eyes behind the slit of a helmet: right.
- Missed are mostly parts of a face that fill the picture (one eye and a cheek), and full profiles that lie or look up.
- Small faces, 45 portraits set into other photos of 4416 x 2944, upright; the share is the face's height of the picture's:

| share | right | wrong | missed |
| --- | --- | --- | --- |
| 8 % | 44 | 0 | 1 |
| 5 % | 44 | 0 | 1 |
| 4 % | 44 | 0 | 1 |
| 3 % | 42 | 0 | 3 |
| 2 % | 32 | 0 | 13 |

The photos: Unsplash (its licence; addresses from the Unsplash Lite set and from the lists `korexyz/unsplash-people-v2`, `-v5`,
`-v6` on Hugging Face) and, for the conventions, 40 of Flickr by different people with the word "cosplay" (CC BY 2.0, from
`common-canvas/commoncatalog-cc-by` on Hugging Face). None is in the repository, and nobody was identified.

### In the developed photo

`find_in` with the JPEG's `Found` takes the same face and the same eye again: 40 ms, nine of ten below 220 ms. 101 photos,
other tones, 1560 pixels, measured in widths of the eye: median 0.02, nine of ten below 0.1, 3 or 4 of 101 above 0.25 (up to
1.7; faces from the side and half hidden ones); the same with 5 % of distortion either way. With a crop margin of 5 % and a
shift of 1 %: median 0.02, 7 above 0.25, one tiny face not found again. Without certainty it answers with the hint's place,
which is then off by as much as the frames differ. A place the user chose moves with the face.

### Speed

Milliseconds; "cold": the file is not in the system's memory (a fast disk). `then`: `crop` right after `find`. Piece 600 x 400.

| file | JPEG | find cold | find warm | then | crop cold | crop warm | crop, kept | find, two at once, per photo |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| X-T5 | 4416 x 2944 | 269 | 262 | 0.4 | 35 | 29 | 0.2 | 268 |
| A7 V | 7008 x 4672 | 330 | 321 | 0.5 | 89 | 77 | 0.5 | 278 |
| R6 III | 6960 x 4640 | 324 | 323 | 0.4 | 76 | 68 | 0.3 | 256 |
| S1 II | 1920 x 1280 | 190 | 193 | 0.5 | 15 | 14 | 0.4 | 186 |
| Z 8 | 8256 x 5504 | 300 | 278 | 122 | 129 | 121 | 0.5 | 227 |
| A7R V | 9504 x 6336 | 365 | 363 | 291 | 315 | 295 | 0.5 | 261 |
| JPEG, 24 MP, with a person | 4213 x 5697 | 328 | 306 | 0.2 | 74 | 70 | 0.2 | 253 |

The RAW files hold no person, so they get the whole search; of 601 photos of 2400 pixels, most with people, nine of ten took
less than 0.43 s and the longest 0.78 s (crowds, heads askew).

A camera that writes restart marks into its JPEG (Fujifilm, Olympus, Pentax) lets a piece be decoded alone; for the others the
decoder has to go through all lines above it, so a place far down in 60 MP takes 0.3 s: the aim of 0.25 s is missed there.
Two at once share the two cores. Cancelling is asked for between the steps, 10 to 30 ms apart; the look for small faces
takes 60 ms, and the decoding of the JPEG is one step too (75 to 200 ms for these files, more for a PNG, TIFF or HEIF).

### Limits

- The pieces of decoded pictures: 192 MB together, 100 MB one, the last used stay. Above 40 MP one picture at a time is
  decoded in full. Three threads through 169 RAW files: 1.2 GB for the whole process at the most, 0.6 GB after.
- 121 MP: JPEG 0.3 s and 0.1 GB to find, 0.6 s and 0.7 GB for a piece at the lower edge; PNG 6 s and 1.2 GB. More than 250 MP: None.
- PNG, TIFF, WebP and HEIF are decoded whole for `find` and again for a `crop` that is not near the last place; a HEIF of
  24 MP takes 1.8 s. 16 bits: through the loader of the photo.
- Not a JPEG in the usual colours: through its profile, as the thumbnails do; a JPEG in Adobe RGB without a profile is shown as
  the thumbnails show it (pale).
- A statue, a doll, a poster, an animal can be found; that is accepted.
- `EyeStore`: one SQLite file `eyes.sqlite3` in the folder it is given, 100 000 photos, the oldest go first, places of the user
  stay. It is not synced to the disk at each write: after a power cut it may be damaged, is then renamed to `eyes.damaged`
  and begun anew, and the places the user chose are lost with it. A higher `eyes.VERSION` drops what was found, not those.

### Tests

`test_eyes31` (43): files built in the test for six makers in all eight orientations, 360 damaged ones, pieces against the whole
decode for eight kinds of JPEG, scales, colours, the bounds of what is kept, threads, the store (damaged, locked, two
programs), and on the photo that comes with the program: turned, small, lying, one eye covered, focus points, calling off,
`find_in`. Without the models and that photo the class of the search is left out, not skipped.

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
