# 2.8: the frame of a film scan, and Auto straighten

Owner, 2026-12-24 18:48 (Taipei): Lightroom's Auto for levelling in the crop panel; and, because he photographs his
own film (135 and 120), a function of its own, beside the crop, that finds the picture frame and cuts away what
surrounds it, "as precise as possible", with the usual frame sizes of both films.

## What the user gets (crop page)

- **自動拉直** under the straighten slider: `upright.solve(image, 'level')` put on `Geometry.angle` (Upright's Level
  puts the same number on Rotate; on the angle the crop follows and stays inside the picture, as in Lightroom).
- **底片自動裁切**: format (自動判斷; 135 36×24, half frame 18×24, 65×24; 120 6×4.5, 6×6, 6×7, 6×8, 6×9, 6×12,
  6×17), inset (0 to 3 % of the frame's short side, 0.4 % by default), "straighten the frame" (on), one button.
  The search runs in a pool job on the developed frame of the photo shown. Its result becomes the straighten
  angle and the box of the open crop tool (proportions: free), to adjust and confirm with Enter; the note under
  the button says the format, the measured proportions, the lean, and a side that had to be placed. The three
  choices are kept in the settings (`film_crop/kind`, `film_crop/inset`, `film_crop/straighten`).
- The crop tool's proportions gain 4:3, 7:6, 2:1, 3:1 and 65:24, lying and standing.

Nothing is stored that an older version cannot read: the result is an ordinary straighten angle and crop.

## How the frame is found (`tone_relay/film_frame.py`)

1. `_lean`: the most common lean of the scan's long line segments (LSD), by length.
2. `_Maps`, on a copy 1200 px long turned upright: where an edge of either polarity runs along a column or a row
   (the steepest point across it only), where the scan is even, and the level of the even places; all as running
   sums, so any stretch of any line is two look-ups.
3. `_search`: up to 18 candidate columns and rows. Every rectangle of them, and every one whose fourth side is
   placed by the proportions of a format, is scored: the share of each side with an edge of ONE polarity (the
   picture is darker than its surroundings on every side, or brighter on every side), weighted by how even the
   scan is just outside it; the agreement of the levels outside the four sides (one film base, or one holder,
   lies around a frame); how well the proportions suit a film frame (a chosen format excludes others beyond
   8.5 %). A placed side needs something even outside it and a full-length line not far beyond it.
   A rectangle of the OTHER polarity inside the best one that fills at least 45 % of it is taken instead: the best
   one was the holder's opening (dark holder around bright base, bright base around the negative picture).
4. `_measure`: 160 profiles across each side in a copy up to 2600 px long, smoothed along the side; the edge's
   place is the steepest point in linear light (in a perceptual scale the steepest point of a bright picture
   against a black rebate lies one pixel out); a line through the places (Theil-Sen, then least squares on the
   points near it) gives each side's position and the correction of the lean. Steps 2 to 4 run twice.
5. `cut`: the angle that makes the frame upright through `geometry.matrix` (the sign is chosen by which leaves
   the frame's sides upright) and the crop as a window on that geometry's output.

## Measured (drawn scans with known frames)

`tests/test_film_frame28.py` draws the scans: film base, holder, sprocket holes, neighbouring frames, markings in
the rebate, lean, blur, falloff, grain. On 60 random ones (formats by how common they are, negative / inverted /
slide, lean about 1.5 degrees, with and without holder, 30 % with deep shadow along one side) and 50 more drawn
afterwards as a check:

| | found within 0.3 % of the short side |
|---|---|
| all four sides visible, format chosen | 43 / 43, 35 / 35 |
| all four sides visible, 自動判斷 | 43 / 43, 35 / 35 |
| one side in deep shadow, format chosen | 16 / 17, 14 / 15 |
| one side in deep shadow, 自動判斷 | 7 / 17, 4 / 15 |

Where found, the corners are within 0.023 % of the frame's short side (median; 95th percentile 0.056 %; that is one
to three pixels of a 40 megapixel scan), the lean within 0.01 degrees. One search takes 0.4 to 0.6 s for a
1560 px frame on two cores.

## Not known, not done

- **No real scan was tried.** None is at hand; the owner was asked for some. Real film has things the drawing does
  not: curl, uneven light, dust, light leaks, frames that overlap or touch, holders of many shapes, rebate text
  that touches the frame.
- With 自動判斷 a side in deep shadow cannot be placed reliably: a shorter frame always fits the three found
  sides better. The note says which side was placed and asks for the format. With a format chosen it works in
  30 of 32 drawn cases.
- A slide in a black holder with a dark side and sprocket holes can be taken too large (the one failure above).
- One photo at a time; a whole roll is not searched in one go.
- An ordinary photo can yield a rectangle (scores 0.2 to 0.5 against 0.5 to 1 for frames; accepted from 0.3).

## Rollback

Revert the commit. Photos keep their angle and crop: they are ordinary settings.
