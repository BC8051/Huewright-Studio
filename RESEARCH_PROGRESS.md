# RAW Engine & AI Color Matching 3.0 · P0

Owner Codex RAW/Color · issue key raw-color-v3 · branch `research/raw-color-engine-v3`. Research only. Released reference [v2.3.0](https://github.com/BC8051/ToneRelay-Studio/releases/tag/v2.3.0) Build 20301 points to 0993c18d616a12d338710dd32d84f76c2177f2c9. GitHub latest release and tag checked. Base and starting remote SHA ba517cada2fa0a5017079428c0c4e1a8280d1192 is the studio/2.3.1 Lens Blur merge. Only __init__.py differs under tone_relay between those two trees. The default branch main is older. No application, release or Lighting Lab edits.

## 結論與交接

- [RAW 研究庫](docs/RAW_ENGINE_RESEARCH_DATABASE.md) 及 [樣本矩陣](RAW_COMPATIBILITY_MATRIX.json) 記錄三份本輪實測與十六份歷史樣本。四執行緒順序實驗在一份 X-T5 RAF 與單執行緒基準一致。沒有更換產品內的 LibRaw。
- [色彩契約](COLOR_SCIENCE_RESEARCH_DATABASE.md) 及 [追色研究庫](AI_COLOR_MATCHING_RESEARCH_DATABASE.md) 分開記錄可重複性、風格誤差及人物保留。A 不適合自動整合。B 僅建議繼續做可調的語意保護測試。
- [實驗索引](EXPERIMENTS.json) 對應七組實驗與十六份結果。[模型清單](MODEL_CANDIDATES.json) 將本機實測與文獻候選分開。安裝研究依賴後，執行 `python -m research.raw_color_v3.verify` 核對記錄，無需下載資料或模型。重新量測請依下方指令使用新輸出檔。
- Recorded issue key raw-color-v3 in the branch task ledger. The shell had no GitHub write credentials. Each checkpoint used the connected GitHub Git API with an expected parent. Full tree digests matched the local tree before ref advancement and after remote fetch. No forced updates. The ledger records the previous verified SHA to avoid self-reference. Verify the tip with `git ls-remote origin refs/heads/research/raw-color-engine-v3`. Six prior experimental checkpoints verified. No pending source changes on other worktrees in this environment.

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

### RAW22, normalized inputs and repeatability

```bash
export PYTHONPATH=. OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=2
D=benchmarks/results/raw-color-v3
python benchmarks/raw22.py --revision ba517cada2fa0a5017079428c0c4e1a8280d1192 --raw ../fixtures/{X-T5.RAF,a7RV-lossless-large.ARW,70D-full.CR2} --report ../raw22-new.json --legacy --verify-export
python -m research.raw_color_v3.ingest ../fixtures > ../ingest-new.json
python -m pip install --target ../oldlib --no-deps rawpy==0.25.1
export OMP_DYNAMIC=FALSE
run_repeat() { OMP_NUM_THREADS="$1" python -m research.raw_color_v3.repeat ../fixtures/X-T5.RAF "../$2-$1.json" ../fixtures/fixed.tif "${@:3}"; }
run_repeat 1 0222 --freeze
run_repeat 4 0222
for n in 1 4; do PYTHONPATH=../oldlib:. run_repeat "$n" 0214 --modes unpack legacy blend clip half linear; done
```

Bash, new outputs and scratch TIFF required. [Full results](benchmarks/results/raw-color-v3/raw22.json) · [sensor metadata](benchmarks/results/raw-color-v3/ingest.json). All six renders round-trip RGB16 exactly through TIFF. Rendered linear DNG reopens within 6 codes. Original digests preserved. 1320 px preview against reduced full output, FP32 / Legacy PSNR dB, X-T5 48.681 / 46.093, ILCE-7RM5 28.482 / 41.494, 70D 31.208 / 39.427. Investigate Bayer preview phase reduction before changing defaults. No calibration verdict. Peak 3,913,856 KiB. Shared Linux AMD EPYC 9V74 CPU, overlapping tasks. Timings are diagnostic. All three 640 px FP32 frames contained negative components and survived +2/−2 EV exactly. None exceeded one at original exposure. Mode labels follow fixture records, not inferred from extensions.

[0.22.2 OMP1](benchmarks/results/raw-color-v3/repeat-0222-1.json) · [OMP4](benchmarks/results/raw-color-v3/repeat-0222-4.json) · [0.21.4 OMP1](benchmarks/results/raw-color-v3/repeat-0214-1.json) · [corrected Legacy trial](benchmarks/results/raw-color-v3/legacy-0214-1.json) · [OMP4](benchmarks/results/raw-color-v3/repeat-0214-4.json). One fresh process per build/thread setting, three independent opens per mode. First old-build comparison with the new TIFF failed shape validation (5184 vs 5178 rows). The comparator now records different shapes and skips only that cross-version subtraction. Repeated Legacy separately. Compare only like-sized trials within build.

On this X-T5, each build has repeatable unpack and LINEAR control. Default ProPhoto gamma 1 with Blend or Clip, half-size Blend and the Legacy application path all vary at 4 threads. At 1 thread every tested mode was exact. With LibRaw 0.22.2, four-thread Legacy runs 2 and 3 differ from the first at 3,921,666 and 3,906,493 pixels. Only 15,006 and 11,305 pixels exceed 257 codes in any channel. Half-sized linear ProPhoto differences exceed that threshold at 553,377 and 559,699 pixels. Native ToneRelay FP32 rendered hashes match across all six trials. Never extrapolate to other builds or substitute the LINEAR control as a default. The 7752×5178 frozen reference is uncompressed sRGB16 TIFF (explicit convention, no embedded profile), SHA-256 b763932ae5ca4b850b5cf46d9b7f97cc91a88d4d627d574e35fb764368b69471.

### Learned reference proposal A · reject automatic use

Use `python -m pip install -r research/raw_color_v3/requirements.txt`. The [v2.3.0 source package](https://github.com/BC8051/ToneRelay-Studio/releases/download/v2.3.0/ToneRelay_2.3.0_Source.zip) was downloaded and SHA-256 verified. Its portrait asset matches SOURCE_ASSETS.json and the upstream ONNX at 6db8421a7150ac20558f2c24675078eb3a1a04d0. Offline inference after staging.

```bash
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python -m research.raw_color_v3.stage ../source.zip
for n in 1 4; do OMP_NUM_THREADS=$n python -m research.raw_color_v3.evaluate frozen ../fixtures ../frozen-$n.json; done
python -m research.raw_color_v3.evaluate paired ../fixtures ../paired.json
python -m pytest -q research/raw_color_v3
```

[OMP1](benchmarks/results/raw-color-v3/frozen-1.json) and [OMP4](benchmarks/results/raw-color-v3/frozen-4.json) — all eight fresh 960 px resizes, foreground inference, reference fits and explicit preview renders from the same fixed TIFF match across thread groups. Single-process cold run plus three warm calls each. This is a color replay, not a Lens Blur or GPU test. Eight unit tests passed including a CIEDE2000 verification vector, zero strength, immutable input, independent repeated rendering, equal RGB at protected and unprotected positions, failed model lookup and bounds.

[Paired results](benchmarks/results/raw-color-v3/paired.json). One COCO 872 photo and three CC0 RAW-derived references, no training overlap. Two independent known linear RGB looks plus identity, each under three single-reference conditions, consensus and an adverse reference. Manually chosen face, arm, shirt and cap interiors have original RGB as target. Tree and grass interiors have the known graded target. Pixels outside those boxes have no assigned target. For the ten nonidentity setups, averaging the two background ROI medians per case and then cases, ΔE00 was 6.553 unchanged, 5.400 for scene22, 7.868 for the masked learned preview. The learned auto gate accepted an opposing minority in one case, ignoring the intended majority. It also false-triggered on identity. Reject this estimator for production. The semantic union preserved the four interior controls, warranting an independent ablation with the original fitter. This evidence is extremely small and correlated. No success rate or probability.

The private example is a cropped screenshot with no paired goal. Use `python -m research.raw_color_v3.evaluate private /path/to/image.png ../private.json` with the original 1659×1176 file. Keep its outputs off GitHub. The reference rectangle excludes overlay icons. Assume encoded sRGB. No camera calibration or absolute accuracy inference.

### Standalone LibRaw interventions

See [mechanism, results and limitations](docs/RAW_ENGINE_RESEARCH_DATABASE.md#x-t5-reproducibility--controlled-source-experiment). Use a clean disposable checkout with g++, make, zlib headers and OpenMP. The second run includes both original control variants. No local library installation or environment-wide thread change.

```bash
git clone --branch 0.22.2 --depth 1 https://github.com/LibRaw/LibRaw.git ../libraw-p0
python -m research.raw_color_v3.intervention ../libraw-p0 ../fixtures/X-T5.RAF ../wave-new.json
```

### B · hold the scene22 cube fixed and vary only the mask

```bash
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 QT_QPA_PLATFORM=offscreen
python -m research.raw_color_v3.guard ../fixtures ../guard.json
python -m research.raw_color_v3.holdout ../fixtures ../holdout.json
python -m research.raw_color_v3.proof ../upload/image.png ../private-comparison.png
python -m pytest -q research/raw_color_v3 tests/test_{color22,raw22,engine2,export22}.py
```

The optional last image comparison needs the original private screenshot and Noto Sans CJK TTC. No private image or output is tracked. The reproduction paths above use fresh output names. [B results](benchmarks/results/raw-color-v3/guard.json) verify all 15 scene22 pixel digests against the A experiment before comparing. The 10 nonidentity cases use the same COCO 872 target and ten reference setups. For each ROI measure pixel ΔE00 median then average equally across ROIs and setups. Relative to intended preserved subject boxes, 4.1051 → 0.0000. The worst ROI P95 was 13.1924 → 0.0000. Background error was 5.4004 → 5.4011 and worst ROI P95 was 11.9116 → 11.9817. Identity-case background drift remains 2.7169. Small interiors cannot certify edges. A zero result reflects fully protected pixels. Treat subject protection separately from extraction quality.

[Second subject](benchmarks/results/raw-color-v3/holdout.json) uses NASA Eileen Collins via scikit-image 0.26.0 and two different channel curves. See [fixture provenance](https://scikit-image.org/docs/0.26.x/api/skimage.data.html#skimage.data.astronaut). The cool edit shifts face/hair/suit interior medians by 7.1202 on average before protection vs 0 after. If the photographer intended to recolor that person too, the same intervention worsens the error from 3.9361 to 4.9389. Provide a user control. The ONNX card specifies [0,1], the current repository uses [-1,1]. Both were tested on the small public sample. Neither justifies a global normalization change.

44 scoped tests plus three subtests passed on Linux. A pytest plugin deprecation warning remains. The 33³ and 64³ global components reloaded within 1e-7 per cell and produced internal look payloads. Existing .cube and look readers reject 65³. No Lightroom import or spatial-mask parity claim.

## AI Color Matching P1 continuation

Branch `research/color-matching-v3-p1` from `ab2af906536a38172a3a4c20dcf5f4a0490472e4`. Color matching only; no `tone_relay/`, RAW decoder, Metal or Lens Blur changes. See [P1 report](research/color_match_p1/README.md) and `python -m research.color_match_p1.verify`. P0 receipts above remain unchanged and verified (16/16); P0 B was reproduced numerically on a different CPU (`benchmarks/results/color-match-p1/p0_rerun.json`).
