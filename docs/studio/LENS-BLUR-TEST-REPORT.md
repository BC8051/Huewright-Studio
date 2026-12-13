# Lens Blur evidence

Linux x86-64, Python 3.12.16, AMD EPYC 9V74 virtual CPU. Installed repository requirements. Ran `PYTHONPATH=. python scripts/fetch_ci_subject.py`, `python scripts/fetch_raw_qa.py ../fixtures` and ModelStore.install with registered Depth Anything V2 Small FP32. Download digests verified. No Lightroom installation, native hardware or GPU evidence here. Use only pinned fixtures outside Git.

## Standalone engine

`python -m unittest discover -s tests -p test_lens_blur.py` ran 11 tests, all passed. Synthetic RGB16 and depth tests cover impulse response, clipping direction, highlight gating, front and rear occlusion, focus modes, depth direction, interpolation, cancellation, presets, visualization, correction replay, flat fields and tiled output. No model required. Large-frame performance and subjective image comparisons are separate checks.

## Local analysis and persistence

`python -m unittest discover -s tests -p 'test_lens*.py'` passed 16 tests. The five new cases include simulated missing model and inference retry, live and settled cache reuse, changed source, cancellation, explicit GDepth XMP orientation, edit serialization and an exact TIFF comparison with injected maps. Separately ran the verified FP32 and U²-Net-P models on the pinned backlit portrait (CPU, 350×518 depth, 320×320 probability). Q4, MODNet and BiRefNet Lite also passed registry installation checks. The window and cathedral URLs from lighting231 returned HTTP 401, excluded. Forest and portrait hashes matched.

## Qt workspace

Linux offscreen `python -m unittest discover -s tests -p test_lens_panel.py` passed three tests. Real MainWindow, simulated maps, two temporary photos, translated controls, range drag and numeric input, area and brush gestures, visual mode exit, history, reset and sync. The existing five tests in test_light_gizmo23.py passed. The clean checkout lacks the packaged icon, producing Qt null pixmap diagnostics. Native display acceptance is still required.

## Initial CPU receipts

