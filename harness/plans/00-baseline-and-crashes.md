# TR-000 | Baseline and crash reproduction
Status: BLOCKED until full current source and native test environment are identified.

Goal: make the existing app reproducible and investigate reported Mac/Windows crashes without changing image algorithms.

1. Inventory actual source tree, release artifacts, build scripts, version tags, patches, lockfiles, runtime architecture and dependencies. Establish relationship between 2.0.0-beta.1 and Build 20009; record commit and SHA-256. Identify private material and exclude it from Git.
2. Establish known baseline and capture exact commands. Run existing unit tests and Qt offscreen smoke with authorized samples. Save failed and skipped checks as well as passes.
3. Reproduce the Mac crash from the crash report and exact actions. Inspect relevant native/Qt/Python stack and lifecycle. For Windows, collect real crash dump/Event Viewer entry and app log if reproducible. Do not assume the causes are the same.
4. Make the smallest root-cause fix, add a regression for the reproduced issue and test unchanged RAW rendering. Use a separate branch/worktree. Preserve fallback, edits and originals.
5. Run native manual verification on both systems. Build from the same recorded source commit. Record package and download checksums, differences, installation, and rollback. Do not claim the crash is fixed on a device not tested.

Acceptance: known baseline commit and reproducible build; recorded existing tests; each crash either reproduced and regression-tested, or explicitly not reproducible with the conditions tested; native launch/import/edit/export/close outcomes on both supported platforms. Release only after applicable quality gates pass.

Handoff fields: source commit; files changed; tests + exact command; result evidence; known limitations; next task; rollback.
