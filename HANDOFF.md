# AI Color Matching P4 handoff

Branch `research/color-matching-v3-p4` (from P3 `090df67`). Owner Claude (color matching). Read [the P4 report](research/color_match_p4/README.md), [data and licences](research/color_match_p4/DATA_AND_LICENSES.md) and [the Studio API draft](research/color_match_p4/STUDIO_API_P4.md).

- Resume: P1 setup plus `pip install pyarrow rawpy`; rebuild FiveK with `python -m research.color_match_p4.fivek` (Hugging Face mirror, AdobeMIT/Adobe licences), then `splits check DATA` must match the frozen image SHAs. `pytest research/color_match_p4/test_p4.py`.
- Holdout is spent (`benchmarks/results/color-match-p4/fivek_holdout_frozen.json`); never retune on it. New tuning needs a new dataset.
- Blind review: the page is built by `review4.py`; letters decode with `research/color_match_p4/review_key.json`.
- Product: PR #19 (`product/color-match-style-learn-2.3.3` @ `d631282`, base v2.3.3 `548f3a0`), engine only, draft. PR #16 and #17 untouched.
- Rollback: research only; PR #19 adds one module, one test and one fixture.

# AI Color Matching P3 handoff

Branch `research/color-matching-v3-p3` (from P2 `5799bd2`). Owner Claude (color matching). Read [the P3 report](research/color_match_p3/README.md) and [licences](research/color_match_p3/LICENSES_P3.md).

- Resume: P1 setup, `python -m pytest -q research/color_match_p3/test_p3.py`. p3blind and p3real are spent: never retune on them; build p4 manifests with new seeds and looks.
- WCT2 (research only): isolated venv + `wct2/convert_wct2.py` (weights_only -> safetensors) + `wct2/worker.py`; never run the upstream `transfer.py` or `utils/`.
- Product side: PR #16 (same-scene, `product/color-match-same-scene-2.3.3`) and PR #17 (content guard, `product/color-match-content-guard-2.3.3`), both on v2.3.3 `548f3a0`, drafts, not merged.
- Next: licensed real multi-reference sets that share a known preset (same photographer, same LUT); RAW-reference path using AsShotNeutral and the camera matrix as measured layers; native Mac/Windows timing.
- Rollback: research only; product untouched.

# AI Color Matching P2 handoff

Branch `research/color-matching-v3-p2` (from P1 `a6ce454`). Read [the P2 report](research/color_match_p2/README.md), [licenses and models](research/color_match_p2/LICENSES_AND_MODELS.md) and the P1 [same-scene toggle contract](research/color_match_p1/SAME_SCENE_TOGGLE_CONTRACT.md).

- Resume: P1 setup (requirements, pinned portrait/sky models), then `python -m research.color_match_p2.verify` and `python -m pytest -q research/color_match_p1/test_p1.py research/color_match_p2/test_p2.py`.
- Frozen: p2blind was evaluated once after `7562ff1`; do not retune on it. pairval/anchorval/P1 holdout are also spent.
- Decision pending from the user: whether to execute WCT2 (clovaai, MIT) in the isolated env `/home/claude/wct2env` (third-party code + pickle weights; blocked by auto mode).
- Next: licensed real multi-person / skin-tone / wig / backlight sets and real burst/costume sets; integration PRs per the README recommendations (same-photo toggle first); native Mac/Windows/GPU timing.
- Rollback: product untouched; studio/2.3.2 or v2.3.2.

# AI Color Matching P1 handoff

Branch `research/color-matching-v3-p1`. Base `ab2af906536a38172a3a4c20dcf5f4a0490472e4`. Owner Claude (color matching only). Last verified code and results checkpoint `fc9d528d40ede88b85cc327bc19823bed0ba801d`; resolve the current tip with `git ls-remote origin refs/heads/research/color-matching-v3-p1`. Read [the P1 report](research/color_match_p1/README.md) first.

- Resume: clean checkout, Python 3.12, `pip install -r research/color_match_p1/requirements.txt`, stage pinned `portrait.onnx` and `skyseg.onnx` from the v2.3.0 source package (verify against SOURCE_ASSETS.json), then `python -m research.color_match_p1.verify` and `python -m pytest -q research/color_match_p1/test_p1.py` (13 tests).
- Fixtures: `python scripts/fetch_raw_qa.py ../fixtures` needs raw.pixls.us, huggingface.co and its CDN (`us.aws.cdn.hf.co`). Rebuild `fixed.tif` with P0 `repeat --freeze` (expected SHA b763932a...).
- Do not retune same-scene thresholds on the holdout set. Its routing failures (3 false pairings, 1 miss) are recorded; validate any fix on new independent data and then freeze a new holdout.
- Round 2 done (freeze `7f5c07a`): pairing v3 noise fingerprint, additive region union + protected core, anchors NO-GO, same-scene toggle contract draft (`research/color_match_p1/SAME_SCENE_TOGGLE_CONTRACT.md`). Do not retune on pairval / anchorval / holdout: all evaluated once.
- Next: P2 cross-scene work continues on `research/color-matching-v3-p2`; licensed real burst/costume sets; native Mac/Windows timing.
- Rollback: nothing in the product changed. Use studio/2.3.2 (f05168e) or v2.3.2. No merge, packaging or release authority on this branch.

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
