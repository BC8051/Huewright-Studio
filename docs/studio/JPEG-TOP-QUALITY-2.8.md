# 2.8: what JPEG quality 99 and 100 write

Owner report (2026-12-23): the same 40 MP photo exported at quality 100 from both programs is 38.9 MB from Huewright
and 19.5 MB from Lightroom desktop. Accepted by the owner on 2026-12-24 ("JPEG 品質 100 的對應": 可以).

## Cause

The encoder's own 100 uses quantisation tables that are all 1 (nothing is divided); its 99 divides by at most 2.
Lightroom's file at its highest setting has divisors 1 to 3 (4:4:4). The difference is invisible and doubles the file.

## Change

`tone_relay/exports.py`: `jpeg_tables(quality)` and `jpeg_arguments(encoding)`. Qualities 1 to 98 are written
exactly as before (the encoder's scale). 99 and 100 are written with the JPEG standard's tables scaled the way the
encoder scales them, at 3.5 % and 3 % of their size: between the encoder's 98 (4 %) and 99 (2 %). No table of
another program is used. Both export interfaces and batch export go through the same writer; chroma sampling is not
changed. The quality controls have a tooltip that says so.

## Measurement (owner's DSCF0278 export, private; a 4000x3000 centre crop, 4:4:4)

| tables | size | error against the 8-bit pixels |
|---|---|---|
| encoder 100 (before) | 14.14 MB | 53.8 dB, largest 5 |
| encoder 99 | 11.09 MB | 49.1 dB, largest 7 |
| **new 100 (3 %)** | **8.95 MB** | **47.0 dB, largest 11** |
| Lightroom's tables | 9.12 MB | 47.2 dB, largest 11 |
| new 99 (3.5 %) | 8.69 MB | 46.6 dB, largest 11 |
| encoder 98 | 7.80 MB | 45.8 dB, largest 14 |

Two other crops of the same photo (dark corner, lower right): 12.89 -> 8.00 MB and 12.53 -> 7.77 MB (Lightroom's
tables 8.16 and 7.92 MB). So a file at 100 comes out about 37 % smaller than before and within 2 % of what the same
pixels weigh under Lightroom's tables. The whole 40 MP file was not written again here.

## Tests

`tests/test_jpeg_top_quality28.py` (6): below 99 nothing changes; the tables for 99 and 100 lie between the
encoder's 98 and 99 element by element; the scaling formula reproduces the encoder's tables for 98 and 90; sizes and
errors rise in order 95 < 98 < 99 < 100; 100 is under 80 % of the encoder's 100 and above 44 dB on a synthetic
picture; an export at 100, 99 and 96 carries the expected tables, 4:4:4 and the profile.

## Rollback

Empty `_JPEG_TOP` in `tone_relay/exports.py`, or revert the commit. Nothing stored changes.
