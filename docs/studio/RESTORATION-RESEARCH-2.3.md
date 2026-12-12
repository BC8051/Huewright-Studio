# 2.3 物件移除與高解析修復研究

本輪保留 LaMa FP32。一般物件可用區域修復，小污點可選本地修補。五個進階候選都沒有足夠證據通過授權、部署與實拍比較三項門檻，本次沒有加入新權重。建築輪廓、大型人物及生成式填補仍需檢驗。所有推論補出的背景都屬推測內容。

## 選型證據

本輪新增模型的實驗條件是 Linux CPU、有限記憶體及最多 400 MB 新下載量。這個限制只適用於本次測試。下列數字指各來源列明的檔案，不能視為完整安裝容量或 VRAM 需求。僅 LaMa 進行了實際推論。其餘候選沒有測得速度、記憶體、量化品質或跨平台相容性。

| 候選與論文 | 官方實作、模型與輸入輸出 | 暫緩或保留依據 |
|---|---|---|
| [LaMa](https://arxiv.org/abs/2109.07161) | [原專案](https://github.com/advimman/lama) 採 Apache 2.0。[Carve ONNX 轉換](https://huggingface.co/Carve/LaMa-ONNX) 標示 Apache 2.0。程式採用既有清單的 `lama-fp32-c3c0c9e4`，208,044,816 bytes。 | ONNX Runtime CPU 接收 FP32 RGB 1×3×512×512，值域 0–1，另傳 1×1×512×512 二元遮罩，1 為待補區。程式檢查同尺寸 RGB 輸出的有限性，除以 255 後裁至 0–1。保留既有轉檔及雜湊鎖定。模型卡未單獨證明全部訓練資料權利。 |
| [RORem](https://arxiv.org/abs/2501.00740) | [官方實作](https://github.com/leeruibin/RORem) 採 Apache 2.0。[權重資料夾](https://drive.google.com/drive/folders/1-ZOLMkifypR2SW0n4pOw6_0iIuHu2Ovy) 可定位，尚未核對完整檔案與逐檔權利。RGB、移除遮罩及提示經 Diffusers、文字編碼器、U-Net、VAE 得到生成圖片。四步版本仍須檢查 U-Net 和 LoRA。 | [SDXL inpainting 0.1 基礎模型](https://huggingface.co/diffusers/stable-diffusion-xl-1.0-inpainting-0.1) 另受 OpenRAIL++ 條款約束。[參考 U-Net 的 FP16 檔](https://huggingface.co/diffusers/stable-diffusion-xl-1.0-inpainting-0.1/tree/main/unet) 已達 5.14 GB。此為規模參考，RORem 實際修改版權重大小未核實。 |
| [PowerPaint](https://arxiv.org/abs/2312.03594) | [專案](https://github.com/open-mmlab/PowerPaint) 採 MIT。輸入圖、遮罩、任務及提示，可輸出移除、插入或擴圖結果。[V2.1 權重庫](https://huggingface.co/JunhaoZhuang/PowerPaint-v2-1/tree/main/PowerPaint_Brushnet) 標示 Apache 2.0，BrushNet 權重約 3.54 GB，另有文字編碼器。 | [示範程式](https://github.com/open-mmlab/PowerPaint/blob/main/app.py) 的 V2 流程涉及 CUDA、SD 1.5 及 Realistic Vision。V2.1 權重與示範版本的精確對應、底模授權與再散布條件皆須另驗。 |
| [ZITS](https://arxiv.org/abs/2203.00867) | [官方實作](https://github.com/DQiaole/ZITS_inpainting) 採 Apache 2.0。PyTorch 的 GPU 路徑接收圖和遮罩，使用 LSM-HAWP 偵測線條、TSR 補結構、FTR 補紋理，輸出修補影像。 | [檔案來源一](https://drive.google.com/drive/folders/1Dg_6ZCAi0U3HzrYgXwr9nSaOLnPsf9n-)及[來源二](https://drive.google.com/drive/folders/1yg4Nc20D34sON0Ni_IOezjJCFHXKGWUW) 尚缺逐檔校驗、合計大小、Places2 及線條模型的獨立權利審查。CPU 部署未確認。值得保留為線條重建研究對象。 |
| [MAT](https://arxiv.org/abs/2203.15270) | [官方說明](https://github.com/fenglinglwb/MAT#license-and-acknowledgement) 以 StyleGAN2-ADA 及 PyTorch 1.7.1 為基礎，提供 512 像素 Places365、FFHQ、CelebA-HQ 檢查點。輸入圖片與遮罩，輸出填補影像。 | 官方限定程式及模型為研究用途，排除商業散布。未下載或反序列化 pickle。 |
| [BrushNet](https://arxiv.org/abs/2403.06976) | [官方專案](https://github.com/TencentARC/BrushNet) 使用 PyTorch、CUDA 及自訂 Diffusers。遮罩圖、遮罩與提示經雙分支擴散生成圖片。SD 1.5 與 SDXL 版本需分別配對底模。 | [程式授權](https://github.com/TencentARC/BrushNet/blob/main/LICENSE) 採 Apache 2.0 並保留第三方條款。須再檢查適配器、Realistic Vision 或 Juggernaut、LAION 與 BrushData。[SD 1.5 參考 U-Net](https://huggingface.co/stable-diffusion-v1-5/stable-diffusion-v1-5/tree/main/unet) 的 FP16 檔已約 1.72 GB，另受 CreativeML OpenRAIL-M 約束。 |

如後續取得可驗證權重，應固定上游修訂及各元件 SHA-256，獨立確認商用與再散布權，隔離轉檔。須在相同遮罩及照片上比較推論時間、常駐與峰值記憶體、誤改、殘影、建築直線、陰影、種子與重播一致性，再決定是否新增可下載的模型路由。研究連結不能作為安裝來源清單。

## 實拍照片對照

[2.2 原始紀錄](../../benchmarks/results/restoration23-brush22.json) 和 [2.3 原始紀錄](../../benchmarks/results/restoration23-linux.json) 分別記錄測試樹版本、模組 SHA-256、輸入與輸出陣列雜湊、遮罩幾何、執行環境及各次時間。修訂號指測試時的本地 Git 樹，遠端整合時應比對模組內容雜湊。基準為 `b4abf23158211f372497d688ac3bdf03abd508ff`，候選為 `6a2d5a86105cb22297040caf111b350b4c3f95bc`。

三張實拍圖來自 [scikit-image 0.25.2](https://scikit-image.org/docs/0.25.x/api/skimage.data.html)。Camera 由 Lav Varshney、Coffee 由 Rachel Michetti 以 CC0 提供，Rocket 為 SpaceX 公共領域照片。影像檔與修補圖均未納入版本庫。來源為 8-bit，乘 257 轉成 RGB16 供既有編輯路徑處理，不能據此推論原生 16-bit RAW 的畫質。

在相同位置與半徑以線段和圓端建立遮罩。舊筆刷使用原生筆觸羽化，新區域用完整二元遮罩，兩者修補上下文及混合方式會有差異。對照以相同照片和幾何比較整個編輯路徑。三個已知真值案例把距離遮罩外緣大於 8 像素的內部換成洋紅色。PSNR 以這些像素的 RGB 及峰值 1 計算。SSIM 採編碼域亮度權重 0.2126、0.7152、0.0722，僅使用完全位於挖空區的 11×11 高斯窗，標準差 1.5。每格為 PSNR dB / SSIM。

| 隱藏區 | 2.2 與 2.3 原 AI 筆刷 | 2.3 區域 LaMa | 2.3 本地修補 |
|---|---:|---:|---:|
| 三腳架 | 21.165 / 0.4682 | 21.341 / 0.4833 | 14.754 / 0.1081 |
| 杯盤 | 26.292 / 0.6839 | 26.047 / 0.6472 | 17.717 / 0.4837 |
| 天空 | 43.778 / 0.9854 | 44.298 / 0.9852 | 39.748 / 0.9737 |

區域修復在三腳架上的數值稍高，杯盤稍低，天空的兩項指標方向不一致，證據不足以支持全面替換原筆刷。另兩個實拍物件移除案例沒有真值，不打分。逐張檢視時，舊筆刷將背景高塔補成天空，新區域 LaMa 在原塔底生成較矮的深色建築，傳統修補有垂直拖影。杯盤上僅圈選湯匙前端，兩個 LaMa 路徑都留下暗影及未選取的握柄，本地修補還有明顯橫向色帶。使用者應預覽並調整選區，把需要同時消除的倒影與陰影納入遮罩。

五組舊筆刷結果在兩版逐位元相同。共 20 次首輪編輯均未更改遮罩外像素，輸入檔案雜湊保持不變。五組新區域 LaMa 編輯重播皆與首輪逐位元相同，沒有新推論進度回報。重播在同一程序及同一暫存模型庫測量，尚未驗證跨程序還原。

兩版皆使用 ONNX Runtime 1.23.2 CPUExecutionProvider，模型工作執行緒為 intra 4、inter 1。2.2 程序峰值 RSS 1,069,768 KiB，2.3 為 1,071,428 KiB。2.3 首次筆刷含模型載入 6.58 秒，已暖機的區域 LaMa 約 3.03–3.44 秒，重播約 0.91–1.48 毫秒。單次共用主機量測未校正背景負載，無法據此判斷版本效能差異。

## 重現

準備兩份對應程式樹與 Python 3.12 環境。將上述三個檔案從 [v0.25.2 原始檔目錄](https://github.com/scikit-image/scikit-image/tree/v0.25.2/skimage/data) 下載至獨立資料夾。從完整已驗證安裝取得整個權重目錄。設定 `tree22`、`tree23`、`samples`、`report` 為兩份原始碼、樣本目錄、全新報告目錄的絕對路徑，並在含腳本的工作樹執行下列命令。腳本核對檔案雜湊，拒絕回退至其他模型或覆寫既有報告。

```bash
mkdir -p "$report"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
weights="$tree23/tone_relay/assets/models/inpaint/lama-fp32-c3c0c9e4/lama_fp32.onnx"
PYTHONPATH="$tree22" python benchmarks/restoration23.py --weights "$weights" \
  --fixtures "$samples" --output "$report/brush22.json" --inspect "$report/v22" --routes brush
PYTHONPATH="$tree23" python benchmarks/restoration23.py --weights "$weights" \
  --fixtures "$samples" --output "$report/linux.json" --inspect "$report/v23" --routes brush region heal
```

## 未驗證及回滾

本次覆蓋小型選區。程式碼審查顯示，2.3 對超過 2 百萬像素或長邊大於 1920 的修補區建立長邊最多 1080 的引導影像。每塊 768 像素，外加最多 112 像素上下文，在內部邊界 80 像素內過渡至共同引導影像。當遮罩覆蓋局部區塊達 47% 時僅使用引導結果，背景細節可能過軟。這些數字來自程式碼，本次照片並未觸發大型分塊。另須驗證 40/61 MP、跨塊接縫、白假髮、多人遮擋、散景、原生安裝包、M4 和 RTX 3080。此研究只新增可移除的測試腳本、結果與文件，回滾時可單獨撤銷研究提交，無須變更模型登錄或使用者編輯資料。
