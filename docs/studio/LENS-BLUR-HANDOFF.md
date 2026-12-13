
## Lens Blur · scoped checkpoint log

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

### Review state

[Draft PR #13 and full commit list](https://github.com/BC8051/ToneRelay-Studio/pull/13/commits) target the verified integration branch. The current application snapshot is 8ca614ad1f96cf76a9df3213f77ab8347ffa833b. Later commits contain tests, measurements and review notes. See the [native workflow](LENS-BLUR.md), [model decisions](LENS-BLUR-RESEARCH.md) and [test report](LENS-BLUR-TEST-REPORT.md). Rebuild visual proofs outside Git. Start the next acceptance run with the same 16-bit TIFF in both editors, a recorded Lightroom build and 100% crops. Confirm actual native device performance. Preserve the existing RAW engine while the owner investigates X-T5 decoded pixel variation.

- From `40794c85b13a29fc21c97b114dfd824af78694b5` — X-T5 varied before Lens Blur at four OpenMP threads. One-thread pair matched. Fixed RGB gave identical inference and rendered hashes at both settings. No RAW engine changes. Next step — Keep PR 13 in draft for matched Lightroom and device reviews. Verify remaining edge, stress and packaging cases with the integration owner.
