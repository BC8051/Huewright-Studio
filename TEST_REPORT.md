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
