# F6 第三方渲染器與授權（研究用）

| 方案 | 來源（鎖定） | 程式授權 | 權重 | 本環境能否執行 | F6 使用方式 |
|---|---|---|---|---|---|
| BokehMe（CVPR 2022） | github.com/JuewenPeng/BokehMe @ 8b3ed556dc146207c9bb39fccd078a113f8d1bd8 | Apache-2.0（repo LICENSE） | 同 repo 的 `checkpoints/arnet.pth`（SHA 6c7dba6f…）、`iunet.pth`（SHA 6df92779…），由 repo 一併散布、無另附條款；訓練資料（BLB 合成、EBB400）權利未個別核對 | 官方需 CUDA＋CuPy＋PyTorch 1.8：**不能**原樣執行 | `f6/native/scatter.c` 逐行移植 CUDA classical kernel；ARNet／IUNet 依公開架構在 ONNX Runtime 1.23.2 CPU 重建，權重由只允許張量重建的受限 unpickler 讀取 |
| Dr. Bokeh（CVPR 2024） | github.com/ShengCN/DrBokeh-Src @ 24d96e4fb76a698494e86835c84a7c45ae2ebc10 | **repo 沒有 LICENSE 檔，未授予任何權利** | 外部連結 LDF、LaMa、MiDaS（各自授權） | 需 nvcc 11.7 CUDA kernel：**不能**執行，也不應複製 | 未讀取或使用其 CUDA 原始碼。依論文（arXiv 2308.08843 §3）方程式獨立實作 `layered_scatter`（`f6/native/scatter.c`）作為「Dr.Bokeh 式原型」，不是官方結果 |

## BokehMe 移植驗證

使用 repo 自帶的 `inputs/21.jpg`、`inputs/21.png` 與作者輸出 `outputs/21/*.jpg`，參數同 demo.py 預設（K 60、disp_focus 90/255、gamma 4）。

| 比對作者 JPEG 輸出 | MAE | PSNR |
|---|---:|---:|
| classical | 0.0031 | 46.88 dB |
| neural | 0.0058 | 40.91 dB |
| 最終 pred | 0.0042 | 42.56 dB |
| error map | 0.022 | — |
| （參考）作者 image.jpg 對原 input 的 JPEG 誤差 | 0.0034 | — |

開啟 `--highlight` 時誤差較大（pred 0.0097），可推知作者附的輸出是在未開啟時產生的。1350×1080、K 60 在 CPU 單執行緒約 25 秒。

## 商業散布判定

- BokehMe：程式碼為 Apache-2.0，可在保留授權與 NOTICE 的前提下研究整合；權重的訓練資料權利仍須另審，在審查完成前**不得放進產品包**。
- Dr. Bokeh：官方原始碼不可使用。獨立原型只依公開論文的數學描述實作，是否涉及專利或其他限制未經審查。
- Adobe Research 有人參與這兩篇論文，不代表 Lightroom 正式版使用相同演算法。F6 不做這類推論。
