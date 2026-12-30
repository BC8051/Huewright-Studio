# Creative Rays engine — vendored from Creative Rays P8

Source: `BC8051/ToneRelay-Lighting-Lab` (private research), branch `research/creative-rays-p8`,
commit `79f63a4952b5934ac2e10bd0a2cdbb453c1ddfb8`, directory `creative_p8/crays8/`.
The owner approved moving the P8 *product modules* into Studio 2.4 (Studio 2.4 integration brief,
2026-12-17, §三/§十一). Nothing else from the private repository is copied: no history, photos,
holdouts, receipts, research apps, packaging or tests with private inputs. `assist.py` and `io.py`
are not used (Studio has its own pinned depth/subject models and image IO).

| file | P8 SHA-256 | Studio change |
|---|---|---|
| `__init__.py` | e3b0c442… | none |
| `engine.py` | 81f170d1… | 3.1: `reach` and `scatter_stage(..., beam_rule)`: a manual light that is not at its virtual source is gathered up to its emitter only, without the random shift (rule 2). Rule 1, the default, is P8 to the bit |
| `gpu.py` | 16eca627… | none (not enabled in Studio: P8 measured no GPU speed-up) |
| `modes.py` | addebe9d… | none |
| `params.py` | 8ee30bc5… | none |
| `presets.py` | 0c9e78e6… | none |
| `native.py` | ec1f5632… | none |
| `native/crays8.c` | 197e416e… | none |
| `params8.py` | 4b98eeae… | schema names `tonerelay.studio.rays.light/2` / `scene/2` (P8 `/1` still read); colour mode `custom`; field `kelvin_model` (`p8` default, `cie`); 2.8.1: fields `auto_density`, `auto_haze` (below 0, not written: as P8); 3.1: fields `subject_rule`, `auto_surface`, `auto_density_var`, `auto_threshold`, `beam_rule`, written beside the scene (`Scene.more`) and only when used, so that released versions still read it |
| `color.py` | 63f53b20… | `cie_kelvin_rgb` (Planckian locus, Kim et al. 2002 spline → XYZ → linear sRGB), `custom_colour` (wheel hue/sat, luma 1, peak ≤ 4), `light_colour` dispatch |
| `light8.py` | 0a712a2f… | automatic-strength cache key includes the light colour (P8 reused the first colour's gain after a colour edit, so a replay depended on edit order); `kelvin_model` in COMPOSITE_KEYS; 2.8.1: the automatic strength is solved at `auto_density` / `auto_haze` when they are set; 3.1: also at `auto_surface`, `auto_density_var`, `auto_threshold` (`solved_at`); `subject_rule` 2 (`subject_parts`). A P8 scene has none of them and keeps its pixels; 3.2: `solved` asks what `field` has already, `field(step=)` is called between its long parts and may stop it (no arithmetic changed) |

With the P8 presets (`kelvin_model='p8'`, colour modes `natural`/`creative`) the output is bit-identical to
P8 (`tests/test_creative_rays24.py`, 7 modes × 2 looks × preview/final on Linux x86-64).

Licence: original ToneRelay code (owner's own research). No third-party code; the Henyey–Greenstein,
Beer–Lambert and Planckian-locus formulas are public-domain physics/colorimetry.
