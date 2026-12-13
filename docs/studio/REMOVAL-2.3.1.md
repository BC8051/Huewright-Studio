# ToneRelay 2.3.1 LaMa 修復驗證

在「AI 移除與修復 → 物件與污點」用筆刷、框選或套索標記，再選「套用修復」。在「人像修飾 → 筆刷 → AI 污點移除」放開筆刷即可執行。失敗或取消時，使用「套用修復」或「重試污點修復」重新處理同一選區。完成後可復原。

## 重現及修正

- 用已發布的 `v2.3.0-rc.1`、固定權重和 COCO 872 實拍照片在 Qt 編輯器中重現。大型框選跨越多個 512 × 512 塊時，垂直羽化的 512 筆權重被放到水平軸。NumPy 回報 `(512,)` 無法廣播到 `(512,1)`。同一機制也在 Canon 70D 原尺寸 RAW 上重現。新版按水平與垂直軸分別計算羽化。
- 對 2.3 注入一次 ONNX 載入失敗。選區被清空，歷史已經新增，但預覽仍是修復前畫面。相同模型即使恢復可用，同一程序仍拒絕重新載入。新版在預覽成功之後提交歷史。暫時性失敗可重建同一個工作階段，失敗或取消會保留筆跡和選區。
- 使用既有 Apache 2.0 Compact 與 FP32 模型。測得 ONNX 輸入為 float32 NCHW 的 512 × 512 RGB 和二元遮罩，RGB 輸入是 0–1，模型輸出以 0–255 轉回 RGB16 管線。新紀錄保存模型版本和候選種子。 [模型清單、雜湊與來源](../../MODEL_REGISTRY.json)

原始故障照片及當次診斷紀錄尚未取得。上述是目前能重現並定位的兩條路徑。正在執行的單次 ONNX 呼叫可能需要完成後才會停止，取消的結果不會寫入歷史。

## Linux 實測

22 項修復、模型庫及人像遮罩單元測試通過。Qt 以 Compact 和 FP32 實際權重分別執行大型框選與人像污點筆刷。測試涵蓋載入重試、取消、選區保留、復原／重做、SQLite 目錄重開、100% 檢視和 16-bit TIFF。修復後與原檔並排比較，遮罩外 RGB16 維持一致。

Canon 70D 原尺寸框選的 106,764 個選區像素在 2.3.1 以 CPU 完成修復，推論及融合耗時 23.99 秒，遮罩外改變 0 個，RAW 的 SHA-256 相同。規則磚牆和標牌附近仍可能出現局部紋理過渡，沒有被車遮擋區域的背景真值可供比對。 [實測輸入、設定與結果](../../benchmarks/results/removal231-linux.json)

## 重現

使用 `scripts/fetch_raw_qa.py` 準備固定 RAW 和 COCO 872 樣本。使用鎖定資產中的 Compact 權重與 `scripts/stage_models.py` 準備的 FP32 權重。用基線工作樹重測舊錯誤時，對原尺寸命令加上 `--allow-baseline-failure`。COCO 872 和 Canon 70D 來源的授權與下載位置記在 [fixture 腳本](../../scripts/fetch_raw_qa.py)。

```sh
export PYTHONPATH=. QT_QPA_PLATFORM=offscreen TONERELAY_OFFLINE=1
python -m unittest tests.test_lama231 tests.test_removal23 tests.test_model_library23 tests.test_portrait_matte23
python tests/removal23_smoke.py --people fixtures/000000000872.jpg --recovery
python benchmarks/removal231.py fixtures/70D-full.CR2 --crops repair-crops
```
