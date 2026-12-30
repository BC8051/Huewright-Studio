# Selection by the client (3.2, orders 4-11)

Branch `wip/3.2-batch`. 檔案 > 客戶選片… makes a page for the client; 檔案 > 貼上客戶的選片… takes the answer. Both are in the tool search too. Nothing is sent by the program or by the page.

## The page

`client_proof.py` (no Qt), `client_words.py` (the words of the page, three languages), `client_proof_dialog.py`. Taken are the selected photos, or with one or none selected the whole list as it is filtered. Photos folded away in a group are asked about, as before an export.

A new folder is made, never one that is there (`春日棚拍`, then `春日棚拍_02`):

    春日棚拍/春日棚拍.html      the page, with the pictures inside
    春日棚拍/photos/001.jpg     the same pictures as files

The client ticks, looks at one photo large, sees how many are chosen and presses 複製編號. The text also stands in a field: a page opened from a file may not use the clipboard everywhere. The ticks are kept when the page is closed, if the browser allows it;
if not, the page says so. Without scripts (some mail programs show a page like that) there are the pictures, the numbers, and a line that asks to write the numbers down.

- **Pictures inside the page: on.** On a phone a page that was sent opens alone, without the folder beside it. It can be switched off; then the whole folder has to be sent.
- **The number printed into the picture: on.** Who looks at `photos/` in a gallery sees no file names. It can be switched off.
- File names under the numbers: off. Watermark: off; text, place and strength.
- Language of the page: that of the program, or another of the three.

**What the client does not get**: a path, a file name (unless wanted), camera, serial number, place, time, author. Every picture is encoded anew from its pixels, without EXIF, XMP, comment or colour profile (it is sRGB). Title, names and watermark are text, whatever is typed.

**What the page may do** is in its first lines (Content-Security-Policy): its own script and style, known by their SHA-256, and pictures from itself. No connection, no form, no other script. There is no address in it.

The pictures come from the path of the batch export (`process_batch`), with the edits, at 1000, 1400 or 2000 pixels; quality 80. They were compared with the export: less than .1 of 255 apart on average once both are encoded alike.

Everything is made in a folder with a temporary name and gets its own in one step at the end. Cancelled, failed, or the program closed in the middle: nothing is left. After a power cut a `.huewright-proof-….part` may stay; the next selection made in that place removes it when it is a day old.
A photo that cannot be developed is left out and named; the others keep their numbers.

## Which number is which photo

Kept in `client-selections.sqlite3` in the data folder: number, path, size, time, a fingerprint of the content. Not in the catalog, so 3.0.1 and 3.1.0 see nothing of it, and **not in the folder that is sent**. So the answer can only be taken on the computer the page was made on.

A photo is found by its content: after a rename, and when two files have exchanged their names. When nothing has that content the name counts, because another program may have saved the file anew; the window then says that only the name is the same. A virtual copy has its own number.

## The answer

The page copies `KRTWX: 3, 12, 18 (3)`: a code for the selection, the numbers, how many. The window shows which photos will be 留用, and below in orange what it did not take:

- numbers this selection does not have, photos that are not in the list (with a button that opens their folder), numbers that occur twice (they count once)
- fewer numbers than the page had counted: the text was cut off
- pieces with digits that are no photos: a date, a time, a telephone number, a price, `5 張`, `DSCF0278`, numbers written as words
- numbers that stand elsewhere in the mail: offered with a box that is not ticked
- a second selection in the same text: named, and taken after the first

Understood are full-width digits, commas of any kind, spaces, line breaks, ranges (`12-18`, `12～18`, `12 到 18`), `#3`, `第5張`. Numbers typed by hand have no code: the last selection made is taken for it, the window asks to check that, and another one can be chosen.

標為留用 is **one step** for any number of photos, and one undo takes it back. Photos that were not chosen stay as they are. One that was 排除 becomes 留用, and the window says how many beforehand. The clipboard is put into the field only when it has the code of a selection in it.

## 200 photos

Free pictures of scikit-image, made without a watermark, opened from disk in Chrome 159. "Phone": 390 x 780 with the processor slowed down 6 times, on this computer (`benchmarks/client32`).

| | page | opens, computer | opens, phone |
| --- | --- | --- | --- |
| 1000 px | 28.4 MB | .7 s | 2.9 s |
| **1400 px** (usual) | 45.7 MB | 1.0 s | 4.9 s |
| 2000 px | 74.9 MB | 2.4 s | 11.2 s |
| 1400 px, pictures beside the page | .1 MB | .8 s | not measured |

Many mail services refuse an attachment of 25 MB; the window says beforehand how large the page will be, about.

## Not done, and what is not known

- **No real phone was tried**, and no Safari, Firefox or messenger. On an iPhone the preview of a file may not run scripts; then the client sees the page without ticks, as described above.
- The question when the program is closed while a page is made is that of the export. It says that files already exported are kept; of a page nothing is kept.
- Old selections are not removed from the list. One of 200 photos takes 25 KB.

## Tests

From `tests/`: `test_client_proof32` (23), `test_client_proof_dialog32` (23). In a browser: `python benchmarks/client32/build.py …`, then `node benchmarks/client32/try.mjs <page>`. Taking it back: revert the commits; `client-selections.sqlite3` may stay.
