# Studio 2.5 integration line (2026-12-20)

**Owner decision (2026-12-20 09:40):** the Lens Blur work and the 2.4.1 known-issue fixes both go to **2.5**. There is no 2.4.1 release from these lines.

| item | value |
|---|---|
| integration branch | `integration/studio-2.5`, created at `f2b1f62` |
| build identity | `2.5.0-dev.1 · Build 20490`, development only; the update center offers only `rc` / `beta` releases |
| base | `release/2.4.0` = `v2.4.0` (`66fde5a`) |
| merged lines | `feature/lens-blur-gpu-2.4` (this chat) and `fix/2.4.1-known-issues` @ `fee48b2` (known-issues chat) |
| PRs | #21 (Lens Blur; retarget from `integration/studio-2.4.1` to `integration/studio-2.5`); `fix/2.4.1-known-issues` has no PR yet |

## What 2.5 contains so far

**Lens Blur** (still 「鏡頭模糊（實驗性）」; records in `docs/studio/LENS-*-241.md`):
- CPU speed-up with bit-identical output; GPU correlation shelved.
- New edits start with subject selection v2 (BiRefNet Lite, if installed and it fits) and with grain matching. Existing edits are unchanged.
- Opt-in: auto focus v2; 「＋對焦不受細長物影響」.
- Removed or hidden: the hair-protection window; falloff 2.
- On-disk analysis cache.
- Edit feature marker `features.lens = 2`, with a newer-edit notice.

**Known-issue fixes** (`docs/studio/KNOWN-ISSUES-2.4.1.md`):
- Eye and mouth masks follow the Face Mesh outline.
- Small distant people are found with tiled detection.
- Portrait V2 slider caches are split (no LaMa rerun per slider).
- Previous-photo contamination is fixed.
- The body-shape panel explains which sliders clothing protection blocks.
- Optional MediaPipe parser for Portrait V2 (`TONERELAY_PORTRAIT_V2_PARSER=mediapipe`); the default is unchanged.

## Checks on the merged tree (`f2b1f62`, Linux 2 vCPU)

- 420 unit tests (run in two processes for memory): only `test_engine2` corrupt-import errors, because it needs the CI-staged model fixture. It errors the same on v2.4.0 here.
- `qt_smoke` and `color22_smoke` pass.

## Before a 2.5 beta

1. Hosted CI (four-platform tests, three-platform builds with re-download) on the integration head.
2. Physical M4 and RTX 3080: app start, Lens Blur with BiRefNet (analysis time 未驗證), export, upgrade from 2.4.0.
3. Owner try-out; decide on the remaining owner questions in KNOWN-ISSUES-2.4.1.md (colour-match negative, slow sliders, Portrait V2 parser).
4. Then the identity becomes `2.5.0-beta.1`, built by a beta workflow, delivered as Actions artifacts. Nothing is released without the owner.
