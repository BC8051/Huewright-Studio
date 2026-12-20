# Interface hang when Lens Blur starts · Studio 2.5

Branch `fix/2.5-lens-ui-hang` = `feature/smooth-drag-2.5` (`d942c17`) + `fix/2.5-package-smoke` (`96d2205`) + this
work. Owner: Claude (2026-12-20/21). Verified commit `a2bd5f8`, Actions run 50645687948 (7 jobs, all passed).
Not merged, not released; version unchanged (`2.5.0-dev.1 · Build 20490`).

## Report

Owner, 2026-12-20 23:06, MacBook Pro M4 (Mac16,1, macOS 27.3), package of run 50586018330 (`938e7b7`): while a
photo's first preview was rendering, Lens Blur was switched on; the app stopped responding. The attached file is a
macOS **hang** report (spindump), not a crash: `Event: hang`, unresponsive for 31 s before sampling.

- Main thread: `QTimer` → `PyGILState_Ensure` → `take_gil` (waiting for Python's global lock) in all 11 samples.
- One worker (`QRunnable`): `onnxruntime … InferenceSession::Initialize` → `GraphPartitioner::Partition` →
  `CoreMLExecutionProvider::Compile` → Core ML compiling a model (`MLModel compileModelAtURL`, E5 AOT compile).

ONNX Runtime's Python binding keeps the global lock for the whole of `InferenceSession` creation. The session was
BiRefNet Lite (the 2.5 default subject model of Lens Blur) on the Core ML provider: 48 partitions are compiled
first and the session is then refused, because Core ML supports 5254 of its 6109 nodes and the app requires every
node on the GPU provider. The compile took 67 s on the hosted Apple silicon runner and 205 s on Mac Intel
(run 50586018330); on the M4 it had run for more than 31 s. Every Python slot, timer and paint of the window waits
for the lock that long. It is not related to the preview render running at the same time, and not to the
smooth-drag changes: any first use of Lens Blur after starting 2.5 did this on a Mac.

## Fix

`50f0610` (from `fix/2.5-package-smoke`, merged here): BiRefNet Lite no longer attempts Core ML / DirectML unless
the experimental Lens Blur GPU switch is on. The output is unchanged, because the CPU session was always the one
that ran.

## Sweep for the same class

The class: the interface thread cannot run, because a worker keeps the global lock inside one native call, or
because the interface thread does the work itself.

| Tool | What it does |
|---|---|
| `tone_relay/ui_watch.py` | A timer on the interface thread of every editor window. A tick more than 0.75 s late is recorded and logged with the running jobs. `TONERELAY_UI_STALLS=<file>` collects the stalls |
| `tests/lens_first_use_package_smoke.py` | The report's sequence on the packaged app in a fresh process: open a RAW, switch Lens Blur on while the first preview renders. Fails at a stall of 15 s |
| `tests/model_session_probe.py` | Creates every model session the app creates by itself, per provider it tries, and times it (each second is a second without a responsive window on first use). Fails at 15 s per model |
| `scripts/verify_beta_24.py` | Runs both on each packaged target and writes all stalls of the packaged checks into the receipt |
| `tests/test_ui_watch25.py` | 5 tests; one reproduces the mechanism with `ctypes.PyDLL` (a native call that keeps the lock) |

Static review of every session creation (`compute.inference_session`, `ai_masks`, `depth`, `denoise`, `lama`,
`portrait_matte`, `portrait_v2`): only depth, BiRefNet Lite and FFDNet try a GPU provider by themselves. No
`ctypes.PyDLL`; the native cores are `CDLL` (lock released). No session is created on the interface thread.

### Results, packaged apps (run 50645687948 @ `a2bd5f8`; raw: `benchmarks/results/lens-ui-hang-2.5-run-50645687948.json`)

The report's sequence (Lens Blur switched on while the first preview rendered: yes on all three):

| Target (hosted runner) | To the Lens Blur preview | Longest interface stall | Before the fix |
|---|---|---|---|
| Mac Apple silicon | 11.0 s | none over 0.75 s | 67 s Core ML compile with the lock held |
| Windows x64 | 17.8 s | 1.1 s | (DirectML refused in about 2 s) |
| Mac Intel | 15.3 s | 1.2 s | 205 s Core ML compile with the lock held |

Session creation, seconds with the lock held on first use:

| Model, provider | Mac Apple silicon | Windows x64 | Mac Intel |
|---|---|---|---|
| U²-Net subject, CPU | 0.03 | 0.08 | 0.06 |
| U²-Net sky, CPU | 0.25 | 0.17 | 0.40 |
| FFDNet denoise, GPU provider | 0.18 (Core ML, accepted) | 0.01 (DirectML, refused) | 0.93 (Core ML, accepted) |
| FFDNet denoise, CPU | 0.01 | 0.01 | 0.01 |
| **LaMa (AI repair), CPU** | **2.4** | **14.4** | **6.1** |

All stalls over 0.75 s recorded by the editor windows of the packaged checks (Lens Blur, Creative Rays + Lens
Blur, upgrade / rollback): 1 on Apple silicon (0.8 s), 3 on Windows (1.1–1.2 s), 10 on Mac Intel (0.8–1.2 s).
Every one is about one second during the first preview after a photo loads or while the window is being built.

### Findings left open

1. **LaMa, first AI repair after starting the app**: the CPU session creation keeps the lock for 2.4 s (hosted
   Apple silicon), 6.1 s (Mac Intel), 14.4 s (hosted Windows). Same mechanism as the report, shorter. Not changed:
   the lock cannot be released from Python during session creation; removing the stall means creating and running
   that model outside the editor's interpreter (a helper process, as `native_f` does for RAW, or ONNX Runtime's C
   API through `ctypes`). Owner decision. Not measured on a physical M4.
