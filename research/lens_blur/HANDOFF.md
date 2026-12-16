# ToneRelay Lens Blur Lab · 續接

**F8（2026-12-17，研究版）**：分支 `research/lens-blur-f8`（從 F7 `ac734a5`）。先讀 [F8 報告](f8/REPORT.md)。消融結果：主瓶頸是 AI 深度形狀（比真值深度差 10 倍）；F5–F7 舊點選評測有偏差；hybrid 在 AI 深度下 −14%，但 61 MP 峰值 5.8 GiB。F7 原生核心的產品候選另見 PR #18。

**F7（2026-12-17，研究版）**：分支 `research/lens-blur-f7`（從 F6 `825de96`）。先讀 [F7 報告](f7/REPORT.md)、[預登記門檻](f7/GATES.md)、[帳本](f7/LEDGER.md)。可替換卷積後端 `tone_relay/lens_convolve.py`，預設仍是 OpenCV；`exact` 通過門檻，40 MP 127 s → 32 s，520 px 拖曳 30 ms。深度兩階段分塊不採用。沒有 GPU 效能、Lightroom 或盲評。

**F6（2026-12-16，研究版）**：分支 `research/lens-blur-f6`。先讀 [F6 報告](f6/REPORT.md) 與 [第三方授權](f6/THIRD_PARTY.md)。Renderer Arena 實測 R1、R2、F3、F5、BokehMe（CPU 移植）與 Dr.Bokeh 式獨立原型。結論：保留 R2 核心；主要瓶頸是深度；F6 候選為 R2＋matte 邊緣帶分層（`render_hybrid`）搭配 BiRefNet Lite。沒有 Lightroom 對照、盲評、GPU 或實體機驗證。

**F5（2026-12-16，研究版）**：分支 `research/lens-blur-f5`，從 F4 `2da67b2` 分出，獨立 worktree。先讀 [F5 報告](f5/REPORT.md) 與 [Lightroom 最小匯出清單](f5/LR_EXPORT_CHECKLIST.md)。新增選用的深度證據與局部透視平面（`tone_relay/lens_confidence.py`），以及多層前乘合成（`tone_relay/lens_multilayer.py`）。Studio 新增「多層景深合成（F5 研究版）」與「套用建議方向」。R1 預設不變，`research/lens-blur-engine-v2` 沒有改動。尚未通過 Lightroom 對照、盲評、實體 M4／RTX 3080 與 GPU 驗證。

