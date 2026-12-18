# Portrait V2 模型登錄（研究用）

所有權重都不進 Git。程式在載入前逐檔核對 SHA-256（`tone_relay/portrait_v2/models.py`）。
Portrait Lab 測試版不內含下表的研究權重，首次使用時由使用者同意後從發布者的固定版本下載。

## 本輪實際使用

| 用途 | 模型 | 檔案 | 大小 | SHA-256 | 來源（固定版本） | 授權與限制 |
|---|---|---|---:|---|---|---|
| 人物偵測＋實例遮罩 | RTMDet-Ins-s（COCO） | `rtmdet-ins_s_640x640.onnx` | 43,236,976 | `9cd1787fbf3eb2bd64cc2d8154f41c036f5484b85599e1cbe0227a2dc5a4a08b` | huggingface.co/tori29umai/rtmdet-ins-onnx-person-masks @ `e5218e8` | Apache-2.0（MMDetection）。COCO 影像標註 CC BY 4.0 |
| 全身 133 點姿態（Fast／Balanced） | RTMW-m 256×192 | `rtmw-m-256.onnx` | 62,376,212 | `936fca9632e6f9fa295bdc9090b4b936a1454470f0b09ef802d4790b9bbb563c` | huggingface.co/bukuroo/RTMW-ONNX @ `75637d7` | 程式與權重標示 Apache-2.0（MMPose）。**訓練資料含 COCO-WholeBody（標註為 CC BY-NC 4.0）等，權重可否商用需法務確認** |
| 全身 133 點姿態（High Quality） | RTMW-l 384×288 | `rtmw-l-384.onnx` | 229,320,930 | `bd033156e5104c4f5d2edfe0453e02661e30a2f3da453ec93c8764d561b83054` | 同上 | 同上。**本輪只下載與核對，未做精度比較** |
| 人體語義分割（衣物、四肢、頭髮、配件 18 類） | SegFormer-B2 clothes | `segformer_b2_clothes.onnx` | 110,039,291 | `12aee5578c95cd43706062d9a37e7359b320c147c92c437681c730a580716ef4` | huggingface.co/Xenova/segformer_b2_clothes @ `cb6ac44`（轉自 mattmdjaga/segformer_b2_clothes） | 模型卡標示 MIT。**骨幹為 NVIDIA SegFormer（其授權限制研究／評估用途）、訓練資料 ATR 條款未查明：不可進公開正式版** |
| 臉部 478 點網格 | MediaPipe Face Mesh V2 | `face_mesh_v2.onnx`（2.3.3 內建） | 4,921,000 | `4e50f5410357ac4b03c9cf18707668f7a42f4a41b2fdc08fa3212be368e69fd4` | 2.3.3 既有資產 | Apache-2.0，正式版已隨附 |
| 臉部偵測（備援） | YuNet | `face.onnx`（2.3.3 內建） | 232,589 | `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4` | 2.3.3 既有資產 | MIT，正式版已隨附 |

結論：目前 V2 組合中，**RTMW 與 SegFormer-B2 clothes 兩項在授權確認前只能留在研究分支與私人測試**。
人物偵測（RTMDet-Ins）、臉部網格與 YuNet 沒有已知的商用障礙。

## 已評估但未採用（依公開授權文件判定，未執行推論）

| 候選 | 不採用原因 |
|---|---|
| InsightFace SCRFD／2D106／3D68、RetinaFace 權重 | 官方說明所有預訓練模型僅供非商業研究 |
| CelebAMask-HQ 訓練的臉部分割（BiSeNet、SegFormer face-parsing） | 資料集僅供非商業研究；改以 478 點網格多邊形＋人體分割產生臉部語義區 |
| Sapiens（Meta） | CC BY-NC 4.0 |
| Sapiens2（Meta，2026） | 自訂 Sapiens2 License，條款未審；模型 0.1B–5B，桌面 CPU 不實際 |
| SMPL／SMPL-X、HMR 2.0／4DHumans、Multi-HMR、OSX、DECA、EMOCA、FLAME | 人體／臉部參數模型本身僅供非商業研究（商用需向 Meshcapade／MPI 另購授權） |
| DensePose | 標註 CC BY-NC；模型需 Detectron2，無現成 ONNX |
| DWPose | 與 RTMW 同源（RTMPose 蒸餾），RTMW 在 COCO-WholeBody 較新；授權疑慮相同 |
| ViTPose、Mask2Former、SAM 2 | 模型較大（數百 MB 以上），本輪以 CPU 可互動為先；留待 High Quality 階段比較 |
| MODNet／BiRefNet／ViTMatte | 2.3.x 已有 MODNet 與 BiRefNet Lite 路線（Lens Blur 聊天室負責），P9 接入時共用，不在本輪重複評估 |

