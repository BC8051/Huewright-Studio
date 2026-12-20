# 2.5 package verification unblocked (fix/2.5-package-smoke, 2026-12-20)

Owner: Claude (package smoke). Base `integration/studio-2.5` @ `f2b1f62`. Review candidate: not merged, not released, version unchanged (`2.5.0-dev.1 · Build 20490`).

## Problem

In Actions run 50586018330 (smooth-drag branch) package verification stopped in `tests/lens_blur_package_smoke.py` on every platform, so the later Creative Rays package smoke and the upgrade / rollback checks never ran on the 2.5 line.

1. **Line 68 (Apple Silicon, Windows):** the check expected the 2.4 subject model (U²-Net). On 2.5, new edits start with subject selection v2, which uses BiRefNet Lite when it is bundled and fits.
2. **Line 62 timeout (Mac Intel):** not a test problem. `ai_masks._birefnet` opened a Core ML session under the strict rule (every node on the GPU provider). Core ML supports 5254 of 6109 BiRefNet Lite nodes, so that session is always refused, but only after Core ML compiles 48 partitions:

| Runner | Core ML compile before refusal | Then CPU inference |
|---|---|---|
| Apple Silicon (hosted) | 67 s | ran |
| Mac Intel (hosted) | 205 s (exceeds the 150 s wait) | — |
| Windows DirectML | ~2 s | ran |

Because BiRefNet is now the new-edit default, every Mac user would pay this once per launch the first time they use Lens Blur.

## Change

- `tone_relay/ai_masks.py`: BiRefNet Lite skips Core ML and DirectML unless the experimental Lens Blur GPU switch (`lens_gpu.enabled()`) is on, the same switch `depth.py` uses; with the switch on, the session allows CPU nodes. CUDA is still tried with the strict rule. **Output is unchanged**: the CPU session was always the one that ran.
- `tests/lens_blur_package_smoke.py`: expects BiRefNet when bundled and fitting (else U²-Net), checks `grain == 2` and `subject_select`, and records `birefnet_ready` and `first_analysis_seconds` in the receipt.
- `tests/test_birefnet_providers25.py` (5 tests): Core ML / DirectML skipped with the switch off, CUDA still tried, switch on uses relaxed sessions, `gpu=False` never opens a GPU session. Three of the five fail on the old code.
- CI-only, same bytes as `feature/smooth-drag-2.5` (993d78b, d435ac0): audit-clean paths in `tools/hair_eval.py` and `tools/select_metrics.py`; sqlite connection closed in `tests/test_edit_features.py` (Windows).

## Evidence

Actions run **50598172252** on `3d15cb3`: all 7 jobs passed.

- Tests: Linux, Mac Apple Silicon, Mac Intel, Windows all pass.
- Package build + verification of the downloaded package passed on all three platforms, including the stages that had never run on 2.5: Lens Blur package smoke, Creative Rays + Lens Blur package smoke, and Build 20303 seed → Build 20490 upgrade → Build 20303 rollback.

Lens Blur receipt (X-T5 40 MP RAW, first activation through settled preview):

| Platform | Models | Backends | First analysis |
|---|---|---|---|
| Mac Apple Silicon | depth fp32, BiRefNet Lite | CPU, CPU | 9.46 s |
| Mac Intel | depth fp32, BiRefNet Lite | CPU, CPU | 16.7 s |
| Windows x64 | depth fp32, BiRefNet Lite | CPU, CPU | 17.8 s |

Before, Mac Intel did not finish within 150 s.

Local (Linux 2 vCPU): 52 modules, each in its own process; 50 pass. `test_engine2` (bundled subject model missing from a fresh clone) and `test_lens_native` (native core not compiled) fail identically on the untouched base `f2b1f62` and pass on the hosted runners.

## Not tested

Physical M4 and RTX 3080. Hosted runners have no usable GPU, so the CUDA path is covered only by the unit test.

## Rollback

Revert `50f0610` (code + smoke test) and/or `3d15cb3` (CI-only). No catalog, settings or export format change.
