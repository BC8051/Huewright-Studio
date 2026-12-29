# The settings of a photo travel with the photo (3.1)

Owner, 2026-12-29 10:20 (Tokyo): 「像 Lightroom 一樣，我去編輯一張照片，在那個照片的原資料夾裡面會有那個 XMP 的那種設定檔或 ACR 的設定檔
……圖的設定是跟著檔案走的，而不是說跟著這個程式走的，不然你到時候會太多東西疊在一起」. Branch `feature/3.1-sidecar`, from
`integration/3.1` @ `4653e9e`. Not released, not in `main`.

## What happens

- About a second after an edit, a rating, a flag or a label, an `.xmp` is beside the photo. No command, no question. The photo itself is
  never written to. 偏好設定 (Ctrl+,) › 編輯時自動把設定存到照片旁邊（XMP）turns it off; it is on by default.
- **The file counts.** A folder copied to another computer has its edits, ratings, flags and labels there, before a photo is opened. What
  was changed there counts when the folder comes back. The catalog in the program's data folder stays as the quick copy and as the
  place to fall back on.
- A photo nobody has touched gets no file. One whose edits are taken back keeps its file, which then says so.

| photo | file | read by Lightroom and Camera Raw |
| --- | --- | --- |
| camera RAW | `DSCF0001.xmp` | yes: the nearest Camera Raw settings, rating, label, flag |
| JPEG, HEIF, TIFF, PNG, DNG | `DSCF0001.JPG.xmp` (the full name) | no: Adobe keeps those inside the photo, and we do not write into photos |
| the second of `A.RAF` and `A.NEF` | `A.NEF.xmp` | no |

## Rules

1. **Another program's edits stay.** Where Lightroom, Camera Raw or Bridge has already put develop settings into the `.xmp` of a RAW, or has
   changed ours, those stay as they are and our record stands beside them under a name of its own (`tr:Edits`). Neither is read as a change
   of the other; 3.0.1 and Lightroom see what they saw. Keywords, places and everything else stay too. Only the command 儲存選取 RAW 的
   XMP (Ctrl+Shift+S) replaces them, as before, and keeps what it replaced.
2. Rating, label and flag are where Lightroom has them: `xmp:Rating`, `xmp:Label`, `xmpDM:pick` and `xmpDM:good` (the flags since Lightroom
   Classic 13.2). They are read from Lightroom's files too, for photos not marked here yet.
   Each of the three goes for itself (`sidecar.joined`), against what file and catalog had when they were last in step (the ledger keeps it):
   changed on one side, that side counts, also when the user has taken the value away; changed on both, the later one, and the other is kept
   among the earlier XMP versions. A file nobody here has looked at is looked at before anything is written into it, and "no rating" here is
   no answer to a rating there. (Until 2026-12-29 the three were written as one: a flag of 3.0 took Lightroom's stars and label away when the
   folder was opened.) A file by Lightroom has only the time it was last written: written after our mark, its value counts.
