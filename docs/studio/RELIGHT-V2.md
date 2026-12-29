# Relighting version 2, stage one: the lamps of 多光源 (2026-12-28)

Branch `feature/relight-v2`, from `fix/3.0.1-new-cameras` @ `0936279` (= v3.0.1). Not merged, not packaged, not released.
Order: project document `Huewright_待辦指令_打光第2版_2026-12-28`; reasons: reports L1 and L2 of the 2.8 QA round.
Stage two: the rays panel below, glow in [GLOW-V2.md](GLOW-V2.md). Stage three (rays with depth) has not been started.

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
- On a photo that was turned or mirrored the numbers of position and direction are those that are seen (since stage two). Straightening and the
  crop are not counted in: 0 % is the edge of the frame, not of the crop.
- Not tested: a GPU, physical Mac and Windows machines, Portrait V2 with its models together with lamps, AI RAW denoise with lamps.

## Stage two: the rays panel (branch `relight2-rays`, 2026-12-29)

Creative Rays (創意光束). Records of 3.0.1 are drawn and written back as they were; what is new is stored only when it is used.

**Two panels with lights.** The handles of 多光源 are on the photo while its section is open and seen, those of the rays on their page; never both, not
over the original, not under another tool. Esc gives a ray back that is held. Numbers of position and direction as seen on a turned photo
(`light_gizmo.Shown`). A lamp added in the first 5 s asks for the depth model itself.

**Three sliders more** (`creative_rays_panel.LIGHT_KNOBS`): 發光門檻 (`threshold`), 霧的濃淡變化 (`density_var`), 地面受光 (`surface`). The automatic
strength took part of them back, as it did with density and haze in 2.8.1: an uneven haze made the light up to 5 times darker, more light on the
ground took light out of the air, a threshold near 1 made it jump. Moving one keeps the strength as it was (`auto_surface`, `auto_density_var`,
`auto_threshold`; `light8.solved_at`); put back, the record is as if it had never been moved. 發光門檻 starts at .40: below, a night photo shines as a whole.

