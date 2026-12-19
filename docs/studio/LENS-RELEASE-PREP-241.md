# Lens Blur · release preparation for the next Studio version (2026-12-20)

The owner asked for the six follow-up items to be done unattended (2026-12-20 00:20). Item 6, release preparation, is done first. **The version number is not changed**: the owner has not yet decided between 2.4.1 and 2.5. The build identity stays `2.4.1-gpu.3 · Build 20413` until then.

## Done

- **Failed option hidden.** 「邊緣保護＋漸進景深（實驗性）」 (`falloff = 2`) failed blind test 2, so its checkbox is hidden. It reappears only on an edit that already uses it, so that edit can be switched back. The engine path is kept, and old edits render unchanged.
- **Feature marker in saved edits** (`tone_relay/edit_state.py`).
  - An edit that uses any lens field newer than 2.4.0 (`auto_focus`, `falloff`, `subject_select`) is written with `features: {"lens": 2}`.
  - Edits that do not use them are encoded byte for byte as before.
  - This build knows `FEATURES = {"lens": 2}`. When the catalog loads an edit whose marker is higher, the status bar says that the edit came from a newer ToneRelay and that some settings cannot be shown here. It also asks the user to update before editing, so the newer settings are not overwritten.
  - Limitation: the already-released 2.4.0 cannot read the marker. An edit made with the new options and opened in 2.4.0 still shows the 2.4.0 result silently. Only later builds benefit.
- Tests: `tests/test_edit_features.py` (5); the panel test checks that the failed option is hidden.
