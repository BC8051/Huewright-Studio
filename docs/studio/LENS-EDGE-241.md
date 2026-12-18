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
