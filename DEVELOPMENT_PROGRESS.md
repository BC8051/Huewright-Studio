# ToneRelay Studio development progress

The project uses isolated, remote feature branches and an integration branch. Each feature checkpoint records its GitHub commit in [TASK_STATUS.json](TASK_STATUS.json). See the [handoff](HANDOFF.md) to recover after interruption.

## Lens Blur research F7 (not a release)

Branch `research/lens-blur-f7` from F6 `825de96`. Replaceable aperture convolution backend (default unchanged); the native `exact` backend passes pre-registered gates (max 1 code) and cuts X-T5 40 MP rendering from 127 s to 32 s on 2 Linux cores. FFT and float32 direct were rejected by the gates. Two-stage tiled depth was not adopted. WebGPU kernel verified for correctness on a software adapter only. See `research/lens_blur/f7/REPORT.md`.

## Lens Blur research F6 (not a release)

Branch `research/lens-blur-f6` from F5.1 `ddb0ae0`. Renderer Arena: R2 kept as the core; BokehMe (CPU port) and a Dr.Bokeh-style prototype measured but not adopted; depth is the main bottleneck. Candidate: R2 plus band-limited layered pass with the BiRefNet Lite matte. Linux CPU only; Lightroom, blind review, GPU and physical hardware pending. See `research/lens_blur/f6/REPORT.md`.

## Lens Blur research F5 (not a release)

Branch `research/lens-blur-f5` from F4 `2da67b2`. Opt-in depth evidence, local perspective plane and multi-layer compositing behind the research checkbox. R1 stays the default. Linux CPU evidence only. Lightroom parity, blind review, hosted CI and physical M4/RTX 3080 checks are pending. See `research/lens_blur/f5/REPORT.md`.

## 2.3.2 Build 20302

- Base: public 2.3 `0993c18d616a12d338710dd32d84f76c2177f2c9`. Editor checkpoint `e235b1be7ec489e3462ba7ee324f37846005d18d`: 170 source unit tests and offscreen Qt passed on Linux; these are not final ZIP checks.
- Source branch `studio/2.3.2` removes lighting authoring, keeps legacy replay, and adds closed-loop object selection. Only completed RAW Lab CPU functionality is in release scope; the private RAW Lab repository remains private.
- Keep final build receipts linked from the release. Do not reuse the editor-only checkpoint as evidence for the integrated native runtime.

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

### 2.3 final distribution checkpoint
- Baseline: studio/2.3.1 at efdd39fc59dd14e0837b0224196430b6296f400e and Lens Blur PR #13 through 411ae27c76771ba9171b75a2253ca4937aa966f3. Candidate: studio/final-2.3.
- User accepted the Lens Blur visual result and requested ToneRelay Studio 2.3. The compatible GitHub tag is v2.3.0, Build 20301; the public release title uses 2.3. No preview profile, no export/cache preference changes.
- The candidate workflow stages exactly four ZIPs in a new draft, verifies re-downloaded contents on the three hosted native runners, tests Lens Blur on pinned RAW and checks the genuine Build 20300 upgrade/rollback. Prior drafts, the RC and its tag are not changed by this workflow.
- Do not confuse hosted native verification with Apple M4 or RTX 3080 device acceptance or Developer ID notarization. The candidate workflow never publishes. Record the exact commit and receipts in the evidence branch and issue #12.

## Lens Blur 2 research · 2026-12-15

Codex owns research/lens-blur-engine-v2 in an isolated worktree. Verified starting
remote f05168e82cf0f208415b1396915064cb8e2d7af5 matches v2.3.2 and contains
411ae27c via PR #13. Main lacks this engine. No release or catalog changes.
Checkpoints below use the last verified predecessor to avoid self-reference.

- eb718570181d85ff9eab3a7d7352c0ffeb4e14f2 verified by full tree and fetch.
  Linux Actions 49578988295 passed 14 original kernel tests. Preview p99
  difference 0.0240 on known depth. Local Python lacks cv2, so use the
  repository-pinned hosted environment. Added 9 analytical development charts.
- The proposed automatic model acquisition step was rejected by review.
  No model download in this checkpoint. --models only accepts installed local assets.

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

- 31da61305709cfdcfd1003a34a379e4c03600e40 · LB0/LB11 · freeze thirty held-out sources and document comparison gates · Codex, research/lens-blur-engine-v2.  Verified 31da613 on all four hosted systems in run 49585573324, including Darwin arm64, x86_64 and Windows AMD64. Checked public-source provenance, JPEG hashes and frame 0 for 30 independent held-out scenes. The first verification failed on EXIF 6 then MPO, both now explicit. No Adobe or optical-pair result. 201 unit tests passed including 30 synthetic blind pairs, metadata removal and mismatch rejection. 30 decoded photos in the sealed manifest, no acceptance votes. Offline proof sheets checked against pixel hashes. Next — Consolidate receipts and handoff, preserve sealed split. Keep real licensing and native checks open.

