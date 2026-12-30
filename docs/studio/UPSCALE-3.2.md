# AI 放大評估（3.2，第 3-9 項）

2026-12-30。只評估，程式沒有任何改動，模型也沒有放進倉庫。

## 結論

1. **找得到授權標示清楚的模型。** 同一位作者的三個 2 倍模型（下面叫 A、B、C），標示 Apache-2.0，可商用、可散布。每個 30 MB，能轉成程式現在用的 ONNX。
2. **好處要看是什麼照片。**
   - 已經縮小過的照片（網路圖、社群圖、小尺寸輸出）：B 明顯比一般放大好。
   - RAW 顯影後的原尺寸畫面：**A、B 和一般放大幾乎看不出差別**。C 看得出變銳利，但那些線條是 AI 推測的。
3. **放大 4 倍不建議用在人像。** 臉小的時候，眼睛和表情會變成別人。
4. **每一種 AI 放大都會編造細節。** 2 倍時最明顯的是小字，4 倍時連臉都會變。
5. **慢。** 在只有處理器的 2 核心電腦上，2400 萬像素放大 2 倍約 50 分鐘。您的 M4 和 RTX 3080 我沒有量。

## 建議

- **3.2 先不加。** 先用您自己的 3 到 5 張照片做 B 和 C 的對照圖，看過再決定。我手上沒有 100% 原尺寸的人像 RAW，臉只在縮小過的照片上看過。
- 如果要加：只做 2 倍，放在匯出，預設關閉。B 給縮小過的照片，C 給 RAW。介面寫明「細節由 AI 推測，可能和實物不同」，不寫「還原」。
- 不加臉部修復。查到的兩個都有非商用限制。

## 要您決定的

1. 要不要用您的照片再試一輪？需要您給幾張，最好有一張人像 RAW。
2. 訓練照片的來源，作者只寫用了五萬六千多張標示 CC0 或公有領域的照片，**沒有列出清單，我無法查證**。這個程度您能不能接受？
3. 要加的話，模型另外下載（像現在的模型庫），還是放進安裝檔？兩個共 60 MB。

## 對照圖

人像是 CC0 圖庫裡的成年模特兒，我認不出其中有名人。

### 實際使用：RAW 的 100% 畫面放大 2 倍

這張最接近您平常的用法。沒有更大的原圖可以比，只能用眼睛看。

![RAW 放大 2 倍](upscale-3.2/real-raw.jpg)

- A、B 和一般放大幾乎一樣。RAW 在 100% 時本來就有點軟，這兩個模型沒有學過怎麼處理。
- C 和 Real-ESRGAN 的樹枝比較清楚。細枝哪裡相連是推測的，不一定對。

### 先縮小一半，再放大 2 倍：東西

![2 倍：毛髮、樹葉、線條、文字、布料](upscale-3.2/x2-things.jpg)

- 毛、樹葉、珠飾：B 最接近原圖。A 在貓毛上有細小的方格。
- C 和 Real-ESRGAN 把樹葉之間變成一個個白洞，把淺色細線畫深。Real-ESRGAN 比較嚴重。
- **編造**：藍底的「System CRM」，AI 版都寫成別的字，看起來卻很像真的字。

### 先縮小一半，再放大 2 倍：臉和髮絲

![2 倍：臉和髮絲](upscale-3.2/x2-faces.jpg)

- A、B、C 看得出是同一個人。B 的髮絲最分明；C 的皮膚比較平，眼白比較白。
- **編造**：Real-ESRGAN 把藍眼睛的虹膜改畫成深色的圈，皮膚也磨平了。

### 先縮成四分之一，再放大 4 倍

![4 倍：臉和髮絲](upscale-3.2/x4-faces.jpg)

- **改變長相**：第一張臉，B 做兩次把眼睛變成碎亮點，Real-ESRGAN 畫成全黑的眼珠。第三張臉，Real-ESRGAN 變成另一個人。
- 小字每一種都讀不出來。