3. Which side counts when a folder is opened (`beside._sidecars_found`):

   | file | catalog | |
   | --- | --- | --- |
   | changed elsewhere | not changed since | the file; on a photo that is open, a step that can be undone |
   | not changed | something newer (edits of before 3.1; a folder that could not be written to; switched off meanwhile) | the catalog; the file is written |
   | changed | changed | edits: asked when the photo is shown, with the window 3.0 has for it; rating, label, flag: rule 2 |
   | gone | has edits | asked once for the folder: 寫回設定檔, or 當作沒有編輯過 (can be undone; the edits stay among the earlier versions) |

   "Since" goes by the revisions of the catalog and by size and time of the file as last written or read (`xmp-written.sqlite3` in the data
   folder). That small database can be lost: every file is then read once more.
   Each file also says which catalog wrote it and which revision of its edits it has (`tr:Saved`, a random name, not the computer's): a file this
   catalog wrote itself is an earlier or a later state of the same edits, never somebody else's change. So a program that was ended in the
   middle of writing asks nothing at the next start, and a catalog put back to an earlier day gets the later edits from the files. The note holds for
   the record and the mark it was written with: a file 3.0.1 has saved over with its command is a change made elsewhere, and still ours.
4. **Edits of before 3.1 stay as they are** and get their files when their folder is opened, as Lightroom does when its option is turned on.
   Not those a newer version made.
5. A folder that cannot be written to (a locked card, a shared drive): the edits stay in the catalog, a window says so once, and the files are
   written later: after a moment, after 30 s, at the next edit, or when the folder is opened again. A file another program has open for a moment
   is written the second time without a word.
6. 永久刪除 moves the file to the trash with its photo. Nothing is written beside the program's own demo photo.
7. A photo whose own file was changed since its edits (another picture under the old name) is asked about as in 3.0; the file beside it does not
   answer for the user.
   A file with settings that cannot be read (damaged, or a version whose record this one does not understand) is said, and kept among the
   earlier XMP versions before the next edit replaces it. A folder that was renamed or moved with its files while the catalog had later edits
   that were not in them is asked about as a moved photo (照片改名或搬移後).
8. A save is one step (a file of its own in the folder, then renamed) on a thread of its own, after the catalog's. A window that is closed waits
   for it as for the catalog, a minute at most; the rest is written when the folder is opened next.
9. 較早的 XMP 版本 works for every photo now. One version is kept for a session, not one for every slider, without the table for Camera Raw
   (3 KB instead of up to 250).

## Changed on the way

- Our settings are found in a file ExifTool has rewritten (one description for every namespace, values as elements). Until now they were not.
- Lightroom rounds the sliders when it writes a file again. A value within half a step of ours is no change (it moved the picture a little).
- The settings of `A.RAF` are no longer taken for those of `A.NEF`.
- A new file has the permissions of the photo. Until now only the user himself could read it (0600), also on a shared drive.
- A full disk no longer leaves a half-written `.tonerelay-…` file behind.

## Code

`sidecar.py`: the files (`find`, `write`, `look`, `Ledger`), no Qt. `beside.py`: the part of the window. `adobe.py`: reading with `tr:Edits`, the
command. `edit_state.EditStore.marked_at`: when a mark was stored. `desktop.py`: the calls (`browse_folder`, `add_files`, `_save_catalog`,
`_load_source`). Whoever adds a place that stores edits needs nothing: what goes through `_mark_saved` and `_marks_changed` goes beside
the photo as well.

## Tested

- `tests/test_sidecar31.py` (28) and `tests/test_beside31.py` (28, with two "computers" and one folder; `Raw` needs `TR_RAW_NEW`).
- Whole suite, run 52442814902 on `a791417`: passed on Linux, Windows and the Intel Mac, nothing skipped. (The run before it, 52431152638 on
  `629c5bc`, the same program: 1954, 1955 and 1952 tests, all passed; GitHub shows it as failed because tests without samples said "skipped".)
  Apple silicon has not run.
- 84 stored records of the integration tests (RAW looks, lens, portrait, healing, lamps, masks) through the three forms of the file: the record read
  back is the same, byte for byte, 0 of 252 differ. The program of 3.0.1 reads the 84 files beside a RAW as the same settings, and in the 84
  files of Lightroom's only Lightroom's.
- Four real photos (Fujifilm and Sony RAW, HEIF, JPEG) edited in one window and opened by a second "computer": the previews are the same, 0 pixels
  differ. (`Raw` in the tests does one of them.)
- The program ended with SIGKILL while it wrote 150 files, twenty times: no file damaged, one temporary file left behind at most. With
  the final code (ten of them) file and program say the same after the next start, without a question.
- 2,500 photos on two cores: a folder that is in step costs 0.2 s more than before; the first time on another computer all edits are there after 7 s,
  the folder itself after 2.5 s.

## Not done, not known

- **Not tried with Lightroom itself** (none here). The files are built from what the published format and files of others show.
- Lightroom does not look at `DSCF0001.JPG.xmp`. For it, export a JPEG or an editable DNG.
- A photo that is renamed or moved in the Finder or Explorer needs its `.xmp` renamed or moved with it. If it is left behind, the question of 2.8
  (照片改名或搬移後) still brings the edits over on the same computer, and the file that was left behind goes after its photo.
- A file changed elsewhere while the photo is open is seen when the photo or its folder is opened the next time.
- Edits in folders that are not opened any more stay in the catalog only.

Rollback: revert the branch. The catalog has every edit as before, and 3.0.1 opens the same folders.