At source 0c1ff52 use `PYTHONPATH=. python benchmarks/lens_blur.py PHOTO MODELS OUT`. For RAW add `--raw`. For five full aperture TIFFs on a photo add `--proofs`. Set OMP_NUM_THREADS=4 and OPENBLAS_NUM_THREADS=2. ModelStore root MODELS contains pinned FP32. The bundled U²-Net-P comes from scripts/fetch_ci_subject.py. Inputs are [CC0 RAW pins](../../scripts/fetch_raw_qa.py) and the [lighting benchmark](../../benchmarks/lighting231.py) backlit portrait under the [Unsplash license](https://unsplash.com/license). Keep photos outside the repository. [Raw receipts](../../benchmarks/results/lens-blur/) include digests, configuration and timing samples.

| Source | Output | Wall time incl. RAW decode and TIFF write | Process peak RSS |
| --- | --- | ---: | ---: |
| Canon EOS 70D | 5496 × 3670 | 50.55 s | 925 MiB |
| Fujifilm X-T5 | 7752 × 5178 | 114.62 s | 1171 MiB |
| Sony a7R V | 9566 × 6374 | 155.36 s | 1451 MiB |

Each was one separate CPU run. Reopened non-constant RGB16 TIFF and verified source hash before/after. RSS includes readback. No RAW quality claim. Some concurrent Qt test activity occurred on the shared Linux VM. On the 960 × 640 portrait, CPU cold analysis was 1539 ms. Over five parameter edits median/p95 were 84.7/94.15 ms live and 1048/1213 ms settled. The original already has optical bokeh. Inspection revealed loss of some fine backlit hair and a nearer shoulder outside the automatic range. Primary subject faces stayed sharp in the inspected preview. Adobe output unavailable.

At the GUI checkpoint b0eabc1 the Linux harness passed 157 tests, zero skips. The harness's separate Qt stage was skipped without --raw. Ran tests/qt_smoke.py --raw ../fixtures/X-T5.RAF and tests/color22_smoke.py separately, both passed. Three lens panel tests passed at each of QT_SCALE_FACTOR=1, 1.5 and 2. Source audit passed. [Draft PR #13](https://github.com/BC8051/ToneRelay-Studio/pull/13) targets studio/2.3.1.

## Edge and footprint revision

21 Lens tests passed. The optional portrait path estimates two local emitter radiances, conserves their sum in linear light and filters their opacity before compositing. A synthetic partial strand with gaps remains visible across a tile seam. Connected subject depth and separate bystander checks pass. With the pinned backlit portrait, FP32 and U²-Net-P plus MODNet, the automatic interval changed from 0.589–0.833 to 0.581–1.000, including the near shoulder. This does not establish general hair or transparency accuracy.

A separate 1567 × 416 seeded step-depth comparison of a single frame versus 389 px tiles gave a maximum RGB16 difference of 0 for Cat Eye 0 and .8. The revised design restricts per-layer work to contributing footprints and analyzes the same 1560 px proxy grid on export. Rendering remains full resolution.

The release v2.3.0-rc.1 source ZIP matched SHA-256 136f46216de1e9da5d8a8dd3f8edd42e4db372f8b86291e82a17964a73ab90e1. Used only its image and ONNX assets verified against SOURCE_ASSETS.json, plus registry-verified optional models. With offscreen Qt, tests/removal23_smoke.py --people ../fixtures/000000000872.jpg --modnet ../models/portrait_alpha/modnet-fp32-fa2fa546 --recovery passed. Two-person detection, mask exterior invariance, MODNet, Compact and FP32 LaMa intentional failures, retry, cancel, undo/redo, catalog reopen and TIFF were exercised.

## Seven photographs and RAW rerun

Run `PYTHONPATH=. python benchmarks/lens_blur_photos.py ../fixtures ../visual ../models` with FP32 depth, U²-Net-P and MODNet installed. See [machine-readable parameters, license links, credits and digests](../../benchmarks/results/lens-blur/revised/photos.json). Network access is for acquiring fixtures only. Once cached, the test reads local files. The reviewed TIFFs are RGB16 conversions of JPEG inputs at up to 1200 px on the long side. Conversion does not add precision. All seven input and output TIFF arrays matched recorded RGB hashes on readback. The five night outputs have distinct hashes and visibly different highlight contours.

| Scene | Observed at the review resolution |
| --- | --- |
| Pink hair | Face and ornaments preserved. Background shadow softens. Shoulder transparency needs further review. |
| White wig, crowd | Rear people separate, but the antler tips soften against the bright roof. |
| White wig, studio | Face, hand and main locks retained. Some wisps merge with the wall. |
| Sunglasses | In-focus rims and specular reflection retained. Does not test optical transmission through clear lenses. |
| Night | Same windows become discs, rim-weighted discs, pentagons, rings or vertical ovals. |
| Forest | Selected rear plane stays sharp. Near tree trunks spread over the distant foliage. |
| Backlit portrait | Shoulder improved. Several thin flyaways visibly disappear against dark foliage. |

The revised renderer was tested again on all three full-size RAW files. See [revised receipts](../../benchmarks/results/lens-blur/revised/). Canon 25.30 s / 861 MiB, Fujifilm 70.35 s / 1121 MiB, Sony 198.11 s / 1456 MiB. The Sony run overlapped with other experiments. Do not infer a speedup from these single runs. Source SHA-256 unchanged. CPU analysis on the same 960 × 640 portrait took 2858 ms / 737 MiB with Q4 + U²-Net-P, 2825 ms / 934 MiB with FP32 + U²-Net-P + MODNet and 14806 ms / 2162 MiB with FP32 + BiRefNet Lite. Memory is peak process RSS including render. These are unpaired trials, not a model ranking. No Adobe comparison performed.

[CI 49056303417](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49056303417) at a7fe8d8 passed all four hosted jobs on Linux, macOS 15, macOS 15 Intel and Windows 2022. Offscreen tests do not certify a physical display or GPU.

## Offline integrated editor

Linux, local FP32 depth, U²-Net-P and MODNet. Ran `PYTHONPATH=. QT_QPA_PLATFORM=offscreen python tests/lens_blur_smoke.py ../fixtures ../models` on the portrait and forest. The native window reused the same maps across amount, aperture and brush changes. Undo/redo and closing/reopening the actual SQLite catalog reproduced the edited preview exactly. Copy/paste and Previous retained style without transferring strokes. The batch invoked analysis separately for both sources. Each RGB16 TIFF matched its 960 px long-edge settled preview byte-for-byte. Both JPEG hashes were unchanged. This comparison is at matched input and preview dimensions.

## Strand support

A diagnostic crop showed MODNet resolving individual backlit strands that were absent in the relative depth estimate. Cached depth from a nearby eroded, opaque portrait core can now support partial emitters beyond the local filter radius. Distant alpha specks cannot borrow that plane. The new test covers a strand, gap, distant speck and tile parity. 22 Lens tests passed. [Second seven-photo run](../../benchmarks/results/lens-blur/strand-photos.json) passed all input and output digest checks. At 100% several long illuminated strands on the left are now distinct. Very fine ends still soften. The white costume antler is absent in most of the portrait alpha and remains partially blurred. Manual refinement is appropriate here.

## Manual replay, cancellation and alignment

Replayed eight hand-traced Focus strokes with Auto Mask on the white wig crop via `PYTHONPATH=. python benchmarks/lens_blur_refine.py ../proof ../models` after running the default photo suite into ../proof. [Paths, settings and digest](../../benchmarks/results/lens-blur/white-manual.json). Several tips sharpened. Part of the background post still coincides with the left antler, so this is not a fully automatic pass.

26 Lens tests passed on Linux including Qt cancel, cancellation at the render and publication boundaries with no staged files left behind, lighting inputs before defocus, and rejection of stale live maps across sources and model switches. Re-ran the real offline Qt smoke. Both edited TIFFs again matched settled previews exactly. The three-entry preview analysis cache holds weak source references. A switch to another source never reuses the previous frame's planes. Model center changes rebuild the renderer.

Single rendered Lens exports now expose a cancel button. Cancellation is cooperative between model and render stages and tiles. Already published separate RAW groups are kept. Existing batch stop semantics finish current photos before stopping.

## Application source 8ca614ad1f96cf76a9df3213f77ab8347ffa833b

[Actions 49057247969](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49057247969) passed all four jobs on ubuntu-24.04, macos-15, macos-15-intel and windows-2022. The two superseded runs at ee9d09d and 19f0dab were canceled by branch concurrency. They are not counted. Hosted tests run offscreen with the CI subject fixture. Local Linux x86-64 with pinned assets separately passed the source audit, compile check, three harness self-tests and 164 discovered unittests with zero skipped, including 26 Lens tests. The X-T5 RAW Qt smoke and color22 smoke passed. Four panel tests each passed at QT_SCALE_FACTOR=1.5 and 2 in addition to the default.

The [combined local regression](../../tests/lens_blur_combined.py) ran with the real recognized face and body pose from the pink costume sample at 901 × 1200. Skin corrections, body and shoulder adjustment, manual warp, depth relight, light shafts, subject-scoped Black Mist, Bloom and Lens Blur rendered together. Preview maps changed after geometry edits. TIFF and PNG decoded exactly to settled RGB16 with digest 1d330f7e8ad9cf69772c8e2705d3a86e9a4b6ced3201cb1a38ed463843ffa777. JPEG and WebP decoded to the expected size. Linear DNG passed raw_page inspection and PSD passed a signature check only. Source digest unchanged.

[Final CPU receipts](../../benchmarks/results/lens-blur/8ca614a/) use the same hardware, models and full-size commands above. A 960 × 640 portrait with optional MODNet took 2516 ms to analyze. With five parameter edits, live median/p95 were 93.47/126.18 ms, settled 1013.11/1118.77 ms. Cold analysis and the first independent preview call were timed separately. Peak RSS was 939 MiB. The RAW runs below use FP32 and U²-Net-P, no MODNet, Cat Eye off, Blur Amount 50% and Boost 35%. These measurements exclude physical GPU acceleration. The Sony run overlapped other local tests.

| Source | RGB16 output | Elapsed | Peak process RSS | Source digest |
| --- | --- | ---: | ---: | --- |
| EOS 70D | 5496 × 3670 | 27.01 s | 861 MiB | unchanged |
| X-T5 | 7752 × 5178 | 71.35 s | 1144 MiB | unchanged |
| a7R V | 9566 × 6374 | 197.54 s | 1445 MiB | unchanged |

The Canon and Sony TIFF pixel arrays matched the previous revised run exactly. Fujifilm differed in 993,058 channel values, with 518 above 255 codes of difference, maximum 5589 and mean absolute difference 0.01372 of 65535. Source hash and settings are identical. Do not claim bit-exact RAW determinism.

## Fujifilm repeatability follow-up

A second X-T5 export on the same application source took 85.28 s / 1129 MiB under concurrent load. Its output digest differed again, with the same original digest. The [repeatability diagnostic](../../tests/lens_blur_repeat.py) recorded two independent full-size legacy decodes, then two fresh analyses and renders of one frozen 1560 px RGB buffer per process. Run with the existing pinned environment and OPENBLAS_NUM_THREADS=2.

```sh
OMP_NUM_THREADS=4 PYTHONPATH=. python tests/lens_blur_repeat.py ../fixtures/X-T5.RAF ../models
OMP_NUM_THREADS=1 PYTHONPATH=. python tests/lens_blur_repeat.py ../fixtures/X-T5.RAF ../models
```

| OpenMP configuration | Decoded RGB, depth and subject hashes | Frozen RGB, inference and rendered hashes | Relative focus |
| --- | --- | --- | --- |
| [4 threads](../../benchmarks/results/lens-blur/8ca614a/omp-4.json) | different between decodes | identical within the pair | 0.68265625–1.0 |
| [1 thread](../../benchmarks/results/lens-blur/8ca614a/omp-1.json) | identical within the pair | identical within the pair | 0.68265625–1.0 |

Variation is observable in load_photo before Lens Blur runs. The single-thread result is a diagnostic observation on one fixture. It does not establish the underlying cause or guarantee all RAW decodes are deterministic. Preserve the existing engine and thread settings. For comparisons, decode once to a fixed TIFF and retain its hash. The RAW owner should evaluate repeatability separately.

Full application acceptance remains open. See the [workflow and rollback guide](LENS-BLUR.md) for explicit limitations. No Lightroom result, physical M4/RTX evidence, new model approval, installed package or version change is implied.