2. **About one second during the first preview after start** (0.8 s Apple silicon, 1.1–1.2 s Windows and Intel):
   once per start. Cause not isolated (first use of the GPU colour path and first native library loads are the
   candidates).
3. **Experimental Lens Blur GPU switch**: with the switch on, depth and BiRefNet Lite still attempt Core ML /
   DirectML, so the compile and the frozen window come back on a Mac. Not changed (Lens Blur GPU work).
4. The probe does not list Depth Anything V2 and BiRefNet Lite (it runs without the editor's model store); their
   first use is covered by the first-use check instead (both created on the CPU with no stall over 0.75 s on
   Apple silicon).
5. Developer machine (Linux, CPU only): all tests and smokes that open the editor, with the watch on: one stall of
   1.4 s, in a test's own teardown.

## Tests

- Run 50645687948 @ `a2bd5f8`: 451 tests passed on ubuntu-24.04, macos-15, macos-15-intel, windows-2022. All three
  packages built; **package verification completed and passed on all three** (hashes, launch, Native RAW, Lens
  Blur first use, session probe, Lens Blur, Creative Rays + Lens Blur with the in-package colour core assertion,
  20303 → 20490 upgrade and rollback). First time the smooth-drag colour core is confirmed active inside a package
  (arm64 macOS, x86-64 macOS, Windows).
- Run 50644434642 @ `2f54f5e`: one error on three runners, in the new `test_ui_watch25` (editor windows left over
  from earlier tests of the same process wrote to the same stall file). Corrected in `a2bd5f8`.
- Development machine: 451 tests in per-module processes, `qt_smoke`.

Not run: physical M4, RTX 3080.

## Reproduce

```
gh api -X POST repos/BC8051/ToneRelay-Studio/actions/workflows/beta-24.yml/dispatches -f ref=fix/2.5-lens-ui-hang
PYTHONPATH=. QT_QPA_PLATFORM=offscreen python -m unittest tests.test_ui_watch25 tests.test_birefnet_providers25
TONERELAY_UI_STALLS=stalls.jsonl <packaged python> tests/lens_first_use_package_smoke.py X-T5.RAF receipt.json
```

## Rollback

Revert the branch; no catalog, settings or export change. The stall watch only measures and logs.
