# Lens Blur · hair fringe round (2026-12-20, unattended)

Item 1 of the owner's follow-up list. The owner is away, so everything here is measured objectively and ships opt-in. The default for new edits stays candidate 2.

## Diagnosis (exploration on 20 images of the round-2 P3M tuning subset)

- Round 2's thin-structure recall (.87 for BiRefNet) was measured on the binary mask at the 518 px analysis resolution. That understates what the render protects.
- Measured at 1024 px through the render's own protection (guided filter of the subject probability, then the `MATTE_PROTECT` smoothstep):
  - BiRefNet already protects 98 % of GT thin hair and 97 % of semi-transparent hair at least halfway (keep ≥ .5).
  - Only 92 % (mean) of GT hair is **fully** protected (keep ≥ .95). The rest sits in the smoothstep's soft part and is partly blurred. That matches the owner's notes on hair ends.
- Fusing U²-Net-P or MODNet into the fringe raises hair coverage but triples to eightfold the background held sharp next to the subject (bg_prot .011 → .029–.093). That is the "frizzy edge" failure, so fusion is not pursued.
- Tightening the protection window (e.g. `(.05, .20)` instead of `(.02, .35)`) raises full hair protection to .973 (mean) for bg_prot .011 → .018, with no extra model and no extra time.

## Candidate (`LensBlur.hair = 2`, opt-in)

The same mask and pipeline as the edit's subject selection (2, 3 or 4); only the protection window is tighter. The window is chosen on the 200-image tuning subset by the rule below.

## Pre-registered rule and gates (written before the 200-image grid and before any validation run)

**Choice, on the 200 tuning images** (round 2's P3M-500-NP subset):
- Grid: lo ∈ {.02, .05, .10} × hi ∈ {.12, .16, .20, .25}.
- Pick the window with the highest mean `hair_full`, subject to mean `bg_prot` ≤ baseline + .010 **and** mean `bg_full` ≤ baseline + .007.
- Baseline is the current window (.02, .35).
- Ties go to the larger hi (softer).

**Validation:** P3M-500-NP's 300 images not in the tuning subset, and 200 images of P3M-500-P (face-blurred split, never used). Gates, on **each** set:
- **H1:** mean `hair_full` ≥ baseline + .03, and median ≥ baseline.
- **H2:** mean `bg_prot` ≤ baseline + .012, and mean `bg_full` ≤ baseline + .009 (tuning limits plus a small allowance for set differences).
- **H3:** mean IoU of protected vs GT > .5 ≥ baseline − .01.

**Regression on the owner's 20 photos at 2048 px** (same reference regions as LENS-SELECT-241.md; `subject_select = 2` with and without `hair = 2`):
- Median inner edge ≥ .99.
- No photo's inner edge more than .03 below `hair = 1`.
- No photo's leakage more than .03 worse.
- Subject, face and face min as before.

**Decision:** all pass → `hair = 2` ships opt-in as 「＋髮絲完整保護（實驗性）」. Default unchanged. Any failure is recorded, and nothing is retuned on validation data.

Metrics (`tools/hair_eval.py`, 1024 px long side):
- `hair_full`: share of GT thin (GT > .5 minus opening, disk 1.2 % of the short side) or semi-transparent (.25 < GT < .95) pixels with keep ≥ .95.
- `bg_prot` / `bg_full`: share of GT background (GT < .02) within 3 % of the short side outside the subject with keep ≥ .5 / ≥ .95.

## Choice on the 200 tuning images

The baseline (.02, .35) has hair_full .931 (mean), bg_prot .0153 and bg_full .0072, so the limits are bg_prot ≤ .0253 and bg_full ≤ .0142.

| window | hair_full mean | bg_prot mean | bg_full mean | within limits |
|---|---:|---:|---:|---|
| (.02, .25) | **.967** | .0225 | .0122 | yes → **chosen** |
| (.05, .25) | .966 | .0199 | .0118 | yes |
| (.10, .25) | .964 | .0165 | .0113 | yes |
| (.10, .20) | .976 | .0199 | .0152 | no (bg_full) |
| (.05, .20) | .977 | .0245 | .0159 | no (bg_full) |
| (.02, .20) and tighter | .978–.987 | .028–.043 | .016–.029 | no |

`HAIR_PROTECT = (.02, .25)`.

## Validation 1: the 300 P3M-500-NP images not in the tuning subset

| | baseline | hair = 2 | gate |
|---|---|---|---|
| hair_full median / mean | .944 / .929 | .979 / .966 | H1 pass (+.037) |
| bg_prot mean | .0155 | .0225 | H2 pass (+.007) |
| bg_full mean | .0076 | .0124 | H2 pass (+.005) |
| IoU mean | .979 | .975 | H3 pass (−.004) |

Validation 2 (P3M-500-P, 200 images) and the owner-photo regression are pending.

## Validation 2: P3M-500-P, 200 images (face-blurred split, never used)

| | baseline | hair = 2 | gate |
|---|---|---|---|
| hair_full median / mean | .958 / .942 | .986 / .971 | **H1 FAIL**: mean +.0286 < +.03 (median passes) |
| bg_prot mean | .0176 | .0275 | H2 pass (+.0099) |
| bg_full mean | .0067 | .0133 | H2 pass (+.0066) |
| IoU mean | .981 | .977 | H3 pass (−.0035) |

## Regression on the owner's 20 photos (2048 px, subject_select 2 with and without hair = 2)

- Median inner edge 1.001 and leakage worst +.021 (0027) both pass. Subject, face and face min are 1.0.
- **Fail:** "no photo's inner edge more than .03 below hair = 1". The bunny photo drops 1.065 → 1.008 (−.057).
  - Values above 1 mean more edge contrast than the original has, and every photo moves toward 1.0 with hair = 2. So this looks like a gate-design weakness.
  - The gate was written before measuring and is recorded as failed.

## Verdict

**hair = 2 does not ship.**
- It narrowly fails H1 on P3M-500-P and fails the per-photo edge regression gate.
- The checkbox is hidden; it is shown only on an edit that already uses it. The engine path stays for the owner to judge in blind test 5.
- Default unchanged.

## Owner blind test 5 (39 hair pairs)

- Result: current 1 / hair = 2 0 / tie 38. The one decided pair was 0043 edge, where the hair = 2 side was 「相對於Ｂ沒切好邊緣」.
- The owner sees no benefit, so hair = 2 stays hidden. It is a candidate for removal at release.

## Owner decision (2026-12-20 09:40)

Remove before release. Done: the `hair` field, `HAIR_PROTECT`, the hidden checkbox and its tests are gone. A saved `hair` value is ignored when decoded. This document and `tools/hair_eval.py` keep the record.
