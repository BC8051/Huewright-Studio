# 2.4.1 known issues (fix/2.4.1-known-issues) — review candidate, 2026-12-20

Owner: Claude (known issues). Base `66fde5a` (v2.4.0). Lens Blur is out of scope (another chat owns `feature/lens-blur-gpu-2.4`).

1. `git fetch origin fix/2.4.1-known-issues`; read `docs/studio/KNOWN-ISSUES-2.4.1.md` and `docs/studio/PORTRAIT-V2-PARSER-2.4.1.md`; ledger `TASK_STATUS.json` → `known_issues_241`.
2. Assets from the v2.4.0 Source.zip (SHA-256 `a5874a84…4784147`), fixtures `python scripts/fetch_raw_qa.py ../fixtures`, optional Portrait V2 research models in `TONERELAY_PORTRAIT_V2_MODELS`.
3. Tests: `PYTHONPATH=. QT_QPA_PLATFORM=offscreen TR_RAW_QA=../fixtures python -m unittest discover -s tests -p 'test_*.py'` (new: `tests/test_known_issues241.py`), `tests/qt_smoke.py`, `tests/color22_smoke.py`. Measurements: `benchmarks/known241_*.py`, raw results in `benchmarks/results/known-issues-2.4.1/`.
4. Open: owner examples for the colour-match negative and for which sliders lag; owner photos for the MediaPipe parser; physical M4 / RTX 3080. Merge only through a reviewed PR into the 2.4.1 integration line.
5. Rollback: revert the branch commits or stay on v2.4.0. No catalog/settings schema change; AI Person masks and eye/mouth effects render differently after the fix.

# ToneRelay Studio 2.4.0 · Build 20410 (release/2.4.0) — release in progress (2026-12-18)

Owner accepted 2.4 on 2026-12-18 and asked for the official release: content = 2.4.0-beta.3 (`e32687f` + docs), only the version identity changes (2.4.0, Build 20410). Lens Blur stays experimental. **Portrait V2 is opt-in in the public release** (owner decision 2026-12-18; some research models are non-commercial research/evaluation only): the tab is shown greyed (「人像 V2（研究・需同意授權）」); clicking it shows every model's terms and source (`PortraitV2Panel.request_consent`); only 「我已閱讀，同意並下載」 writes the `portrait_v2_research.on` flag in the app data folder and starts the download. 「關閉人像 V2（研究）」 or the owner shortcut Ctrl+Alt+Shift+P (Cmd+Option+Shift+P) withdraws it; `TONERELAY_PORTRAIT_V2_RESEARCH=1` also enables it. Next: replace SegFormer-B2 clothes with a clearly licensed parser (project doc `ToneRelay_Portrait_V2_公開版_模型授權與替換計畫`); the Source ZIP still contains the research code. Flow: branch `release/2.4.0` → `.github/workflows/release-24.yml` (test, build, clean-download verify on three platforms, then a DRAFT release only) → owner checks the draft → merge to `main`, tag `v2.4.0`, publish. GPU Lens Blur work goes to 2.4.1 (see project doc `ToneRelay_待辦指令_LensBlur_GPU加速`).

# Resume ToneRelay Studio 2.4.0-beta.3 · Build 20402 (integration/studio-2.4)

