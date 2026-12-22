# 2.5: LaMa's session in a helper interpreter (first AI repair froze the window)

Branch `fix/2.5-lama-worker` from `fix/2.5-raw-open-gil` @ `03220ac`. Owner: Claude, 2026-12-22 (owner go-ahead
11:49). Ledger: `TASK_STATUS.json` → `lama_worker_25`.

## Problem

ONNX Runtime's Python binding keeps the interpreter lock for the whole of `InferenceSession` creation
(`LENS-UI-HANG-2.5.md`). LaMa's session takes 2.4 s (hosted Apple silicon), 6.1 s (Intel) and 13-17.7 s (Windows) to
create, so the first AI removal or repair after the app started froze the window that long, and the Windows package
check (`tests/model_session_probe.py`, limit 15 s) failed on it in runs 50819592743, 50822432750 and 50950863280.
Here (Linux, 2 vCPU, lama_fp32.onnx): creation 7.4 s with the lock held for all of it.

## Change

- `tone_relay/lama_worker.py`: a script run as `python -I -B -X utf8 -X faulthandler lama_worker.py` (the pattern of
  `native_f_worker.py`). It creates the LaMa session with exactly the options `lama.py` used (CPU provider,
  4 intra-op threads, 1 inter-op, `ORT_ENABLE_BASIC`) and answers `open` / `run` / `exit` requests over a framed
  stdin/stdout protocol (JSON header + raw float32 arrays). It imports only json, math, struct, sys, numpy and
  onnxruntime.
- `tone_relay/lama.py`: `_open_session` returns a `_WorkerSession` (same `get_providers` / `get_inputs` /
  `get_outputs` / `run` surface as an `InferenceSession`), so the provider check, the model contract check, the
  one-rebuild retry policy and every test that patches `_open_session` work unchanged. Waiting on the pipe does not
  hold the lock. A model error comes back under ONNX Runtime's own class name (`InvalidProtobuf`, …), because the
  retry policy reads `type(error).__name__`. A worker that dies is an ordinary failure (rebuilt once). Sessions that
  are dropped close their worker.
- Fallback: if the helper interpreter cannot start or cannot import ONNX Runtime, the session is created in this
  process as before (logged once). `TONERELAY_LAMA_WORKER=0` forces the old path.
- `tests/model_session_probe.py`: the LaMa row now opens the app's own session (`lama._open_session`) on a worker
  thread and reports the longest time this interpreter's lock was unavailable, plus the wall time.

## Evidence (Linux x86-64, 2 vCPU, CPython 3.13, ORT 1.23.2, pinned lama_fp32.onnx 1faef530…)

| | In process (before) | Worker (after) |
|---|---|---|
| Longest interface stall during the first repair | 10.49 s | 0.024 s |
| First repair (session + inference) | 25.43 s | 25.41 s |
| Second repair | 15.40 s | 13.22 s |
| Output (sha256 of the float32 result) | f2d30739c8c791bc | f2d30739c8c791bc |

`model_session_probe.py` with that model as `assets/lama.onnx`: LaMa lock held 0.01 s, wall 8.44 s.
`tests/test_lama_worker25.py` (6 tests; the model comparison runs when the bundled weights are staged, as in CI),
`tests/test_lama231.py` 8/8. Full discover: 523 tests; the 12 failures and errors of the base commit (missing demo
asset, models and native cores in this workspace) and one timing assertion under load (`test_heif_thumb24`, 0.27 s
> 0.25 s; passes 3/3 alone).

## Hosted run 50973133673 (3a6e80b)

- Attempt 1: macos-15-intel could not download the RawPy source (DNS error on the runner); macos-15 failed
  `test_lens_panel.test_single_lens_export_cancel` (the export finished before the cancel click). Failed jobs re-run:
  all four test jobs passed. (Run 50970027227 on 0470f6d was cancelled after a Windows-only test fix.)
- Packages, model probe in the installed app (LaMa row = interpreter lock held / wall):

| Package | LaMa lock held | Wall | Result |
|---|---|---|---|
| Mac_AppleSilicon | 0.06 s | 2.97 s | passed |
| Mac_Intel | 0.04 s | 7.47 s | passed |
| Windows_x64 | 0.01 s | 14.91 s | passed (first complete Windows package verification of 2.5 since the probe was added) |

## Not verified

- The owner's M4 (first AI removal after launch: the window should stay
  responsive while the model loads).
- Memory: the worker holds the session in its own process (same size as before, now outside the editor). It ends
  when the session is dropped (model change, failure, `clear_session`) or the editor exits (its stdin closes).

## Rollback

`TONERELAY_LAMA_WORKER=0`, or revert the branch.