- 0f4a866d32b1f7c25e28492ba04b99c72c07a05c · LB0–LB5 / LB11 · reproducible research checkpoint, product hold · Codex, research/lens-blur-engine-v2.  Verified remote base and 0f4a866, all staged image and model files outside published Git. See research/lens_blur/HANDOFF.md, TASK_STATUS.json and TEST_REPORT.md. No product or RAW code changed. Scoped progress remains partial, not a Studio release. No outstanding source edits expected after this ledger commit. 201 local tests and source audit passed. Validated ten scoped records, all JSONL and input hashes. Prior four hosted CPU checks passed at 31da613. No Lightroom score or native-app signoff. Next — Start with calibrated sloping targets, multi-instance visibility and antler boundaries. Resume from verified branch, keep 30 originals out of tuning. GPU and packaging remain gated.

- d28229ae3365a5089cdac3d2362c37429395c9b5 · Lens continuation A0 · verified intake · Codex, research/lens-blur-engine-v2. Linux pip check, 22 NumPy tests and python -m benchmarks.lens_blur_intake ../lb-fixtures ../lb-cross ../photo-comparison passed. Matched all 54 existing outputs, 11 photo sources, RGB16 triplets and depth hashes. No change to R1. Preserve the separate studio worktree's staged removals. Next step — Compare an independently pinned DA3 export against V2, test perspective depth, then review occlusion and UI. No Lightroom reference in intake.

- 748f2cfcba9a8a5b91cccc4d2faf5ed204baf5ae · A1 · depth selection and surface geometry · Codex, research/lens-blur-engine-v2. Linux 26 optical and 34 lens tests passed. 92 model trials, 86 paired renders and 27 unchanged R2 pixel digests. V2 FP32 perspective MAE 0.010069 to 0.003702 on three new charts. DA3 Small helps floor and hurts edges. Keep V2. Shell push for intake lacked credentials. GitHub Git Data fast-forward plus fetched tree verification recovered it. Next step — See research/lens_blur/continuation/REPORT.md for replay. Work on occlusion and fine attachments, then integrate opt-in UI and run hosted tests.

- a8681953952883d1d2e616f660b8e2d20095fecb · B · portrait support and crop ablation · Codex, research/lens-blur-engine-v2. Three new detail tests passed. Ten more registered inputs and twelve portrait runs, including two size repeats. Full-frame and local ablations at 512 and 1200. The depth-supported matte recovers the staff and reduces antler loss. The crop variant damages the staff. Keep it offline only. Detail does not fix every edge. Part C optical work in engine.py, optical_checks.py and test_lb2_continuous.py is in progress outside this checkpoint. Next step — Replay research/lens_blur/continuation/REPORT.md. Validate fixed-sample radius correction and add optional Studio controls.

- 766b1f18952f0f91205d81784fa49b379f83e851 · C · continuous radius and highlight energy · Codex, research/lens-blur-engine-v2. 29 NumPy tests passed. 38 paired trials, visibility error below 7.52e-6. See continuation/optics.json. Truth slopes improve from 0.003221 to 0.002940. AI on the original two slopes stays unchanged. The two manual drags average 0.010993 using extra information. Next step — Integrate surface, matte, finite aperture and diagnostics into the existing Qt panel behind an opt-in version. Re-run benchmarks and compare observed limitations.

- af1795d45c4d1d566bc7c8f682a3c42f8cf6cf59 · D1 · opt-in Studio integration · Codex, research/lens-blur-engine-v2. Linux 29 optical tests, 44 lens tests, 74 chart rows, 23 photo runs and real Qt history, reopening, batch TIFF parity and source hashes passed. Same R1 checksums. Finer PSF improves known and perspective slopes. Alpha and ambiguous AI slopes remain weak. Review first-studio records in continuation/REPORT.md. Hosted a868195 passed all four jobs. Next step — Test mixed-pixel visibility, record stage timings and prepare private paired review. No merge or packaging.

- a62e7efdad288868eb3a9d4b6fbdea3011aba52c · D2 · layered output candidate · Codex, research/lens-blur-engine-v2. 224 tests, both real Qt paths, 74 chart renders and 23 matched photo inputs. D1 CI 49686140181 passed four jobs. True-depth partial MAE 0.029612 to 0.003645. FP32 partial 0.192977 to 0.116058. Two old slopes, transparent frame AI edge and real face preservation remain problematic. Next step — Inspect focus leakage, timing and review images. Keep R1 default.

- c636107bb1515569685bc2e70de8bcfc5ffb06b5 · D3 · focused object protection and latency · Codex, research/lens-blur-engine-v2. 226 Linux tests, true Qt input, 74 chart and 23 matched photo replays. D2 CI 49687005697 passed all four jobs. A weak matte could change a focused staff. Its 1200px U2-Net-P crop returned from 191.76 to zero. Restored foreground overlap after a transparent-frame regression. Fine mode initial preview 10 s. See continuation/PERFORMANCE.md. Next step — Confirm hosted coverage and ship a private offline review page with tagged TIFF inputs. Keep test catalogs separate.

