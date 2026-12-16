# ToneRelay Studio development progress

The project uses isolated, remote feature branches and an integration branch. Each feature checkpoint records its GitHub commit in [TASK_STATUS.json](TASK_STATUS.json). See the [handoff](HANDOFF.md) to recover after interruption.

## AI Color Matching 3.0 · P4 (research, 2026-12-17)

- Branch `research/color-matching-v3-p4` from P3 `090df67`. FiveK manifest frozen (`b833c28`), candidates and Go rule frozen (`598269c`) before a single holdout score. Report: [research/color_match_p4/README.md](research/color_match_p4/README.md).
- Holdout (153 photos x 3 retouchers): Scene 2.2 is worse than no edit (11.63 -> 10.94 vs 10.60); P4 unpaired 9.92 (k3) and P4 paired 9.80 (k20) beat it with CIs below 0. Both pass the frozen objective gate; RAW-aware P4 only ties, stays research.
- Product candidate: PR #19 (engine only, draft). Blind review pending; paired-mode tail risk and 61 MP memory open.

## AI Color Matching 3.0 · P3 (research, 2026-12-17)

- Branch `research/color-matching-v3-p3` from P2 `5799bd2`. New manifests frozen first (`a6ecc98`), blind config frozen on p3dev evidence (`e2b2bd8`), p3blind and a real-photo set evaluated once. Report: [research/color_match_p3/README.md](research/color_match_p3/README.md).
- Multi-reference Scene 2.2 improves measurably with more references (p3blind 6.07 -> 5.69 dE00, none 6.80), but no method identifies the look (<= 0.07 of 21). Tone curves are not identifiable from 1-5 cross-scene references (SNR 0.23). P3 colour consensus, E1 and WCT2 are not recommended.
- Product candidates from this round: same-scene match (PR #16) and content guard (PR #17).

## 2.3.1 Build 20301

The remote head at handoff was `922d801d3fced511f54c07efe3ae839bff557bb7`. Development resumed from a clean checkout on `studio/2.3.1`. The earlier worktree still contains the modified engineering note, hardware validator, package smoke test and local model link. Its lighting feature worktree contains the original untracked benchmark and note. The new checkout carries reviewed versions of the benchmark, validation and package test changes. The model path is recreated with digest-verified assets.

| Verification | Remote checkpoint | Result |
| --- | --- | --- |
| Procedural shafts | [10294ed](https://github.com/BC8051/ToneRelay-Studio/commit/10294ed5a7bbff899e8a95b8b92b7aaf37d48415) | 29 lighting tests, including Qt canvas edits and 16-bit TIFF |
| LaMa failure and retry | [a74e774](https://github.com/BC8051/ToneRelay-Studio/commit/a74e7743aa1a653a9486182c1bd6c6d79eb6c8ba) | Both failures reproduced in Build 20300. 22 scoped tests and the pinned Compact and FP32 Qt repair tests passed. |
| Basic canvas lights | [f9b9fad](https://github.com/BC8051/ToneRelay-Studio/commit/f9b9fad89a05a7e8306b09d9de32003e6a8ea25b) | 30 integrated lighting tests passed. Model-free light drag and TIFF, optional depth and prior settings were exercised. |
| Update and profile replay | `studio/2.3.1` | The update-policy, release and validation suites passed. Build 20300 saved the profile, Build 20301 replayed it, and Build 20300 reopened the backup. Prior light output, film favorites, ratings, tags, model selection and the update channel were retained. |

See the [engineering record](docs/studio/DEVELOPMENT-2.3.1.md) and [candidate tracker](https://github.com/BC8051/ToneRelay-Studio/issues/12) for final-archive evidence. Physical GPU acceptance and signing status belong to the candidate's test index. The Build 20300 archive and profile backup provide rollback.

Linux integration passed 138 source tests with zero skips, the offscreen RAW editor run, the color-matching smoke, the packaging smoke executed from source with the locked weights, and Build 20300 profile upgrade and rollback. The original 2.3 GitHub assets matched the three pinned migration inputs. Native launcher and exact GitHub ZIP verification are run separately at the candidate commit.

## 2.3.0 Build 20300

The verified starting point is [2.2.0 RC 1](https://github.com/BC8051/ToneRelay-Studio/releases/tag/v2.2.0-rc.1) at `b4abf23158211f372497d688ac3bdf03abd508ff`. The 2.3 integration branch is [studio/2.3](https://github.com/BC8051/ToneRelay-Studio/tree/studio/2.3). The repository is public. Existing release tags remain the rollback points.

| Track | Owner | Remote branch | Validation planned |
| --- | --- | --- | --- |
| Editor and integration | root | `studio/2.3` | Keyboard navigation, trilingual UI, edit state and native package integration |
| Canvas light handles | gizmo | `feature/23-gizmo` | Qt pointer input, coordinate mapping and undo/redo |
| Volumetric lighting | shafts | `feature/23-shafts` | Real photo render and export differences |
| Removal workspace | removal | `feature/23-removal` | Confirmation, painted regions, candidate protection and 16-bit compositing |
| Local people inference | people | `feature/23-people` | Actual model inference, multi-instance masks and annotated examples |
| Update notifications | updates | `feature/23-updates` | Version channels, deferred checks, offline and rate limiting |
| Verification and packaging | release | `feature/23-release` | Public-source audit, ZIP re-extraction, platform receipt and manifest verification |

The v2.2 base was cloned from GitHub and its release commit matched. SHA-256-pinned X-T5, a7R V, 70D and two HEIF fixtures were staged. The Linux test environment was installed from `requirements.txt`. The 2.3 source and feature checkpoints were preserved on GitHub before packaging.

## Verified feature checkpoints

| Task | GitHub checkpoint | Scope of validation |
| --- | --- | --- |
| light-handles | [35dddcda00](https://github.com/BC8051/ToneRelay-Studio/commit/35dddcda006484bd58b4c2459bd09da2b033389f) | 4 Qt tests × scale 1, 1.5 and 2; EXIF, pan, 100%, history and exact TIFF |
| light-shafts | [5caac024b9](https://github.com/BC8051/ToneRelay-Studio/commit/5caac024b93975da8427ef41cd28d1972487f9c8) | 18 lighting tests and five real-image TIFF comparisons |
| removal-studio | [da8fdd95a9](https://github.com/BC8051/ToneRelay-Studio/commit/da8fdd95a912e347998441976d9d1a0969ab6280) | 7 tests, real two-person confirmation and MODNet Qt; full 40/61 MP masked regions |
| people-models | [8a06c90f9b](https://github.com/BC8051/ToneRelay-Studio/commit/8a06c90f9bedb891542080fd13dbbb055eb6f790) | 16 annotated real photos, 22/77 matches at mask IoU ≥ 0.5; 8 model-library tests |
| github-updates | [ac895a9740](https://github.com/BC8051/ToneRelay-Studio/commit/ac895a9740738e28cd18ae92e7d36ec13de5108d) | 11 scoped tests, public API live 200/304 and Qt offline replay |
| release | [2ff878d0d2](https://github.com/BC8051/ToneRelay-Studio/commit/2ff878d0d2f26dd359caf59fd8af2173536ed456) | 4 release audit tests, 2 Git history tests, scripted native workflows and provenance |
| device-validation | [aa9a0ad37e](https://github.com/BC8051/ToneRelay-Studio/commit/aa9a0ad37eb138ab7ebf0ec9f49a858a8d4a2e10) | 6 validation tests, local CPU Qt and real-data tests |
| portrait-alpha | [53cad8ab14](https://github.com/BC8051/ToneRelay-Studio/commit/53cad8ab14df0b6495dc06ebe30a350ef9b86e47) | Actual 12 MODNet FP32 CPU runs with repeated exact output; optional installer/import Qt proof |
| restoration-study | [83f1d431c6](https://github.com/BC8051/ToneRelay-Studio/commit/83f1d431c65a2a570559c5eeeb6cbe45f65d040d) | 20 actual region/legacy cases, exterior passed; mixed structural quality |

Linux integration passed 113 unit tests, interactive Qt checks and the packaged test suite run directly from source with pinned weights. The native packaging jobs report their own evidence for the actual extracted ZIPs. Physical GPU validation is open.

The first hosted source run treated the geometry suite's asset-dependent skip as a blocked result. The follow-up puts that check in the package test suite and makes the demo image and real depth weights mandatory there. The clean source suite still exercises gizmo geometry, serialization and undo/redo. See the [first source run](https://github.com/BC8051/ToneRelay-Studio/actions/runs/48996524767) and [Linux short stress report](https://github.com/BC8051/ToneRelay-Studio/blob/98cb6cfaf560f90e60224c26e40c716774133886/docs/studio/QA-2.3-LINUX.md).

The first Apple Silicon package run reached the complete-source check and rejected the source ZIP because its manually maintained root-file list omitted the new checkpoint documents. The fix stages the exact Git tree and verifies each tracked blob before packaging. A local ZIP rebuild and fresh extraction preserved all checkpoint files and 320 pinned assets. [First package run](https://github.com/BC8051/ToneRelay-Studio/actions/runs/48996524837)

## Published 2.3.0 RC 1

[GitHub release](https://github.com/BC8051/ToneRelay-Studio/releases/tag/v2.3.0-rc.1) · [Source verification](https://github.com/BC8051/ToneRelay-Studio/actions/runs/48997444472) · [Native release workflow](https://github.com/BC8051/ToneRelay-Studio/actions/runs/48997444432) · [Final archive test report](https://github.com/BC8051/ToneRelay-Studio/releases/download/v2.3.0-rc.1/RELEASE_TEST_REPORT.md) · [SHA-256 checksums](https://github.com/BC8051/ToneRelay-Studio/releases/download/v2.3.0-rc.1/SHA256SUMS.txt)

The release tag targets `3207ad4fba3358561beeba64c0365b20d090f32f`. Linux, Apple Silicon, Intel Mac and Windows x64 completed 115 source tests per runner with zero skips. All three re-extracted desktop ZIPs completed the native launcher, real RAW and HEIF input, lighting drag and export, individual people selection and local LaMa removal, model switching, undo/redo and clean close checks. The GitHub publication job verified the uploaded ZIP digests against the three runner manifests.

The [Linux short acceptance results](https://github.com/BC8051/ToneRelay-Studio/blob/98cb6cfaf560f90e60224c26e40c716774133886/docs/studio/QA-2.3-LINUX.md) cover a generated 500-photo catalog, a canceled RAW batch, and 180.05 seconds of repeated editing. Physical M4 and RTX 3080, 100 distinct RAW exports and the 120-minute run remain pending. [PR #11](https://github.com/BC8051/ToneRelay-Studio/pull/11) is a draft. This ledger update changes documentation only.

## Lens Blur · Codex · feature/231-lens-blur

Each row records the last verified remote SHA before the work in that row. Resolve the current tip with `git ls-remote origin refs/heads/feature/231-lens-blur`.

- From `efdd39fc59dd14e0837b0224196430b6296f400e` — Verified branch, dependency locks, pinned U²-Net-P, depth FP32 and three RAW fixture digests. Reviewed Adobe control contracts and model terms. Next step — Implement independent CPU optics and synthetic contract tests.

- From `6f10f7a9d6690a3f0977241e534446e4f77f61d3` — 11 standalone optics, focus, brush and tile tests passed on Linux CPU. Next step — Integrate pinned local inference, preview, edit replay and full export.

- From `b146f9a062dc261fec9d4b0e7582124d6f110e4a` — 16 Lens Blur tests passed and FP32 plus U²-Net-P CPU inference ran on a locked portrait. Next step — Connect Qt controls, image gestures and selective batch sync. Verify hardware independently.

- From `0c1ff523baff71acb5d17161dcf3deeff5e878d6` — 3 Qt Lens Blur and 5 existing light gizmo tests passed offscreen. UI tests inject deterministic maps. Next step — Check full RAW, refine soft edges on real photos, verify the source matrix and publish PR evidence.

- From `b0eabc168020cea162ea9d7399a313f2bf8a3c69` — 157 Linux tests, RAW Qt and color smokes passed. Three RAW to 16-bit TIFF exports preserved source SHA-256. Draft PR #13. Next step — Address soft-edge and performance limitations, repeat measurements and run the hosted matrix.

- From `8c7d9583bf7954a11c1d581270e98486e596ed3a` — 21 lens tests passed. Verified optional MODNet and revised shoulder interval. Real people, LaMa Compact and FP32 repair smoke passed. Next step — Repeat RAW and licensed photos on this source. Run native matrix and inspect edge failures.

- From `d5d47936f407b6bbc632c45b2d20396147b888d7` — Validated pinned actions, branch scope, read-only permissions and four runner configuration. Next step — Inspect workflow results and collect licensed visual evidence. Hosted runners cannot close physical gates.

- From `a7fe8d8bd9851908c50dd63f3ddce229f1d8bf27` — Four hosted jobs passed at a7fe8d8. Verified RGB16 digests for seven photos and reran three native-size RAW exports. Documented antler and fine hair defects. Next step — Verify real Qt catalog and batch parity. Improve cancellation and backlit edges.

- From `ee9d09d5225b793973b2f866bc428b69592059f1` — Offline Qt with three pinned models passed. Two preview and batch pairs matched exactly after catalog reopen. Source hashes unchanged. Next step — Improve strand support and export cancellation. Repeat hosted QA after source changes.

- From `e01c2ae2b382f8e1f4860b58304bedd684ba2e0a` — 22 Lens tests passed. Seven RGB16 proofs rerun and checked. More backlit strands survive at 100 percent. Antler tips still need refinement. Next step — Check live cache, export cancellation and scope of independent light masks before final regression run.

- From `19f0dab8f3ada13cc423386364467fe060390bb4` — 26 Lens tests passed. Real Qt reopen and TIFF parity repeated. Checked manual antler refinement, stale live data and single export cancellation. Next step — Review full regressions, hosted checks, evidence, integration and rollback. Physical device and Lightroom review remain open.

- From `8ca614ad1f96cf76a9df3213f77ab8347ffa833b` — 164 tests with zero skips, four hosted jobs, X-T5 Qt, color and combined six-format checks passed. Recorded CPU timing and unchanged hashes on three cameras. Next step — Isolate observed X-T5 RGB variability. Remaining local diagnostic tests/lens_blur_repeat.py compares frozen RGB with repeated RAW decode.

- From `40794c85b13a29fc21c97b114dfd824af78694b5` — X-T5 varied before Lens Blur at four OpenMP threads. One-thread pair matched. Fixed RGB gave identical inference and rendered hashes at both settings. No RAW engine changes. Next step — Keep PR 13 in draft for matched Lightroom and device reviews. Verify remaining edge, stress and packaging cases with the integration owner.

## RAW/Color 3.0 · Codex RAW/Color · research/raw-color-engine-v3

See [evidence and commands](RESEARCH_PROGRESS.md). Each SHA is the verified remote parent. No uncommitted source outside this branch.

- From `ba517cada2fa0a5017079428c0c4e1a8280d1192` — Release and source audit, 34 regression tests and offscreen color smoke passed after staging subject asset. Indexed 16 historical samples with 12 native FP32 previews, 3 Legacy fallbacks and 1 failure. Next — Replay three pinned RAWs, color22 and the X-T5 thread matrix.

- From `3ee9873de96fa721f8f68d734da75af1b8a8ae13` — Reran color22 before prototype development, verified three original hashes. Four contract tests and 20 CFA trials passed sample preservation. Independent chromatic edges regressed. Next — Complete repeatability and full-size export measurements. Run paired and unpaired semantic comparisons.

- From `0e6fcadc93668601f06a18190abdc2d79ad5c139` — Measured six full RAW pipelines, exact TIFF and rendered DNG ≤6 codes. Both LibRaw builds vary at OMP4 after stable unpack. Measured native FP32 is repeatable on the X-T5 fixture. Next — Test row scheduling and tile reads independently in a pinned, non-shipping LibRaw build. Replay fixed TIFF through AI.

- From `9715f49785f5a3342b1c5c81bbf29a699e53abd7` — Four more tests passed. Eight fixed-TIFF AI renders match. Learned proposal A loses to scene22 on controlled background grades and is rejected. Next — Ablate semantic protection on the original fitter. Verify LibRaw parallel scheduling interventions.

- From `b3422aa0088414a0c76ff1a9062657898dd2be8d` — Standalone LibRaw A/B repeated. With four threads, paired rows and full wavefront each matched three serial comparisons. Immutable reads were stable but changed 340731 pixels. Next — Verify semantic protection ablation and cross-subject limitations. Expand X-Trans fixtures before integration.

- From `2d8bfdc709e9c4f183e2fec148574f1f99dbb4d1` — B preserved small subject interiors on two photos and left controlled background error close to baseline. Full-strength protection regressed an intended global grade. 44 tests plus three subtests passed. Next — Index experiments, model licenses and integration gates. Keep A out of automatic use.

- From `3ae76aacd697be22927edc3208890bf30ce447d9` — 16 result digests verified, seven research comparisons indexed. 44 tests and three subtests passed. Linux only. No application changes. Next — Resume with HANDOFF.md. Extend RAF serial equivalence to other fixtures, validate adjustable person protection on hair edges, and reject the current automatic estimator.

## AI Color Matching P1 · research/color-matching-v3-p1

Base `ab2af906536a38172a3a4c20dcf5f4a0490472e4`. Research only; product code untouched.

| Checkpoint | Remote SHA | Evidence |
| --- | --- | --- |
| M1 engine, guard, routing, spectral benchmark, frozen manifests | `a0e85f40281c4f76728534399749b5ef28a40865` | Holdout manifest committed before any holdout evaluation |
| M2 UI, batch, tests, repeat probe, P0 numeric rerun | `beb9db8e9722919f72d7ec708b6833a0b0c94543` | 13 tests; offscreen UI smoke; P0 B ROI metrics identical |
| M3 dev/holdout/real/perf results, 40 MP memory fix | `fc9d528d40ede88b85cc327bc19823bed0ba801d` | 224 + 280 synthetic cases replay-exact; real NASA/COCO; 40 MP 22.7 s / 2.7 GiB |
| M4 report and ledgers | `d18ccc4918ffedde34b7625b23c04b0f0485aac8` | `python -m research.color_match_p1.verify` |
| R2 independent pairing sets frozen | `5e78a78b71fbe8dec3ab1b608e212269eac35877` | pairval manifest committed before evaluation |
| R2 freeze: pairing v3, refine core, additive union | `7f5c07ab1997b1ef6e3bac3926cd4be8daa58ead` | thresholds from dev data only |
| R2 validation results and docs | see `git ls-remote` | pairval / real / holdout / anchorval evaluated once |

Environment: Linux x86-64 (Intel Xeon, 2 vCPU, no GPU), Python 3.12, pinned requirements plus colour-science 0.4.7. Not run: Apple Silicon, Intel Mac, Windows, RTX 3080, native GUI. Verdict: P1 does not replace defaults; same-scene paired matching is recommended as a research toggle; cross-scene identity remains open.

## AI Color Matching P2 · research/color-matching-v3-p2

Base `a6ce454f899614b2c488fe4a30a089564fdf1efb` (P1 round 2). Research only; product code untouched.

| Checkpoint | Remote SHA | Evidence |
| --- | --- | --- |
| P2 start, p2dev/p2blind manifests frozen | `559e6c309db62a91e47fb58c844771504c6aa440` | blind manifest before any evaluation |
| p1.2 engine, route-3 sub-pixel noise fingerprint | `041a59b9c2aaa24971d0eab5ae002e2001a62c70` | 15 P1 tests |
| P2 candidate frozen (s22_content75) | `7562ff17e2d2d6eb3e4bc47794b86ee03d174231` | chosen on p2dev |
| p2blind once + real photos, UI/batch P2 policy | `a0eaf809bddc5603d20071d2e6d198408aa03fb2` | p2blind.json, p2real.json |
| repeat matrix, 61 MP perf, RGB16 kit, >12 MP fix | `e9ab0b786677eb8d2a691610e6c0a19b2ee16089` | 19 tests |
| report and ledgers | see `git ls-remote` | `python -m research.color_match_p2.verify` |
