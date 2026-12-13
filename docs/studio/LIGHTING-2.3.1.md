# ToneRelay 2.3.1 光影工作室驗證

在「光影工作室 → 多光源」新增點光源、方向光、聚光燈、柔光箱或環形燈。新增光源預設以照片平面計算，直接拖曳畫布上的位置、方向與範圍。從模型庫安裝深度模型後，可對單一光源啟用「使用 AI 深度」。近景、遠景及主體範圍可依所選遮罩調整。

在「丁達爾／體積光」套用預設後，拖曳光源、箭頭與扇形控制點。逆光人像預設的保護區可移到臉部或其他前景。按 Esc 取消拖曳，放開滑鼠後可復原或重做。控制點只顯示在編輯畫面。2.2 和 2.3 的舊光束保留原渲染，套用「改用新版光束」後可用復原返回。

## 實拍對照

同一張輸入分別輸出 2.3 發布版和 2.3.1 程序化效果。每種場景採同一個位置、方向和長度。下列觀察以整圖與同座標的原尺寸裁片比對。固定下載來源、SHA-256、參數、裁片座標與原始量測都在 [lighting231-linux.json](../../benchmarks/results/lighting231-linux.json)。

| 場景 | 觀察 |
| --- | --- |
| 森林自然光束 | 光束亮度和間距有變化，深色樹幹仍可見紋理。前景樹幹若需完全隔絕薄霧，可移動手動遮擋區或使用深度輔助。 |
| 室內窗光 | 光場由窗口入射，沿室內距離逐漸衰減。窗片與暗處的亮度仍有區別。 |
| 日系逆光人像 | 保護區降低臉部增亮，眼睛、皮膚和髮絲細節維持可見。 |
| 電影體積光 | 柱拱與遠處暗部保留細節，體積光沿開口方向衰減。此案例設定為柔和光束。 |

樣片來自 Unsplash，包含 Takashi Sakamoto 的 [窗光](https://unsplash.com/photos/JQIH5eLRkCM) 與 [教堂](https://unsplash.com/photos/YSUsAw0gxQs)。森林和人像的原始下載位置見量測資料。比較圖可由下方工具生成。樣片保留於測試目錄。 [Unsplash 授權](https://unsplash.com/license)

## 輸出和資源測試

- 四張照片在 2.3.1 重播舊參數時，逐樣本符合 2.3 發布來源的 RGB16 輸出。新版同尺寸預覽與重新讀取的 TIFF 也逐像素相同。
- 30 項 Linux 渲染及 Qt 測試涵蓋拖曳、手動前景保護、無模型基本光源、復原、比例與畫面外位置。已安裝 FP32 深度和主體模型的選配路徑重用快取陣列。
- 兩份原尺寸 TIFF 都逐像素符合相同設定的獨立渲染，RAW 檔案雜湊相同。量測在 Linux x86-64 執行。匯出包含解碼、光影渲染、TIFF 壓縮與寫入。RSS 是同一測試程序至該筆測量為止的峰值。

| 原檔 | 原尺寸 | 光影渲染 | 16-bit TIFF 匯出 | 峰值 RSS |
| --- | ---: | ---: | ---: | ---: |
| Fujifilm X-T5 RAF | 7752 × 5178 | 1.65 秒 | 29.24 秒 | 1,073 MiB |
| Sony a7R V ARW | 9566 × 6374 | 2.42 秒 | 17.26 秒 | 1,580 MiB |

## 重現

先備妥 `SOURCE_ASSETS.json` 鎖定的資產，使用 `scripts/fetch_raw_qa.py` 準備 RAW 和 HEIF。`PHOTOS` 指定量測 JSON 所列的四個 JPEG，`COMPARISON` 指定可寫入的目錄。`DEPTH` 指定已核對雜湊的 FP32 權重資料夾。以下使用絕對路徑。基線與新版分別在各自的工作樹執行。

```sh
export OMP_NUM_THREADS=1 OPENCV_OPENCL_RUNTIME=disabled QT_QPA_PLATFORM=offscreen PYTHONPATH=.
git worktree add --detach /tmp/tonerelay-lighting-baseline v2.3.0-rc.1
# From the 2.3 worktree:
python /path/to/2.3.1/benchmarks/lighting231.py baseline "$PHOTOS" "$COMPARISON" --depth "$DEPTH" > "$COMPARISON/baseline.json"
# From the 2.3.1 worktree:
python -m unittest discover -s tests -p 'test_light*.py'
python benchmarks/lighting231.py replay "$PHOTOS" "$COMPARISON" --depth "$DEPTH"
python benchmarks/lighting231.py candidate "$PHOTOS" "$COMPARISON"
python benchmarks/lighting231.py raw "$PHOTOS" "$COMPARISON" --raw "$RAW"
```
