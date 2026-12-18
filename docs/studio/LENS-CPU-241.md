# Lens Blur CPU · 2.4.1 round — non-convolution hotspots, pre-registered gates (2026-12-18)

Owner request (17:40): speed up the ~60 % of Lens Blur time that is not aperture convolution, on the CPU, for both platforms. Typical use is 2–3 exports at a time, sometimes large batches.

## Profile before any change (X-T5 40 MP, Amount .65, subject focus, native core, Linux 2 vCPU, cProfile)

| Hotspot | Time | Share | Note |
|---|---:|---:|---|
| `depth_refinement.edge_refiner.refine` (two `guided` filters + transition reconstruction) | 6.4 s | 26 % | 924 + 231 `cv2.blur` calls on separate float planes, NumPy temporaries |
| `_filter_layer` resampling (INTER_AREA down, INTER_LINEAR up, border copies) | 3.0 s | 12 % | |
| `_radiance` | 3.7 s | 15 % | 2.5 s is `rgb.max(axis=2)` (NumPy last-axis reduction) |
| `srgb_to_linear` + `linear_to_srgb` | 1.6 s | 6 % | elementwise on every tile |
| aperture correlation (native) | 4.5 s | 18 % | out of scope here |

## Pre-registered gates (written before any optimisation is measured)

Baseline = the CPU output of this branch before this work (`1274a67`, same as 2.4.0 for rendering), same machine, same analysis planes.

- **C1 correctness**, RGB16, per render: max |Δ| ≤ 2 codes, mean ≤ 0.02, ≥ 99.99 % within 1 code (the F7 gate). Whether a change is bit-identical is reported separately; a change that is not bit-identical must say why.
- Test set:
  - X-T5 40 MP full; a7R V 61 MP full; X-T5 at 1560 (still) and 520 (live).
  - Settings: circle / five / cat-eye .6 / bubble, boost 0 / .2 / .8, Amount .3 / .65 / .9.
  - Strokes and the MODNet alpha path: covered by the existing unit tests; MODNet weights are not staged here, so the alpha branch on real photos is "not measured" until the kit runs.
- **C2 speed** (same machine, median of runs): 40 MP and 61 MP export renders ≤ 0.77 × baseline (≥ 1.3× faster). Still preview and drag no slower than baseline. Physical M4 / Windows numbers come from the acceptance kit's CPU rows and are reported as measured, not assumed.
- **C3 memory**: peak RSS ≤ baseline + 10 % at 40 MP and 61 MP.
- Anything failing C1 is reverted, not re-tuned against the same images.
