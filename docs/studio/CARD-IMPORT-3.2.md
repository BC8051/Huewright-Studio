# Import from a memory card (3.2, orders 4-7)

Branch `wip/3.2-batch`. Owner's order: "選來源，複製到目的地，同時備份到第二個位置，依日期、角色、編號改名（用 file_names.py）。每個檔案複製後核對雜湊；中斷可以接著做；已匯入過的跳過；RAW＋JPEG 和 .xmp
用同樣的名稱。絕不刪除或寫入記憶卡。"

檔案 > 從記憶卡匯入…, and in the tool search. The window is not modal: the program can be used while an import runs, and the window can be put away (在背景繼續).

| | |
| --- | --- |
| `card_import.py` | reading the card, the plan, the copying; no Qt |
| `card_journal.py` | `card-import.sqlite3` in the data folder: what was imported, what is under way. The catalog of the edits is not touched; 3.1.0 and 3.0.1 do not know the file |
| `card_import_dialog.py` | the window; `MainWindow.card_import` |
| `closing.py` | the question when the program is closed meanwhile |

## The card

It is opened for reading only. A destination in the source folder or on the card is refused (a card: a DCIM folder at the top of the disk, and it comes out, or all other folders there are those cameras make).
A test runs an import in a process that is told of every file it opens, makes, changes, renames or removes (`sys.addaudithook`): below the source there is nothing but opening for reading, and names, sizes,
times, permissions and content are the same before and after; the same with a card without write permission, and by hand with one mounted read-only. (The system may note the time of the last reading, as with any program.)

## One file

1. A row in the journal: the temporary name (`.huewright-<32 digits>.part`, in the folder it goes to) and the name it is to get.
2. Read from the card once, SHA-256 while reading, written into both places, flushed (`fsync`).
3. The time of the file is set. Each place is read back by itself and compared. Not the same: thrown away and copied once more; again not: reported, nothing is left.
4. The name, in one step that fails where the name exists: `renameat2`/`renamex_np` without overwriting, `os.rename` on Windows. A disk without that: a hard link. Without that too (perhaps exFAT on a Mac): an empty file takes the name and the
   finished one replaces it. **There a kill can leave an empty file under a proper name**; the next opening of the window removes it.
5. The journal says that it is there.

**Read back from where?** Linux and macOS are asked to forget the file first (`POSIX_FADV_DONTNEED`, `F_NOCACHE`). Windows reads it without its buffer (`FILE_FLAG_NO_BUFFERING`); where a drive refuses that, it may come from the memory of the
system. Network drives may answer from a memory of their own. The window says 寫入後讀回，和卡上的內容比對相同, not that the disk is sound.

## Known again

By content, whatever the file, the card or the destination is called now. Size and both ends (64 KB each) find it. If name and time are those of then too, that is enough; otherwise it is read in full and the SHA-256 decides, after everything new has been copied.
Also known: a photo in the destination folder that was copied by hand (always read in full). An `.xmp` goes with its photo; one that has changed since does not replace the one that is there, and that is said.

**What was imported once and is not found any more is imported again**, unless the box is unticked (it is ticked each time anew). Reason: it may have been deleted on purpose, or exist nowhere but on the card, and the program cannot know which. One copy
too many is deleted in a moment; a photo skipped for that reason is gone when the card is emptied. It stands out in the list and has a line of its own. Exceptions: a photo that was sorted out of the destination while its backup is still
there does not come back; a backup that is gone is made again. A drive that is not connected is said to be that. The price: who moves photos out of the destination and never empties the card has to untick the box.

## Names

`file_names.py`: date, role, original name, number, in this order; a folder by date on wish. All files of a shot get one name, also a RAW that comes later than its JPEG. The order is that of taking (two folders, two cameras, a counter that began again).
The numbers go on behind the highest there is of the same name (接在已有的編號後面): the second card, and the rest of an import that was ended. Off, or without a number: `_02`. Nothing is written over; a name that somebody takes meanwhile is
found when the file gets its name.

## What the window says

Somebody may read it and then empty the card. So: numbers, no "done" (of how many files both places have one, only one, none); files that are not photos with their endings and numbers (影片), folders that cannot be read, failures, photos that are not
found any more, before the start and after it. No text speaks of erasing the card (test).

## What can end it

Full disk: asked before the start (64 MB stay free); one that fills up meanwhile is given up and the other place goes on. A drive pulled out: the same, and nothing is written into the folder it leaves behind. The card pulled out: told from one bad file, which does
not stop the others. Cancel, closing (等完成後關閉, 停止並關閉, 取消), a kill, a power cut: the next import goes on, with the names it would have had; the window offers the settings of then. If the program waits to close and something did not come along, it stays open and shows it.
A second process: a lock file; the system takes the lock from a program that was killed.

## Measured (2 shared processors, disk of the machine)

| | |
| --- | --- |
| 1200 MB, 25 RAW + JPEG | `shutil.copy2` 0.7 to 1.0 s; one place, read back 1.9 to 2.8 s (430 to 620 MB/s of the card); two places 3.1 to 4.4 s |
| a card of a fixed speed, modelled, two places | 100 MB/s: 89; 250: 171 to 174; 500: 237 to 242 MB/s (without reading the next file ahead 78, 147, 204 to 213) |
| 2500 JPEG | read with their times .3 to .6 s, planned .3 s, the same card once more .35 s |
| the window meanwhile | no answer for 47 ms at the most in three runs (an earlier run had 235 ms once) |

`benchmarks/card_import32/`: `kill.py`, `measure.py`, `window.py`, `disks.py` (Linux as root: small, unmounted and read-only disks). Killed with SIGKILL at a random time: 70 times with the system's call, 60 with hard links, 69 with neither; 19,471 files with a proper
name were read after the kills, none was wrong; two empty ones in the last way, removed by the next run. Each of the 20 rounds ended with the names and the content of a run without a kill.

## Not run, not done

- Real cards, readers and cameras. Windows and macOS: the volumes, the reading without a buffer, the lock and the rename of those systems were written after their documentation and have not run here; the tests need no mount and no rights.
- Videos and sound are counted, not copied. Phones and cameras that are connected by cable have no drive letter and are not seen.
- What was deleted from the destination before the import had a journal, or copied by hand into another folder, is not known.
- A disk that lies about `fsync` cannot be found out.

## Tests

From `tests/`: `python -m unittest test_card_import32` (42), `test_card_import_dialog32` (18). Taking it back: revert the commits; `card-import.sqlite3` may stay or be deleted (then photos are known by the destination folder only).

## Decided by the owner

- 2026-12-30 17:28 (Tokyo): videos are not copied along. They are counted and named by their ending before and after the import, as built.
