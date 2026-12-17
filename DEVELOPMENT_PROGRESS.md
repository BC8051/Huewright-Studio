# ToneRelay Studio development progress

The project uses isolated, remote feature branches and an integration branch. Each feature checkpoint records its GitHub commit in [TASK_STATUS.json](TASK_STATUS.json). See the [handoff](HANDOFF.md) to recover after interruption.

## Portrait Engine V2 research (branch `research/portrait-engine-v2`, 2026-12-17)

- Base `studio/2.3.3` `548f3a0`. Checkpoint `248abe7` (P0-P9b). The 2.3.3 portrait modules are unchanged and serve as the Legacy baseline. Status **PARTIAL**; not for integration.
- New: `tone_relay/portrait_v2/` (multi-person detection and instance masks, 133 whole-body keypoints, 478-point face mesh with pose and visible side, human parsing, body-surface cross-sections and chest/waist/hip regions, coordinate frames, manual corrections, sidecar) and `portrait_lab/` (standalone viewer with draggable control points, undo/redo, legacy A/B, export).
- Held-out OCHuman (300 photos, 506 people): people found 36.6% -> 87.7%, mask IoU 0.40 -> 0.65, chest-control proxy wrong when placed 53.2% -> 19.9% with 31% declined. 300W (600 faces): 13-point NME 4.60% -> 4.29%, face failure 5.7% -> 1.7%. Frontal <= 3% and hard <= 5% NME targets are **not met**.
- Portrait Lab 0.1.0 packaged and self-tested on hosted macOS arm64 and Windows x64 ([run 49984772336](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49984772336)); CPU only. No GPU, physical M4 or RTX 3080 evidence. Research weights are fetched on first use, not bundled; RTMW and SegFormer-B2 clothes licences are unconfirmed for commercial release.
- P6a (`7f78b87`): first face-reshape engine - 28 mesh-driven controls, one displacement field, single resampling, fold-over limiting; Portrait Lab 0.2.0 with sliders, preview and full-resolution export ([run 49996928573](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49996928573)). 300W, 60 faces, 3,360 edits: 0 folds, 2.0% leak onto other features; against the 2.3.3 oval warp on 36 same-face photos eye-size leak 25.7% -> 4.9%. Occluders (glasses, hands) are not protected yet; no subjective or competitor evaluation.
- P4b: chest declines on held-out OCHuman 143 -> 117 but wrong-when-placed 19.9% -> 21.9%.
- Lab 0.1.0 could abort right after analysis (thread object released early); fixed in 0.2.0.
- P6b (`b07a6a2`): displacement outside the head on strong profiles traced to the anchor ring and fixed (max 8.9% of inter-ocular -> 0 on the same 3,360 edits); glasses and hand-on-face protection. Thin-rimmed glasses are not detected automatically (2 of 6 wearers).
- P7a (`09bcecf`): first body-reshape engine - 8 width controls driven by measured outlines, arms follow the trunk, neighbours and long straight lines held, unmeasured controls disabled with a reason; Portrait Lab 0.3.0 ([run 50023367027](https://github.com/BC8051/ToneRelay-Studio/actions/runs/50023367027), 37 tests on three hosted platforms, packaged self-test incl. a body edit). OCHuman held-out, 100 photos, 2,544 edits, ground-truth masks: 0 fold-overs; a slider doing nothing on the same person 354 -> 177 of 1,120 (thighs 132 -> 26 of 146; arm sliders got worse, 58 -> 87); neighbours moved by more than 5 px in 21.0% -> 12.6% of edits. **Multi-person isolation is not met** (torso width 36%).
- Monocular depth (Depth Anything V2 Small) probed on 60 photos for body facing and chest level: no improvement, not adopted.
- P7b (`3e8f5b1`): chest-placement research. Literature survey with licences, three probes run and not adopted (RTMW3D-x shoulder depth agrees with known facing 18/34 and 6/12 on hand labels; depth 8/12; current 2D rule 11/12; RTMDet-Ins-m cuts merged people 21 -> 14 on 100 photos). Found and fixed: 72 of 157 profile chest levels labelled "measured" were end-of-range picks. ANSUR II puts the chest point at 0.334 (women) / 0.277 (men) of shoulder-to-hip; the prior is 0.34. Held-out rerun: declines unchanged, wrong-when-placed 75 -> 73 of 343. Lab 0.3.1 ([run 50037612201](https://github.com/BC8051/ToneRelay-Studio/actions/runs/50037612201)). Report: research/portrait_v2/P7B_CHEST_RESEARCH.md.
- P9a (`c7b7433`): V2 skin smoothing computed on the photo's own pixels (band removal sized by inter-ocular distance, edge and brightness aware, luminance and chroma, dithered 8-bit output); Portrait Lab 0.4.0 skin tool ([run 50051239135](https://github.com/BC8051/ToneRelay-Studio/actions/runs/50051239135), 41 tests on three hosted platforms). 59 real faces at full strength: uneven-tone band energy left 0.99 (2.3.3) vs 0.49 (V2); pore-scale energy 1.13 vs 0.83; change on eyes, brows and lips relative to skin 0.67 vs 0.008. The banding the owner reported was not reproduced on the available photos.
- P9b (`248abe7`): stray-hair detection and removal at a detail scale, independent of hair colour; Portrait Lab 0.5.0 with a stray-hair slider and HEIF input ([run 50056357003](https://github.com/BC8051/ToneRelay-Studio/actions/runs/50056357003), 43 tests on three hosted platforms). Reviewed by eye on two private 40 MP photos from the owner (not in the repository): loose curls outside the outline are removed and accessories are left alone; stubs remain at the cuts and the selection is conservative. No ground truth. Correction: an earlier line here said 2.3.3 selects 0 pixels on pale wigs; it selects pixels, in the wrong places (props, bystanders, background) - the count had used the wrong threshold.
- Owner 2026-12-17: 2.3.3 skin smoothing is acceptable; the V2 skin version is accepted as it is; banding is not pursued.
- Merged people: the duplicate-removal rule is not the cause; RTMDet-Ins-m merges 14 instead of 21 on 100 photos; counting faces inside a mask does not identify merged detections. Detector unchanged.
- Owner decision 2026-12-17: personal, non-commercial use only; non-commercial model licences are acceptable on this branch.
- Not started: garment-texture protection, retouch integration, optimisation and competitor comparison (P8-P10). Details: [research/portrait_v2/HANDOFF.md](research/portrait_v2/HANDOFF.md).
- P9c: stray-hair v2 (residue traced with overlays to four causes and fixed: over-wide keep-out, fill drawing from hair, out-of-focus background edges taken for objects, enclosed background pockets; selection loosened; fill is now background-only multi-scale) and a new skin tone uniformity control (`skin.unify`: Lab a,b pulled to the person's own skin-colour line, lightness and texture untouched). Two private 40 MP photos, manual inspection only: loops fully removed, accessories intact, thin tuft tips are thinned, low-contrast strands still missed. OCHuman 60 people: face-to-limb colour gap 3.65 -> 0.48 Lab, lightness change 0.16 L, nothing outside skin. 44 tests. Portrait Lab 0.6.0 (`329ffca`, [run 50062977845](https://github.com/BC8051/ToneRelay-Studio/actions/runs/50062977845): 44 tests on Ubuntu/macOS arm64/Windows, both packages self-tested).
- P7c: leg length and height as a stretch of whole picture rows (feet fixed, upper body moves up, the strip above the head absorbs the change, frame size kept). Offered only when measurable and upright: 181 of 331 foreground people on 100 OCHuman photos, the rest disabled with the reason. Everything else in the stretched rows is stretched too (179 of those 181 share rows with another person in this crowded set). 46 tests. Shoulder width, neck and head size are still not implemented. Portrait Lab 0.7.0 (`e9e5108`, [run 50065310984](https://github.com/BC8051/ToneRelay-Studio/actions/runs/50065310984): 46 tests on three systems, both packages self-tested; CPU only).
- Sapiens probes (normal and body-part segmentation, CC BY-NC): VOID. The body-part ONNX labels ~98% of pixels background with the preprocessing used, so the input contract or the export is wrong; the earlier normal-map numbers were produced the same way and are withdrawn. Not yet validly tested.
- Owner-reported defects fixed for Lab 0.8.0: (1) raster layers, the default outline included, were drawn as an opaque picture over every edit, so no slider appeared to work in 0.2.0-0.7.0; they are now a transparent sheet over the edited picture and the GUI test checks painted pixels (it fails on the 0.7.0 code); (2) packaged macOS build could not download models (no CA store); certifi is bundled, verification stays on, not yet confirmed on a physical Mac.
- P7d: head size, shoulder width, neck (`body_dense.py`: motion model x per-pixel weight, one dense field). 60 OCHuman photos: targets move 4-5 px median, hips/wrists/head stay, neighbours <= 0.65 px, no folds; head size is scaled back in 57% of edits (neighbours touching), neck is offered for 31 of 188 people and moves 0.23 px median at this image size. P8a: non-person instances from the same detector pass are kept still (101 of 347 edits had an outline held by an object; object interiors moved > 1 px in 2 of 283 fields); all fields are composed and resampled once (`warp.apply_chain`). Garment-texture protection not done.
- P8b (owner request): the person is reshaped as a layer over an unmoved background (`layer.py`); the strip of background that comes into view is rebuilt with the LaMa model ToneRelay already ships (512 px windows, only where needed, cached), quick smooth fill while a slider moves. One private 40 MP photo: background pixels changed by more than 8 levels 1,574,536 (whole warp) -> 8,213 (layer). Limits: the matte is the analysis-resolution instance mask (soft edge, hair and fur outside it stay behind), repaired background is analysis-resolution, LaMa is slow on CPU (about 7 s per window here), leg length and height still stretch whole rows. Owner decisions: chest stays simple, multi-person isolation dropped. The 0.8.0 run failed (Windows GUI step crashed without a traceback, macOS runner never started); no 0.8.0 packages. Object protection no longer treats animals, toys, ties or things lying mostly on the person as objects (a fur costume detected as a horse had blocked waist and arm edits). Portrait Lab 0.9.0 (`33690f9`, [run 50086005138](https://github.com/BC8051/ToneRelay-Studio/actions/runs/50086005138)): 55 tests on Ubuntu, macOS arm64 and Windows, both packages self-tested, CPU only; whether model download now works on the owner's Mac is unconfirmed.
- Owner 2026-12-17, after testing Lab 0.9.0 on their Mac: person layer acceptable; AI background fill about 5-10 s, acceptable. Integration requirement: Studio shows no skeleton and no detected points - sliders only.
- P9d (owner request, Lab 1.0.0): stray-hair removal gains a soft mode in the manner of retouching programs - outside the solid hair, thin hair-coloured structure is drawn back to the blurred background over whole areas, fading toward the hair; it backs off where the background has detail of its own, and solid things of another colour keep their pale rims. Two private photos, manual inspection: loops and fringe wisps gone, horn intact; some hard cuts at the fringe, slower (20-25 s for the removal step on 2 vCPU). The owner's reported floating white patch could not be checked (photo not available). Owner decisions: no manual-correction entry in Studio; tone uniformity and length amplitudes are fine. The 0.9.1 macOS job never got a runner. Portrait Lab 1.0.0 (`660a0cb`, [run 50096841588](https://github.com/BC8051/ToneRelay-Studio/actions/runs/50096841588)): 56 tests on three systems, both packages self-tested, CPU only. This is a Lab research build number, not a Studio release.
- P8c (Lab 1.1.0): the person layer's outline now comes from BiRefNet Lite (MIT, the pinned file of ToneRelay's model library, fetched on first use), held to the person the instance mask names: instance mask decides who within a 3.5% margin, the matting model decides where the edge runs and how opaque it is. One private 40 MP photo, manual inspection: hair outline follows the locks with a soft edge where the instance mask was a rounded blob; IoU with the instance mask 0.85; 19 s once per photo on 2 vCPU, about 3 GB while the model runs (analysis models are released first). Accessories outside the instance mask are still left behind; no quantitative edge metric.

## 2.3.3 Build 20303

- Branch `studio/2.3.3` from published `f05168e`. Only change: FP32 2×2 Bayer preview registration (`tone_relay/raw_engine.py`, +3 regression tests), ported from `research/raw-bayer-preview-parity` `29d49bf`.
- Linux (CPython 3.12, 2 vCPU): 179 unit tests, Qt and color smoke tests pass. raw22 at 1320 px: Sony a7R V 28.48 → 43.63 dB, Canon 70D 31.21 → 42.75 dB, X-T5 and all Legacy unchanged; all six full-size pixel hashes identical to 2.3.2.
- Upgrade replay from source: 2.3.2 seed → 2.3.3 upgrade → 2.3.2 rollback passed. Packaged native checks run in `release-233.yml`.
- Known change: at fit-to-screen size the FP32 Bayer preview no longer reflects the RAW noise slider; full-size still applies it.
- Physical M4 and RTX 3080 not tested; publication approved by the owner with GitHub Actions as the test platform.
- Release audit scope (owner decision, 2026-12-16): `release-233.yml` screens the full history of the release commit only. A research branch (`research/lens-blur-f6`) pushed a hard-coded sandbox path that failed the repository-wide scan; that branch is not part of this release.

## 2.3.2 Build 20302

- Base: public 2.3 `0993c18d616a12d338710dd32d84f76c2177f2c9`. Editor checkpoint `e235b1be7ec489e3462ba7ee324f37846005d18d`: 170 source unit tests and offscreen Qt passed on Linux; these are not final ZIP checks.
- Source branch `studio/2.3.2` removes lighting authoring, keeps legacy replay, and adds closed-loop object selection. Only completed RAW Lab CPU functionality is in release scope; the private RAW Lab repository remains private.
- Keep final build receipts linked from the release. Do not reuse the editor-only checkpoint as evidence for the integrated native runtime.
- **Published 2026-12-15 09:50 (UTC+8)** as [v2.3.2](https://github.com/BC8051/ToneRelay-Studio/releases/tag/v2.3.2) from `f05168e`, marked latest, not a prerelease. The four asset SHA-256 values on the release match the hosted-verified candidate hashes. Hosted native acceptance passed. Physical Apple M4 and RTX 3080 acceptance was not run, and no clean re-download after publication is recorded. Mac builds are ad hoc signed, not notarized. The owner approved publishing with these checks open; this does not waive the requirement for later releases. Ledger synced 2026-12-16.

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
