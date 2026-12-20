# Lens Blur GPU 2.4.1 round — test record (2026-12-18)

- 2026-12-20 2.5 line (merged tree f2b1f62): 420 tests in two processes, 1 known error (test_engine2 CI-only fixture), 21 skipped; qt_smoke, color22_smoke pass. New: pin_models first-activation tests (3), version-independent update fixture.

- 2026-12-20 Unattended follow-up: + test_edit_features (5), test_lens_analysis_cache (4), HairWindow (3), GrainMatch (4), panel grain test; full discover 404 run, 1 known error (test_engine2 CI-only fixture), 16 skipped; qt_smoke passed.

- 2026-12-19 Lens subject selection round 3: Candidate4 tests (3), panel test_thin_interval_checkbox; lens suites 95 OK; full discover 387 run, 1 known error (test_engine2 CI-only fixture), 16 skipped; qt_smoke passed.

- 2026-12-19 Lens subject selection round 2: Candidate3 tests (3) for the unexposed engine path; lens suites 91 OK; qt_smoke passed.

- 2026-12-18 Lens subject-selection round: `tests/test_lens_falloff.py` now 11 (selection, protection), `test_lens_panel.test_subject_select_v2_checkbox`; lens suites 82 OK; qt_smoke passed. 2026-12-19: + NewEditDefault (3); lens suites 88 OK; full discover 380 run, 1 known error (test_engine2 CI-only fixture), 16 skipped; qt_smoke passed.

- 2026-12-18 Lens edge round: `tests/test_lens_falloff.py` (6) and `test_lens_panel.test_falloff_v2_checkbox` added; lens suites 42 OK; full discover 371 run, 1 error (`test_engine2` corrupt-import test, needs the CI-staged model fixture; same on d48838a), 16 skipped; qt_smoke passed. `test_backend_status_and_gpu_shelved` now ignores the colour pipeline's 調色 row (order-dependent false failure).

| Check | Result |
| --- | --- |
| Backend diagnosis (X-T5, Linux 2 vCPU) | native core: 0.052 s at 520 live, 0.648 s at 1560, 21.2 s at 40 MP; convolution 27 / 40 / 19 %. OpenCV path: 0.154 s / 3.21 s, convolution 70 / 79 %. Raw: `benchmarks/results/lens-gpu-241/` |
| `tests/test_lens_gpu.py` (llvmpipe, software) | 9 OK: kernel vs OpenCV ≤ 1e-5 relative, tiled = untiled = banded bit for bit, G1 render gate on 4 settings, cancel, device loss, OOM halving, no adapter |
| Acceptance kit self check (llvmpipe) | G1 vs CPU: 520 live max 1 code (mean 6e-5), 1560 max 1 (mean 4.3e-4), 40 MP max 1 (mean 4e-5). Timings are software rendering, not evidence |
| Lens / panel / workflow regressions | 46 OK; updates/24/depth/mask set 62 OK (2 skips need fixtures staged in CI); qt_smoke OK |
| Acceptance kit full self check (llvmpipe, `--allow-software`) | Completed end to end: G1 pass on all 4 sizes (61 MP a7R V max 1, mean 3e-5) and the 15-setting matrix (max 1 each); G3 pass (cancel, 16 MB forced banding identical over 822 bands, 50 alternating renders identical with 0 MiB RSS growth, simulated device loss → identical CPU result with reason shown); G2 not-run (software). Note: GPU mode peak RSS +32 % (40 MP) / +30 % (61 MP) on llvmpipe, where "GPU" memory is host memory; the RAM check must be read on real hardware. Raw: `benchmarks/results/lens-gpu-241/kit-selfcheck-llvmpipe.json` |
| Hosted CI run 50244292213 | success: 4 test runners (attempt 2 after a fixture download timeout on macos-15-intel) and 3 native build → re-download → verify jobs; artifacts listed in HANDOFF.md |
| Physical RTX 3080 (owner, D3D12) | G1 pass (max 1 code, all sizes and 15 settings); G3 pass; **G2 fail**: GPU/CPU p50 1.01 (520 live), 1.07 (1560), 1.13 (40 MP), 1.12 (61 MP), peak RAM +26–54 % → GPU stays off on Windows. DirectML depth fell back to CPU. Raw JSON in `benchmarks/results/lens-gpu-241/` |
| Hosted CI run 50272692512 (gpu.3) | 4 test runners pass (attempt 2 after macOS arm64 capacity); Windows and Apple Silicon build → re-download → verify pass; Mac Intel verifying at 11:35 UTC; packaged smoke imports wgpu native backend |
| Physical Apple M4 (gpu.3) | Metal works; G1 fail (2/15 settings mean .0237 > .02), G2 fail (GPU slower 1.13-1.56x), G3 pass. CPU 2.4.1 vs 2.4.0: still 2.0x, 40 MP 2.7x, 61 MP 2.5x faster, peak RAM +50-57 %. GPU option shelved by owner |
| Physical Apple M4 (gpu.1) | GPU not-run: wgpu import failed (Rubicon-ObjC missing). CPU: drag 0.035 s, still 0.306 s, 40 MP 10.3 s, 61 MP 26.7 s |
| CPU round (Linux 2 vCPU) | bit-identical everywhere; sequential 40 MP 0.81x, 61 MP 0.72x; 2 parallel tiles 0.56x / 0.53x, +21-27 % peak RSS (owner accepted, dynamic by free memory). `tests/test_lens_cpu241.py` 9 OK |
| Task A frozen validation (once) | M1-M5 pass, M6 fail on one photo -> auto_focus 2 stays opt-in. `tests/test_lens_autofocus.py` 5 OK |