最新桌面與測試為 [b6c0084](https://github.com/BC8051/ToneRelay-Studio/commit/b6c008431863bc78fbe7d1b432c78c6587a08d5f)，[GitHub Actions 四項通過](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49746045437)。以研究分支遠端 HEAD 續接，先讀 [F1–F4 交接、畫質、失敗、重播與回退](continuation/followup/REPORT.md)、[驗證狀態](TEST_REPORT.md)。正式 R1 不變。自動細件改善只在 BiRefNet Lite、MODNet 與進階 AI 深度同開時生效。雙層與斜面方向都需人工輸入。建議優先驗左角尖、逆光、透明度偏移與真實透視校準，不要用合成層深冒充自動模型。封存組保持未開封。

## E3 與先前基線

E3 舊版桌面程式固定在 [1e35ab0](https://github.com/BC8051/ToneRelay-Studio/commit/1e35ab0dd1f03ba2fcdc39ebdf36f280cb3af46b)。研究分支遠端 HEAD 另含最新重播工具與紀錄。另見[E3 成果](continuation/REPORT.md)、[預覽與 40 MP 性能](continuation/PERFORMANCE.md)、[分支測試](TEST_REPORT.md)和[隔離啟動與回退](continuation/INTEGRATION.md)。從專案根目錄執行 `python -m benchmarks.lens_blur_metrics` 可先核對已提交數據。

E3 的問題包括兩個舊斜面方向、透明框與多層交疊、角飾鋸齒和手杖末端。請使用新的物理標定開發對照，保持 30 景封存。DA3 兩個候選已測，未進 Studio。不可將離線光線積分與桌面近似混為一談。

**繼續使用 research/lens-blur-engine-v2，先處理 AI 斜面與細件。** 原生 Qt 已有可選的進階景深，保留 R1 預設。尚未提供 Mac、Windows 或 GPU App。沒有更新正式 Release。

| 入口 | 內容 |
|---|---|
| [畫質](LENS_BLUR_QUALITY_REPORT.md) · [測試](TEST_REPORT.md) | 固定對照、失敗案例、效能和平台邊界 |
| [架構](LENS_BLUR_ARCHITECTURE.md) · [研究](LENS_BLUR_RESEARCH_DATABASE.md) · [權利](MODEL_LICENSES.md) | 訊號契約、逐光線可見率、論文和權重處置 |
| [實驗](LENS_BLUR_EXPERIMENTS.json) · [效能](LENS_BLUR_BENCHMARKS.json) · [狀態](TASK_STATUS.json) | 雜湊、原始量測、未達標項目 |
| [Lightroom](LENS_BLUR_LR_COMPARISON.md) · [獨立驗收來源](holdout.json) | 固定 TIFF、盲評方法與實拍配對步驟 |

## 來源與隔離

起點為 studio/2.3.2 與 v2.3.2 的 `f05168e82cf0f208415b1396915064cb8e2d7af5`，包含 feature/231-lens-blur 的 `411ae27c76771ba9171b75a2253ca4937aa966f3` 和已合併 PR 13。第一輪工具與資料檢查點為 `0f4a866d32b1f7c25e28492ba04b99c72c07a05c`。這份文件的遠端 SHA 由分支查詢，避免在同一提交內記錄自己。以下在受信任的既有 clone 執行，所有輸出用新的空目錄，保留現有工作樹。

```bash
git status --short --branch
git branch -vv
git log --oneline --decorate -n 20
git ls-remote origin refs/heads/research/lens-blur-engine-v2 refs/heads/studio/2.3.2
git fetch origin research/lens-blur-engine-v2
git worktree add --detach ../lens-review FETCH_HEAD
cd ../lens-review
git merge-base --is-ancestor f05168e82cf0f208415b1396915064cb8e2d7af5 HEAD
git diff --exit-code f05168e82cf0f208415b1396915064cb8e2d7af5 HEAD -- requirements.txt
git diff --stat f05168e82cf0f208415b1396915064cb8e2d7af5 HEAD -- tone_relay
git log --oneline -15
```

在動手前讀根目錄 AGENTS.md。要接續修改時使用已分配且無未提交變更的研究工作樹。只有回放可使用 detached 工作樹。不要重設舊分支。陌生模型、原生核心及私人影像一律留在獨立私人環境。回退直接繼續使用既有正式 Studio，無圖庫遷移。

## 可重播指令

本地驗證 Linux x86_64、CPython 3.12.16，v2.3.2 requirements.txt SHA-256 為 ab92e67ef16fa5d9893eed5582bfc5eadd519d0c730ece2203c4fa9238135ce9。僅限原本核准的套件及模型。其他系統的完整 RAW 安裝另按該平台指引。只有核心測試時只需鎖定的 NumPy 2.3.5。

```bash
python3.12 -m venv ../lens-env
. ../lens-env/bin/activate
export PYTHONPATH=. QT_QPA_PLATFORM=offscreen OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
python -m pip install --only-binary=:all: -r requirements.txt
python -m pip check
python -m unittest discover -s tests -p 'test_lb2*.py'
python -m unittest discover -s tests -p 'test_lens*.py'
python -m research.lens_blur.baseline
python -m research.lens_blur.compare ../known --v2
python -m research.lens_blur.review ../known ../known.html
```

權重只在隔離的模型目錄安裝。五項來源與逐檔大小、SHA 見 [登錄快照](registered-models.json)。下面這一段才會連網取得登錄模型。離線可跳過，或把外部已核對檔案目錄以 `source=` 傳給 install。請勿指定 Studio 日常使用的模型位置。需要執行舊版整套測試時，在乾淨的研究 checkout 準備原有 U²-Net-P，絕不覆寫已存在的資產。

```bash
python - <<'PY'
from pathlib import Path
from shutil import copyfileobj
from tone_relay.model_store import ModelStore, DEPTH_FP32, DEPTH_Q4, SUBJECT, MODNET, BIREFNET
store=ModelStore(Path('../lab-models'))
for model in (DEPTH_FP32, DEPTH_Q4, SUBJECT, MODNET, BIREFNET):
    if not store.installed(model):
        store.install(model)
    assert store.installed(model)
path=Path('tone_relay/assets')/SUBJECT.bundled
if not path.exists():
    with (store.directory(SUBJECT)/SUBJECT.files[0].name).open('rb') as src, path.open('xb') as dst:
        copyfileobj(src,dst)
assert store.bundled_directory(SUBJECT)
PY
python -m unittest discover -s tests -p 'test_*.py'
python -m research.lens_blur.compare ../cross --models ../lab-models --q4 --v2
python -m research.lens_blur.ablation ../cross > ../ablation.jsonl
python -m research.lens_blur.focus_probe ../cross > ../focus.jsonl
python -m research.lens_blur.review ../cross ../charts.html
```

若持有研究資料包，可直接把已解壓的 charts 目錄代入最後三個指令，不需重跑模型。不要用 `python -O` 略過核對。不同 CPU 或函式庫的浮點結果可能不同，先比對輸入及版本，再記錄實際差異。

## 實拍、配件及效能

固定來源在 [原始相片基準](../../benchmarks/lens_blur_photos.py) 與 [RAW 樣本](../../scripts/fetch_raw_qa.py)。兩個既有入口會依原登錄來源連網，前者另跑原本七張基準。若已在本機備妥可跳過前兩個指令。之後皆離線。

```bash
python scripts/fetch_raw_qa.py ../images
python -m benchmarks.lens_blur_photos ../images ../legacy-proofs ../lab-models --size 512
python tests/lens_blur_smoke.py ../images ../lab-models
python -m research.lens_blur.photos ../images ../lab-models ../proofs
python -m research.lens_blur.photos ../images ../lab-models ../large --side 1200 --limit white portrait
python -m research.lens_blur.accessory ../proofs ../secondary
python -m research.lens_blur.attachment ../proofs ../connected
python -m research.lens_blur.attachment ../large ../large-connected
python -m research.lens_blur.attachment ../large ../rejected --unbounded
python -m benchmarks.lens_blur_crop_sheet ../large/white ../large-connected/white ../white.html
python -m research.lens_blur.bench --studio
```

裁切工具只接納已凍結的內容雜湊。跨機差異請另存新結果並核對，不能直接改寫舊數據。大尺寸速度測試在獨立程序且有足夠 RAM 時執行，不包含一般多層渲染。實機 ROI 和工具選項見 Lightroom 比較文件。

## 原開發目標與歷史檢查點

1. 不使用封存 H01–H30 調校。補有物理標定的道路與地板，分別測量幾何方向、焦段映射和光線重採樣誤差。以合成多個相距不同的人、髮絲和前景交叉測試散射方法。
2. 保留 512、1200 兩個白假髮對照，先處理角飾局部鋸齒與手杖末端，再做高解析裁切融合和多實例透明度。保護前景細節，但不能抑制合法的模糊前景覆蓋。
3. 取得授權和攝影參考後才試新模型。畫質與記憶體通過再做原生加速及獨立私人 Lab，優先 Apple Silicon。最後在解壓後的實機驗證，取得使用者畫質確認前不得發布。
4. 每個階段保留前一個已核對 SHA、命令、失敗、證據與恢復方法。需要續寫時先核對遠端。研究輸出與模型目錄位於 Git 外，可從以上流程重建，不要推送。

- d28229ae3365a5089cdac3d2362c37429395c9b5 · Lens continuation A0 · verified intake · Codex, research/lens-blur-engine-v2. Linux pip check, 22 NumPy tests and python -m benchmarks.lens_blur_intake ../lb-fixtures ../lb-cross ../photo-comparison passed. Matched all 54 existing outputs, 11 photo sources, RGB16 triplets and depth hashes. No change to R1. Preserve the separate studio worktree's staged removals. Next step — Compare an independently pinned DA3 export against V2, test perspective depth, then review occlusion and UI. No Lightroom reference in intake.

- 748f2cfcba9a8a5b91cccc4d2faf5ed204baf5ae · A1 · depth selection and surface geometry · Codex, research/lens-blur-engine-v2. Linux 26 optical and 34 lens tests passed. 92 model trials, 86 paired renders and 27 unchanged R2 pixel digests. V2 FP32 perspective MAE 0.010069 to 0.003702 on three new charts. DA3 Small helps floor and hurts edges. Keep V2. Shell push for intake lacked credentials. GitHub Git Data fast-forward plus fetched tree verification recovered it. Next step — See research/lens_blur/continuation/REPORT.md for replay. Work on occlusion and fine attachments, then integrate opt-in UI and run hosted tests.

- a8681953952883d1d2e616f660b8e2d20095fecb · B · portrait support and crop ablation · Codex, research/lens-blur-engine-v2. Three new detail tests passed. Ten more registered inputs and twelve portrait runs, including two size repeats. Full-frame and local ablations at 512 and 1200. The depth-supported matte recovers the staff and reduces antler loss. The crop variant damages the staff. Keep it offline only. Detail does not fix every edge. Part C optical work in engine.py, optical_checks.py and test_lb2_continuous.py is in progress outside this checkpoint. Next step — Replay research/lens_blur/continuation/REPORT.md. Validate fixed-sample radius correction and add optional Studio controls.

- 766b1f18952f0f91205d81784fa49b379f83e851 · C · continuous radius and highlight energy · Codex, research/lens-blur-engine-v2. 29 NumPy tests passed. 38 paired trials, visibility error below 7.52e-6. See continuation/optics.json. Truth slopes improve from 0.003221 to 0.002940. AI on the original two slopes stays unchanged. The two manual drags average 0.010993 using extra information. Next step — Integrate surface, matte, finite aperture and diagnostics into the existing Qt panel behind an opt-in version. Re-run benchmarks and compare observed limitations.

- af1795d45c4d1d566bc7c8f682a3c42f8cf6cf59 · D1 · opt-in Studio integration · Codex, research/lens-blur-engine-v2. Linux 29 optical tests, 44 lens tests, 74 chart rows, 23 photo runs and real Qt history, reopening, batch TIFF parity and source hashes passed. Same R1 checksums. Finer PSF improves known and perspective slopes. Alpha and ambiguous AI slopes remain weak. Review first-studio records in continuation/REPORT.md. Hosted a868195 passed all four jobs. Next step — Test mixed-pixel visibility, record stage timings and prepare private paired review. No merge or packaging.

- a62e7efdad288868eb3a9d4b6fbdea3011aba52c · D2 · layered output candidate · Codex, research/lens-blur-engine-v2. 224 tests, both real Qt paths, 74 chart renders and 23 matched photo inputs. D1 CI 49686140181 passed four jobs. True-depth partial MAE 0.029612 to 0.003645. FP32 partial 0.192977 to 0.116058. Two old slopes, transparent frame AI edge and real face preservation remain problematic. Next step — Inspect focus leakage, timing and review images. Keep R1 default.

- c636107bb1515569685bc2e70de8bcfc5ffb06b5 · D3 · focused object protection and latency · Codex, research/lens-blur-engine-v2. 226 Linux tests, true Qt input, 74 chart and 23 matched photo replays. D2 CI 49687005697 passed all four jobs. A weak matte could change a focused staff. Its 1200px U2-Net-P crop returned from 191.76 to zero. Restored foreground overlap after a transparent-frame regression. Fine mode initial preview 10 s. See continuation/PERFORMANCE.md. Next step — Confirm hosted coverage and ship a private offline review page with tagged TIFF inputs. Keep test catalogs separate.

- 6cfb63016f22dfabaeb57028a3657003b4c22c8f · E1 · isolated native test launcher · Codex, research/lens-blur-engine-v2. Hosted 49709021653 on 6cfb630 passed Ubuntu, macOS 26, macOS Intel and Windows. Intel optics only. 29 optical and 50 lens tests repeated locally. Started the lab twice and verified rejection of a foreign catalog. Use python -m benchmarks.lens_blur_studio with a dedicated directory. See continuation/INTEGRATION.md. Tools for full X-T5 and offline review still under validation. No application files changed after 6cfb630. Next step — Complete full-frame TIFF readback, review assets and restore instructions. Hardware and Lightroom signoff remain open.

- 65e0d9b34211cf48012a91de1f3b037db6fce843 · E2 · full-resolution geometry and native UI · Codex, research/lens-blur-engine-v2. 227 Linux tests, five live diagnostic views on one photo, two Qt batch parity checks, 11 opaque proxy pairs and full X-T5 ICC readback passed. 40,139,856 pixels. Wide 186.40 s vs bounded 91.78 s. Only 9 pixels differ by one RGB16 code. R1 still faster at 71.45 s. Separate inference, unpaired with Adobe. Retain both negatives and historical metrics. Next step — Confirm hosted tests on this revision and finish the offline reviewer, evidence links and handoff.

- 1e35ab0dd1f03ba2fcdc39ebdf36f280cb3af46b · E3 · development candidate and reproducible review delivered · Codex, research/lens-blur-engine-v2. Tested app 1e35ab0 passed all four hosted jobs in 49710489136. Intel optics only. Linux 227 total, 29 optical and 51 Lens subsets. Browser checked 39 items, 288 embedded choices and one mock import. ZIP, 33 RGB16 TIFFs, ICC, source audit, compile and pip check passed. Private HTML and 10-scene kit delivered. Check continuation/REPORT.md, PERFORMANCE.md, INTEGRATION.md and TEST_REPORT.md. Strong perspective and coverage gains. Old slopes, frames, overlap, fine accessories, speed and external validation still open. No new weights, product merge or release. Unrelated studio worktree untouched. Next step — Resume research/lens-blur-engine-v2 at its remote HEAD, keep R1 default and use the isolated catalog. Calibrate physical sloped surfaces and obtain actual Lightroom matches before sealed review and hardware validation.

- 266be7957ff66861542981a7b299ef388a0e1633 · F1 · opt-in portrait detail · Codex, research/lens-blur-engine-v2. Linux 230 tests OK. E3 replay 74 charts and 58 photo outputs exact. F1 preserves all charts and 46 R1/U2 photo outputs. See research/lens_blur/continuation/followup/REPORT.md. Right antler 2107 to 775, face 46 to zero. Left tip and backlight defects remain. Next step — Separate plane direction from front coverage, validate paired geometry and cross-platform behavior.

- baa741af389f3c1ff7864679fc452687d8db7723 · F2 · separate portrait and backing plane in the native editor · Codex, research/lens-blur-engine-v2. Linux 235 tests OK, 21 guided probes, 12 F1 portraits reverified, two-photo Qt TIFF replay exact. F1 CI 49734416564 passed. See continuation/followup/REPORT.md. Reduced transparent-frame edge error with manual depths and registered alpha. One-pixel shift and backlight regressions retained. Next step — Evaluate ambiguous depth, inspect real failures, verify hosted F2 and deliver offline comparisons.

- 605753649fd22521ad0f07ac8c35adde2021cfc9 · F3 · full-frame projection and direction uncertainty · Codex, research/lens-blur-engine-v2. Linux 237 tests and two-image editor and export passed. 24 model-chart checks and 23 FP32 photo checks. F2 run 49745241768 passed. No automatic direction override. Short-line manual extension lowers slope errors, reverse fails. See continuation/followup/REPORT.md. Next step — Recheck hosted source and assemble the visual and failure review.

- b6c008431863bc78fbe7d1b432c78c6587a08d5f · F4 · private inspection and replay delivered, research only · Codex, research/lens-blur-engine-v2. Studio b6c0084 verified on Linux and CI 49746045437. All 74 chart and 58 photo outputs reproduced. 41-entry offline viewer and 100 RGB16 TIFFs verified. See research/lens_blur/continuation/followup/REPORT.md. Manual planes help ordered scenes but can keep bystanders sharp. No Lightroom, hardware or package acceptance. Next step — Keep R1 default. Check calibrated geometry, left tips, alignment and backlighting on development data. Preserve the 30 sealed scenes and isolated catalogs.

- F5 · research/lens-blur-f5 · Claude agent. Multi-layer compositing, depth evidence and replay. Linux CPU, CPython 3.12.3, ORT 1.23.2. Lens tests 125 plus 11 new F5 tests pass. F4 0.081010/0.003225 reproduced exactly; the gap is slope order/direction (unidentifiable on those two charts), so they are flagged for user correction. Local plane: dev-floor-person 0.006263 to 0.001953. Automatic layered mean MAE over 12 failure scenes 0.017962 vs F3 0.018154 (7/12 better). White left tip worse (5349 vs F1 4121). X-T5 40 MP F5 344 s. Kits verified (100 + 33 TIFF). No Lightroom output, blind review, GPU or physical hardware. Next step — obtain the three LR exports in f5/LR_EXPORT_CHECKLIST.md, fix left-tip occlusion, then sealed blind review. Remote SHA in TASK_STATUS.json.

- F5.1 · research/lens-blur-f5 `ddb0ae0` · Claude agent. Ordered backing slices and guided backing depth. White left tip 5349.3 to 4197.1 (F1 4121.1). Six scenes rise by 1e-6 to 1.8e-5; listed in f5/REPORT.md.
- F6 · research/lens-blur-f6 · Claude agent. Renderer Arena in three stages (truth inputs, shared model inputs, one input changed at a time). Mean MAE: truth inputs R2 0.001722 and F5 0.001718 best, BokehMe 0.009421; model inputs all renderers 0.0228 to 0.0272; true depth halves the error. Candidate R2 + band-limited F5 layering with BiRefNet Lite matte at 0.019656 against R2 0.023908. 78 to 80 % of render time is cv2.filter2D. 252 tests OK. Next step — Lightroom exports, sealed blind review, a convolution backend with GPU validation on real hardware.
- F7 · research/lens-blur-f7 · Claude agent. Pre-registered gates, then replaceable convolution backend. exact (span/direct64) max 1 code on X-T5 520 px to 61 MP and 41 kit renders; fft rejected (679 codes after coverage division), float32 direct rejected (4 codes). X-T5 40 MP 127 s to 32 s, 1560 px 6.2 s to 1.10 s, drag 87 to 30 ms on 2 cores. WGSL kernel correct on llvmpipe only. Two-stage tiled depth worse for hybrid (0.019887 vs 0.019656); flip TTA helps R2 3.5 %. 260 tests (259 OK, 1 expected skip). Next step — physical GPU and native packaging, real-photo depth review, Lightroom exports.
