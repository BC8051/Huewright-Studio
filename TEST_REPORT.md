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

## Independent Lens Blur 2 research verification

The separate [research test report](research/lens_blur/TEST_REPORT.md) and [quality decision](research/lens_blur/LENS_BLUR_QUALITY_REPORT.md) apply only to the research branch. The Studio release and original renderer are unchanged. Hosted CPU success does not qualify a native application or GPU backend for release.
