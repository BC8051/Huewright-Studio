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

## Candidate 1 result (2026-12-18 22:3x) — safety gates, all 16 photos at 2048 px

Reference regions as registered: the intersection of the U²-Net-P and BiRefNet masks. Same Amount as the current default (Lightroom-matched on the 10, .50 on the 6).

| gate | current | candidate 1 | result |
|---|---|---|---|
| G-S subject / face / face min | 1.0 / 1.0 / 1.0 | 1.0 / 1.0 / 1.0 | pass |
| G-B σ within ±25 % | – | out on 0359 (.10 → .06), 0422 (4.82 → 2.99), 0027 (1.40 → 2.71) | blind test must be strength-matched |
| G-H halo median / worst | .044 | .060 / +.054 (0027), +.051 (0007) | **FAIL** |

Not a gate, but also seen: inner-edge retention fell on 0027 (.973 → .593), the fountain photo (.995 → .909) and 0007 (1.0 → .966). It rose on 0376 (.943 → .992), 0422 (.930 → 1.015), DSC01498 (.936 → .971) and 0411 (.945 → .975).

Cause (0027):
- With U²-Net-P, the v2 focus interval was .318–1.0. The app already flags this as 「主體深度跨度很大」, and it kept nearly everything sharp.
- BiRefNet gives a correct interval of .524–1.0, so the background blurs as it should.
- The subject's edge pixels carry background depth (depth bleed in the DA V2 map), so a correct interval exposes them. This is the "hair eaten" complaint from blind test 1.
- Component selection behaved as intended: only 0422 changed, where another person's head 1.1 % of the frame was dropped.

**Verdict: candidate 1 fails G-H and is not taken to the decision blind test.** The 6 validation photos have now been seen by this round, so any next candidate needs fresh owner photos for validation.

## Candidate 2 — pre-registered (written before any candidate-2 output exists)

`subject_select = 2` = candidate 1 plus edge protection. In the render, the selected (BiRefNet) mask goes through the guided filter and the smoothstep of the edge round (`MATTE_PROTECT = (.02, .35)`, reused unchanged). The result sets the circle of confusion to 0 where the matte is solid and blends to the normal falloff-1 value outside. So subject pixels whose depth bled toward the background stay sharp. The interval and everything outside the subject are unchanged from candidate 1. No new constants.

Tuning check — the 10 tuning photos only, same reference regions and Amounts:
- G-S as above.
- G-H: median ≤ .069, and no photo more than .03 worse than the current default.
- **E1 edges**: median inner-edge retention ≥ .99 and no photo below .90 (the edge round's gate).
- G-B: report only; strength-match for the blind test.

Validation:
- The 6 earlier validation photos were seen in candidate 1, so they are no longer independent. They are reported but do not decide.
- Independent validation needs fresh photos from the owner, never used in any round. On those: G-S, G-H and E1 as above.
- Then the decision blind test, part T, on the fresh photos. It passes if the candidate wins more pairs than the current default, overall and in the subject-edge crops.
- Part L (Lightroom vs candidate, 10 photos) as registered above.

## Candidate 2 result

Tuning set (10 photos, 2048 px, Lightroom-matched Amount):

| | current | candidate 2 | Lightroom |
|---|---|---|---|
| edge median / min | .984 / .936 | **1.010 / .993** | 1.023 / .929 |
| leakage median / worst vs current | .039 | **.034 / −.005** (no photo worse) | .046 |
| subject / face / face min | 1.0 / 1.0 / 1.0 | 1.0 / 1.0 / 1.0 | .997 / .995 / .992 |
| σ ratio vs current | – | .86–1.17 (0359: .10 → .06, both near zero) | – |

**G-S, G-H and E1 all pass on the tuning set.**

The 6 seen photos are reported only and do not decide:
- Edges improve on 0411 (.945 → 1.015), 0422 (.930 → 1.021), 0393 and 0425.
- Edges fall on 0027 (.973 → .859) and 0007 (1.0 → .994).
- Leakage is worse on 0007 (+.055) and 0027 (+.049).
- On 0027 the background blur nearly doubles (σ 1.40 → 2.65) because the interval is now correct. A private crop shows the dress edge equally sharp; the loss is in the background visible between hair strands.
- These would fail E1 min and G-H if they counted. That is a warning for the fresh-photo validation, not a reason to change any gate.

UI: checkbox 「主體選取 v2：精細遮罩＋邊緣保護（實驗性）」, default off; old edits unchanged.

Blind test 3: part L = Lightroom vs candidate 2 on the 10, at the Lightroom-matched Amount. Part T-seen = current vs candidate 2 on the 6 seen photos, strength-matched (0027 at .264, 0422 at .809), informative only. The deciding part T on fresh photos follows when the owner sends new photos.

## Owner blind test 3 (2026-12-19 00:04, 79 pairs)

| | reference better | candidate 2 better | tie |
|---|---:|---:|---:|
| **L: Lightroom vs candidate 2 (50)** | 8 | 9 | 33 |
| ↳ subject edge | 2 | 4 | 4 |
| ↳ background next to subject | 4 | 2 | 4 |
| ↳ whole frame | 1 | 2 | 7 |
| ↳ face | 0 | 1 | 9 |
| ↳ far background | 1 | 0 | 9 |
| **T-seen: current vs candidate 2 (29, informative)** | 8 | 7 | 14 |
| ↳ subject edge | 2 | 3 | 1 |
| ↳ by photo | 0027 3–0, 0007 2–0, 0393 1–0 | 0425 0–3, 0411 0–2 | 0422 2–2 |

Lightroom's lead over ToneRelay across the three rounds: round 1 +7 (19–12), round 2 +10 (18–8), round 3 **−1 (8–9)**. On subject edges: 6–2, 7–2, **2–4**.

Part L as registered: "ToneRelay wins ≥ 12 **and** Lightroom lead < 7". The lead clause passes (−1). The wins clause **fails** (9 < 12), because most pairs became ties. The result is recorded as a fail of part L as written; the gate is not reinterpreted after the fact.

Part T-seen agrees with the metrics:
- The owner prefers the current default on 0027 and 0007, the bright white-dress / fountain photos whose leakage and edge numbers regressed.
- The owner prefers candidate 2 on 0425 (hat edge) and 0411 (clothing edge), whose edges improved.

Owner notes to follow up:
- Noise in candidate 2's transition (0349 「雜訊很多」, DSC01498 「主體有噪點」 on Lightroom's side).
- Railing depth (0047).
- Hair range (0393 face, 0376).
- 0027 「沒模糊好」 and 「比較接近真實光斑」 on the current side.

