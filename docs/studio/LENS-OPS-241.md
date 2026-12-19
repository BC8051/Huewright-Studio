# Lens Blur · operations and speed (2026-12-20, unattended)

Item 5 of the owner's follow-up list.

## Inventory (before changes)

- **Click-to-focus already exists:** 「點選或框選」 sets the focus from a click or a box. Edge-aware 「清晰／模糊」 brushes with 「自動遮罩」 exist too.
- **Analysis results were only kept in memory**, for at most 3 photos in the preview. **Export did not use any cache**, so every export ran the depth model, the subject model (BiRefNet ~12 s on a 2-core CPU) and face detection again. Reopening the app repeated all of it.

## Done: on-disk analysis cache

- `lens_analysis.configure_analysis_cache(folder)`. The app uses `<app data>/lens-analysis`, capped at 800 MB; the least recently used entries are removed first.
- Each stage is a separate entry: depth, subject probability, portrait alpha and faces.
  - Key: SHA-1 of the analysis sample (the 1560 px frame the models see), the model version, and the GPU request.
  - Changing subject selection (v1 ↔ BiRefNet) therefore reuses the depth.
- Writes are atomic (temporary file, then rename). An unreadable or corrupt entry is recomputed. Results stay on the user's computer.
- Effect: preview, export and a later session of the same photo run each model once. The time saved per photo is the model time. On owner hardware: 未驗證.
- Tests: `tests/test_lens_analysis_cache.py` (4). `test_lens_workflow` turns the cache off where it counts model calls.

## Not done, with reasons

- **BiRefNet on Core ML / DirectML.**
  - Core ML and DirectML sessions refuse BiRefNet unless CPU fallback nodes are allowed. That relaxed mode was only ever enabled behind the shelved GPU switch.
  - Whether it is faster or correct cannot be measured here (no Mac or Windows GPU). After the GPU round's results (slower than the CPU on both machines), it should not ship unmeasured.
  - Proposal: add a BiRefNet timing line (CPU vs Core ML / DirectML) to the existing acceptance kit for the owner to run.
- **Peak memory of parallel tiles (+50 %).** Parallel tiles are already sized by available memory and retry on out-of-memory, so no change here. The OOM-killed processes during this session were this workspace's own concurrent research jobs, not the app.
