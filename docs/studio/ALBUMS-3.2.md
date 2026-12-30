# Albums (相簿, 3.2)

Owner's list 3.2, item 4-8. Branch `wip/3.2-catalog`. Not released.

## What the user gets

- 相簿 in the row at the left edge (also 檢視 › 相簿, and the search for tools): the albums with their numbers, in the column that has the folders and the
  steps. 建立相簿… (Ctrl+N, as in Lightroom Classic), a click opens one, a right click: 打開, 加入選取的照片, 重新命名…, 刪除相簿….
- 照片 › 加入相簿…, also in the menu of a photo: a list that is found by typing; a name that is not there makes a new album.
- An open album is the list of photos, as a folder is: filters, orders, 只看眼睛, 兩張並排, copying and pasting settings, batch and export work in it as they
  are. The program opens the album again that was open last.
- **No file is moved, copied or written to.** A photo can be in any number of albums, a virtual copy is there for itself.
- **Taking out is not deleting.** In an album the key Delete takes the selected photos out of it, as in Lightroom Classic. Its entry in the menu says 從相簿移出 then,
  從清單移除選取照片 is gone, and the question says that nothing is deleted. To delete a photo from the program one goes to its folder (在資料夾中顯示).
- A photo that is not there stays in the album: 找不到 on its last picture, and where it was. It can be rated and pasted to. It is there again when its disk is, and when the
  folder it was moved or renamed to is opened.
- Making, renaming, deleting an album, adding and taking out are steps of the history. Deleting is asked about as well: undo ends with the session.
- **The albums are in the catalog of this computer only.** Said in the panel, in the boxes, and in the tip of the button.

## Decided

- *Order by hand:* not made. The orders of `FILTER-SORT-3.2.md` hold, and 加入順序 is the order in which the photos came. Dragging in a grid that can be filtered and
  sorted is a feature of its own (what does a drop mean while the list is sorted by time?).
- *Delete:* see above. The question goes with the setting 刪除前先詢問, and says how to get the photos back.
- *A new virtual copy made in an album* is in it, as in Lightroom Classic. A copy that is in an album is shown without its photo.
- *Two albums of one name* are not made: the box says that there is one.
- *No question* when a photo has changed its name and nothing but its places in albums goes with it: nothing about the photo changes. Where edits come along the question is
  asked as before, and the place in the album follows whatever the answer is, also with 不套用: that photo is in the album, whoever wants its earlier edits.

## In the catalog

`albums` (id, name, revision, deleted) and `album_photos` (path, number of the copy, album, added, size, time, revision, deleted, print, became), an index by album.
`_repair`, `_refill` and the copies a day treat them like the others. 3.1.0 and 3.0.1 leave them alone.

What follows a photo to its new path is in `followers.py` now, for the snapshots and the albums: found by path, by size and time, by fingerprint; put aside when another photo
gets the name; brought with the record of the photo, in one transaction. The difference: a snapshot stays at the former path as well (a disk can come back), a place in an
album does not, or the photo would be in the album twice, once as missing.

A place in an album counts as one record of the photo in `find_moved`, but not as a newer one than its fingerprint (`photo_prints._NEWEST`): that check is for edits an
earlier version stored without knowing of fingerprints, and none stores albums. A fingerprint that is void when a photo comes into an album is thrown away.

## Photos that are not there

Whether the files are there is asked by `Reach`, one thread for each disk, which nobody waits for longer than a second. A folder that is not there is asked about once, not for
each of its photos. The album is shown with what is known; `所在的磁碟還沒有回應` is said of the rest, and when the disk answers the list follows. Until then, and for what is not
there, nothing asks for the files again: no thumbnail, no develop, no data of the camera (an empty answer would be kept for good), no `.xmp`. What is changed meanwhile is stored
in the catalog, and written beside the photo when it is there again.

## Tested, measured

- `tests/test_albums32.py`: 32 tests of the tables and of the window. 30 protections were taken out one at a time in a copy of the tree. Six went unnoticed the first time: for four the
  tests were completed, two were code that was not needed and is gone.
- `benchmarks/catalog32/earlier_versions.py`: 3.1.0 and 3.0.1 on a catalog with an album, also of a photo with nothing else, before and after a rename.
- Two processors, no display (`python benchmarks/catalog32/measure_albums.py`): 2,500 photos of 25 folders in one album, 200 more albums with 240,000 places:

| | window held | in all |
| --- | --- | --- |
| an album is made of 2,500 photos | 30 ms | 30 ms |
| the list of 201 albums | 0.16 s | 0.29 s |
| the album of 2,500 opens | 72 ms | 0.34 s |
| the same, no photo is there | 0.12 s | 0.29 s |
| one photo is taken out / undo | 0.13 s / 74 ms | |
| all are taken out / undo | 0.11 s / 0.11 s | |

- Pictures of the window at 1030 x 670 in three languages.

## Limits

- Not on another computer.
- Photos cannot be dragged onto an album.
- A photo whose file another program has changed, and that was renamed before it was edited again or its album opened, is not found.
- When another photo has the name of a missing one, the album can only say how many are missing: there is no place to show it at.
- Adding photos on a network drive has their fingerprints read in the background, 192 KB a photo, as editing them does.
- A damaged catalog that 3.1.0 or 3.0.1 *repairs* loses the albums: they copy the tables they know. The damaged file and this version's daily copies have them.
- No real network drive was at hand: a disk that hangs was put on in the test. Not run on Windows or macOS by hand; the hosted run comes with the batch.

Rollback: revert the commits. The tables stay in the catalog and are looked at by nobody.
