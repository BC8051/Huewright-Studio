# Lens Blur · subject-selection round (2026-12-18), after blind test 2

Owner request (22:13): next round on subject selection: a better mask model (BiRefNet), mask and depth judged together, gates written first, and a blind test on the owner's photos.

## Diagnosis (before any variant)

- In the 2.4.1 default (auto focus v2, falloff 1) the subject mask does two things:
  - it sets the focus interval (depth range of the confident subject, `subject_focus_v2`);
  - it guides the depth reconstruction at subject edges (`depth_refinement.edge_refiner`).
  Sharp vs blurred is then decided by depth.
- falloff 2 made the mask the sole judge, which exposed U²-Net-P errors (blind test 2, LENS-EDGE-241.md).
- BiRefNet Lite (MIT, pinned `birefnet-lite-dc064531`) is already a registered subject model (「專業」 preset). On the 16 private photos it takes ~12 s per photo on a 2-core cloud CPU at 2048 px. It runs once per photo in analysis and is cached.
- Visual comparison (private overlays): BiRefNet is cleaner at railings and props (DSCF0349, 0043 no longer include the rail) and more complete at feet (0393). It also selects another person's head behind the subject (0422) as a separate region, so a depth check is needed.
- **Lightroom agreement is not a valid proxy.** "Sharp region IoU vs Lightroom" in a boundary band (`tools/select_metrics.py`) does not track the owner's per-photo votes. For example, 0349 and 0359 have the highest IoU (.97) yet are the owner's clearest Lightroom wins, while 0018 has the lowest yet favours ToneRelay (the owner noted Lightroom misjudged the armrest). So it is reported, not used as a gate or for tuning.

## Candidate (fixed a priori, not tuned)

`LensBlur.subject_select = 2` (versioned field, default 1 so old edits are unchanged):
1. Subject model BiRefNet Lite (falls back to U²-Net-P with a visible note if BiRefNet is missing or does not fit memory).
2. Component check on the mask (> .5, 8-connected, at analysis resolution):
   - main component(s) = those holding a detected face centre, else the largest;
   - another component is dropped when its median depth lies more than `.10` (relative inverse depth) behind the focal plane of the main component.
     The `.10` is set a priori: it is the depth offset at which Lightroom keeps ~86 % of detail in the tuning measurements (LENS-EDGE-241.md T1 baseline), i.e. clearly outside the plane.
   - Small components under .05 % of the frame are dropped as noise.
3. Everything downstream is unchanged (auto focus v2, falloff 1, renderer).

## Pre-registered gates (written before any candidate output is measured)

Safety, numeric. Measured at 2048 px with the same fixed reference regions for every output: the core of the intersection of the U²-Net-P and BiRefNet masks, the YuNet face boxes, and the outer band of that intersection.
- **G-S subject**: median subject core ≥ .97, median face ≥ .98, no face below .95. All 16 photos.
- **G-B strength**: background equivalent σ within ±25 % of the current default at the same Amount, per photo. Otherwise the blind test is strength-matched first, so it compares selection and not strength (lesson of blind test 2).
- **G-H halo**: median leakage ≤ .069 and no photo more than .03 worse than the current default.

Decision, owner blind test 3. Full size, random sides, private offline HTML:
- **Part T** (current default vs candidate, all 16 photos, Amount .50 or strength-matched by G-B): the candidate wins more pairs than the current default, overall **and** in the subject-edge crops. Reported separately for the 10 tuning photos and the 6 validation photos. The candidate is adopted only if both subsets are not worse (wins ≥ losses).
- **Part L** (Lightroom vs candidate, 10 photos, Lightroom-matched Amount): ToneRelay wins ≥ 12 (blind test 1's level) and Lightroom's lead (Lightroom wins − ToneRelay wins) < 7 (blind test 1).

If part T passes, `subject_select = 2` becomes the default for **new** edits only. If it fails, it stays opt-in or is withdrawn, and the result is recorded as is.
