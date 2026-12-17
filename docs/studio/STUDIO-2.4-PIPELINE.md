# Studio 2.4 — processing order, colour, caches and recipe versions

Integration branch `integration/studio-2.4` (base `v2.3.3` `548f3a0`). This records the decisions the
2.4 integration brief (§九) asks to be explicit. Measurements are Linux x86-64, 2 vCPU, CPU only.

## 1. Order of operations (one photo, all tools on)

| # | Stage | Input | Notes |
|---|---|---|---|
| 1 | RAW / image decode | original file | X-Trans LibRaw postprocess on one OpenMP thread (RAW Lab K1). |
| 2 | 2.3.3 portrait retouch | decoded frame | unchanged |
| 3 | **Portrait V2** | retouched frame | analysis from the *unretouched* frame (§2) |
| 4 | Depth / subject / masks | frame after 2–3 | resolved **before** any light or blur is added |
| 5 | AI denoise | | unchanged |
| 6 | Lens Blur analysis | frame after 5 | maps from the unlit frame |
| 7 | **Creative Rays** | frame after 5 | light field solved from the frame of step 4, composited in linear light |
| 8 | **Lens Blur** render | lit frame | beams are defocused with the scene they cross |
| 9 | Colour grade (cube), local masks, optical effects, grain | | the light is graded with the scene |
| 10 | Export ICC / bit depth | RGB16 | |

### Rays ↔ Lens Blur order study (`studio-2.4/rays-lens-order.json`)

Same photo, same settings; A = Lens Blur then Rays (first draft), B = Rays then Lens Blur (adopted).

| photo · mode | added light A | added light B | beam detail A | beam detail B |
|---|---:|---:|---:|---:|
| COCO 872 · forest dramatic | .0336 | .0339 | .260 | .244 |
| X-T5 · window | .0442 | .0435 | .161 | .144 |
| X-T5 · backlight dramatic | .1024 | .1019 | .106 | .099 |

Beam energy and subject protection are the same; in A the beam keeps sharp leaf texture over a defocused
background (visible pasted-on look), B defocuses it with the air it crosses. With Lens Blur off both orders are
identical, and with an identity grade the Studio output equals the P8 engine bit for bit.

Consequence of B: a colour grade also grades the light (the light is part of the scene).

## 2. Where depth and masks come from

- Creative Rays: Depth Anything V2 Small (Studio model library) and the subject model's raw probability
  (BiRefNet Lite when installed, else bundled U²-Net-P), resized as P8's assist did. Computed once per preview
  frame (`creative_rays.analysis_inputs`, cached in the preview AI cache) and once at export from the full frame.
  Never from a lit, blurred or graded frame.
- Lens Blur: unchanged (`lens_analysis.analyze`), from the unlit frame. The optional confidence view runs one
  extra horizontally flipped depth inference on demand only.
- Portrait V2: one `engine.analyze` per settled preview frame, reused for the live drag with the scale adjusted;
  export analyses the full frame.

## 3. Colour

- Creative Rays works in scene-linear sRGB/Rec.709 primaries (D65). Light colours are luma-normalised, so a
  colour or temperature change does not change luminance; the automatic strength aims every light at the same
  perceptual beam strength V′ and is cached per light colour (deterministic replay).
- Temperature: CIE Planckian locus (Kim et al. 2002 spline → XYZ → linear sRGB). P8 presets keep the P8
  three-wavelength colour (`kelvin_model='p8'`) until the slider is moved; the slider shows the equivalent CIE
  CCT. P8's labels are warmer than CIE: P8 4300 K ≈ CIE 5300 K, 5200 K ≈ 6190 K, 5600 K ≈ 6580 K, 6500 K ≈
  7430 K (Δuv .0054–.0062 off the locus).
- Custom colour: wheel hue/saturation of a display-sRGB colour at full value, linearised; no channel above 4×
  (a pure blue would otherwise need ×14 and clip). RGB/HEX set hue/saturation only.
- Saturated red/blue/purple: ≤ 2 % extra clipped pixels on the synthetic stage test (`test_creative_rays24`).

## 4. Preview vs export

| Tool | live drag | settled preview | export |
|---|---|---|---|
| Creative Rays | P8 `drag` (512 px field, auto-strength frozen) | P8 `preview` (1024 px) | P8 `final` (1600 px) — as Rays Lab |
| Lens Blur | unchanged 2.3.3 | unchanged | unchanged (F7 native core) |
| Portrait V2 | no LaMa, no matte, no stray hair | full | full, re-analysed |

## 5. Caches and invalidation

- Rays: one P8 `Engine8` per source frame object (strong reference, so ids are never reused across photos); field
  caches per light geometry/physics; composite-only changes (colour, intensity, opacity) re-run the composite.
- Portrait V2: analysis per source frame (3 most recent); per-frame contexts for lines, strands, mattes and plates.
- Switching photos never shares a slot; export uses its own engine (not kept).

## 6. Recipes and compatibility

| Field | Schema | Older reader |
|---|---|---|
| `optics.rays` | `{enabled, scene}`; scene `tonerelay.studio.rays.scene/2` (P8 `/1` read) | 2.3.3 ignores it (tool off) |
| `optics.lens.foreground/background/transition` | numbers, defaults 1/1/0 | 2.3.3 ignores them |
| `portrait.v2` | `{enabled, values, scope}` | 2.3.3 drops it on decode |

Undo/Redo, copy/paste, batch and catalog replay carry these fields through the existing edit history.
Rollback: v2.3.3 with the pre-upgrade catalog backup (tested by `tests/upgrade24_smoke.py` in CI).
