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

## Results (Linux 2 vCPU, X-T5 / a7R V public fixtures, `benchmarks/lens_cpu_opt.py`; raw JSON in `benchmarks/results/lens-gpu-241/cpu-*.json`)

| Render | 2.4.0 baseline | Identical-value rewrites, 1 tile at a time | + 2 tiles in parallel |
|---|---:|---:|---:|
| Drag 520 (p50) | 0.044 s | 0.037 s (0.83×) | 0.035 s (0.79×) |
| Still 1560 | 0.728 s | 0.608 s (0.84×) | 0.481 s (0.66×) |
| X-T5 40 MP | 22.59 s | 18.22 s (0.81×) | 12.74 s (0.56×) |
| a7R V 61 MP | 69.41 s | 50.02 s (0.72×) | 36.79 s (0.53×) |
| Peak RSS 40 / 61 MP | 1,070 / 1,476 MiB | 1,053 / 1,458 MiB | 1,360 / 1,791 MiB |

- C1 (pixels): **bit-identical** in every render and all 15 matrix settings, in both columns.
- Rewrites:
  - `_radiance` peak via `np.maximum`: 26 → 1 ms per tile.
  - uint16 → linear through a 65,536-entry table: same float32 values.
  - Shared guide mean and variance across both guided filters.
- Rejected: one multi-channel `cv2.blur` for all planes was 2× slower (OpenCV's > 4-channel path plus the stacking copy).
- Sequential: C2 fails at 40 MP (0.81 > 0.77); C3 passes.
- Parallel tiles: C2 passes; **C3 fails** (+27 % / +21 % peak RSS).
- **Owner decision (18:0x, after seeing the numbers): parallel tiles on by default, sized dynamically by available memory.** Each extra tile is allowed only if it fits in half of the free physical memory (224 B per padded tile pixel), capped at 4 and at one per two logical CPUs. If free memory is unknown, tiles run one at a time. A tile that hits MemoryError or OpenCV's allocation error is rendered again alone after the others finish. Menu switch: 運算 › 鏡頭模糊平行處理（依可用記憶體自動調整）. 後端狀態 shows the last tile count and the free memory. This is an owner-accepted deviation from the pre-registered C3, recorded here, not a changed gate.
- M4 / Windows timings come from the acceptance kit's CPU rows in build 2.4.1-gpu.3, compared with the same machines' 2.4.0 CPU rows from build gpu.1.
