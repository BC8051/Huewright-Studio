# Evidence register | initial snapshot

Source: ToneRelay 2.0.0-beta.1 TEST_REPORT.md, dated 2026-12-11, as reported (not rerun here). Do not confuse that source build with the later Build 20009 packages.

| Reported item | Baseline or observation | Status |
|---|---|---|
| Environment | Linux x86-64, Qt offscreen; rawpy 0.28.0 / LibRaw 0.22.2; ONNX Runtime 1.23.2; also rawpy 0.25.1 / LibRaw 0.21.4 | Historical report |
| RAW coverage | 9 real samples opened, including X-T5 RAF, Canon 70D CR2 and Sony a7R V ARW variants | Historical report |
| FP32 preview | 1320 px X-T5 1.655 s, 70D 0.797 s, a7R V 1.071 s | Historical single-run Linux results |
| FP32 full-size | X-T5 12.184 s, 70D 6.452 s, a7R V 18.485 s | Historical single-run Linux results |
| X-T5 reference appearance | FP32 median Delta E00 3.69 / SSIM 0.825 versus RawTherapee reference; LibRaw reference 3.06 / 0.949 | Appearance difference, not calibrated accuracy |
| Export | 16-bit TIFF exact readback on 3 images; linear DNG max channel difference 6/65535 | Historical report |
| Tests | 11 automatic regressions; offscreen open, film A/B, apply, undo/redo, reset, engine switch, close | Historical report |
| AI | FFDNet synthetic denoising and LaMa synthetic inpainting metrics; model center resume/checksum/fallback | Historical report; no broad real-photo or commercial comparison |
| GPU / native | Native Mac/Windows startup, Metal/Core ML/ANE, CUDA/DirectML and RTX 3080 acceleration not verified in that report | OPEN |
| Crash patches | Later Build 20009 Mac and Windows cumulative patches reported; native crash reproduction and verified fix outstanding | OPEN |
| Large files | Small patches reported uploaded to Drive; ~478.23 MB full Windows package failed upload; round-trip hash not verified | OPEN |

The full current source tree and exact commit are not included in this starter kit. Determine whether the later patches correspond to the source before establishing a new tag. Avoid treating a historical report as validation of a newer build.

When the baseline is acquired, replace the missing entries with actual source commit, exact dependency lock, release asset SHA-256, OS/arch, authorized fixtures manifest, test commands and reports. Keep previous evidence as dated history.
