# RAW Bayer preview parity handoff

Branch `research/raw-bayer-preview-parity`, base `ab2af906536a38172a3a4c20dcf5f4a0490472e4`, code checkpoint `9373692f6f4cec1af08e4464faf1344023fea821`. Resolve the current tip with `git ls-remote origin refs/heads/research/raw-bayer-preview-parity`. Status and evidence: the `raw-bayer-preview-parity` entry in TASK_STATUS.json and DEVELOPMENT_PROGRESS.md.

1. Python 3.12, `pip install -r research/raw_color_v3/requirements.txt`, then `PYTHONPATH=. OMP_NUM_THREADS=1 python -m pytest -q tests/test_raw22.py` and `python -m research.raw_color_v3.verify`.
2. Synthetic probe: `python -m research.raw_color_v3.bayer_preview --report NEW.json`. For the baseline, check out `tone_relay/raw_engine.py` from `ab2af90` in a separate worktree.
3. Real gate (passed on Linux, receipts `bayer-preview-raw22-{base,new}.json`): `python scripts/fetch_raw_qa.py ../fixtures`, then `python -m benchmarks.raw22 --raw ../fixtures/X-T5.RAF ../fixtures/a7RV-lossless-large.ARW ../fixtures/70D-full.CR2 --legacy --side 1320 --revision SHA --report NEW.json` on this branch and on `ab2af90`. Pass only if Sony and Canon FP32 preview PSNR is not below Legacy, X-T5 is unchanged, `full_pixel_sha256` matches the baseline for every record and input SHA is unchanged.
4. Roll back by using `research/raw-color-engine-v3` at `ab2af90` or shipped v2.3.2. Review by PR only; no merge, packaging or release from this branch.

# RAW/Color 3.0 research handoff

On `research/raw-color-engine-v3` use [the research log](RESEARCH_PROGRESS.md) and the raw-color-v3 entry in TASK_STATUS.json. Owner Codex RAW/Color. Verify remote tip, check git status, and fetch that branch in a separate clean checkout. Recreate licensed inputs outside Git. Do not run release steps below for this research. Roll back by selecting the unchanged application on studio/2.3.1 at ba517cada2fa0a5017079428c0c4e1a8280d1192 or the shipped v2.3.0. Keep a catalog copy. No integration without separate review.

Start with `python -m research.raw_color_v3.verify` after installing [research dependencies](research/raw_color_v3/requirements.txt). This validates receipts only. Use the [experiment index](EXPERIMENTS.json) and [model register](MODEL_CANDIDATES.json) to reproduce locally. The last verified experimental code commit was 3ae76aacd697be22927edc3208890bf30ce447d9. Re-resolve the branch tip for ledger changes. Work in a fresh output folder. Never stage private photos, derivatives, model weights or the standalone LibRaw checkout.

- RAW follow-up — extend the [serial-equivalence experiment](docs/RAW_ENGINE_RESEARCH_DATABASE.md) across RAF samples, alignment and thread counts. Keep the existing Legacy and FP32 routes. The lab does not patch the application.
- Color follow-up — read [the controlled comparisons](AI_COLOR_MATCHING_RESEARCH_DATABASE.md) before fitting new models. Preserve both failures. Evaluate B on annotated edges and nonhuman scenes, and separate global grading from selective protection. Use [the precision boundary](COLOR_SCIENCE_RESEARCH_DATABASE.md) for cross-camera work.
- Review only. No merge, packaging, version change or release authority on this branch. Earlier release notes below belong to the integration owner.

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

## Product integration of the Bayer preview fix (2026-12-16)
The fix (9373692) was ported alone onto `studio/2.3.2` in `product/raw-bayer-preview-parity-2.3.2` (`93dc67b`), draft PR #15. Product-path evidence on 8 pinned CC0 RAWs, the added strip-level cancel, measured cost and open items (noise slider on the fit proxy, color-match statistics, native packaging) are in that branch's `docs/studio/RAW-BAYER-PREVIEW-2.3.3-CANDIDATE.md`. This research branch is not merged.
