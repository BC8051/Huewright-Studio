# Resume ToneRelay Studio 2.3.2 · Build 20302

1. Read AGENTS.md and the 2.3.2 release notes. Work from the exact remote HEAD on `studio/2.3.2` after checking a clean worktree. The published rollback target is `v2.3.0` at `0993c18d616a12d338710dd32d84f76c2177f2c9`.
2. Do not restore lighting or volumetric-ray authoring. Keep nondestructive playback for earlier photographs. Never merge or publish either private research repository or share its history, assets or tests containing private photographs. Scope public RAW Lab integration to the approved completed CPU runtime only; do not promote Metal or experimental quality modes.
3. Deploy only the three complete native platform ZIPs and the rebuildable source ZIP from the same tested SHA. Re-download each file and verify SHA-256, clean launch, RAW preview, editing/export and catalog replay. Record hosted results separately from physical Apple M4 and RTX 3080 acceptance. Leave the stable release untouched while required checks are open.

## Historical 2.3.1 handoff follows

# Resume ToneRelay Studio 2.3.1 · Build 20301

1. Run `git status --short --branch` in any existing checkout. Check the current remote SHA with `git ls-remote origin refs/heads/studio/2.3.1`, fetch `studio/2.3.1` and resume in a clean checkout. Preserve any earlier dirty worktree separately. The initial handoff was `922d801d3fced511f54c07efe3ae839bff557bb7`.
2. Read [AGENTS.md](AGENTS.md), the [2.3.1 engineering record](docs/studio/DEVELOPMENT-2.3.1.md), [release notes](docs/studio/RELEASE-2.3.1.md) and [task status](TASK_STATUS.json). Reproduce licensing, lighting and LaMa checks with the fixture and benchmark commands linked in the engineering record.
3. Use Python 3.12 and `requirements.txt`. Run `scripts/fetch_ci_subject.py`, `harness/tools/verify.py`, `tests/qt_smoke.py` and `tests/color22_smoke.py` with `PYTHONPATH=.` and the offscreen Qt platform for source checks. Use `scripts/fetch_raw_qa.py` and `scripts/stage_models.py` for the pinned fixtures and offline model pack. The runtime seeds and source assets are pinned in `scripts/runtime-lock.json` and `SOURCE_ASSETS.json`.
4. Review the current candidate and CI results in [issue #12](https://github.com/BC8051/ToneRelay-Studio/issues/12). The source commit for a candidate comes from the 2.3.1 packaging run. The `evidence/2.3.1` branch records the downloaded ZIP hashes, tested source, and hosted runner results when they are ready.
5. Complete final-archive hardware acceptance on Apple M4 and RTX 3080. Record the SHA-256 of the ZIP with the bundled validation launcher and check signing and notarization state. Preserve draft status while required checks remain open. Release exactly the three complete platform ZIPs and the one rebuildable source ZIP.

## Recover the shipped 2.3 candidate

For downgrade, reopen `v2.3.0-rc.1` with a copy of the original Build 20300 catalog and settings. Its tag points to `3207ad4fba3358561beeba64c0365b20d090f32f`. [Release artifacts](https://github.com/BC8051/ToneRelay-Studio/releases/tag/v2.3.0-rc.1) · [Build records](https://github.com/BC8051/ToneRelay-Studio/actions/runs/48997444432) · [File hashes](https://github.com/BC8051/ToneRelay-Studio/releases/download/v2.3.0-rc.1/SHA256SUMS.txt) · [2.3 task ledger](https://github.com/BC8051/ToneRelay-Studio/blob/studio/2.3/TASK_STATUS.json)

## Isolated Lens Blur work

Resume only on `feature/231-lens-blur` from a clean fetch. Owner is Codex Lens Blur. Check [scoped handoff](docs/studio/LENS-BLUR-HANDOFF.md) and [evidence](docs/studio/LENS-BLUR-TEST-REPORT.md) before edits. Base is `efdd39fc59dd14e0837b0224196430b6296f400e`. Compare the integration tip and preserve concurrent ledger entries. Use the same Python 3.12 locks, work on a catalog copy and keep model weights outside Git. Review by PR only. Leave release packaging, tags and version decisions to the integration owner.

For this isolated review use [Draft PR #13](https://github.com/BC8051/ToneRelay-Studio/pull/13). Start with [native workflow, installation, review and rollback](docs/studio/LENS-BLUR.md). Application source 8ca614ad1f96cf76a9df3213f77ab8347ffa833b passed the [four-platform matrix](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49057247969). Check the scoped evidence for X-T5 repeatability, fine hair and pending device, Lightroom and physical GPU review. Do not infer release inclusion from this branch.

## Isolated Lens Blur 2 research

Use research/lens-blur-engine-v2 from f05168e8 (v2.3.2). See research/lens_blur/
and the lens-blur-v2 entry of TASK_STATUS.json. Keep the Studio catalog closed.
GitHub connector writes must use the expected SHA and compare the complete tree.
Rollback by leaving the research checkout. No release, settings or decoder migration.
Run python -m research.lens_blur.baseline and python -m research.lens_blur.compare ../lb-run
in the locked Studio environment. Add --models ../models for registered FP32.
Output folders must be new. No inference is approximated if assets are missing.

- f6465c8a9cbdc17b423bfbaa370372ed74bcd7a8 · LB1 source review · Codex, research/lens-blur-engine-v2.  Ground truth captures in r1-oracle.json. Code and license register available. No new model rights assumed. Hosted 49579702996 passed 14 R1 tests + 9 analytical charts. Verified five existing model records. Next — Implement independent depth, opacity, continuous radius and layer reference.

- 77bf2f928751887449aa844d3f05bbfe8e746d33 · LB2 geometric prototype · Codex, research/lens-blur-engine-v2.  Reflected crop borders biased an affine alignment (max 0.002136). Dropping incomplete pairs reduced it to 1.19e-7. No device hardware or new weight tested. 4 NumPy geometry tests passed on Linux Python 3.12.16 after one initial failure. Next — Recover two radiances from measured alpha, without flattening depth.

- 1fb8b5b5b50f91b3d425f37fdde04879b8113e44 · LB3 opacity and radiance · Codex, research/lens-blur-engine-v2.  The original random test inadvertently provided extra pure anchors. Constrained mixed samples to 0.02–0.98 while testing pure anchors separately. No claim on inferred opacity. 8 local NumPy tests passed including signed HDR reconstruction, finite support, wig, glass and backlight. Next — Continuous signed thin lens radius and matched virtual control.

- accf7af5969d66d076a53d4a07faddf21eb6b070 · LB4 optical model · Codex, research/lens-blur-engine-v2.  LB2 hosted 49580366423 passed. Matched-radius comparisons keep the optional shoulder and existing-blur budget off. Physical scale requires measured geometry. 12 local tests passed, including independent 50 mm thin lens values, sign, symmetry and aperture energy. Next — Test layered integration and quantify missing background errors.

- d36967943aee7d42070d5a40fb41a5ccd2fa08aa · LB5 layered CPU candidate · Codex, research/lens-blur-engine-v2.  Initial halo regression traced to unsupported hair radiance and contaminated far depth. Prefer pure background, variance-weighted reconstruction and exact opaque assignment. Runs 49580537777 and 49580679550 passed earlier stages. 18 local tests passed after fixing 1.49e-8 hidden-color rounding in oracle. Next — Check identical RGB16 pairs and report any regressions and performance gaps.

- edeea64c9bd4a1b737f853e686b380fc6f6802c3 · LB5 artifact path correction · Codex, research/lens-blur-engine-v2.  Run 49581340022 produced 18 paired rows and then failed at upload because the glob contained a parent path. Use runner.temp. Night silhouette spill regressed slightly. Hosted 14 original and 18 new tests passed before artifact error. No complete job pass claimed. Next — Repeat upload and include panel and workflow tests.

- ddaf2d7fafd4ba3200ff1ad9cf63a143685d0834 · LB5 analytic disk control · Codex, research/lens-blur-engine-v2.  Generated-only artifact 16898839864 CRC and SHA verified (55 members). Extended tests missing libEGL.so.1 on run 49581656474. Restore signed Ubuntu Qt system dependencies from existing Lens workflow. Fixed contaminated impulse ROI in bench. 21 local tests passed including exact disk-area, seam and two-layer reduction. Standalone 40 and 61 MP FP32 and 100 tiny frames ran. Next — Measure both paths on the same Linux runner. Constant-depth figures cannot establish general throughput.

- 6992ec9c374d0f36195fe09db51c02249d36f23e · LB0–LB5 · isolated AI cross-check and proxy receipts · Codex, research/lens-blur-engine-v2.  Verified 6992ec9 on hosted Linux. After initial review denial the user authorized the locked PyPI packages and SHA-verified registry models for isolated tests. Five models ran locally, no networks in replay and no model or photo bytes published. Both AI slopes regress despite known-alpha gains. Detailed data in cross.json, ablation.jsonl, photos.json and LENS_BLUR_BENCHMARKS.json. 194 unittest cases passed, R1 Qt two-image smoke, 54 synthetic renders, 36 complementary ablations and 11 JPEG/RAW proxy records with verified TIFF readback. No Adobe or hardware acceptance. Next — Separate focal mapping and layer failure. Keep Studio unchanged.

- 85c74190ab60d63cee49f9af91094de301232cf4 · LB3/LB5 · distinguish visible props from portrait transparency · Codex, research/lens-blur-engine-v2.  Hosted 49583711969 passed on 85c7419. A near-zero portrait prior replaced the wand depth with the wall. Separate, opt-in measured support reduces the fixed staff crop input MAE in 16-bit values from 2905.74 to 104.65, R1 remains better. Antler still open. An initial regression disturbed pixels outside the probe when constant planes changed sampling mode. Corrected with grouped replay outside support. 195 local unit tests, 22 optical core tests included. 54 chart outputs and metrics repeat exactly excluding timings. Six deterministic portrait comparisons. Source audit passes. Next — Check the hosted pure NumPy optics core on ARM/Intel macOS and Windows. Review remaining slope and antler errors before integration.

- c5baf9a2542c5024073af5c45dc6accbb10d77a2 · LB2–LB5 · same-pixel focus and bounded opaque attachment ablation · Codex, research/lens-blur-engine-v2.  c5baf9a passed hosted Linux, Windows AMD64 and macOS Intel CPU tests. ARM macOS 15 queued at review, use macOS 26 for next ARM optics run. Click matching and 3x sampling do not remove the AI slope regression. A connected trimap variant transfers to a larger wig proxy. Rejected unbounded reconstruction changed 988 samples beyond 24 pixels. The bounded intervention preserves both control crops at both scales. 199 unit cases passed locally. 24 focus renders, 18 boundary records, two additional proxy sizes, six plus two attachment comparisons per mode. Source audit passed. Next — Document scope, conditional performance, Lightroom inputs, open hold-outs and no-release gates.
