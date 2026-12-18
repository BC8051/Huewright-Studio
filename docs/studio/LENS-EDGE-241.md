# Lens Blur · edge and transition round (2026-12-18), from the owner's blind A/B

Owner feedback: ToneRelay's hair and contour edges are "eaten" or odd. At one edge ToneRelay is too soft and Lightroom too hard, so aim between them. The transition right behind the subject looks abrupt, once "like dash-cam interpolation". Faces and far bokeh are already on par.

## Plan

1. Try what exists before writing new renderer code, on the 10 tuning photos. All variants use v2 focus at the Lightroom-matched Amount (`eq`).
   - `eq`: baseline.
   - `alpha`: + MODNet portrait alpha. This is the existing two-layer edge path, Apache-2.0, pinned revision.
   - `t30`, `t50`: the existing 焦內焦外過渡 shoulder at .3 / .5.
   - `alpha+t30` and `alpha+t50`.
2. Screening renders at 2048 px on the long side; the metrics are computed at 2048 anyway. The winner is re-rendered at full size for the blind test.
3. Validation: the 6 photos never used for edge work (DSCF0393, 0411, 0422, 0425, 0007, 0027), plus an owner blind test of old versus new ToneRelay.

## Pre-registered gates (written before any variant is measured)

Tuning-set selection: among the variants that pass all four gates, take the one with the highest median edge retention.
- **E1 edges**: median inner-edge retention ≥ .99, and no photo below .90. Baseline: .97 median; .81 / .83 / .86 on three photos.
- **E2 halo**: median leakage ≤ .069 (Lightroom's median), and no photo more than .03 worse than `eq`.
- **T1 gradual transition**: median detail retention behind the subject ≤ .95 at depth offset −.10 and ≤ .85 at −.20. Baseline: 1.00 / 1.00; Lightroom .86 / .67.
- **S1 subject**: median subject core ≥ .97, median face ≥ .98, and no face below .95.

Validation on the 6 new photos (ToneRelay only; there is no Lightroom output for them):
- E1, T1 and S1 as above.
- E2 against their own `eq`.
- The owner prefers the new version in more pairs than the old one.

If no variant passes: report it, then write new edge / transition code with its own pre-registered gates.

Product rule: whatever is adopted must not change existing edits. It goes in as a new default for new edits, or as a versioned field, as 2.4 did for `foreground` / `background` / `transition`.

## Results (2026-12-18)

### Tuning set (10 photos, 2048 px, all at the Lightroom-matched Amount `eq`)

| variant | edge median / min | leakage median / worst vs eq | t10 / t20 | subject / face / face min | σ | gates |
|---|---|---|---|---|---:|---|
| eq (2.4.1 v2 focus) | .978 / .898 | .050 / 0 | 1.00 / 1.00 | .998 / 1.0 / 1.0 | 1.14 | E1 ✗ T1 ✗ |
| alpha (MODNet) | .968 / .852 | .049 / −.001 | .999 / .998 | .999 / 1.0 / 1.0 | 1.14 | E1 ✗ T1 ✗ |
| t30, t50, alpha+t30, alpha+t50 | .968–.978 | ≈ eq | ≈ 1.00 | ≈ eq | 1.14 | E1 ✗ T1 ✗ |
| f2 (falloff from focal plane, no matte) | .919 / .888 | .032 / −.006 | .867 / .740 | .998 / 1.0 / 1.0 | 1.96 | E1 ✗ |
| f2p25 / f2p35 / f2p45 (+ guided matte) | .976–.984 / ≈.898 | .033–.034 | ≈ .87 / .78–.80 | .998 / 1.0 / 1.0 | 1.96 | E1 ✗ (min) |
| **f2s35** (+ matte .02–.35, subject solid) | **1.002 / .988** | **.031 / −.015** | **.876 / .795** | **1.0 / 1.0 / 1.0** | 1.96 | **all pass** |
| f2s45 | 1.002 / .978 | .024 / −.018 | .874 / .782 | 1.0 / 1.0 / 1.0 | 1.96 | all pass |
| Lightroom (reference) | 1.033 / .791 | .070 | .860 / .673 | .994 / .995 / .992 | 1.35 | – |

None of the existing options passed, so new code was written: `LensBlur.falloff = 2` in `tone_relay/lens_blur.py` (`focus_plane`, `MATTE_PROTECT`, `SUBJECT_SOLID`). Blur grows with distance from the focal plane — the inner face median, else the eroded subject core — instead of from the edges of the focus interval. A guided soft matte of the subject keeps hair and contours at full sharpness. f2s35 and f2s45 both pass; the tie-break by highest median edge retention is a tie at 1.002, so the higher edge minimum was used and f2s35 chosen. Those became the product constants.

Note: at the same Amount, falloff 2 blurs the background more (σ 1.96 vs 1.14), because blur is measured from the focal plane rather than from the far end of the interval.

### Validation (6 photos never used for edge work, 2048 px, default Amount .50) — run once

| gate | eq (old) | new (f2s35) | result |
|---|---|---|---|
| E1 edges | .980 / .847 | 1.000 / .997 | pass |
| E2 halo | .060 | median .075 > .069; DSCF0007 .050 → .111 (+.061 > .03) | **FAIL** |
| T1 transition | 1.00 / 1.00 | .791 / .620 | pass |
| S1 subject | .998 / 1.0 / 1.0 | 1.0 / 1.0 / 1.0 | pass |

Leakage is measurable on 3 of the 6 (0007, 0027, 0422); the other three have no clean background band.

**Verdict under the pre-registered rule: falloff 2 is not adopted as the default.** It ships only as an opt-in, per-photo checkbox 「邊緣保護＋漸進景深（實驗性）」, default off; old edits decode to `falloff = 1` and render bit-identically (test `tests/test_lens_falloff.py`).

Post-hoc, labelled as such, not a gate: at the old Amount, new blurs about twice as strongly (σ 1.15 → 2.49), which by itself raises leakage. A strength-matched rerun (Amount scaled so σ ≈ eq, variant `newm`) still gives DSCF0007 .116 and median .082. So the halo increase is not only a strength effect. It comes from the bright white dress against a dark background, now blurred from the focal plane outward. The next edge round should look at highlight spill from the subject into the background layer.

The owner's preference check (the third validation item) is the round-2 blind test: part L is Lightroom vs falloff 2 at Lightroom-matched Amounts (`eq_new`) on the 10 tuning photos; part T is old vs new at Amount .50 on the 6 validation photos. Full size, sides random, private offline HTML sent to the owner only.

### Owner blind test, round 2 (2026-12-18 22:09, 79 pairs)

| part | reference better | falloff 2 better | tie |
|---|---:|---:|---:|
| L: Lightroom vs falloff 2 (50) | 18 | 8 | 24 |
| ↳ subject edge | 7 | 2 | 1 |
| ↳ background next to subject | 4 | 2 | 4 |
| ↳ face | 2 | 2 | 6 |
| ↳ far background | 2 | 0 | 8 |
| ↳ whole frame | 3 | 2 | 5 |
| T: 2.4.1 current vs falloff 2 (29) | 12 | 5 | 12 |
| ↳ whole frame | 4 | 0 | 2 |
| ↳ background next to subject | 4 | 1 | 1 |
| ↳ subject edge | 3 | 2 | 1 |

Round 1 for comparison (Lightroom vs v2 eq): 19 / 12 / 19, subject edge 6 / 2 / 2.

**Validation item 3 (owner prefers new over old) fails: 5 vs 12.** Against Lightroom there is no improvement either. Together with E2, **falloff 2 is rejected as a default**. It stays an opt-in, default-off field so the code path is kept for the next round. Before release, the owner decides whether to hide its checkbox.

Owner notes, grouped:
- **Subject selection, most notes.** Accessories treated as background (DSCF0027), shoes blurred (0393), hands and hat cut badly (0422), something behind pulled into the subject (0422), "沒選好／不夠俐落／毛邊多" (0349, 0376, 0043).
- Lightroom's edges are described as 乾淨／整齊 (cleaner, tidier).
- Where falloff 2 won, the notes say hair more complete (0011 face) and softer (bunny edge). Wins in part T were on 0411 and 0425 edges.

Diagnosis (private overlays of mask vs depth near the focal plane, 2048 px):
- falloff 2 makes the U²-Net-P mask the sole judge of what stays sharp. Anything the mask misses is blurred by its depth distance from one plane; anything it wrongly includes stays sharp.
- Examples: DSCF0422's mask includes another person's hair behind the subject (2.6 % of the frame lies 0.12+ behind the plane). DSCF0027's head accessories are outside the mask. DSCF0393's foot is nearer than the face and outside the mask.
- The 2.4.1 interval focus hid these mask errors because everything inside the depth interval stayed sharp.
- The bottleneck is subject segmentation and how mask and depth are combined, not the bokeh renderer.

Method files: `tools/lr_variants.py`, `tools/edge_gates.py`, `tools/blind2_renders.py`, `tools/lr_blind2.py`. Photos, renders and per-photo metrics stay private.
