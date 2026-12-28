# 自適應色彩: a RAW look chosen for the one photo (3.1)

Owner, 2026-12-28 22:36 (Tokyo): "add a function, adaptive colour, the kind Lightroom has". Branch `feature/adaptive-colour`, from
`integration/3.1` @ `6367f32`. Not released.

## What it is

編輯 › 細節 › 顯影風格 › 自適應色彩, with a strength (自適應強度, 0 to 200 %, 100 is the default). RAW files with the Legacy develop
only, as Adobe's is for RAW and DNG only. **A new photo keeps the look 標準; no stored photo changes.**

Adobe describes its profile (https://blog.adobe.com/en/publish/2024/10/14/the-adobe-adaptive-profile) as a grid of tone curves over
the picture and three colour tables (picture, subject, sky) made by a model for the photo, with every slider left at zero. Ours
does the same kind of thing with what is on board. It has no part of Adobe's model or tables and **has not been compared
with Lightroom's result**: nobody here has one. The owner's RAW files with Lightroom's 自適應色彩 exports would allow that.

## How (tone_relay/adaptive_tone.py)

One image of the whole frame, 416 px, after lens correction and cleaning and before the tone step, is looked at. Subject: U²-Net-P; sky: SkySeg
(both already in the program, on the CPU). From it:

| step | rule |
| --- | --- |
| the whole picture | its middle left alone between L* 47 and 62, else half of the way there, 8 L* at most; less where there is nothing at the other end (night, snow) |
| dark areas | up to 40 % of the way to L* 42; less in a light picture, much less at night; black stays |
| bright areas | up to 50 % of the way down to L* 68; what the sensor clipped stays at L* 96 or above and gets no colour that 標準 does not show there |
| contrast | a flat picture gets more; what the two steps above took is given back in part (86 to 98 %) |
| subject | lifted by up to 10 L* when it is darker than what is around it, by that difference only |
| sky | up to 5 L* down, a blue one a little more colourful |
| colour | weak colours up to 34 % more, strong ones less, skin tones a third of that; a grey picture stays grey |

The result is a gain in stops for every place, stored as two small planes (a guided filter's slope and level over the logarithm of the
scene's light) and applied to the scene's light before the curve of 標準, pixel by pixel. So it follows the edges of the full-size frame, bright areas get
back what the sensor still has, and the preview (half size) and the export use the same planes. Lift at most 1.7 stops, 0.6 at ISO 12800
and above; drop at most 1.5.

`RawOptions.adaptive` is written into a record only when it is not 1; `features: {look: 2}` tells an older build, which shows 標準.

## Measured (Linux, two cores, shared with other jobs)

80 public RAW files (raw.pixls.us, CC0; 11 makers' formats), strength 100 against 標準:
mean change of lightness +1.6 L* (per photo −7.3 to +10.7); 1 % and 99 % of the pixels −4.9 and +7.3 on average, −15.9 and +19.6 at most;
area above L* 97 1.1 % → 0.5 %; spread of lightness 19.5 → 17.6; mean chroma 3.9 → 4.8.

Highlights that 標準 shows white: where the sensor still has them they get their colour back (sunlit leaves of the Z6 III, half a stop
under its limit; the sky of the S1 II). Where it clipped they stay white: of 172,444 such pixels of the S1 II 195 have channels more than
12 of 255 apart (90,270 before tester B's note on it).

The preview (half size) against the full-size develop, five files (tester B): 99 % of what the look changes agrees within 0.25 to 0.82 L*, 1.19 at
most. Strength 0 is 標準 byte for byte, 5 of 5. With the lens correction, lamps and new retouching the 100 % view and the export are equal.

Looked at: all twelve strongest and 34 others side by side, four at 1:1 with 100 and 200 %. At 200 % there is a faint light edge around
dark trees before a pale sky; none was seen at 100 %.

## Limits

- No model decides the taste: rules do. Only four of the sample photos have people in them.
- Not for JPEG, TIFF, HEIF, film negatives, or the FP32 and Native engines (these keep what they had).
- No black-and-white version (Adobe has one).
- The first use of a photo costs the two networks once more in the preview and once in the export; changing the strength
  or another slider of the panel does not run them again.
- Not tested on a physical Mac or Windows machine.

## Reproduce

From `tests/`: `python -m unittest test_adaptive_look31` (19 tests; two need `TR_RAW_QA`). Rollback: revert the branch; a record that names the
look is read as 標準 by any build that does not know it.
