# ToneRelay 2.0.0-beta.1 實測報告

2026 年 12 月 11 日。驗證環境為 Linux x86‑64、Qt 離屏、rawpy 0.28.0／LibRaw 0.22.2、ONNX Runtime 1.23.2。Intel 相依版本另以 Linux 的 rawpy 0.25.1／LibRaw 0.21.4 抽驗。測時為單次開發環境內壁鐘時間，包含解碼或推論等表列工作。原始相片沒有隨套件發布。

## 真實 RAW

| 相機及全尺寸檔 | 1320px Legacy | 1320px FP32 | 1320px LibRaw 對照 | FP32 全尺寸顯影 | 16-bit TIFF ＋ 線性 DNG 匯出 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Fujifilm X‑T5 RAF，7752 × 5178 | 3.071 s | 1.655 s | 12.882 s Markesteijn | 12.184 s | 16.484 s |
| Canon 70D CR2，5496 × 3670 | 1.219 s | 0.797 s | 1.521 s AHD | 6.452 s | 8.026 s |
| Sony a7R V 壓縮 ARW，9564 × 6376 | 2.735 s | 1.071 s | 3.172 s AHD | 18.485 s | 23.607 s |

九個真實相機 RAW 均可開啟。FP32 直接處理 X‑T5、70D 全尺寸和 a7R V 壓縮、未壓縮、大及中尺寸無損。70D mRAW／sRAW 及 a7R V 小尺寸無損經 Legacy 解碼。所有輸入檔前後 SHA‑256 相同。

以 Intel 版的對應 LibRaw 0.21.4 重現 X‑T5 回傳無效 CFA 索引後，加入檢查及重新開檔回退。同版單執行緒下，該 RAF 與兩張 70D 縮小 RAW 回退結果和直接用 Legacy 讀取逐像素相同。70D 全尺寸與 a7R V 壓縮 ARW 可在該版本進入 FP32。

三個全尺寸 TIFF 讀回均與應用程式顯影像素完全相同。相同影像寫入線性 DNG 再讀回，每通道最大差 6／65535。批次與單張使用一致的轉正設定。另驗證可續編 DNG 的負片設定、JPEG／PNG／WebP／PSD 匯出及多張參考的並行擬合。基準腳本全程記錄的峰值 RSS 約 3.93 GiB，包含複製檢查 TIFF／DNG 的測試陣列。

| 與 RawTherapee 5.13 參考顯影的距離 | Legacy 中位 ΔE00／SSIM | FP32 中位 ΔE00／SSIM | LibRaw 對照中位 ΔE00／SSIM |
| --- | ---: | ---: | ---: |
| X‑T5 | 3.09／0.950 | 3.69／0.825 | 3.06／0.949 |
| 70D | 2.67／0.966 | 2.72／0.958 | 2.63／0.966 |
| a7R V | 3.13／0.919 | 3.50／0.877 | 3.13／0.921 |

RawTherapee 參考為相同原檔以隨附 PP3 配方處理，再縮至同一解析度比較。這些值量測顯影外觀差距。誤差包括色調、構圖邊界及縮放。三台相機要建立可比較的色彩準確度，仍需實拍雙光源色卡和受控照明。X‑T5 的快速 FP32 預覽仍比 Markesteijn 有較大的細節差距。

## 推論、修復與流程

| 測項 | 實測 |
| --- | --- |
| 部分截斷的合成 RAW 高光 | 6,595 個部分截斷像素，4,609 個具可用鄰域估算。部分截斷區線性 RMSE 從 0.1644 降至 0.1499。另有單元測試確認全通道截斷及未截斷通道維持原值。 |
| FFDNet RGB CPU 推論 | NASA 示範圖加入已知隨機噪聲後，PSNR 27.98 → 36.58 dB，SSIM 0.657 → 0.899，1.214 s。 |
| LaMa CPU 修補 | 在合成斜線及色彩背景上遮擋橢圓區，區內 RMSE 0.4600 → 0.0201，6.293 s。這個案例有可比較的真值。 |
| 白色假髮公測照 | 偵測一張臉，修改 28,861 個預覽像素，遮罩外 0 個像素改變。CPU 去雜毛 16.328 s，另計臉部及人物分析 0.446 s。 |
| 階梯旁假髮公測照 | 偵測一張臉，修改 2,351 個預覽像素，遮罩外 0 個像素改變。CPU 去雜毛 3.424 s。人像兩張都缺少無髮絲真值，因此無法以 PSNR 判定殘影或背景自然度。 |
| 深度推論 | 同一張人像 518 × 350，FP32 再次 0.349 s，Q4 再次 0.384 s。兩者相對深度 MAE 0.0355。校驗、匯入和回滾均通過。 |
| 模型中心下載 | 從已保留的 131,072 bytes 繼續下載 U²‑Net‑P 至 4,574,861 bytes，校驗通過後啟用。移除本機版後可使用內附版。 |
| Qt 及編輯相容性 | 11 項自動回歸通過。Qt 離屏測過開檔、底片 A/B、套用、Undo／Redo、還原、RAW 新舊引擎及關閉。 |

## 封裝與驗證界線

Windows ZIP 檢查 x64 PE、Python、Qt、DirectML、解碼器及原始碼內容。兩份 Mac ZIP 重新 ad-hoc 簽章並檢查 Mach‑O 架構、連結、CodeDirectory 頁雜湊、資源封印、Qt 框架連結與 ZIP 完整性。

本輪使用 CPU 和 Linux 離屏環境。真實 Mac／Windows 上的啟動、Metal／Core ML／ANE／CUDA／DirectML、RTX 3080 與 Apple Silicon 速度和輸出一致性需另在對應裝置驗證。Lightroom、Capture One、Photoshop、DxO、Retouch4me、Negative Lab Pro、Aftershoot 及其他商業軟體未執行同圖盲測。

## 重現

```sh
python -m unittest discover -s tests -v
QT_QPA_PLATFORM=offscreen python tests/qt_smoke.py --raw /path/to/photo.CR2
python -m pip install scikit-image==0.26.0
python tests/benchmark.py --raw /path/to/XT5.RAF /path/to/70D.CR2 /path/to/a7RV.ARW \
  --portrait /path/to/portrait.jpg --full XT5.RAF 70D.CR2 a7RV.ARW \
  --rawtherapee /path/to/rt-rendered-tiffs --depth-weights /path/to/onnx --report benchmark.json
```

從專案目錄執行測試時，若環境未安裝 `tone_relay`，請先將此目錄加入 `PYTHONPATH`。完整輸出見 `docs/benchmark.json`。