**What does nothing is not shown** (`creative_rays.idle_controls`, a rule on the light's fields, tested against the engine). Mean change of the
picture in 8-bit steps from one end of the slider to the other, four photos (forest, window, stage, a hiker in a wood), natural / dramatic:

| | window, light in the frame | window, beside it | forest | backlight | stage | column | smoke | ambient |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 光束數量 | 0 | 0 | 0 | 0 | .5-.8 / .7-1.3 | .1-.2 / .2-.3 | 0 | 0 |
| 光紋寬度 | 0 | 0 | 0 | 0 | .3-.5 / .5-1.0 | 0 / .1 | 0 | 0 |
| 光源尺寸 | 0 | 15-38 / 23-47 | 0 | 12-36 / 12-40 | 5-12 / 7-19 | 3-4 / 4-7 | 5-42 / 7-53 | 0 |
| 發光門檻 | 6-22 / 9-31 | 0 | 18-51 / 26-71 | .4-19 / .4-20 | 0 | 0 | .5-14 / .5-20 | 4-31 / 6-49 |
| 霧的濃淡變化 | 1.7-6 / 2-8 | 5-7 / 6-10 | .8-11 / 1.1-15 | 14-24 / 14-25 | 1.3-2.5 / 1.8-3.5 | 2.5-3.8 / 4-6 | 11-21 / 17-29 | 2-10 / 3-14 |
| 地面受光 | .1-2.5 / .1-3.3 | .6-3.8 / .9-4.3 | .1-4.5 / .1-6 | 1.0-10 / 1.0-11 | .3-1.4 / .4-1.5 | .1-.8 / .1-1.1 | 1.1-6 / 1.1-8 | .3-4 / .5-6 |
| 光束方向 | 7-24 / 11-35 | 15-26 / 23-40 | 3-19 / 5-27 | 0 | 5-13 / 8-18 | 3-6 / 5-8 | 0 | 0 |
| 光束柔度 | .2-1.3 / .3-1.8 | .4-1.1 / .7-1.0 | .2-2.2 / .2-3.0 | 0-.6 / 0-.5 | .2-.5 / .3-.9 | .4-.7 / .6-1.0 | .1-.5 | 0-.3 / 0-.5 |

(The three new ones as the panel moves them, the strength kept; the others as in 3.0.1.) 地面受光 lights what is there: next to nothing on a dark stage.
光束柔度 acts too little; 場景色彩保護 0 on a black and white photo, .2 to 1.4 on most, 5 at most. The engine was not changed for them. 主體保護 and
主體受光 act where a subject is found. 邊緣柔和 also acts on a ray whose coverage is below 360° (森林穿透光, 1 to 3); it is shown for lamps only, as before.

**Small subjects** (`Scene.subject_rule` 2, `light8.subject_parts`). A matte below 2 % of the picture was thrown away. New rays keep each part that is
sure and larger than about .03 %, protected the less the smaller (the farther away) it is. What shines is no subject at any size: a window that
the subject network took for the subject blocked its own light. Light added on the subject against the ring around it:

| | rule 1 (3.0.1) | rule 2 |
| --- | --- | --- |
| hiker, .15 % of the picture, four modes | .73-1.97 | .21-.57 |
| figures on a stage, .81 % | .95-1.12 | .35-.46 |
| board before a cafe, .73 % | .76-.78 | .16-.17 |
| face between neon signs, 1.9 % (small network) | .88-.89 | .12-.13 |
| letters of a neon sign, no subject in a wood | | the same pixels as rule 1 |

Rays that were there before keep rule 1 until 保護小主體 is pressed (one step); the button is there only when the photo has such a subject. The small
network of the program seldom finds a small person: this needs the fine subject model.

**吸附到最近的亮處** (`bright_spots.py`): the nearest place that looks like a source, for the selected ray or lamp; no network, .06 to .15 s. On 25 photos and
a COCO picture, sources marked by eye, lights put on a grid of 52 places: 692 of 780 right (89 %), 447 of 482 (93 %) for those put within .12
diagonals of a source, 11 of 11 photos without a source left alone. Without depth and matte 87 % and 7 of 11. The rules were made on these same photos. On six
others: four without a source right, a backlit cat half (the window, but also its white cheek), a white gable under a grey sky wrong. Known wrong: the
haze beside a low sun (misty path), a sunlit wall when the light stands on it and the window is far.

**Records.** The new fields lie beside the scene, `{"scene": <as 3.0.1 writes it>, "more": {...}}`: 3.0.1 refuses unknown fields in a scene and drew no
rays at all; of this form it reads the scene and draws it without them. `frame_change._rays` looks for `lights` at the top and would miss them in this
form: no matter today (such a record always has its `frame`), to be changed before `frame` 3.

Against 3.0.1 and 4653e9e, separate processes, SHA-256: 88 records (all modes and looks, 1 to 4 lights, random sliders, colours, with glow, bloom,
diffusion, lamps of version 1 and 2, masks, old shafts), each as preview, two drag frames, 100 % view and export: 440 pictures, 0 different. 6000 random
scenes read and written again: the same bytes. 3000 scenes of this branch read by 3.0.1: all drawn, none refused.

Tests: `test_rays_panel31.py` (28, no model).

## Hosted tests

Run 52236869168 (`qa-28.yml`, tests only) at `2d7e55d`: ubuntu-24.04, windows-2022, macos-15 and macos-15-intel passed. The whole unit run
is PASS on all four, which `verify.py` says only when no test was skipped. The later step with files of new cameras skips three tests by
design (it fetches 10 of 48 files); they have nothing to do with the lamps.

## Reproduce

    python -m unittest discover -s tests -p "test_relight2_*31.py"            # 73 tests, no model
    python benchmarks/relight2.py --store <models> --output results.json      # known geometry

Rollback: revert the branch. A record with version 2 lamps is drawn by 3.0.1 with its own lamps; spot, softbox and ring then shine the other
way round, since their direction is named from the other end.
