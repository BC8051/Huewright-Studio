# ToneRelay 2.2 實機驗收 / Hardware validation

解壓縮完整安裝包。Mac 雙擊「Run_Full_Validation_Mac.command」，Windows 雙擊「Run_Full_Validation_Windows.cmd」。驗收使用包內 Python、Qt、LibRaw 與 ONNX Runtime，完成後在 Finder 或檔案總管顯示「ToneRelay-Validation」資料夾內本次測試的 JSON。請將不同機身、曝光和細節的合法 RAW 樣本放在啟動腳本旁的「validation-raw」資料夾，或使用參數挑選。驗收會把另存影像及測試編輯資料放入暫存目錄，計算 RAW 測試前後的 SHA-256。

Extract the full package, then double-click the Mac or Windows validation launcher. The launcher uses the packaged runtime and reveals the JSON report in the **ToneRelay-Validation** home folder. Add RAW specimens that you may use in a sibling **validation-raw** directory, or pass file paths explicitly. The tool makes no downloads, writes edits to a temporary catalog, and checks the source hashes after processing.

## 測試內容 / What is measured

| 報告欄位 | 實際執行 |
| --- | --- |
| runtime, hardware | Python、Qt、NumPy、rawpy、LibRaw 版本與可取得的 CPU、RAM、顯示卡、驅動資訊。 |
| tetrahedral_lut | 對同一張圖和非恆等 LUT 執行 CPU 與程式自選運算路徑，記錄實際 dispatch 後的介面卡和數值差異。 |
| onnx_depth_cpu, onnx_depth_auto | 對同一張示範圖用 Depth Anything V2 Small 真實推論，記錄已執行運算節點的 ONNX Runtime provider、尺寸、NaN／Inf 檢查、冷啟動與暖機時間。 |
| model_switch_and_rollback | 選取 SHA-256 校驗後的 Q4 權重並推論，量測深度圖差異，回滾至原先使用的模型。 |
| qt_edit_export_undo, qt_close | 用獨立 Qt 工作階段開圖，調整光影，核對 16-bit TIFF 的像素與 ICC，再驗證撤銷、重做、編輯資料持久化及關閉。Qt GUI 採離屏執行。 |
| real_raw | Legacy 預覽、FP32 預覽和全尺寸 16-bit TIFF，核對 ICC、像素尺寸、CFA 與來源 SHA-256。比較縮小後的匯出與預覽，用 RMSE 和最大絕對差記錄差距。 |
| device_evidence | 用硬體清單及實際執行證據區分 M4 Metal LUT、Core ML 推論、RTX 3080 CUDA、DirectML，目前能取得的 VRAM 為 NVIDIA 裝置層級快照。 |

「pass」適用於所執行的案例，GPU 或實機門檻另看 **device_evidence**。已安裝的 provider 和實際執行的 provider 分別記錄。Core ML 運算記錄證明該段由 Core ML 承接。它不具備 ANE 或 GPU 的晶片計數器。RTX 3080 CUDA 證據要求 Windows、單一可辨識的 RTX 3080 及真正的 CUDA 節點記錄。DirectML 證據單獨列出。程式不會在驗收時安裝 GPU 驅動或額外 runtime。記憶體高水位屬於驗收程序，VRAM 快照屬於全裝置。報告不包含相片本身、圖片名稱或主機序號。可識別的本機路徑會從測試錯誤中替換。

A case can pass on CPU. Check **device_evidence** for the tested accelerator and target machine. Installed providers, session providers, and executed node providers are separate fields. Core ML execution does not establish ANE or GPU occupancy. DirectML execution does not establish CUDA use. NVIDIA memory snapshots are device-wide, and peak resident memory counts process RAM. Depth timings include profiling overhead and two warm samples. RAW preview comparisons are measured differences and require calibrated references to claim color accuracy.

## 壓力驗收 / Stress options

Use a directory with at least 500 supported photographs and 100 distinct RAW files. The batch develops each RAW at full size before limiting the temporary JPEG output to 2048 pixels. Add individual 40 or 61 MP RAWs to see full-size TIFF save and read-back. Replace the example paths with approved local fixtures.

Mac

~~~sh
./Run_Full_Validation_Mac.command --raw "/path/40mp.RAF" --raw "/path/61mp.ARW" \
  --catalog "/path/photo-library" --batch-count 100 --stress-minutes 120
~~~

Windows PowerShell

~~~powershell
.\Run_Full_Validation_Windows.cmd --raw "D:\QA\40mp.RAF" --raw "D:\QA\61mp.ARW" --catalog "D:\QA\Library" --batch-count 100 --stress-minutes 120
~~~

Use a separate run with **--batch-count 100 --cancel-after 3** to exercise cancellation between exports. The long run cycles through the photo list, repeats adjustment/undo/redo, and logs periodic process memory. The report records actual work counts and whether 500 photos, 100 exports and two hours were reached. Add **--report-dir** to choose another output folder. JSON checkpoints are committed before and after each case. A process crash can leave the interrupted case marked **running** in the last checkpoint.

## Evidence limits and references

This tool is separate from the final app ZIP launch, genuine hardware, notarization, image quality, and all-model release gates. No report from a hosted CPU-only runner verifies physical M4 or RTX 3080 execution. The 100-RAW and two-hour cases require provided fixtures and sufficient uninterrupted time. Driver OOM injection and crash recovery are separate cases.

### Local harness rehearsal

The validation harness was exercised against v2.1 editor behavior on Linux x86-64 with Qt offscreen, rawpy 0.28.0, LibRaw 0.22.2 and ONNX Runtime 1.23.2. Forced CPU and automatic depth runs each recorded 804 CPU node executions across three inferences and identical depth maps. The CPU warm median was 0.488 s. The measured output used verified local FP32 weights. The Q4 route ran and successfully restored FP32 after rollback.

| RAW fixture | Full TIFF dimensions | Per-file QA duration | Preview RMSE vs resized TIFF |
| --- | ---: | ---: | ---: |
| Canon 70D CR2 | 5496 × 3670 | 10.041 s | 0.02802 |
| Fujifilm X-T5 RAF | 7752 × 5178 | 16.734 s | 0.04888 |
| Sony a7R V ARW | 9566 × 6374 | 30.764 s | 0.03611 |

All three fixture hashes matched before and after. The process peak RSS was 2,108,260,352 bytes. The rehearsal registered 500 generated JPEG fixtures, cycled through 100 photo switches with ten adjustment/undo/redo cycles in 7.934 s, and cancelled a three-RAW batch after one valid JPEG. The edit survived catalog reload after closing. These results verify the harness mechanics and its CPU paths.

- [ONNX Runtime profiling](https://onnxruntime.ai/docs/performance/tune-performance/profiling-tools.html)
- [Core ML Execution Provider and compute units](https://onnxruntime.ai/docs/execution-providers/CoreML-ExecutionProvider.html)
- [CUDA Execution Provider and device selection](https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html)
- [DirectML Execution Provider and device selection](https://onnxruntime.ai/docs/execution-providers/DirectML-ExecutionProvider.html)
- [NVIDIA System Management Interface](https://docs.nvidia.com/deploy/nvidia-smi/index.html)
