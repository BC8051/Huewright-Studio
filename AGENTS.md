# ToneRelay Studio - repository instructions

## Start here
Read `harness/docs/baseline.md`, `harness/docs/architecture.md`, `harness/docs/quality-gates.md`, and the assigned plan only. Existing code, actual tests and verified release records supersede proposals. Do not read unrelated modules merely to fill context. If these files are not yet installed, locate the reviewed equivalents.

## Working rules
- Preserve all original photos, nondestructive edit history, catalog compatibility, and existing user workflows. Never overwrite a RAW original. Use copies for migration or reproduction.
- Start from a known Git commit. Use one issue and an isolated branch/worktree per coherent change; avoid simultaneous edits to shared interfaces.
- Inspect existing code, dependency versions, architecture and build commands before proposing implementation. Document evidence and unknowns. No blanket refactor, dependency upgrade or unsupported platform claim.
- For RAW, preserve an existing verified decoder fallback; explicitly test CFA layout, black/white levels, orientation, color space, output precision and malformed inputs. Avoid implicit clipping or conversion in scene-linear stages unless justified.
- Keep AI model files separate from source; require license, provenance, pinned version, digest, input/output contract, memory bounds and fallback before integration. Never fetch executable or model artifacts from unapproved sources.
- Reproduce bugs before fixing where possible. Add regression tests and compare the same input and settings against the established baseline. Run relevant actual tests; skipped or absent checks are not passing checks.
- Log commands, environment, commit, results, skipped tests, artifacts, limitations and rollback. Review diffs before merging; report evidence, not estimated completion percentages.
- Keep Mac and Windows source aligned, with platform adapters and an explicit CPU fallback. Test GPU paths on actual supported hardware before claiming acceleration.
- Do not upload personal photos, logs, credentials, paid or restricted assets. Do not publish, merge, deploy, delete, or sign releases without the user's authority.

## Definition of done
Scoped implementation + review + reproducible relevant tests + recorded native platform status + documented rollback. Release additionally requires package integrity, dependency/license review, native launch/close, import/edit/export checks, and required platform/device evidence. See `harness/docs/quality-gates.md`.

## Persistent development checkpoints

These rules apply to every ToneRelay version and every agent.

1. Work in a named development branch and an isolated worktree. Record the verified base commit and task owner before editing. Assign a successor the same remote branch when resuming an interrupted task.
2. Test each independently verifiable change and commit it as soon as its scoped tests finish. Push that commit to the agent's own GitHub branch and verify the remote SHA. With a connector that writes Git data, verify the complete source tree and report the resulting GitHub commit. A local commit or a draft description alone does not make a durable checkpoint.
3. Record the task owner, branch, remote SHA, tests actually run, evidence, open questions, and next step in `TASK_STATUS.json` and `DEVELOPMENT_PROGRESS.md`. Update `HANDOFF.md` with reproduction and integration instructions. List any uncommitted changes by relative worktree and path. Record whether they can be recreated from the checkpoint.
4. Commit reusable test code, model sources, license terms, artifact revisions and hashes, benchmark inputs or licensed fixture references, raw benchmark results, and limitations. Keep credentials, private photos and full model weights out of ordinary Git history.
5. Before integrating or stopping a work session, inspect remote branch heads, reconcile the task ledger, and record any publication failure and recovery steps. Preserve tests that failed or were skipped as such.
6. Integrate through reviewed development branches and PRs. Checkpoints never authorize a merge of unverified work into `main`, a force update, or a release.

## Studio branches

Keep the stable app branch compatible and perform feature work in Studio branches. Establish the release baseline from the applicable version record, the live Git refs and the release artifacts. Review `DEVELOPMENT_STATUS.md` and the applicable research before changing an engine. Configure agents under `.codex/agents/` when a task explicitly calls for parallel reviews. The primary agent owns shared interfaces and checks the integrated diff against the tests.

Rerun application regressions after integration. Package the exact reviewed commit, record it in `BUILD_INFO`, and verify each final downloaded ZIP in a fresh directory on its native platform. A stable desktop release requires acceptance evidence on physical Apple M4 and NVIDIA RTX 3080 systems in addition to hosted native checks. Keep the release in draft or prerelease state while required verification is open.

See [the Build 20009 source anchor](BASELINE.json), [the Build 20200 engineering record](docs/studio/DEVELOPMENT-2.2.md), and [the 2.3.1 release criteria](docs/studio/DEVELOPMENT-2.3.1.md) for version-specific requirements.
