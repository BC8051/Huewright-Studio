# Quality gates (proposed policy)

## Gate A - baseline and change safety
Known commit, reproducible commands, dependency inventory, original files immutable, source diff reviewed, task scope explicit. Missing baseline = BLOCKED for a release, not a passing gate.

## Gate B - functional and image correctness
Run existing unit tests, RAW fixture coverage (X-T5 RAF / 70D CR2 / a7R V ARW variants first), edit state/undo/redo, malformed file handling, import/export and pixel/metadata checks. Compare output to same-settings reference. Calibrated color accuracy needs controlled targets and illumination; agreement with another renderer alone does not establish accuracy. Compare demosaic detail on X-Trans patterns, fine textures and false color. Preserve previous fallback behavior until replacement passes. Report all skips.

## Gate C - performance and resource safety
Record median and p95 over repeated warm runs, cold launch separately, hardware, backend, image size, settings, peak RSS/VRAM and cancellation behavior. Start with historical report as context, not a threshold. Define numeric budgets after measuring the same baseline hardware; no hidden CPU fallback or quality downgrade. Repeat open/edit/export/close, check for memory growth, and verify long batch operations with representative authorized files.

## Gate D - native platform verification
Separate evidence from real macOS and Windows, with OS version, architecture, GPU, driver/runtime, package source commit, exact installed version and crash logs. Exercise startup, opening RAW, adjustments, export, repeated close/reopen and failure recovery. Linux offscreen tests and binary header inspection do not pass this gate. GPU provider claim requires measured output and execution on that hardware.

## Gate E - packaging and distribution
Build from a clean commit, dependency/license inventory, file manifest and SHA-256, platform/architecture, signing/notarization status if applicable, remote download hash match, native clean install and upgrade/rollback verification. Model downloads must be pinned, verified and optional where practical. Never distribute third-party weights without rights. Publish only after approval.

For a bug fix, scope the relevant checks and retain other known passing evidence only when the same commit or justified unchanged surface is documented. A release must explicitly mark each gate PASS / FAIL / BLOCKED with evidence. No blanket PASS from this template.
