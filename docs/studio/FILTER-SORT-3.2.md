# The list by how photos were taken: filter and order (3.2, orders 4-4)

Branch `wip/3.2-batch`. Owner's order: "依相機、鏡頭、ISO、焦段、日期、檔名、評分 … 在背景讀取並存起來，2500 張的資料夾不可卡住". The data come from room 1's
`capture_info` (merged with `feature/3.2-library`).

## What the user gets

Two buttons over the photos, beside their number:

- **the order** (shown as 檔名 ↑): 檔名, 拍攝時間, 評分, ISO, 焦段, 相機, 鏡頭, each 遞增 or 遞減; for photos that were added one by one also 加入順序. The same menu
  is in 檢視 › 排序方式. It is remembered. Nothing chosen: the order of 3.1.0.
- **更多篩選**: a small panel with 相機, 鏡頭, and from-to for ISO, 焦段, 日期, each with the values these photos have and how many have them. With a
  filter on, the button is lit and says how many choices are in force, and ✕ beside it takes them back with one click. In the single view
  the row stays in sight while such a filter is on.

The filters that were there (flag, edited, stars, tag) are as before; a photo has to pass both. One button and not five more boxes: at 1030 px the
row of 3.1.0 is full in every language.

## Rules

- **Nothing moves while photos are being read.** An order or a filter that needs data waits until all of them are there, says 讀取 45 %, and is
  then done once. The photo on screen and the selection stay.
- **A remembered order at the opening of a folder**: data that are kept are there before the list is shown, so it comes up in its order. When they have
  to be read first, the folder comes up by name; it is put in order by itself only if nothing was touched meanwhile (photo, selection, scrolling, view),
  else the button offers it (套用：拍攝時間 ↑).
- **No data**: at the end, whichever way round; an entry of their own (沒有資料) in the filters. A camera whose lens does not come off has 相機內建鏡頭,
  not a gap.
- **Equal ones** stay by name, both ways round.
- **Stars given while the list is ordered by stars** do not move the photo. Choosing the order again does.
- **Another folder**: the filter by data is taken back, and the status line says so (its cameras and days would hide everything there); the order goes along.
- **Versions of one photo** (virtual copies, 4-2) always follow it, by their numbers, at the place of the photo itself: `ordered` asks `photo_facts.file_of`
  and `number_of`, which are those of `photo_copies.py` as soon as that module is there.
- The date is the camera's own clock; a burst is in order where the camera writes parts of a second.

## How

- `tone_relay/photo_facts.py` (no Qt): `Facts`, `read` (the one place that calls `capture_info`), `FactStore`: `<data>/facts/facts.sqlite3`, by path, size and time
  (`edit_state.same_file`: a card that comes back with other clock hours is known), with the reader's number `READER`. Raise it when a reading gives more, or let `capture_info` have
  a `VERSION`, which is added. Not in the catalog: it can be deleted at any time. Damaged: put aside as `facts.damaged` and begun anew; locked or not writable: passed over.
- `tone_relay/photo_filter.py`: `ordered`, `Wanted`, `choices` are plain; `PhotoFilter` is the window's part.
- Reading: one thread of its own, 16 photos between two looks whether they are still wanted, those in view first. It starts at once when an order, a
  filter or the panel needs it, else 1.5 s after the list was put together. Leaving the folder stops it. The database is read on the worker that opens
  the folder (`_facts_ahead`), which may also read for up to .15 s what is missing for the remembered order: small folders need no waiting at all.
- `desktop.py`: `_ordered` where a list comes in, `_facts_pass` in `_filtered`, `_facts_follow` after the list was put together. `_display_photos` now takes the current row
  away before the list is emptied: with the last photo on screen it moved along with every one of 2500 photos (.3 s).
- The number of photos (and 相機 JPEG 100% of the eyes) gives way with "…" where there is no room. A long folder name made the row wider than its place before.

## Measured

`python benchmarks/filter_sort32/measure.py`: 2500 small JPEG, two shared processors, offscreen. *Held*: the longest time between two turns of the event loop.

| step | done after | held |
| --- | --- | --- |
| open the folder, by name | .33 to .40 s | 81 to 84 ms (3.1.0: 76 to 79 ms) |
| next start, kept data, by capture time | .37 to .41 s | 89 to 95 ms; 118 ms when Python cleans up at that moment, as it may in 3.1.0 |
| order by capture time for the first time: all files read, then ordered once | .53 to .60 s | 33 to 51 ms |
| another order, the other way round | 38 to 44 ms | 41 to 49 ms |
| a filter on, off | 26 to 48 ms | 31 to 55 ms |
| the same with all 2500 selected | 32 to 63 ms | 37 to 70 ms |

So filtering and ordering keep to the aim of 50 ms or miss it by a little, and with everything selected by up to 20 ms. **Opening does not**, and did not before: 49 ms of it are
the entries of the list (`_register_photos`), 24 ms the list itself. That is code of 3.1.0 and was left alone.

Files on a network drive were not tried: there reading takes as long as the drive needs, one file after the other, and the list waits with what was asked for.

## Tests

`tests/test_photo_filter32.py` (28), from `tests/`: `python -m unittest test_photo_filter32`. Taking it back: revert the commit; `<data>/facts` is read by nothing else, and
3.1.0 ignores `library/sort` in the settings.
