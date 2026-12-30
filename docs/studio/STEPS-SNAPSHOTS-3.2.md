# The list of the edit steps, and named snapshots (編輯步驟、快照, 3.2)

Owner's list 3.2, item 4-5. Branch `wip/3.2-catalog`. Not released.

## What the user gets

- 步驟 in the row at the left edge (also 檢視 › 步驟與快照, and the search for tools): the column that has the folders shows the steps and the snapshots
  instead. 資料夾 or F7 brings the folders back. The program remembers which of the two was there.
- **編輯步驟**: what was done, the newest on top. A click goes there, back or forward. The place the history is at has an orange bar; what lies
  above it was undone, is dimmed, and stays until the next new edit. The last row is 一開始的樣子; with a hundred steps, 最早可以退回的樣子.
- **建立快照…** (also in 編輯): the edits of the shown photo as they are now, under a name; date and time are suggested. As many as wanted. A click
  applies one, as one step of the history. Right click: 套用, 重新命名…, 刪除…. Deleting is asked about: undo does not bring one back.
- Nothing deletes a snapshot by itself.
- No key of its own: Lightroom Classic has Ctrl+N for a snapshot, which other programs have for something new, and the albums (4-8) may want it.

## Decided: which steps the list shows

`undo_history` and `redo_history` are one row of at most 100 steps, for the session and for all photos. Three ways were weighed:

1. *Only the steps of the shown photo.* A click on the third would also take back what was done on other photos in between, without a word: the row is
   one. Or it would take back the shown photo's steps alone; then the settings stored in the steps that stay (a paste onto twenty photos, a rename, an
   exchange of names) do not fit what is there, and "exactly what that many undos do" is not true.
2. *A history for each photo.* That is Lightroom Classic's. Undo would have to be another thing than the list, and what one step does to several photos
   has no place.
3. **All steps, each saying whose it is.** Those only on other photos are quieter and have the name of the photo under them, those on several their
   number. After a move the line at the bottom says 已退回 5 步，其中 2 步在其他照片.

The shown photo stays shown when any of the passed steps was on it (or on a selected one). Otherwise the last photo that was passed is shown, as with
Ctrl+Z.

## One move is as many single ones

`history_steps.py`, `_through_steps`: Ctrl+Z, Ctrl+Shift+Z and a click use the same text, with one step or many. What is done once at the end: the
picture, the record in the catalog, the `.xmp`, the marks. What is done for each step in its order: a match under way is given up, what a renamed photo
gets or gives back (`_moved_stepped`), copies that come and go. A RAW file is developed again only when its develop settings are others at the
end than at the beginning. Parts of a person whose match was never fitted (`_fit_parts`) are fitted at the end, for a photo that is not shown when it is
shown. Not during a batch, as Ctrl+Z. An edit that is still being made (a slider held, a crop not yet accepted) becomes a step first.

## What a snapshot is

Table `photo_snapshots` in the catalog: path, number of the virtual copy (0: the photo itself), time made (also its name for the program), name, size and
time of the file, revision, settings, deleted, and two columns for photos that changed names. `snapshots.py` has all that knows the table.

- The settings are stored as in `edits` (`encode_state`): the rules for older frames, for settings of a newer version (said when it is applied), for the lens,
  and the check of a same-scene match against the file hold as for a photo that is opened. A snapshot nobody can read is said and changes nothing.
- **Not in it:** rating, flag, label. They are about the photo, not about one of its looks; applying a snapshot leaves them.
- It belongs to one version of the photo. A new virtual copy starts without: it is one more look already, and with a copy of each snapshot the same ten
  names would stand behind each version, of which nobody knows whether they are still the same.
- **Not in the `.xmp`**, for the reasons in `VIRTUAL-COPIES-3.2.md`: 3.1.0 rewrites the file without a word, so nobody could tell which of two lists is the later
  one. Said in the box that asks for the name, and in the tip of the button.
- A deleted one stays as a row with the time, so that an older copy of the catalog does not bring it back when a damaged one is repaired.

### Renamed and moved photos

The snapshots go with the photo, by the rules of `CATALOG-3.2.md`, also when it has nothing but snapshots: they count as a record in `find_moved`, get a
fingerprint, and are put aside when the photo gives way to another of that name (`left_records` has the edits, the column `print` the snapshots).
The question says how many come along. Undo of 套用之前的編輯 takes them back, redo brings them again (a photo that has nothing else gives no step: nothing
about it changes). Exchanged ones are stored with the record
of the photo, in one transaction: at no moment do the snapshots of one photo stand with the edits of another.

A photo renamed and opened by 3.1.0 first has a record under its new name, without the snapshots. They are looked up by themselves, as the copies are.

## Tested, measured

- `tests/test_steps32.py`: 240 moves of random length in 12 random histories (settings, crop, RAW settings, match, parts, rating, copies made and deleted,
  pastes; seed fixed) end with the settings and marks of all photos, the list, the undo and redo rows and the content of the catalog's tables as single
  steps from the same start do. The single steps in the test are the text of 3.1.0, not the function that is tested. Apart from that: names exchanged and
  passed, a RAW setting that comes back to what it was, 18 steps that give one save, one `.xmp` a photo and pictures of the end only.
- `tests/test_snapshots32.py`: made, applied, renamed, deleted, there the next day; versions apart; renamed, moved and exchanged photos with nothing
  else; 20 frames of one size and time; exchange taken back and done again, also faster than it is saved; changed file; newer and unreadable
  records; busy catalog; closing window; daily copy and repair.
- 31 protections were taken out one at a time in a copy of the tree. The first time ten went unnoticed; the tests were completed, now each fails one.
- 3.1.0 and 3.0.1 (`benchmarks/catalog32/earlier_versions.py`, their own code on a copy) open a catalog with snapshots, store edits, make their daily
  copy, are the first to see renamed photos, and leave the table as it is; all snapshots are found afterwards.
- Two processors, no display (`python benchmarks/catalog32/measure_steps.py`), 2,500 photos:

| | |
| --- | --- |
| folder opens, without a snapshot / with one of each photo | 0.34 s / 0.33 s |
| the list of 100 steps is made | 2 ms |
| what a move of a slider costs more, list open or not | under 0.01 ms |
| 99 steps back, one by one / with one click (small JPEG, picture not counted) | 1.56 s / 14 ms |
| 建立快照, until the window is free again | 6 ms |

- Pictures of the window at 1030 x 670 in three languages.

## Limits

- A photo that has nothing but snapshots, whose file another program changes and somebody then renames before it is edited again, is not found: its size and
  its content are others than those stored with the snapshots. (With an edit in between it is.)
- The list of the steps is that of the session, as undo always was. A snapshot is what stays.
- A damaged catalog that 3.1.0 or 3.0.1 *repairs* loses the snapshots: they copy the tables they know. The damaged file and this version's daily copies have them.
- 永久刪除 of a photo leaves its snapshots in the catalog, as it leaves its edits.
- Not run on Windows or macOS by hand; the hosted run comes with the batch.

Rollback: revert the commit. The table stays in the catalog and is looked at by nobody.
