# Relighting version 2, stage two: glow, halation and the rays panel (2026-12-29)

Branch `feature/3.1-relight-stage2`, from `integration/3.1` @ `4653e9e`. Not merged (owner 2026-12-29 14:29: not to be integrated yet), not packaged, not released.
Order: section 3 of the project document `Huewright_待辦指令_打光第2版_2026-12-28`; the owner had seen stage one and asked for this on
2026-12-29 09:27. Stage three (rays with depth) waits for his word. The rays panel, small subjects, the snap button and the open way to
多光源 are in [RELIGHT-V2.md](RELIGHT-V2.md); this file is about glow (`tone_relay/glow2.py`).

## What was wrong, and what version 2 does

| | Version 1 | Version 2 (`Optics.glow_model == 2`) |
| --- | --- | --- |
| What shines | luminance: red, blue and magenta lamps never got past the threshold | the brightest channel, where it is clipped or stands alone in the dark; greys and skin as before; a red dress or a blue sky is no lamp |
| Its colour | 柔光 is white, whatever the lamp | the lamp's, and the hue stays where it meets the clip |
| Halation | one blur in one orange, also over white areas | orange close by, red farther out, weak for blue, only around bright sources in the dark |
| Thin tubes | lost in the reduced copy (averaged in code values) | averaged in light |

For 柔光, 暖色光暈, 多尺度輝光, 黑柔擴散 and the 紅色光暈 of a film look. Orton 柔焦 and 微光擴散 are the same in both. `psfglow` of the prototype and a longer tail
are not used: they veiled bright rooms (5th percentile .024 -> .115).

## Which version a photo has

The rules are in the docstring of `glow2.py`, each with a test. In short: the first glow on a photo is version 2; a photo that has glow keeps its
version until 改用新版光暈 is pressed (one step); a drag is one edit; pasted glow takes the version of the glow that stays, or brings its own.
A record names the version only while it is 2, with `features: {glow: 2}`; 3.0.1 then draws its own glow.

## Measured (Linux, 2 CPU cores, no GPU)

Light 8 px beside a lamp of radius 30, linear x 1000, the lamp's own channel (version 1 | 2; `benchmarks/glow2.py lamps`):

| | 柔光 | 輝光 | 黑柔 | halation, red |
| --- | --- | --- | --- | --- |
| white | 65 \| 66 | 79 \| 84 | 52 \| 54 | 130 \| 303 |
| warm | 48 \| 65 | 59 \| 65 | 39 \| 44 | 95 \| 274 |
| red | 0 \| 66 | 0 \| 84 | 0 \| 54 | 0 \| 259 |
| blue | 0 \| 66 | 0 \| 84 | 0 \| 54 | 0 \| 9 |

Halation at 100 on photos: red cast of the whole picture (of 255), version 1 | 2: white backdrop 5.1 | .2, living room 3.0 | .3, backlit window 2.3 | .3,
cafe front 7.1 | 1.3, portrait on a light wall 5.6 | 0. Neon sign at night 2.3 | 1.8, there around the tubes only.

Preview against file (2600 px, glow, halation, bloom and black mist together, mean of 255), version 1 | 2: neon sign .14 | .09, backlit wood 1.14 | .17.

Drag at 1560 px with the native colour core: 柔光 182 | 182 ms, halation 179 | 169, bloom 1080 | 222, all four 1500 | 414. The worst case is a whole
12 MP file with 柔光: 1.12 times as long.

**Old edits**, separate processes, SHA-256 of the pixels, 0 different in every set:

| By | Records | Pictures | What |
| --- | --- | --- | --- |
| glow worker | 84 of 4653e9e, 60 of 3.0.1 | 347 + 250 | glow, halation, bloom, diffusion, film looks, masks, lamps, shafts |
| rays worker | 44 + 44 | 440 | all modes and looks, 1 to 4 lights |
| merged tree, another script | 60 + 60 | 135 + 135 | all of it mixed, at `9ef2745`; stage one's 48 records of 3.0.1 in 104 pictures as well |

Records of 3.0.1 written again differ from what 3.0.1 writes in one place, `settings.frame` 2 for 1: that is from the integration, not from here.

Tests: `test_glow2_31.py` (44), `test_rays_panel31.py` (28), no model needed. Hosted: run 52442863580 (`qa-28.yml`, tests only) at `9ef2745`. windows-2022, macos-15 and macos-15-intel passed, unit run PASS (no test skipped). ubuntu-24.04 has no attempt that is green as a whole: in the first one part of ten hung in `test_file_dialogs30` (`test_on_the_window_is_qts_with_drawn_icons_and_the_same_answers`; neither the test nor `file_dialogs.py` was touched) until its time limit, all other steps passed; in the second the whole unit run passed (1969 tests), and the step after it could not download its RAW samples (raw.pixls.us timed out). So every step has passed there on this commit, not in one attempt. The hang did not come back in 586 runs of that test on a busy machine; likely the test presses 開啟 before Qt has listed the folder.

## Known, not solved

- A backlit wood with CineStill 800T gets a red-brown edge on the trunks (red cast 2 -> 7 of 255). Film does this too; it is stronger than in version 1.
- 暖色光暈 does next to nothing in a bright room, even at 100. That is meant; a user may take it for a fault.
- A small coloured thing alone in the dark counts as a lamp. The white core of a clipped neon tube glows pinkish: its lost colour is not rebuilt.
- 微光擴散 lifts the blacks as before (living room, 5th percentile 11.5 -> 25.8). Not in the order.
- Creative Rays: preview and file differ by 1.6 to 2.4 of 255 on average (`forest`, `smoke`; 7 at the 99th percentile). The same in 3.0.1; for stage three.
- Not tested: physical Mac and Windows, GPU, RAW files with version 2.

## For the owner

- Dither of 8-bit output (reports L1 to L3): not done. It changes every file that is exported, also of photos edited before.
- How strongly a small, distant subject is kept out of the rays: now the less the smaller he is, or he looks cut out.

## Reproduce, take back

    cd tests && PYTHONPATH=.. python -m unittest test_glow2_31 test_rays_panel31
    python benchmarks/glow2.py lamps

Rollback: revert the branch. 3.0.1 reads all records made here and draws its own glow, and rays without the new rules.
Before `frame_change.VERSION` becomes 3: `frame_change._rays` must also look for the lights in `scene.get('scene', scene)`.
