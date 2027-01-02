# 3.3: 顏色範圍 does not follow the white balance of a RAW

Owner, 2027-01-02 18:44 (Taipei), on fault 6 of `QA-RECORDS-3.3.md`: 「改吧」. Before, a colour mask on a RAW selected by the colours of
the developed frame, and another white balance made it select something else (43 % of a test frame became 75 % or 0 %).

## How it works

- A colour picked on a frame with another than the camera's white balance says so in its kind, `colour@r,g,b/range/5000`. Picked as
  shot, and on every photo that is no RAW, the kind is written as before.
- Whoever renders a photo tells the colours the white balance of the frame (`colour_range.on_frame`): the window
  (`_render_snapshot`), exports and batches, 比較, 平均臉部, the sheets for social media, the background thumbnails. The rendered kind is
  then `...|5000>3200#photo`; `edit_state` never reads or keeps that part. A new place that renders optics has to call it too.
- `white_table.back` takes the frame back to the colour's white balance before the two are compared. It develops the photo twice at
  1560 px and reads from the pairs of pixels what each colour became: once for a photo and a pair of temperatures, kept for 12 pairs.
- While the white balance is dragged the selection stays as it was; it is found again when the slider is let go.
- Pasted onto another photo the colour means the same as before: as shot there as it was as shot here, or the same Kelvin.

## Measured

Generated RAW of `benchmarks/integration33/old32.py` (strong colours and clipped pastels), 12 picks, looks `standard` and `adaptive`;
share of two selections that is in both (1 = the same):

| change | before | matrix only | now |
|---|---|---|---|
| 3900 K to 4500 K | 0.08 to 0.68 | 0.67 to 0.93 | 0.98 to 1.00 |
| 3900 K to 3200 K | 0.00 to 0.58 | 0.38 to 0.81 | 0.79 to 0.98 |
| 3900 K to 9000 K | 0.00 to 0.03 | 0.23 to 0.68 | 0.69 to 0.95 |

Not the same to the pixel: what the tone curve or the edge of the gamut has clipped in one of the two frames cannot be told apart.
No camera's own RAW was there to measure with. The two developments take a moment the first time (1 to 3 s here on 2 cores for the
small test RAW; a RAW of 40 MP was not timed).

Tests: `tests/test_white_table33.py`.