## 分數

照片先縮小，放大回來，再和原本的比。

- **PSNR**：像素有多接近原圖，越高越好。
- **LPIPS**：看起來有多像原圖，越低越好。

**這些分數會高估您實際得到的好處。** 縮小過的照片每個像素都很銳利，RAW 的 100% 畫面不是；請以上面的 RAW 對照圖為準。

### 2 倍，37 張（動物 8、樹葉 6、建築 7、文字 5、布料 5、人物 6）

| | PSNR | LPIPS | 只看人物：PSNR／LPIPS |
|---|---:|---:|---:|
| 一般放大（Lanczos） | 27.64 | 0.200 | 29.60／0.188 |
| A 忠實 | **29.10** | 0.159 | **31.02**／0.155 |
| B 銳利 | 28.08 | **0.094** | 29.99／**0.089** |
| C 會處理模糊 | 26.84 | 0.171 | 28.98／0.182 |
| RealPLKSR（darktable 用的） | 28.73 | 0.149 | 30.64／0.137 |
| Real-ESRGAN | 25.40 | 0.214 | 27.62／0.219 |

程式現在的匯出只會縮小，不會放大。Lanczos 是放大的常見做法，拿來當比較基準。

### SwinIR，只有 6 張

太慢，只跑 6 張，**不能和上面的表直接比**。同樣這 6 張：SwinIR 26.63／0.154，Lanczos 27.25／0.206，A 28.99／0.160，B 27.98／0.090。它是用另一種縮小方法訓練的，遇到這裡的照片邊緣會過銳。

### 獨立檢查：10 台相機的 RAW

上面 37 張來自同一位作者整理的測試照片，可能和他的訓練照片同一個來源。所以另外用 10 張相機樣本 RAW，顯影、縮小後再做同樣的比較（C 沒有量）：

| | PSNR | LPIPS |
|---|---:|---:|
| 一般放大（Lanczos） | 31.02 | 0.196 |
| A 忠實 | 32.34 | 0.163 |
| B 銳利 | 31.19 | 0.119 |
| Real-ESRGAN | 26.21 | 0.265 |

高低順序相同。照片也是先縮小再放大的，所以同樣高估實際好處。

### 臉的形狀有沒有動

用程式裡的 478 個臉部點，量 5 張臉放大前後的位移，以兩眼距離的百分比表示：

| | 2 倍 | 4 倍 |
|---|---:|---:|
| 一般放大 | 0.90 % | 2.63 % |
| A | 0.71 % | 1.95 %（做兩次） |
| B | 0.68 % | 1.44 %（做兩次） |
| C | 0.80 % | 沒有量 |
| Real-ESRGAN | 1.08 % | 2.11 % |

這只說明五官的位置。4 倍的 B 位移最小，眼睛卻被改畫了，所以長相要用眼睛看。

## 速度和記憶體

這裡的 2 核心處理器（Xeon 2.1 GHz，沒有顯示卡），每次處理 256×256 的一塊：

| | 每百萬像素 | 2400 萬像素放大 2 倍 | 加上接縫重疊 | 模型用的記憶體 |
|---|---:|---:|---:|---:|
| A（B、C 是同一種網路） | 102 秒 | 41 分鐘 | 約 53 分鐘 | 約 460 MB |
| Real-ESRGAN 2 倍 | 48 秒 | 19 分鐘 | 約 25 分鐘 | 約 600 MB |

- 第二、三欄是用一塊的時間換算的，沒有真的跑完一整張。
- 重疊以每邊 16 像素計算，多約三成。
- 結果有 9600 萬像素，照片本身另外要約 580 MB。

**M4 和 RTX 3080 沒有量，要在您的電腦上量。** 粗估如下，可能差三倍以上，請不要當成承諾：

