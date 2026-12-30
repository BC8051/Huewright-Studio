# Virtual copies (虛擬副本, 3.2)

Owner's list 3.2, item 4-2. Branch `wip/3.2-catalog`. Not released.

## What the user gets

- 照片 › 建立虛擬副本, Shift+M, or the menu of a photo: a second version of the photo, behind it in the list, 「副本 1」, 「副本 2」. It starts with
  the edits, rating, flag and label of the photo (or copy) it was made of, and goes its own way from then on. Several photos selected: a
  copy of each. On its picture is a badge with the number: in the narrow film strip the name is cut off.
- `Delete` on a copy, or 刪除虛擬副本: the question says that the photo is not affected. Both, making and deleting, are steps of the history.
- A copy is exported like a photo. Where the name is taken, the export does what it always did: `_02` in the simple dialog and in a batch, a
  warning in the classic one. Nothing is written over.
- Copying and pasting settings, the reference match, filters, thumbnails, the eye view, the batch: as for a photo.
- A photo that is deleted or taken from the list takes its copies along, and brings them back.
- **The copies are in the catalog of this computer only.** Said in a box when the first one is made, and in the tip of the setting that writes the
  `.xmp` files.

## Why not in the `.xmp`

Tried with the published programs (`packet_for` and the command Ctrl+Shift+S): when 3.1.0 or 3.0.1 stores an edit into an `.xmp`, an *attribute* of
our namespace they do not know stays, an *element* is gone. So the copies could go along as an attribute. But 3.1.0 leaves no word that it has
rewritten a file without knowing of them: whether a copy was deleted on the other computer, or never seen there, or is older than the one here,
nobody could tell, and the rules of `SIDECAR-3.1.md` (which side counts) have no answer for a list that is changed on both sides. Lightroom Classic
keeps its virtual copies in the catalog only, too. It can be added later: the table has all that is needed.

## What a copy is in the program

The window knows a photo by its `Path` nearly everywhere. Three ways were weighed:

1. *A key of another kind* (photo and number) in place of the path. Every place has to be changed at once; one that is forgotten compares a path with
   a pair and quietly finds nothing, or the photo.
2. *A path that reads the photo* (a subclass of `Path` whose `__fspath__` is the file). Nothing has to be changed for reading. But a forgotten place that
   writes, renames or deletes does so with the original photo.
3. **A path that cannot be**: `/photos/A.RAF/<copy 2>/A.RAF`. `A.RAF` is a file, nothing lies in it.

The third: a forgotten place gets an error from the system, reading or writing, and cannot touch the photo, its record or its `.xmp`. Tested for opening,
writing, a file beside it, a new folder, renaming, copying over, deleting (`Paths` in `tests/test_virtual_copies32.py`). Name, stem and ending are the
photo's. On Windows `<` and `>` are not allowed in a name (the path was looked at with `PureWindowsPath`; not run on Windows yet).

`photo_copies.py`: `path_of(file, number)`, `number_of(path)` (0: the photo itself), `file_of(path)`. `Edit.file` and `Edit.title` in the window.

**Rules for whoever writes a new place:** reads the file: `shot.file`. Shows the name: `shot.title`. Keeps something of this version (settings, a picture
with its look): `shot.path`. Writes beside the photo: not at all for a copy.

## The places

| place | key now | for a copy |
| --- | --- | --- |
| `photo_index`, `display_paths`, `photos` | `shot.path` | its own entry; `_with_copies` puts it behind its photo |
| the order of the list (`photo_filter.py`) | file, then number | the versions of a file follow each other; what makes a new list is `_ordered(self._with_copies(...))` |
| `pending_saves`, `pending_marks`, `EditStore.save_many` | `shot.path` | goes to `photo_copies`; `_save_many` and `set_deleted` raise for a copy's path |
| `EditStore.read_many`, `read_changed`, `read_changed_marks` | file; copy | the copies of a photo come with it (`EditStore.copies`) |
| `edits`, `photo_marks`, `photo_flags`, `deleted_photos`, `moved_photos` | the photo | never a copy |
| `catalogued`, `moved_asked`, `names_held`, fingerprints | the photo | asked for its file (`file_of`), or skipped |
| `find_moved`, `left_records` | the photo | its copies are part of its record (`MovedRecord.copies`), also when it has no edits itself |
| `sidecar_*`, `Ledger`, `sidecar.write`, `_look_beside`, `_settings_brought` | the photo | left out (`_may_have_file`); `write` raises |
| the command for `.xmp`, 較早的 XMP 版本 | the photo | left out; said |
| `load_photo`, `thumbnail_photo`, `quick_preview`, `file_signature` | | take a copy's path and read its file |
| lens analysis, same-scene match (SHA-256 of the file), camera data, batch and export source, default folder | `shot.file` | the photo's |
| thumbnails on disk | file; and the number for the picture with the edits | one plain picture for all, a look of its own for each |
| `full_frames`, `quick_looks`, `unsupported`, `sidecar_differs` | `shot.path` | its own entry of the same file |
| results of a batch | their order | (photo and copy have one source: until now they were found by it) |
| `_deleted_paths`, `folder_hidden` | the photo | with its photo (`copies_away`) |
| eyes: records of the window; the store | `shot.path`; file | the place of an eye is the photo's, also when it was said on a copy |
| settings copied from (`lens_copy_source`) | `shot.path`, compared by file | a match made for this very photo holds for its copies |
| opening from another window, dropping, folders | files | no copy comes that way |
| `AI RAW` noise reduction kept on disk | file (through `load_photo`) | shared |

## In the catalog

Table `photo_copies` (path, number, size, time, revision, settings; revision of the mark, rating, label, flag; deleted). `_repair`, the copies a day and
`_refill` treat it like the others; a catalog that has nothing but copies gets its daily copy as well.

- A deleted copy stays as a row with the time: undo brings it back in this session, and its number is not given to another one.
- 3.1.0 and 3.0.1 open the catalog, show the photos and leave the table as it is, and ask nothing about it after a rename (their own code on a catalog with
  copies: `python benchmarks/catalog32/earlier_versions.py <tree of v3.1.0> <tree of v3.0.1>`).
- When one of them is the first to open a renamed photo, it stores the edits under the new name and leaves the copies under the former one. The photo
  has a record then, and nobody looked for more. So photos with a record that never had a copy are looked up once more, among the copies only
  (`EditStore.find_moved`, second part); by the same rules, and not at all while the catalog has no copies.

## Tested, measured

- `tests/test_virtual_copies32.py`. Eight protections were taken out one at a time in a copy of the tree: each time a test failed.
- 2,500 photos (`python benchmarks/catalog32/measure_copies.py`, two processors, no display): Shift+M holds the window for 0.11 s, on a hundred photos at
  once 0.20 s; `Delete` on one photo, as in 3.1: 0.23 s. The folder opens in 0.29 s without and 0.33 s with 100 copies.
- Pictures of the window at 1030 x 670 in three languages.

## Limits

- Not on another computer (see above).
- A damaged catalog that 3.1.0 or 3.0.1 *repairs* loses the copies: they copy the tables they know. The damaged file and this version's daily copies have them.
- After the program was closed a deleted copy cannot be brought back from the interface.
- 永久刪除 of a photo leaves its copies in the catalog, as it leaves its edits.
- Not run on Windows or macOS by hand; the hosted run comes with the batch.

Rollback: revert the commit. The table stays in the catalog and is looked at by nobody.
