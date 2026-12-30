# Two photos side by side (3.2, orders 4-6)

Branch `wip/3.2-batch`. Owner's order: "選兩張以上，並排顯示，放大和移動同步；可對齊到各自的眼睛（沿用 eyes.py）。直接按 Z／X 或評分。不顯示任何清晰度判斷。"

## Name, place, key

- **兩張並排** (Side by Side) is the fourth of the buttons 格狀, 單張, 比較 in the top row. 比較 stays what it is: *one* photo, before and after its edits; the new name
  says "two photos". Also in 檢視, in the menu of a photo, and in the tool search.
- **Alt+C** (Option+C on a Mac): Lightroom for the desktop opens its Compare view with it (Adobe, "Compare photos side by side in Lightroom", read 2026-12-30). C alone is the crop
  here as there, and N, Lightroom Classic's survey, is taken by the eye view.

## Two, not a grid

The left photo stays (固定), the arrow keys change the right one (候選 2 / 8). For a burst that is one question at a time, "is this one better than the best so far", with the largest
pictures there is room for: at 1030 x 670 each has 255 x 465 pixels, in a grid of four it would have half of that, and at 100 % on the eyes hardly an eye. ↑ (換到左邊) moves the better one to the left
and brings the next. More than two photos selected: only these are candidates; else the whole list as it is filtered. One selected: it and the one after it.

| | |
| --- | --- |
| ← → | the last, the next candidate |
| ↑ | the right one is held from now on, the next one comes |
| Tab, a click | the active photo (gold frame) |
| Z X U, 0 to 5 | flag and stars of the active photo, one step of the history each. It stays there: the program has no setting that goes on by itself |
| Space, double click | 100 % and the whole photo |
| wheel, Ctrl+= Ctrl+- | whole, 50, 100, 200 % |
| drag; Shift and drag | both; the one under the pointer |
| 連動 | off: each by itself. On again: the same size, each where it is |
| Y, 對齊眼睛 | each at its own eye, the same size; N the next face |
| Enter or D; Esc or 返回; G | the active one alone; back where it was opened; the grid |

## Rules

- What is shown is what the single view shows: the photo with its edits, turned and cropped (`PreviewRenderer`, the same frames). At 100 % a pixel of the photo is one of the screen, in both
  photos, whatever their sizes; the two views have the same pixels (test).
- **Eyes**: those `eyes.py` finds, or the place said by hand, taken over into the developed frame (`developed_place`), through turns, straightening and crop. No eye: the photo stays where it is and says
  沒有找到眼睛.
- **No word about focus or sharpness**, a test looks for them.
- The active photo is the current one of the list: panels, copy, paste, delete, export go to it. A slider that is let go, a paste, an undo: the picture follows.
- **A photo beside its virtual copy** (4-2) is a pair like any other: each with its own edits, crop, stars and name (`IMG_1.jpg`, `IMG_1.jpg · 副本 1`). The file is developed once for both while what
  belongs to the developing (RAW develop, negative, lens) is equal; the eyes are looked for in the file and brought into each version's own frame.
- The line under the histogram (camera, lens, exposure) is that of the active photo.
- A filter that takes a photo out of the list because of the stars just given does not take it off the screen; going on goes to the next one that is left. A photo that is deleted makes room for the next.
- The photo files are not opened for writing, and nothing is stored but stars and flags.

## How

`tone_relay/compare_view.py`: `develop`, `widen`, `enlarge`, `quick`, `eyes_on` (plain, on workers), `CompareView` (draws), `Compare` (`MainWindow.compare`). While it is open the window is as in the grid
(`gallery_open`), so no photo is opened behind it; `_set_gallery`, whichever way, ends it. `shortcuts._run` asks `Compare.takes` for the few keys that mean something else here.

What is seen, in this order: the thumbnail; the camera's JPEG (turned and cropped as the photo is); the developed photo at 1560 px; for a RAW above that the half-size frame its decoder makes anyway;
the full size. Developing is one job at a time, chosen when the last one ends: the active photo, the other one, the next, the last one. A photo that was only passed is given up at its next step.

**Memory.** Held: the frame of 1560 px of 8 photos beside the two on screen at most (16 MB each); the half-size frame of the two and their neighbours, RAW only (60 MB at 40 MP); at full size, 8 bits a channel, the two on screen and one more, as far as
512 MB go (24 MP: 69 MB, 40 MP: 115 MB, 60 MP: 174 MB each). Leaving gives back all but the small ones at once, those after a minute. Before a photo is developed at full size the free memory is asked for: seven RGB16 frames of it and 512 MB
(measured: 1.7 GB for 40 MP X-Trans, 1.8 GB for 60 MP Bayer); with less the smaller picture stays, and that is said.

## Measured

`python benchmarks/compare32/measure.py <folder>`, two shared processors, offscreen. *Held*: the longest time the interface thread did not answer.

| | something of both seen | developed, 1560 px | at the eyes | full size | held |
| --- | --- | --- | --- | --- | --- |
| 8 JPEG of 24 MP: opened | .4 to .6 s | .8 s | | | 20 to 23 ms |
| ... the next one | .01 to .02 s | .27 to .57 s | | | 17 to 36 ms |
| ... at 100 % on the eyes, one step | .01 s | .01 s | .3 to .6 s | .55 to .84 s | 18 to 21 ms |
| RAW: the next one | .01 s | 1.4 to 3.6 s | | | 17 to 34 ms |
| ... at 100 % on the eyes: 20 MP | .02 s | .02 s (ahead) | .7 s | 5 to 6 s | 22 to 31 ms |
| ... 60 MP Bayer | .01 s | .01 s (ahead) | .8 s | 14 to 20 s | 19 to 22 ms |
| ... 40 MP X-Trans | .01 s | 3.6 to 4.6 s | 2 to 4 s | 24 to 28 s | 16 to 20 ms |

The last column but one is the develop of the program itself (16 s for the X-Trans file on this machine, alone); the single view needs as long. The process took 1.3 GB at the most for the JPEG, 3.8 GB for the RAW files of 40 and 60 MP.

## Limits

- Two photos only, always left and right. Wide photos are small in a narrow window: F (full screen) or putting the panel away (F8) makes room.
- RAW files with a person in them were not at hand; the eyes were tried on JPEG and on photos made from the portrait of the program, also turned and cropped.
- An effect whose model is missing is left out and that is said, as in the single view.

## Tests

`tests/test_compare32.py` (30), from `tests/`: `python -m unittest test_compare32`. Taking it back: revert the commit; nothing of it is stored.