- 算法：A 每個輸入像素要 736 萬次乘法，2400 萬像素含重疊約 230 兆次。
- RTX 3080：假設實際每秒 1.3 到 4 兆次，約 1 到 3 分鐘。
- M4 的顯示核心：網路上有人在較新的 M5 上跑 Real-ESRGAN（[出處](https://huggingface.co/moonbox-dev/Real-ESRGAN-MLX)），換算約每秒 1.2 兆次。假設 M4 慢 2 到 4 倍，約 6 到 13 分鐘。
- 這兩個假設都沒有實測依據。這些模型能不能在 Core ML 和 DirectML 上跑，也還沒試。

## 授權

「未確認」是沒有看到原文。這是我讀授權文字的整理，不是法律意見。

| | 程式碼 | 權重 | 訓練照片 | 能不能用 |
|---|---|---|---|---|
| **A、B、C**（[A](https://github.com/Phhofm/models/releases/tag/2xPublic_realplksr_dysample_layernorm_pretrain)、[B](https://github.com/Phhofm/models/releases/tag/2xPublic_realplksr_dysample_layernorm_gan)、[C](https://github.com/Phhofm/models/releases/tag/2xPublic_realplksr_dysample_layernorm_real_nn)） | MIT（[PLKSR](https://github.com/dslisleedh/PLKSR)） | Apache-2.0 | 作者說是 CC0／公有領域，沒有清單 | 可商用、可散布；來源無法查證 |
| RealPLKSR（[darktable 用的](https://huggingface.co/darktable-org/upscale-realplksr-onnx)） | MIT | MIT（依 darktable 的說明） | darktable 推定是 DIV2K＋Flickr2K，原作者沒寫：未確認 | 有疑慮 |
| [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) | BSD-3 | 和程式碼放在一起，沒有另外說明 | DIV2K＋Flickr2K＋OST | 有疑慮：[DIV2K](https://data.vision.ee.ethz.ch/cvl/DIV2K/) 只開放學術研究；另外兩個未確認 |
| [SwinIR](https://github.com/JingyunLiang/SwinIR) | Apache-2.0 | 和程式碼放在一起，沒有另外說明 | DIV2K＋Flickr2K | 有疑慮，同上 |
| [BSRGAN](https://github.com/cszn/BSRGAN)（沒有測） | Apache-2.0 | 未確認 | DIV2K、Flickr2K、WED，加 2,000 張 FFHQ 人臉（[論文](https://arxiv.org/abs/2103.14006)） | 不建議：[FFHQ](https://github.com/NVlabs/ffhq-dataset) 是 CC BY-NC-SA，非商用 |
| [GFPGAN](https://github.com/TencentARC/GFPGAN) 臉部修復（沒有測） | Apache-2.0，但有兩個部分限非商用 | 未確認 | 未確認 | 不可商用 |
| [CodeFormer](https://github.com/sczhou/CodeFormer) 臉部修復（沒有測） | S-Lab License 1.0，非商用 | 未確認 | 未確認 | 不可商用 |

用限學術研究的照片訓練出來的權重能不能商用，各方說法不一，我沒有找到定論，所以寫「有疑慮」。

HAT、SPAN 和用擴散模型放大的做法都沒有測。前兩個的權重放在 Google Drive，我沒有去下載。

## 怎麼重做

- 腳本在 `benchmarks/upscale32/`：`convert.py` 轉檔、`quality.py` 算分數、`faces.py` 量臉、`speed.py` 量速度、`sheets.py` 和 `real.py` 做對照圖。原始數字和檔案雜湊在 `RESULTS.txt`。
- 三個模型轉成 ONNX 後，和 PyTorch 的輸出最多差 0.0004（滿分 1）。輸入的大小要固定，所以一定要分塊處理。
- 測試照片：[PSISRD_val125](https://huggingface.co/datasets/Phips/PSISRD_val125)，CC0，取自 [UHD-IQA](https://database.mmsp-kn.de/uhd-iqa-benchmark-database.html)。LPIPS 用 [timm 的 VGG16](https://huggingface.co/timm/vgg16.tv_in1k) 權重計算。