## 已執行推論但未採用

| 模型 | 檔案 | 大小 | SHA-256 | 來源（固定版本） | 授權 | 結果 |
|---|---|---|---|---|---|---|
| Depth Anything V2 **Small** | `onnx/model.onnx` | 99,060,839 | `afb6a5c28f3b6bf1618c6e43f02073ef9dfdc70e937502d51603e57b0a1df10c` | `onnx-community/depth-anything-v2-small`@`4472b7362082ad9968fee890ca0f1e5aca36b93d` | Apache-2.0（僅 Small；Base／Large／Giant 為 CC BY-NC 4.0，不可用） | 60 張照片的可行性探測：朝向與胸部高度兩種用法都沒有改善，見 P7_BODY_RESHAPE.md。權重未入庫、未列入 `models.py` |
| RTMW3D-x（3D 全身姿態） | `onnx/rtmw3d-x_8xb64_cocktail14-384x288-b0a0eab7_20240626.onnx` | 369,330,857 | `4a289c0e99d47eb595e99679d9d4a2d1def1b4241f9adcbafba44b9ff585ebcd` | `Soykaf/RTMW3D-x`@`a4f0d54c52ee44ee4e1dda1936d714490c6234d2`（第三方轉檔） | 模型卡標 Apache-2.0；訓練資料與 RTMW 同源，商用疑慮相同 | 肩部深度順序不可靠（P7B_CHEST_RESEARCH.md §2）。未入庫 |
| RTMDet-Ins **m**／**l** | `models/m/rtmdet-ins_m_640x640.onnx`、`models/l/rtmdet-ins_l_640x640.onnx` | 115,735,979／238,994,820 | `a003bce8…f7eb052`／`673682f3…1933641` | `tori29umai/rtmdet-ins-onnx-person-masks`@`e5218e8d`（與目前的 s 同來源） | Apache-2.0 | 兩人黏合 21 → 14／19（100 張）；未更換（同檔 §5）。未入庫 |

## 人物圖層用（P8c）

| 模型 | 來源 | 授權 | 檔案 SHA-256 | 用途 |
|---|---|---|---|---|
| BiRefNet Lite 1024（ONNX） | `CoderViking/birefnet-lite-onnx` @ `dc06453148f01ef4131f17e9b791345e32e8ee78`（與 `tone_relay/model_store.py` 的 BIREFNET 同一檔） | MIT | `50a57872cc739192446da2a934159f957c81af8b5a161dfda8e3daa51660ca67`（199,681,624 bytes） | 人物圖層邊緣；Lab 首次使用時下載並核對，不入庫、不隨封裝檔散布 |
| LaMa（ONNX，輕量） | ToneRelay 2.3.3 內建 `tone_relay/assets/lama.onnx` | Apache-2.0 | `96846d47991a2746aba6a0afa61cd3e48fda55dcf55d756ce2f186cdc5902607`（106,284,165 bytes） | 人物圖層露出背景的修復；隨 Lab 封裝檔內含（與正式版相同） |

## 只做過探測、未採用、未隨程式散布（非商用授權）

| 模型 | 來源 | 授權 | 檔案 SHA-256 | 狀態 |
|---|---|---|---|---|
| Sapiens-normal-0.3B（ONNX） | `onnx-community/sapiens-normal-0.3b`（原始：`facebook/sapiens-normal-0.3b`） | CC BY-NC 4.0（僅限非商用；擁有者 2026-12-17 決定本分支只供個人使用） | `c1335fd43f27fa9b8177bbf4753dc2fea73498a4c78cd58fd5c488e8685ecee4`（1,358,209,464 bytes） | 探測結果作廢：輸入格式或轉檔未核對（P7B_CHEST_RESEARCH.md §7 更正）；引擎與 Lab 都不會下載或載入 |
| Sapiens-seg-0.3B（ONNX） | `onnx-community/sapiens-seg-0.3b` | CC BY-NC 4.0 | `877cd4e0a4a29c532f210cae23d4e68dc8524750fcb009ae39ae54646197ebf5`（1,358,286,337 bytes） | 執行過 36 人，輸出幾乎全是背景，判定為輸入格式或轉檔問題，結果無效 |

## 未做的事

- 沒有任何 GPU、Core ML、DirectML 的實測；`TONERELAY_PORTRAIT_V2_PROVIDER` 只是預留開關。
- RTMW-l、其他偵測模型、3DDFA-V2、STAR 沒有做精度比較；下表欄位（小臉、側臉、Apple Silicon／NVIDIA 速度）因此沒有數字可填。
- 沒有訓練或微調任何模型。