# ToneRelay Studio Build 20010 test report

See the original [Engine 2.0 test report](docs/TEST_REPORT.md) for historical measurements. Build 20010 has separately executed Linux x86-64 checks.

| Check | Result |
| --- | --- |
| Archive baseline | Complete source SHA-256 matched. Two Build 20009 cumulative payloads each matched their manifests and provided 26 byte-identical Python modules. |
| Automated regressions | 15 application tests and 3 harness self-tests passed locally. Includes original edit state, FP32 CFA, 16-bit delivery, linear-light reduction, bloom, single/batch watermark and source preservation. |
| Offscreen Qt | Main window, three live languages, negative A/B, undo/redo, bloom and watermark UI. Real Canon 70D CR2 included. |
| Output quality fixture | A half-black half-white linear average produced about 0.735 encoded sRGB at 16-bit precision. Watermark alpha was verified against the same expected 50% linear result. |
| Optional LaMa FP32 | Verified the 208,044,816-byte checkpoint with SHA-256. Ran actual ONNX Runtime CPU inference with a 512×512 RGB input and binary mask. |
| Physical platforms | Pending native launch, UI stress, Metal/Core ML/ANE and CUDA/DirectML GPU tests on the user's Mac and Windows machines. |

## Synthetic restoration comparison

One 512×512 synthetic textured baseline, two masks, four ORT CPU threads. PSNR is measured within the mask, while SSIM is measured on the whole composited image. Load time and single inference timings are not a multi-run hardware benchmark.

| Weight | Thin mask PSNR / SSIM | Larger mask PSNR / SSIM | Load | Thin / large inference |
| --- | --- | --- | --- | --- |
| Bundled LaMa | 38.954 dB / 0.999776 | 38.315 dB / 0.998738 | 3.811 s | 2.726 / 3.097 s |
| FP32 LaMa | 38.958 dB / 0.999777 | 38.313 dB / 0.998737 | 2.787 s | 3.083 / 2.765 s |

These fixtures show closely comparable quality. Backlit wigs, bokeh, irregular foliage and railings still need real-photo validation. The optional weights use the current stray-hair detector. Further matting and detection changes remain open.

## Additional package and RAW verification

- Real X-T5 RAF, a7R V ARW and 70D CR2 each produced nonempty 16-bit Legacy and FP32 previews at a 1350-pixel long edge. FP32 used the X-Trans edge path for X-T5 and edge-directed Bayer for the Sony and Canon files.
- The optional FP32 model was installed through ModelStore from the hash-verified original-download copy, used by the available inference engine, deactivated, and rolled back to the installed version. Actual cold CPU load plus one 512×512 inference was 8.751 s in that run.
- Assembled full native archive structures from both hash-pinned 1.8.1 runtimes. Mac Apple Silicon resource seals and native architecture were structurally verified, including 7,024 sealed items, 65 frameworks, and 456 Mach-O files. Verified Mac cumulative ZIP entries and installer shell syntax. Ran the Windows updater's Python copy, apply and checksum steps against the real Windows 1.8.1 bundle on Linux. The original version remained 1.8.1. Native GUI launch and native installer dialogs remain open.
- GitHub's first clean checkout exposed the bundled U²-Net-P test fixture being excluded from Git. The workflow now fetches the original small pinned checkpoint and verifies its SHA-256 before running the same test. Weight contents stay outside Git.