Status: candidate 2 stays **opt-in**. It is not the default for new edits until part T on fresh, never-used owner photos passes.

## Fresh-photo validation (owner photos sent 2026-12-19 00:09, never used before)

4 photos: DSC05518 and DSC05532 at full size (9504 × 6336); DSC08736 and DSC08767 as received at 2576 × 1717 (the chat app downscaled the owner's originals). Measured at 2048 px, Amount .50, same reference regions. No constant was changed after seeing them.

| gate | current | candidate 2 | result |
|---|---|---|---|
| E1 edge median / min | .967 / .939 | 1.010 / 1.000 | pass |
| G-S subject / face / face min | 1.0 / 1.0 / 1.0 (08767 subject .984) | 1.0 / 1.0 / 1.0 | pass |
| G-H halo | measurable only on 08736 for current (.059) | not measurable on any of the 4 | **not testable** (no clean background band) |
| G-B σ ratio | – | 05518 .14, 08736 .48, 08767 1.45, 05532 1.00 | out on 3 of 4 |

Finding (diagnosis only, not used to change the candidate):
- On DSC05518, BiRefNet includes an overhead **cable** that touches the subject's head and runs to the ceiling.
  - Being connected, it is part of the main component, so the behind-drop rule cannot remove it.
  - The v2 interval stretches to .11–1.0 (the app shows 「主體深度跨度很大」), so almost nothing is blurred: σ .66 → .09.
- On DSC08736 the interval extends to the wall the subject leans on (.30–.53 → .30–.76), halving the blur.
- Under-blurring of this kind matches the owner's 0027 note 「沒模糊好」.
- A fix would need thin-structure pruning inside the main component. It belongs to a later round with its own fresh photos.

Decision blind test (part T, as registered): current vs candidate 2 on these 4 photos, strength-matched (Amounts 05518 1.0 — cannot reach parity, 08736 1.0, 08767 .344, 05532 .50), full size where available. The page does not tell the owner which photo could not be matched; that is explained only after the reveal.

## Owner blind test 4, deciding (2026-12-19 00:21, 20 pairs, fresh photos)

| | current better | candidate 2 better | tie |
|---|---:|---:|---:|
| all | 1 | **8** | 11 |
| subject edge | 0 | **3** | 1 |
| whole frame | 0 | 3 | 1 |
| background next to subject | 0 | 2 | 2 |
| face | 1 (08767 「人物邊緣被吃太多」) | 0 | 3 |
| far background | 0 | 0 | 4 |

Owner notes on candidate 2:
- The current default loses the horn tips entirely (05532).
- More wig detail is kept (05518).
- The bokeh looks more optical (05518), even on the photo where candidate 2 blurred less.
- Current ate the railing detail (08767 transition).

**Part T passes as registered** (8 > 1 overall, 3 > 0 on subject edges).

Decision, as registered: **new edits start with `subject_select = 2`.**
- Implemented in `lens_analysis.pin_models`. It applies only on a first activation, i.e. no subject model pinned yet, and only when BiRefNet Lite is installed and fits the machine (≥ 6 GiB). Otherwise a new edit keeps the 2.4.1 behaviour.
- Existing edits keep what they saved. A user who unchecks it keeps 1.
- Switch: `NEW_EDIT_SUBJECT_SELECT`.

Still true and recorded with the decision:
- Part L failed its "wins ≥ 12" clause, although ToneRelay was ahead of Lightroom for the first time (9–8).
- G-H was not testable on the fresh photos and failed on 0027 / 0007 among the seen photos. The owner preferred the current default on those bright scenes.
- The cable (05518) and leaning-wall (08736) interval stretch are open. The next round, with its own fresh photos, covers thin-structure pruning in the main component and bright-subject spill.
- Speed on the owner's Macs and Windows PC: **未驗證**. Here BiRefNet takes ~12–15 s per photo on a 2-core cloud CPU, run once per photo at analysis.
