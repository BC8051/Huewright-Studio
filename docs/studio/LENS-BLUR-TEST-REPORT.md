# Lens Blur evidence

Linux x86-64, Python 3.12.16, AMD EPYC 9V74 virtual CPU. Installed repository requirements. Ran `PYTHONPATH=. python scripts/fetch_ci_subject.py`, `python scripts/fetch_raw_qa.py ../fixtures` and ModelStore.install with registered Depth Anything V2 Small FP32. Download digests verified. No Lightroom installation, native hardware or GPU evidence here. Use only pinned fixtures outside Git.

## Standalone engine

`python -m unittest discover -s tests -p test_lens_blur.py` ran 11 tests, all passed. Synthetic RGB16 and depth tests cover impulse response, clipping direction, highlight gating, front and rear occlusion, focus modes, depth direction, interpolation, cancellation, presets, visualization, correction replay, flat fields and tiled output. No model required. Large-frame performance and subjective image comparisons are separate checks.

## Local analysis and persistence

`python -m unittest discover -s tests -p 'test_lens*.py'` passed 16 tests. The five new cases include simulated missing model and inference retry, live and settled cache reuse, changed source, cancellation, explicit GDepth XMP orientation, edit serialization and an exact TIFF comparison with injected maps. Separately ran the verified FP32 and U²-Net-P models on the pinned backlit portrait (CPU, 350×518 depth, 320×320 probability). Q4, MODNet and BiRefNet Lite also passed registry installation checks. The window and cathedral URLs from lighting231 returned HTTP 401, excluded. Forest and portrait hashes matched.

## Qt workspace

Linux offscreen `python -m unittest discover -s tests -p test_lens_panel.py` passed three tests. Real MainWindow, simulated maps, two temporary photos, translated controls, range drag and numeric input, area and brush gestures, visual mode exit, history, reset and sync. The existing five tests in test_light_gizmo23.py passed. The clean checkout lacks the packaged icon, producing Qt null pixmap diagnostics. Native display acceptance is still required.
