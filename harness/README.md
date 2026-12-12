# ToneRelay Studio | AI engineering harness starter

2026-12-12. This is an integration kit, NOT an installer, crash fix, or verified source-code release. It does not contain ToneRelay source, RAW photos, model weights, or credentials. No existing file is overwritten by this kit.

## Start on a copy of the actual project

1. Identify the complete current source tree and the exact build/release used on each machine. Do not reconstruct a baseline by blindly stacking binary patches. Back it up and inventory dependencies, licenses, platform, and build provenance.
2. Initialize or reuse a **private** Git repository. Inspect files for secrets, private photos, binaries, licensed model weights and datasets before staging. Do not add them indiscriminately. Keep the original stable branch/tag. Create an integration branch.
3. Review `AGENTS.template.md`; if the repository already has AGENTS.md, merge the relevant guidance manually. Otherwise copy the reviewed template to the root as AGENTS.md. Copy the rest of the kit into a dedicated `harness/` directory, preserving any existing files. Adjust relative references if you choose another directory name.
4. Open the source tree in Codex (local CLI/app/IDE); use `plans/00-baseline-and-crashes.md` as the first task. Do not begin a RAW or AI rewrite before the existing build and regressions are understood.
5. Run the verification helper using the project's own Python environment. The helper invokes the existing tests; it does not install dependencies or fabricate results. Example from the project root:

   ```sh
   python harness/tools/verify.py --project . --output /path/to/local-qa/20009
   python harness/tools/verify.py --project . --output /path/to/local-qa/20009-smoke --raw /path/to/authorized/sample.CR2
   ```

   Windows PowerShell uses the same command with Windows paths. The RAW path must be local and authorized. On both platforms use the actual supported interpreter. Output can contain machine details and test logs; inspect it before sharing. The optional smoke test is Qt offscreen; it is not a native UI or GPU acceptance test.
6. Record native Mac and Windows smoke tests in `templates/native-qa.md`. Review the sample CI workflow in `templates/ci.yml`; it is deliberately not activated. It is only for the harness self-test until the actual app build and dependency commands are established.
7. Keep binary installers and model weights out of normal Git history. Use an authorized artifact store or private release assets; attach version, SHA-256, file size, target OS/architecture and source commit. Verify the downloaded bytes and native installation before publishing a release.

The harness self-test is independent of the application's tests:

```sh
python harness/tools/selftest.py
```

Use `python harness/tools/release_manifest.py --output /path/to/manifest.json /path/to/installer.zip` for a local file digest. It proves byte identity only, not correct installation, licensing, signature or runtime behavior.

## Files
- `AGENTS.template.md`: short repository-level instructions (review before adoption).
- `docs/baseline.md`: reported evidence vs unverified claims.
- `docs/architecture.md`: proposed module boundaries, not a description of inspected source.
- `docs/quality-gates.md`: release policy.
- `docs/research-register.md`: model/paper qualification template.
- `plans/00-baseline-and-crashes.md`: initial milestone and acceptance criteria.
- `plans/backlog.md`: proposed next milestones.
- `templates/task.md`, `templates/native-qa.md`, `templates/ci.yml`: reusable workflows.
- `tools/verify.py`, `tools/release_manifest.py`, `tools/selftest.py`: executable local helpers.
