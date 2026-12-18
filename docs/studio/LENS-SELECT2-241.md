# Lens Blur · subject selection, round 2 (2026-12-19) — without new owner photos

The owner has no unused photos left (2026-12-19 00:26) and chose the proposed route: objective checks on a public dataset, synthetic tests, and regression on the 20 seen photos. **The default for new edits does not change this round.** A candidate that passes stays opt-in until a blind test on fresh owner photos.

## Data

- **P3M-500-NP** (P3M-10k validation split, non-anonymised portraits with hand-labelled alpha mattes).
  - Release agreement: MIT. Images come from free-use sites, and copyright stays with their owners.
  - Cite: J. Li, S. Ma, J. Zhang, D. Tao, *Privacy-Preserving Portrait Matting*, ACM MM 2021.
  - Downloaded from the Hugging Face mirror `nobg/P3M-10K`, which redistributes the original release.
  - Kept in the workspace only, never in this repository or its artifacts.
  - A fixed random subset of 200 images (`random.Random(20261219)`) is used; `tools/p3m_planes.py` lists it.
  - PPM-100 was not used: its mattes are CC BY-NC-SA.
- The owner's 20 photos (10 tuning, 10 seen in earlier rounds) are for **regression only**, not evidence of improvement.

## Problems addressed (from LENS-SELECT-241.md)

1. A thin structure connected to the subject (DSC05518: a cable from the head to the ceiling). It is included in the mask and stretches the focus interval to the far end (.11–1.0), so the background is barely blurred.
2. Depth bleed in the mask's outer band pulls the interval toward the background or a wall the subject touches (DSC08736 .30–.53 → .30–.76).
3. Bright-subject spill (0027, 0007): **diagnosis only** this round, on synthetic composites with an exact reference.

## Candidate 3 (`subject_select = 3`, constants fixed a priori, no tuning)

Same as candidate 2 (BiRefNet Lite, behind-component drop, guided-matte edge protection), plus:
- **Thin-structure pruning.** In the selected mask (> .5), body = morphological opening with a disk of radius 1.2 % of the short side.
  - Thin pixels (mask minus body) are kept only if reachable from the body inside the mask within 4 % of the short side (geodesic, by constrained dilation). The rest is removed with its soft fringe.
  - Flyaway hair near the head is kept; a long cable is not.
- **Interval from the core.** The auto focus v2 interval is computed from the selected mask eroded by 1.2 % of the short side. The full (pruned) mask still drives edge protection, so subject pixels stay sharp whatever the interval.

## Pre-registered gates (candidate 3 vs candidate 2, same inputs)

**P3M, 200 images, at the analysis resolution, Amount .50, auto focus v2:**
- **P1 hair safety.**
  - GT thin structures = GT > .5 minus its opening (same disk).
  - Recall = share of them inside the selected mask.
  - Median and mean recall ≥ candidate 2 − .02.
  - Median mask IoU vs GT > .5 ≥ candidate 2 − .005.
- **P2 interval quality**, from the effective circle of confusion: product `focus_range`, `signed_coc` and the guided-matte protection.
  - Subject sharp = share of the eroded GT subject core (GT > .98) with |CoC| < .05.
  - Background sharp = share of GT background (GT < .02) within a band of 10 % of the short side around the subject with |CoC| < .05.
  - Gate: median subject sharp ≥ candidate 2 − .005, **and** median background sharp ≤ candidate 2.
- **P3 synthetic cable**, on the same 200 images.
  - A line 0.4 % of the short side wide runs from the topmost GT pixel straight up to the frame edge.
  - Along the line, the mask probability is 1 and the depth goes linearly from the subject depth at the head to the frame's minimum depth at the top.
  - Shift = interval near end without the cable − with it.
  - Gate: shift ≤ .03 in ≥ 95 % of images.

**Regression, the owner's 20 photos at 2048 px.** Same reference regions as LENS-SELECT-241.md, Lightroom-matched Amount on the 10, .50 on the rest:
- Median inner edge ≥ .99 and none below .90.
- Subject ≥ .97, face ≥ .98, face min ≥ .95.
- No photo's leakage more than .03 worse than candidate 2.

**Decision:** if P1, P2, P3 and the regression all pass, candidate 3 ships **opt-in**, and the default for new edits stays candidate 2. Candidate 3 becomes the default only after a blind test on fresh owner photos. Any gate that fails is recorded as failed; nothing is retuned on these data within this round.

**Spill diagnosis (no gate):**
- P3M foregrounds are composited, brightened ×1.6, over a darkened plate with a constant far depth, using the GT alpha as the mask.
- The reference is the render of the plate alone.
- Spill = mean |output − reference| in the band from 2 % to 8 % outside the subject, divided by the mean |foreground − plate|.
- Reported for the current default, candidate 2 and candidate 3.
