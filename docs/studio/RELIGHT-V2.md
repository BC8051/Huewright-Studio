# Relighting version 2, stage one: the lamps of 多光源 (2026-12-28)

Branch `feature/relight-v2`, from `fix/3.0.1-new-cameras` @ `0936279` (= v3.0.1). Not merged, not packaged, not released.
Order: project document `Huewright_待辦指令_打光第2版_2026-12-28`; reasons: reports L1 and L2 of the 2.8 QA round.
Stage two (glow, rays panel) and three (rays with depth) have not been started: the owner looks at stage one first.

## What is new

`Optics.light_model == 2` (tone_relay/relight2.py). A record without `light_model` is version 1 and stays so, bit for bit, until
the user presses 改用新版打光. Neither `light_model` nor `light_ambient` is written while it has its default, so records and
thumbnail names of all other photos are unchanged. `features: {lighting: 2}` tells an older build.

| L1 | Version 1 | Version 2 |
| --- | --- | --- |
| Ambient light | can only add light | `light_ambient`, 壓暗環境光: up to 4 stops off the photo's own light, white by less (`SPARE`) |
| Direction of the surface | nearest 4 % flat, at most 42 degrees, relief .32 | logarithm of the raw depth, one relief factor per photo from the subject's slope |
| Cast shadows | none | rays through the relief for every kind of lamp; 陰影柔和度 and 光源尺寸 set the lamp's width |
| Edge | matte cut on the 518 px grid | light laid on the photo's own edges, scoped lamps cut by the matte at its own size (up to 1536 px) |
| Preview and file | depth estimated twice | one scene (light_scene.py) for preview, 100 % view, export, batch, cut-out |
| Bright areas | shoulder, tint off from 0.63 on | one curve: toward the lamp's colour, then white, without a break |
| 光源方向 | from / to, by kind | where the light comes FROM for every kind; the handles still point where it falls |

Reflections (高光) are left out: skin cannot be told reliably from hair with what is on board, and hair turned grey in the prototype.

## Measured (Linux, 2 CPU cores, no GPU)

Old edits against 3.0.1, separate processes, SHA-256 of pixels: 175 records in 734 pictures (lamp kinds x scopes, single light, all
shaft engines, Creative Rays, glow, masks, crop, RAW, 100 % view, export) and, by another script, 48 records in 104 pictures: 0
different. 4282 records re-encoded: the same bytes and names.

Known geometry (benchmarks/relight2.py, 4 scenes x 4 lamps, results/relight2_31.json; light: 1 = a surface facing the lamp):

| Depth | Engine | Normals, head | Normals, subject | Light error | Light in the true shadow, subject / wall |
| --- | --- | --- | --- | --- | --- |
| exact | 1 | 21.1° | 15.3° | .074 | .188 / .207 |
| exact | prototype | 8.2° | 6.2° | .033 | .016 / .007 |
| exact | 2 | 6.1° | 5.0° | .027 | .031 / .042 |
| depth model | 1 | 18.7° | 17.2° | .072 | .155 / .220 |
| depth model | prototype | 8.6° | 13.4° | .043 | .039 / .019 |
| depth model | 2 | 7.2° | 13.2° | .044 | .048 / .006 |

Six portraits: contrast of a face under one side lamp 0.82 stops (version 1); 1.08 / 1.76 / 2.07 / 2.57 at ambient 0 / 25 / 35 / 50 %.
Default lamp on a face: +0.61 and +0.62 stops. Light past the outline (scope 主體, .06-.26 % of the side out, 4320 px): .028 and .006 stops.

| Preview 1560 px | 3.0.1 | Version 2 |
| --- | --- | --- |
| first settled frame, 1 / 4 lamps | 1.2 / 1.0 s | 2.2 / 2.7 s |
| drag frame, 1 / 4 lamps | 23 / 29 ms | 59 / 80 ms |
| export of a 24 MP JPEG, 1 / 4 lamps | 4.9 / 4.8 s | 5.3 / 5.8 s |
| memory at that export | 715 MB | 870 MB |

A RAW that was never opened is developed once more at half size for its scene (3 to 5 s). The panel has at most four lamps (the
order says six: that is Creative Rays). A lamp on 主體 runs the chosen subject model, BiRefNet 13 to 25 s here without a GPU.

The white dot of the prototype: `apply_studio_light` puts pixels at 1.0 back unchanged, which is wrong once light is taken away: a clipped
pixel stays white among dimmed neighbours. Reproduced with the prototype on 13 of 20 photos; the original picture (P_p3m_22) is not here,
so for that very dot it is inferred. Version 2 has no such step.

Found while looking at the pictures, and fixed: the outermost three grid pixels had the slope of a flat wall (a line along the frame on
every photo; version 1 has it too), and clipped white turned dead grey under 壓暗環境光.

## The entry is open since 2026-12-29

2.3.2 took 單光源, 多光源, AI 打光 and 丁達爾 out of the window on purpose (e235b1b); in 3.0.1 old photos only replay their lamps. The owner had
多光源 put back on 2026-12-29 ("打開吧"): `studio_controls.ENTRY` is True, the panel is 光學效果 > 多光源, the tool search has its entry, the photo its
handles. 單光源 and the old 丁達爾 have no way in. `HUEWRIGHT_RELIGHT_PANEL=0` closes it again without a new build (the window of 3.0.1; photos with
lamps are still drawn with them).

Assertions that said "closed" and now say "open": `tests/qt_smoke.py`, `tests/packaged_smoke.py`, `scripts/validate_hardware.py`,
`tests/upgrade24_smoke.py`, `tests/test_light_gizmo23.py`, `Entry` in `tests/test_relight2_wiring31.py`. Two were left as they are:
`upgrade232_smoke.py` and `upgrade233_smoke.py` start the published 2.3.2 and 2.3.3, which have no lamps. `upgrade24_smoke.py` is kept at the
version of the tree: from here on it fails with the published 3.0.1 (use the script of the tag for that package).

## Known limits

- The light in the photo is not removed: strong sun or a coloured rim stays where it was. That needs a model for the colour of things
  without their light, and none may be shipped (L2).
- At ambient 0 a bright face has little room left; the shape comes with 壓暗環境光.
- Shadows come from a 518 px depth: no lashes, no strands. How far the wall is behind is a guess. Foliage is noisy. Glass is a surface.
- Bright windows and skies count as surfaces and take the lamp's light.
- The true shadow is a little too light on the subject (.03 to .05 instead of 0).
- On a turned photo the numbers of position and direction refer to the photo as it was taken; the handles are right.
- Not tested: a GPU, physical Mac and Windows machines, Portrait V2 with its models together with lamps, AI RAW denoise with lamps.

## Hosted tests

Run 52236869168 (`qa-28.yml`, tests only) at `2d7e55d`: ubuntu-24.04, windows-2022, macos-15 and macos-15-intel passed. The whole unit run
is PASS on all four, which `verify.py` says only when no test was skipped. The later step with files of new cameras skips three tests by
design (it fetches 10 of 48 files); they have nothing to do with the lamps.

## Reproduce

    python -m unittest discover -s tests -p "test_relight2_*31.py"            # 73 tests, no model
    python benchmarks/relight2.py --store <models> --output results.json      # known geometry

Rollback: revert the branch. A record with version 2 lamps is drawn by 3.0.1 with its own lamps; spot, softbox and ring then shine the other
way round, since their direction is named from the other end.
