# Similar photos as groups, and eyes that may be shut (3.2, orders 4-10)

Branch `wip/3.2-batch`. Owner's order: "用拍攝時間加縮圖相似度分組，可收合。用現有的眼皮輪廓標「可能閉眼」；瞇眼笑、低頭、遮住時不標。不自動排除、不刪除、不評比清晰度。"

相似照片 in the row under the grid (also 檢視 > 相似照片, and the tool search) has four entries: 把相似的照片分組, 全部收合, 全部展開, 標示可能閉眼. Both switches are off until somebody turns them on; then they stay on.

## Groups

`photo_groups.py` (no Qt), `group_view.py`. Two things must agree: the photos follow each other in time, and their thumbnails are alike. The longer the pause, the more alike they must be: .45 within half a second (only where the camera writes a
part of the second), .60 within 2 s, .72 within 30 s, .80 within 2 minutes; after that never. Compared are the ranks of the tones (a step of the exposure changes nothing) and the place of the edges, 48 pixels on the longer side, with a move of up to a tenth. The
thumbnails the program keeps are used, and the times it has read; nothing is developed.

- **Photos without a time** (a scan, a file without EXIF): only the neighbour by name, and only from .80 on. The time of the file is not used: a copy often has a new one.
- Two cameras that take turns: a photo may join one of the last four groups. A slow pan does not become one group: each photo must also be a little like the first (.40).
- A photo and its virtual copies are one photo and no group. RAW and JPEG of one shot are a group of two.

**Measured** (25 pictures of scikit-image, scikit-learn and matplotlib, three videos of scikit-video; `benchmarks/groups32/likeness.py`):

| | likeness |
| --- | --- |
| one picture taken twice, moved, turned, up to 1.5 stops apart | .64 at the least, .73 and more in 99 of 100 |
| two different pictures | .30 at the most, but for the two halves of a stereo pair (.84) |
| another framing of the same picture (half as near again, or a third aside) | .25 in the middle, .66 and more in one of twenty |
| a man talking, 1 s apart / 2 s apart | .66 to .92 / .49 to .84 |

Whole shootings, made (20 of 40 motifs): **3.7 % of the neighbours that belong together were parted, none of 780 that do not were joined.** Where the next motif is often another framing of the same scene, 4.8 % and 4.0 %. In the videos, taken as bursts of 3 and 10 a second, nothing was joined
over a cut; a fast pan is parted (10 of 119 neighbours at 10 a second).

## Folding

A click on the number, S, or the menu of a photo. A folded group is one photo with the number of all. Which one: the one the user has picked, else the one with the most stars, else the first; one he has rejected only when all are. It is chosen when the group is
folded and stays, whatever is rated afterwards.

**What is folded away is not touched.** It is not in the list, as if a filter had taken it away. So stars, flags, paste, delete and export go to the photo that is seen; Lightroom Classic does the same (Adobe, "How to stack photos", as of 2026-12). The window says so:

- the row under the grid: `3 張 · 已選 1 · 收合 4 張`; after a mark, a paste, a reset: 收合在相似組裡的 3 張沒有變更; in the question before a deletion: they are not deleted and stay in the list
- before an export or a batch: 有 4 張照片收合在相似組裡，現在看不到。要包含它們嗎？ with the numbers on the buttons. Closed without an answer: nothing is exported
- 選取整組 opens the group and selects all of it: what is done then is done to all

Nothing is folded by itself. Groups come up open in every folder, and a folded one opens when a photo joins it. Order and filter go on; only what passes the filter counts as folded away.

## 可能閉眼

`eyelids.py`: how high the opening between the lids is, by its width, from the contour of the face mesh the program has.

A shut eye is .02 to .11 in a video of a real person and .05 to .17 as drawn on portraits; a narrow eye that is open .11 to .23. One limit for everybody would mark who laughs. So a face is held against **itself**: marked when it opens its eyes less than .55 of
what it does in at least two other photos of its group, at the same place and size (who it is, is not asked). Alone, only lids that lie flat on each other (.08) count.

Not judged: a small or uncertain face, a head turned (45 degrees as made) or bent by 30, an eye under something without a dark line of lashes. Several faces: 可能閉眼 1/3, one of three faces found. Dark glasses are seen as open eyes. Somebody who looks down may be marked.

**Measured** (four portraits with the lids drawn, eight photos each; `benchmarks/groups32/lids.py`):

| | marked alone | in its group |
| --- | --- | --- |
| open; laughing, 40 and 50 % shut; narrow, 60 % | 0 of 128 | 0 of 128 |
| narrow, 70 % | 0 of 32 | 2 of 32 |
| nearly shut, 85 % | 5 of 32 | 8 of 32 |
| shut | 8 of 32 | 24 of 32 |
| bent by 30 with low lids; turned by 35, shut; a hand over the eyes | 0 of 32 | 0 of 32 |

A real person, 120 frames of a video with a face 64 pixels high: marked were two frames, both with shut eyes, and no other; two more with the lids nearly shut were not. A shut eye behind strong glasses was never found.

**This is thin**: five people, one of them real in motion, no photo of somebody who really laughs with narrowed eyes (it is drawn), no eyes that are narrow by nature, no make-up or false lashes, no wig over an eye. That is why the mark is off by default. It needs a trial on the owner's own photos.

It runs in the background, one photo after the other, only while the editor has nothing to do; .16 s for 24 MP once the eyes are known. Kept beside the places of the eyes, in a table of its own; `eyes.VERSION` is what it was, places set by hand stay.

## The store of the eyes

Two frames of a burst of one size and one time that exchanged their names got each other's eyes. Now a small part of the content is read for such photos, and for no others, and what is kept goes along with its picture, also a place set by hand. Rows stay under their path, so 3.1.0 reads them.

## Rows that are too narrow

`narrow_rows.py`: on a computer whose fonts are wide the last button of a row was squeezed (found on the hosts, which have no fonts). Buttons with a sign now give up their words one after the other: in the header 兩張並排 after the name of the program; under the grid
相似照片, 更多篩選, the order; in the comparison 左右互換, 換到左邊, 連動, 對齊眼睛. The tip then says the words.

## The window with 2500 photos

Grouped in 4.2 s with the thumbnails at hand, folded and opened in .1 s each; meanwhile no answer for 98 ms at the most (`benchmarks/groups32/window.py`).

## Tests

From `tests/`: `test_photo_groups32` (15), `test_group_view32` (17), `test_eyes_exchanged32` (7), `test_narrow_rows32` (5). Taking it back: revert the commits; the tables `lids` and `eyes_of` in `eyes.sqlite3` may stay.
