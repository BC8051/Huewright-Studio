# Lens Blur evidence

Linux x86-64, Python 3.12.16, AMD EPYC 9V74 virtual CPU. Installed repository requirements. Ran `PYTHONPATH=. python scripts/fetch_ci_subject.py`, `python scripts/fetch_raw_qa.py ../fixtures` and ModelStore.install with registered Depth Anything V2 Small FP32. Download digests verified. No Lightroom installation, native hardware or GPU evidence here. Use only pinned fixtures outside Git.

## Standalone engine

`python -m unittest discover -s tests -p test_lens_blur.py` ran 11 tests, all passed. Synthetic RGB16 and depth tests cover impulse response, clipping direction, highlight gating, front and rear occlusion, focus modes, depth direction, interpolation, cancellation, presets, visualization, correction replay, flat fields and tiled output. No model required. Large-frame performance and subjective image comparisons are separate checks.