Current Beta: [run 50215358370](https://github.com/BC8051/ToneRelay-Studio/actions/runs/50215358370) from `e32687f` — all four test runners and the three native build → download → verify jobs passed; artifacts expire 2027-01-17. Run 50212378614 (`378f850`) lacks the HIF thumbnail fix: do not hand it out.

**Lens Blur is experimental and below Lightroom quality** (owner trial of beta.1, 2026-12-18). Keep the in-app "實驗性" notice; never describe it as Lightroom-level. The next rounds keep strengthening Lens Blur toward Lightroom; see [LENS-BLUR-STATUS.md](docs/studio/LENS-BLUR-STATUS.md).

beta.3 = beta.2 plus edge arrows (left/right/film strip, F7/F8/F6), quick look from the embedded preview while decoding, neighbour prefetch, parallel thumbnails with background fill and the on-disk thumbnail cache (`tone_relay/thumbnail_cache.py`, app data `thumbnails/`). beta.2 (`1cb6428`, run 50209234158) was an intermediate build, not delivered. beta.2 = beta.1 plus the owner's UI round: hideable folder panel (◧ / F7, drag-collapse) and adjustment panel (◨ / F8), reference/LUT block moved into 參考追色, 細部調色 rebuilt in Lightroom Develop order (`tone_relay/panel_widgets.py` Fold/SubHead/Segmented), profile/LUT picker in 基本, quieter style layer in `workspace_style.py`.

Not released. Beta ZIPs live only as GitHub Actions artifacts of `.github/workflows/beta-24.yml` (30 days). Current Beta: [run 50135173826](https://github.com/BC8051/ToneRelay-Studio/actions/runs/50135173826) from `2b6beae`, all three native targets built and verified on hosted runners (artifacts expire 2027-01-16). Do not tag, publish or merge into a `studio/*` or `main` branch without the owner.

1. `git fetch origin integration/studio-2.4` and check `TASK_STATUS.json` → `studio_24` (runs, artifacts, open items). Base is v2.3.3 `548f3a0`.
2. Environment: Python 3.12 + `requirements.txt`; `python scripts/fetch_ci_subject.py`; native cores `python scripts/build_lens_native.py --check` and `python scripts/build_rays_native.py --check` (Windows: MinGW gcc, MSVC fallback). Full local assets: extract `tone_relay/assets/*` from `ToneRelay_2.3.3_Source.zip` (SHA-256 checked against `SOURCE_ASSETS.json`) and `python scripts/stage_models.py <dir>`.
3. Tests: `PYTHONPATH=. QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -p 'test_*.py'`; `python tests/qt_smoke.py`; `python tests/color22_smoke.py`; packaged-style check from source with embedded models: `python tests/studio24_package_smoke.py fixtures/X-T5.RAF out.json`. Portrait V2 render tests need `TONERELAY_PORTRAIT_V2_MODELS` and `TR_RAW_QA`.
4. Rebuild the Beta: push a commit whose message contains `[beta-24]` (or run the workflow manually). `[test-24]` runs the four-runner tests only. Failing tests are printed as job annotations (readable without signing in).
5. Sources: Creative Rays engine provenance `tone_relay/creative_rays/core/VENDOR.md`; Portrait V2 from `research/portrait-engine-v2` @ `0e2954c` (Lab GUI not shipped); Lens/colour PRs #16–#19 merged as listed in `studio_24.integrated`.
6. Rollback: v2.3.3 ZIPs and the pre-upgrade catalog backup (`tests/upgrade24_smoke.py`). Feature switches: `TONERELAY_LENS_NATIVE=0`; Creative Rays and Portrait V2 off per photo; colour features off by default.

# Lens Blur native core candidate (product/lens-native-2.3.3)

1. Base v2.3.3 `548f3a0`. Read `docs/studio/LENS-NATIVE.md`. Build: `python scripts/build_lens_native.py --check` (MSVC is found through vswhere on Windows). Tests: `python -m unittest tests.test_lens_native`; Studio: `OMP_NUM_THREADS=1 QT_QPA_PLATFORM=offscreen python tests/lens_native_studio.py PHOTO MODELS out.json`.
2. Open: package through the release workflow (the desktop builder now compiles the core and records `BUILD_INFO.lens_native`), re-download, and accept on physical M4 and RTX 3080. Keep the PR in draft until then.
3. Rollback: `TONERELAY_LENS_NATIVE=0`, delete `tone_relay/native/lens_core*`, or return to v2.3.3.

# Same-scene color match candidate (product/color-match-same-scene-2.3.3)

Base `548f3a0` (v2.3.3). Owner Claude (AI color matching). Read [the candidate record](docs/studio/COLOR-SAME-SCENE-2.3.3-CANDIDATE.md). Stage the pinned assets from the v2.3.3 Source.zip (verify against SOURCE_ASSETS.json) and the RAW fixtures, then run the unit suite, `tests/color22_smoke.py`, `tests/qt_smoke.py` and `benchmarks/same_scene_repeat_matrix.py`. Review by draft PR into `studio/2.3.3` only; no merge, version bump, packaging or release without the owner. Rollback: toggle off, or v2.3.3.

# Content guard candidate (product/color-match-content-guard-2.3.3)

Base `548f3a0` (v2.3.3). Owner Claude (AI color matching). Read [the candidate record](docs/studio/COLOR-CONTENT-GUARD-2.3.3-CANDIDATE.md). Stage pinned `portrait.onnx` and `skyseg.onnx` from the v2.3.3 Source.zip (verify against SOURCE_ASSETS.json) and the RAW fixtures, then run the unit suite and `benchmarks/content_guard_perf.py`. Independent of the same-scene candidate (PR #16); if both are accepted, the match panel hunks need a small manual merge. Review by draft PR only. Rollback: untick the mode, or v2.3.3.

# Resume ToneRelay Studio 2.3.3 · Build 20303

1. Work from the remote HEAD of `studio/2.3.3`. Scope is the Bayer FP32 preview fix only; research lines stay on their branches.
2. `release-233.yml` runs on a push whose commit message contains `[stage-233]`; with `[draft-233]` it also creates a draft `v2.3.3` from the attested ZIPs. It refuses to touch an existing v2.3.3.
3. Publishing the draft is a separate, owner-approved step. Rollback target: v2.3.2 at `f05168e` with the pre-upgrade catalog and settings backup.
4. Local reproduction: `python scripts/fetch_raw_qa.py ../fixtures`, then `PYTHONPATH=. python benchmarks/raw22.py --revision $(git rev-parse HEAD) --raw ../fixtures/{X-T5.RAF,a7RV-lossless-large.ARW,70D-full.CR2} --report ../raw22.json --legacy --side 1320`.

# Resume ToneRelay Studio 2.3.2 · Build 20302

**Status 2026-12-16:** v2.3.2 is published (2026-12-15) from `f05168e`; see `current_release.published` in TASK_STATUS.json for asset hashes. Open items: physical M4 and RTX 3080 acceptance on the published ZIPs, and a clean re-download check. Do not change this branch for research work.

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
