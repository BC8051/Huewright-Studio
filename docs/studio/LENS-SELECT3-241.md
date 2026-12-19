# Lens Blur · subject selection, round 3 (2026-12-19) — candidate 4

The owner approved the next round (08:48). The default for new edits stays candidate 2; a passing candidate ships opt-in only, until a blind test on fresh owner photos.

## Diagnosis (on already-seen photos, before registering)

- Candidate 3's edge regression on the fountain photo (.993 → .841) has a specific cause. The wig's fine white strands lie outside the BiRefNet matte, so edge protection does not cover them, and their depth has bled toward the background.
  - With candidate 2's interval (.358–1.0) they stay sharp.
  - Candidate 3's interval from the eroded core (.662–1.0) drops the fringe depth, so the strands blur.
  - **Narrowing the interval is the problem**, not the depth refinement or the renderer.
- Using the thin-structure pruning **only to estimate the interval**, with the mask untouched, gives these intervals:
  - 05518: .11 → .555 (cable excluded).
  - Fountain, 0027, 08736 and 0007: identical to candidate 2.
  - 0376: .607 → .670.
- The planned "fringe depth refinement" is therefore not part of this candidate.
- This design was found by looking at already-seen photos, so they cannot validate it. Validation uses unseen P3M images.

## Candidate 4 (`subject_select = 4`)

Identical to candidate 2 (BiRefNet Lite, behind-component drop, guided-matte edge protection), except for the auto focus v2 interval. It is computed from `prune_thin(selected mask)`, with round 2's constants unchanged (body 1.2 %, reach 4 %). The mask used for protection and everything else is untouched.

## Data

- **P3M-500-NP, the 300 images not in round 2's subset**: never used for anything. Same planes as round 2 (`tools/p3m_planes.py`, `rest` mode).
- The owner's 20 photos: regression only.

## Pre-registered gates (candidate 4 vs candidate 2, written before any candidate-4 measurement)

**P3M, 300 unseen images, at the analysis resolution, Amount .50:**
- **Q0 mask unchanged.** Mask IoU and thin-structure recall are identical to candidate 2 (sanity check: by construction).
- **Q1 fringe.** Share of GT subject pixels (GT > .5) within the band 3 % of the short side inside the GT boundary that are sharp (|CoC| < .05).
  - Median ≥ candidate 2 − .005.
  - Mean ≥ candidate 2 − .01.
  - This is the measure that candidate 3's narrowing would have failed.
- **Q2 core and background.**
  - Median core subject sharp ≥ candidate 2 − .005.
  - Median background kept sharp (10 % band outside) ≤ candidate 2.
- **Q3 synthetic cable** (as round 2): shift ≤ .03 in ≥ 95 % of images.

**Regression, the owner's 20 photos at 2048 px** (same reference regions):
- Median inner edge ≥ .99.
- No photo's inner edge more than .03 below candidate 2. This replaces round 2's absolute ".90 minimum", which candidate 2 itself fails on 0027 (.859). The change is made before measuring candidate 4.
- Subject ≥ .97, face ≥ .98, face min ≥ .95.
- No photo's leakage more than .03 worse than candidate 2.

**Decision:** all pass → candidate 4 ships opt-in (a checkbox under 主體選取 v2), and the default stays candidate 2 until a fresh-photo blind test. Any failure is recorded, and nothing is retuned on these data.

## Regression result (owner's 20 photos, 2048 px) — measured 2026-12-19

- **Pass.** Median inner edge 1.010. The largest drop vs candidate 2 is .003 (0376); the worst leakage change is +.001 (0027). Subject, face and face min are all 1.0.
- Only 05518 and 0376 change. On 05518, σ goes .09 → .59: the cable no longer stretches the interval. The other 18 photos render identically to candidate 2.
- P3M Q0–Q3 on the 300 unseen images: pending.
