# The catalog in 3.2

Branch `wip/3.2-catalog`, from `integration/3.1` @ `5ee92b5`. Not released.

## 4-1: the edits of a burst are found after a rename

Owner's list 3.1.1, item 2-5: 「連拍改名後，認不回編輯」. The uncompressed RAW files of a burst have one size, and from a memory card
one time. `EditStore.find_moved` knew nothing else, so after a rename nothing was applied. Found on the way, and worse: where two such
frames **changed names**, each showed the edits of the other, without a word.

20 files of exactly one size and time, each edited in another way (`tests/test_moved_prints32.py`; the same steps with the published
programs):

| | 3.0.1 and 3.1.0 | now |
| --- | --- | --- |
| all renamed | 0 right, 20 "cannot be told" | 20 right |
| names exchanged | 0 right, **20 at a wrong photo** | 20 right |
| folder moved | 20 right | 20 right |
| folder moved, names exchanged | 0 right, **20 at a wrong photo** | 20 right |

What the user sees: the question of 2.8 (照片改名或搬移後: ask, always, never), now for these photos too; one step, Ctrl+Z takes it back and
it is asked again at the next start. A photo that was never edited and shows the edits of one that had its name is in the same question
(「其中 1 張沒有編輯過……會拿掉」).

### How

- `photo_prints.py`: a fingerprint of a file's content, three BLAKE2 sums of 64 KB each: at the start, at 40 % and at 69 %. Not at the end: in
  the RAF of the X-T5 and the lossless ARW of the a7R V half of the last 64 KB is one filling byte, and the a7R V has such a place at 50 %.
- Table `photo_prints`, one row beside a record; written 1.5 s after the edits were stored, on a thread of its own, 24 photos at a time, and
  not while photos are being loaded or thumbnails read. Photos edited before 3.2 get theirs when their folder is open, but only those that
  share size and time with another one there.
- `moved_search.py` decides. **Content is read only where size and time leave a choice**, and what is applied goes by what was read in
  that very search. One record and one photo, or it is unsure and nothing is applied. A record without a fingerprint is treated as
  in 3.1.0. So is one that an earlier version has stored edits over since: nobody can say which file those were made for.
- To notice that two names were exchanged without reading every photo at every opening, the row also has the number the file system
  knows the file by, with the time of its last change of status (`Signature.node`). Same number: nothing has happened. Other number, and
  another photo of that size and time is known: read. The number decides nothing else. A drive without numbers, with other ones each time,
  or a memory card (FAT, where they do not stay with the file) has its photos read once a session, those in question only.
- A record that gives way to another photo's under its name is not lost: table `left_records`, by its fingerprint, until its photo comes.
- The `.xmp` files: a photo whose name is in doubt is compared with the file of its name only after that is settled. Left behind, brought
  along or missing: after the question the files say what the photos have.
- The cached thumbnail and eye of such a name are thrown away: they show the photo that had it.

### Measured

2,500 files of one size, 8 of each time, all edited; two processors, local disk (`python benchmarks/catalog32/measure_prints.py`):

| | time, on a worker | photos read |
| --- | --- | --- |
| folder opens, nothing has happened | 25 ms, and 29 ms after it | 0 |
| two have changed names | 23 ms, and 0.17 s after it | 2 |
| folder is back from a backup (every number is another one), first time | 23 ms, and 0.7 s after it | 2,500 |
| the same, the second time | as if nothing had happened | 0 |
| all 2,500 renamed | 1.9 s (2.8 s when all have one time) | 2,500 |
| fingerprints made for all, once | 1.0 s | 2,500 |

A folder in which no two photos share size and time: no photo is opened (a test counts). 172 bytes a photo in the catalog. Not measured on
a real network drive: 192 KB and three reads for each photo that has to be read.

3.1.0 and 3.0.1 open the catalog, read and store edits and make their daily copy; their own code, a process each, on a copy
(`python benchmarks/catalog32/earlier_versions.py <tree of v3.1.0> <tree of v3.0.1>`). They leave the new tables as they are.

### Limits

- Two files with the same content cannot be told apart: unsure, as before.
- Photos edited before 3.2 and renamed before their folder was opened in 3.2: unsure, as before.
- On a drive that gives all files one number an exchange of names is not noticed (as in 3.1.0); renamed and moved photos are found.
- The result of the AI RAW noise reduction is kept under path, size and time (`raw_denoise.cache_key`, not touched here): after an exchange of
  names the kept result of the other frame is used. `st_ino` in that key would close it.
- (Repaired since: beside a photo NAME.ORI or NAME.DNG that is gone, NAME.xmp was taken for its settings file. It is that of NAME.ORF.)
- A damaged catalog that **3.1.0** repairs loses the fingerprints (it copies the tables it knows).

Virtual copies (`VIRTUAL-COPIES-3.2.md`) and named snapshots (`STEPS-SNAPSHOTS-3.2.md`) follow their photo by the same rules.

Rollback: revert the commit. 3.1.0 opens the catalog as it is.