- 6cfb63016f22dfabaeb57028a3657003b4c22c8f · E1 · isolated native test launcher · Codex, research/lens-blur-engine-v2. Hosted 49709021653 on 6cfb630 passed Ubuntu, macOS 26, macOS Intel and Windows. Intel optics only. 29 optical and 50 lens tests repeated locally. Started the lab twice and verified rejection of a foreign catalog. Use python -m benchmarks.lens_blur_studio with a dedicated directory. See continuation/INTEGRATION.md. Tools for full X-T5 and offline review still under validation. No application files changed after 6cfb630. Next step — Complete full-frame TIFF readback, review assets and restore instructions. Hardware and Lightroom signoff remain open.

- 65e0d9b34211cf48012a91de1f3b037db6fce843 · E2 · full-resolution geometry and native UI · Codex, research/lens-blur-engine-v2. 227 Linux tests, five live diagnostic views on one photo, two Qt batch parity checks, 11 opaque proxy pairs and full X-T5 ICC readback passed. 40,139,856 pixels. Wide 186.40 s vs bounded 91.78 s. Only 9 pixels differ by one RGB16 code. R1 still faster at 71.45 s. Separate inference, unpaired with Adobe. Retain both negatives and historical metrics. Next step — Confirm hosted tests on this revision and finish the offline reviewer, evidence links and handoff.

- 1e35ab0dd1f03ba2fcdc39ebdf36f280cb3af46b · E3 · development candidate and reproducible review delivered · Codex, research/lens-blur-engine-v2. Tested app 1e35ab0 passed all four hosted jobs in 49710489136. Intel optics only. Linux 227 total, 29 optical and 51 Lens subsets. Browser checked 39 items, 288 embedded choices and one mock import. ZIP, 33 RGB16 TIFFs, ICC, source audit, compile and pip check passed. Private HTML and 10-scene kit delivered. Check continuation/REPORT.md, PERFORMANCE.md, INTEGRATION.md and TEST_REPORT.md. Strong perspective and coverage gains. Old slopes, frames, overlap, fine accessories, speed and external validation still open. No new weights, product merge or release. Unrelated studio worktree untouched. Next step — Resume research/lens-blur-engine-v2 at its remote HEAD, keep R1 default and use the isolated catalog. Calibrate physical sloped surfaces and obtain actual Lightroom matches before sealed review and hardware validation.

- 266be7957ff66861542981a7b299ef388a0e1633 · F1 · opt-in portrait detail · Codex, research/lens-blur-engine-v2. Linux 230 tests OK. E3 replay 74 charts and 58 photo outputs exact. F1 preserves all charts and 46 R1/U2 photo outputs. See research/lens_blur/continuation/followup/REPORT.md. Right antler 2107 to 775, face 46 to zero. Left tip and backlight defects remain. Next step — Separate plane direction from front coverage, validate paired geometry and cross-platform behavior.

- baa741af389f3c1ff7864679fc452687d8db7723 · F2 · separate portrait and backing plane in the native editor · Codex, research/lens-blur-engine-v2. Linux 235 tests OK, 21 guided probes, 12 F1 portraits reverified, two-photo Qt TIFF replay exact. F1 CI 49734416564 passed. See continuation/followup/REPORT.md. Reduced transparent-frame edge error with manual depths and registered alpha. One-pixel shift and backlight regressions retained. Next step — Evaluate ambiguous depth, inspect real failures, verify hosted F2 and deliver offline comparisons.

- 605753649fd22521ad0f07ac8c35adde2021cfc9 · F3 · full-frame projection and direction uncertainty · Codex, research/lens-blur-engine-v2. Linux 237 tests and two-image editor and export passed. 24 model-chart checks and 23 FP32 photo checks. F2 run 49745241768 passed. No automatic direction override. Short-line manual extension lowers slope errors, reverse fails. See continuation/followup/REPORT.md. Next step — Recheck hosted source and assemble the visual and failure review.

- b6c008431863bc78fbe7d1b432c78c6587a08d5f · F4 · private inspection and replay delivered, research only · Codex, research/lens-blur-engine-v2. Studio b6c0084 verified on Linux and CI 49746045437. All 74 chart and 58 photo outputs reproduced. 41-entry offline viewer and 100 RGB16 TIFFs verified. See research/lens_blur/continuation/followup/REPORT.md. Manual planes help ordered scenes but can keep bystanders sharp. No Lightroom, hardware or package acceptance. Next step — Keep R1 default. Check calibrated geometry, left tips, alignment and backlighting on development data. Preserve the 30 sealed scenes and isolated catalogs.
