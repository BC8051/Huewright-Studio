# Lens Blur · transition noise / grain matching (2026-12-20, unattended)

Item 2 of the owner's follow-up list. Owner note: on DSCF0349 the ToneRelay transition 「看起來雜訊很多」.

## Diagnosis (before any candidate)

Fine grain was measured as the median |Y − Gaussian σ1(Y)| in 8-bit units on the full-size outputs (`tools/noise_diag.py`). Regions are the subject, a transition band 1–6 % outside it, and the far background beyond 15 %.

| | subject | transition band | far |
|---|---:|---:|---:|
| original (0349, high ISO) | 3.79 | 3.41 | 3.07 |
| ToneRelay candidate 2 | 3.79 | **0.07** | **0.00** |
| Lightroom | 3.66 | 0.49 | 0.23 |

- Across the 10 photos, Lightroom's blurred areas keep a small grain of about .2–.5 even where the original is clean. ToneRelay's are almost perfectly smooth (0–.3), while the subject keeps the camera's full grain.
- At 100 % on 0349, the railing in front of the subject is kept sharp with full high-ISO grain right next to a perfectly smooth background. Lightroom slightly blurs the railing (smoothing its grain) and adds fine grain to the background. The "noise" the owner saw is that contrast.
  - The railing part belongs to item 3 (objects in front of the subject).
  - The background part is handled here.
- Physics: sensor noise is added after the optical blur. In a real shallow-depth photo the background carries the same grain as the subject at the same brightness.

## Candidate (`LensBlur.grain = 2`, opt-in, constants fixed a priori)

- **Noise curve.** Estimate the original's luminance grain as a function of brightness. Take 96 × 96 crops on a grid over the full-resolution image and measure their |Y − G1(Y)| level. Use the 25th percentile per brightness bin, so flat crops dominate, and calibrate to Gaussian σ with the same operator.
- **Re-injection.** Add zero-mean Gaussian luminance grain of that σ to blurred pixels, weighted by min(1, blur radius / 1.5 px). Pixels with zero blur are untouched.
- **Determinism.** The noise is seeded per tile, so a re-render is bit-identical.

## Pre-registered gates

- **N1 consistency**, on the owner's 20 photos at full size (Amount as in the regression sets).
  - r = grain(band) / grain(subject) for each output; error = |ln(r_out / r_original)|.
  - Median error with `grain = 2` ≤ half that of `grain = 1`.
  - The same must hold for the far region.
- **N2 subject untouched.** Unit test: pixels with zero CoC are bit-identical to `grain = 1`.
- **N3 estimate.** Synthetic image with known Gaussian noise σ ∈ {1, 3, 6}/255. The estimated σ must be within ±20 %, and the added grain's measured σ within ±20 % of the estimate.
- **N4 regression** at 2048 px vs `grain = 1`.
  - Median inner edge ≥ .99.
  - No photo's inner edge lower by more than .03.
  - Leakage not worse by more than .03 on any photo.

**Decision:** all pass → `grain = 2` ships opt-in as 「＋顆粒匹配（實驗性）」. Default unchanged. Whether the owner prefers full physical grain or Lightroom's lighter grain is a taste question for the next blind test.

## Results (2026-12-20)

**N1, the owner's 20 photos at full size.** r = grain(region) / grain(subject); the error is measured against the original.

| region | median error, grain = 1 | median error, grain = 2 | ratio | gate (≤ .5) |
|---|---:|---:|---:|---|
| transition band | .628 | .153 | .24 | pass |
| far background | 1.095 | .237 | .22 | pass |

Examples of r, band / far:

| photo | original | grain = 1 | grain = 2 |
|---|---|---|---|
| DSCF0349 | 0.90 / 0.81 | 0.02 / 0.00 | 0.84 / 0.78 |
| DSCF0376 | 1.06 / 1.02 | 0.08 / 0.07 | 1.05 / 1.00 |
| DSC01498 | 1.34 / 1.26 | 0.21 / 0.04 | 1.33 / 1.21 |
| DSCF0013-bunny | 0.01 / 0.48 | 0.00 / 0.01 | 0.00 / 0.18 |
| DSC05518 | 0.94 / 0.43 | 0.77 / 0.25 | 0.86 / 0.37 |

**N2** (zero-CoC pixels bit-identical) and **N3** (σ estimate and the added grain within ±20 % for σ = 1, 3, 6 / 255): unit tests pass.

**N4, regression at 2048 px.** Both full-size renders were downsampled the same way.
- Median inner edge .999. The largest drop vs grain = 1 is .001 (0425); leakage is unchanged (≤ .000).
- Subject 1.0, face 1.0, face min .996.
- Pass.

**Verdict: all gates pass. `grain = 2` ships opt-in** as 「顆粒匹配：模糊區補回原本的顆粒（實驗性）」. Default unchanged.

How much grain looks right is a taste question; Lightroom adds less. It goes into the owner's next blind test.

## Owner blind test 5 (2026-12-20 09:33, 40 grain pairs)

| | current better | grain = 2 better | tie |
|---|---:|---:|---:|
| all | 0 | 2 | 38 |
| background next to the subject | 0 | 2 | 18 |
| far background | 0 | 0 | 20 |

Owner notes, both on the grain side:
- 0376: 「噪點讓過度看起來自然些」.
- 0349: the other side 「主體有噪點但是背景沒有很奇怪」.

No pair preferred the current default.
- Reading: harmless and occasionally better, visible mostly next to the subject on high-ISO photos.
- It stays opt-in. Whether it becomes the default is the owner's call.

## Owner decision (2026-12-20 09:40)

- **Grain matching becomes the default for new edits** (`NEW_EDIT_GRAIN = 2`). Existing edits keep what they saved, and the checkbox turns it off per photo.
- **Fix made at the same time:** the new-edit defaults (this one and subject selection v2) were applied on every change whenever no subject model was pinned. On a machine without models, the user could therefore never turn them off. `pin_models(..., previous=)` now applies them only when the previous lens settings are the untouched default, i.e. the first time lens blur is turned on for a photo in the panel. Sync and copy keep the source photo's values. Tests cover both cases.
