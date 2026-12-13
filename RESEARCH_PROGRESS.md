# RAW Engine & AI Color Matching 3.0 · P0

Owner Codex RAW/Color · issue key raw-color-v3 · branch `research/raw-color-engine-v3`. Research only. Released reference [v2.3.0](https://github.com/BC8051/ToneRelay-Studio/releases/tag/v2.3.0) Build 20301 points to 0993c18d616a12d338710dd32d84f76c2177f2c9. GitHub latest release and tag checked. Base and starting remote SHA ba517cada2fa0a5017079428c0c4e1a8280d1192 is the studio/2.3.1 Lens Blur merge. Only __init__.py differs under tone_relay between those two trees. The default branch main is older. No application, release or Lighting Lab edits.

## Gap audit before experiments

- The RAW 2.2 report already separates algorithm paths and includes real samples. The compatibility fixture field “verified” refers to file provenance, even for HERO7 with a failed unpack. Preserve per-path errors and fallback. New claims require mode, digest, pipeline and version. No per-brand inference.
- raw_engine._reduced_counts subtracts black and floors negatives, scales by the largest valid span and applies WB. _fp32_scene interpolates and estimates partial highlights before camera_matrix. X-Trans previews develop native strips, Bayer reduces phases first. _libraw_scene passes through clipped 16-bit linear sRGB. Legacy raw_develop uses gamma 1 ProPhoto 16-bit, embedded preview and display mapping. The 2.2 Scene type alone cannot distinguish these precision histories. No measured spectral or dual-illuminant calibration.
- The Lens Blur report found variation before inference. Missing controls include exact unpacked samples, linear postprocess before display, different LibRaw builds, multiple thread counts, settings, spatial error extent and one fixed RGB16 TIFF for downstream tests.
- color.fit_match has aligned robust polynomial, distribution and scene routes. scene_match pools near neutrals over 6×6 tiles, compares hue groups, uses bounded monotone tone and robust multi-reference consensus. Its support score is uncalibrated. Similar hue may be unrelated material. A 33³ cube plus hue-based skin weight has no location. Re-fitting must use the immutable original. color22 reports ΔE76 on known grades and change on unrelated scenes. Add ΔE00, protected regions, abstention, a no-op comparator and a positive style control.
- color_gpu accelerates LUT application only. Current display LUTs, RGB-table XMP (lr_profile accepts 2–64), ICC-managed input, linearized rendered DNG and original sensor export have distinct domains. No spatial-mask equivalence through a global cube. ModelStore hashes assets separately. Reuse pinned CPU inference before new checkpoints.

## Reproduction

Use Linux x86-64, Python 3.12.16 and requirements.txt in an isolated environment. From repo root set PYTHONPATH=., QT_QPA_PLATFORM=offscreen, OMP_NUM_THREADS=1 and OPENBLAS_NUM_THREADS=2 for baseline diagnostics. Stage with `python scripts/fetch_ci_subject.py` and `python scripts/fetch_raw_qa.py ../fixtures`. Never commit private images, model files, local TIFFs or personal paths.

1. `python -m pytest -q tests/test_{color22,raw22,engine2,export22}.py` with pytest 9.2.0. First pass 33 passed plus one ModelTests failure before the U²-Net-P asset arrived. After SHA verification 34 passed plus 3 subtests. One pytest plugin deprecation warning. `python tests/color22_smoke.py` passed including repeated application, undo and redo, with offscreen icon warnings.
2. `python -m research.raw_color_v3.matrix` builds the status table from immutable historical receipts and, when available, this branch's measurements.

### Color22 replay and precision controls

```bash
git show v2.1:tone_relay/scene_match.py > ../scene21.py
D=benchmarks/results/raw-color-v3
python benchmarks/color22.py --baseline-scene ../scene21.py --output "$D/color22.json" --repeats 5 ../fixtures/{X-T5.RAF,a7RV-lossless-large.ARW,70D-full.CR2}
python -m research.raw_color_v3.cfa > "$D/cfa.json"
python -m pytest -q research/raw_color_v3/test_contract.py
```

[Color22 rerun](benchmarks/results/raw-color-v3/color22.json) using original source, three raw.pixls.us digests, five fits each. Known Bradford grade with two overlapping crops and an opposing outlier. Median pixel ΔE76 2.1 → 2.2, Fuji 1.809 → 1.460, Sony 4.548 → 1.652, Canon 3.508 → 1.499. This compares two older algorithms. Fuji differs slightly from the historic 1.420 result at the same input digest. Cause unassigned. Unpaired metric measures change only. All input bytes unchanged.

[Contract](COLOR_SCIENCE_RESEARCH_DATABASE.md) and [synthetic results](benchmarks/results/raw-color-v3/cfa.json). Four tests passed including all 65,536 codes, tagged domains, malformed values, orientation and 20 CFA trials. Compare 240×300 known FP32 truth, 10 px inset, one phase per layout. All sampled values retained. Edge reduced weave RMSE on X-Trans 0.1787 → 0.1250 and Bayer 0.1872 → 0.1127. Independent chromatic edges regressed 0.1607 → 0.2041 and 0.1549 → 0.2079 respectively. On X-Trans diagonal gray the P95 channel-error span worsened despite lower RMSE. Keep both comparators. These are stress patterns without an optical transfer function, not high-ISO or hair measurements.
