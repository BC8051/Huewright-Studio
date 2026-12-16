# P2 授權與模型清單

**狀態日期：** 2026-12-16。授權以來源倉庫或套件頁面為準。「可進產品」只代表授權上沒有已知阻礙，不代表品質已通過。

## 1. 本研究實際使用

| 項目 | 版本／雜湊 | 授權 | 用途 | 可進產品 |
|---|---|---|---|---|
| MediaPipe portrait segmenter（`portrait.onnx`） | SHA-256 `35ec1ecd…f85b0`（v2.3.0 原始碼包、SOURCE_ASSETS.json） | Apache-2.0 | 膚、髮、服裝、背景遮罩 | 已在產品中 |
| Sky segmentation（`skyseg.onnx`） | SHA-256 `a682db3c…69d5` | MIT（xiongzhu666；ONNX 來源 JianyuanWang/skyseg） | 天空遮罩 | 已在產品中 |
| numpy 2.3.5、opencv-python-headless 4.13.0.92、scikit-image 0.26.0、scipy 1.17.0、Pillow 13.0.0、tifffile 2025.12.20 | requirements 鎖定 | BSD／Apache-2.0／HPND | 影像處理、ΔE00 | 已在產品依賴 |
| PySide6-Essentials 6.10.2 | requirements 鎖定 | LGPL-3.0 | 研究介面 | 已在產品依賴 |
| colour-science 0.4.7 | PyPI | BSD-3-Clause | 合成基準的光譜資料與相機感光曲線 | 僅研究，不需進產品 |

### 依論文自行實作（未使用任何第三方程式碼）

| 方法 | 文獻 | 實作檔 |
|---|---|---|
| Reinhard 色彩轉換 | Reinhard et al., *Color Transfer between Images*, IEEE CG&A 2001 | `transfer.py` |
| 線性 Monge-Kantorovich（MKL） | Pitié & Kokaram, *The linear Monge-Kantorovitch linear colour mapping for example-based colour transfer*, CVMP 2007 | `transfer.py` |
| Gray-World、White-Patch | 經典色彩恆常方法 | `transfer.py` |
| Shades-of-Gray | Finlayson & Trezzi, CIC 2004 | `transfer.py` |
| Gray-Edge | van de Weijer, Gevers & Gijsenij, IEEE TIP 2007 | `transfer.py` |
| 語意對應的分區轉換（構想） | Luan et al., *Deep Photo Style Transfer*, CVPR 2017：只借用「同類區域對應」的想法，未使用其程式或模型 | `methods.py` |
| 感光雜訊指紋（同一張照片判定） | 本專案設計（概念上與 PRNU 類鑑識方法相近，但只做配準後的雜訊相關） | `research/color_match_p1/pairing.py` |

## 2. 評估過但沒有執行

| 候選 | 類別 | 授權／限制 | 判斷 |
|---|---|---|---|
| compphoto/Intrinsic（Careaga & Aksoy, TOG 2023／2024） | intrinsic 分解（反射率、彩色陰影、殘差） | 倉庫聲明「僅供學術使用」，方法「專利申請中」，商業授權需洽 SFU | 不在產品研發中執行；列為文獻 |
| NVIDIA FastPhotoStyle（PhotoWCT，ECCV 2018） | 照片寫實風格轉換 | CC BY-NC-SA 4.0（不可商用） | 不執行 |
| FC4（Hu et al., CVPR 2017） | 學習式色彩恆常 | 程式碼 MIT，但方法有美國專利 US10713816；權重為 TensorFlow 1／Python 2 | 不執行 |
| Deep White-Balance Editing（Afifi & Brown, CVPR 2020） | sRGB 白平衡編輯 | 倉庫授權標為「other」，相關多光源白平衡方法有專利申請 | 不執行；P0 已註記為非商用條款 |
| color-matcher（hahnec） | Reinhard／MKL／MVGD／直方圖 | GPL-3.0 | 不引入；方法改依論文自行實作 |
| SA-LUT（ICCV 2025） | 空間感知 4D LUT | S-Lab License 1.0（非商用） | 不執行（P0 已記錄） |
| AceTone（CVPR 2026）、NamedCurves（ECCV 2024） | 條件式調色 | 權重或程式條款待確認 | 未執行（P0 已記錄） |

## 3. 待使用者決定

| 候選 | 授權 | 狀態 |
|---|---|---|
| WCT2（clovaai，ICCV 2019，commit `05d17c02c6eb78a3e0afdbc1cf1d7549d4ad1543`） | 程式碼與倉庫內權重：MIT（NAVER Corp.）。權重以 MS-COCO 等資料訓練，訓練資料各圖授權不一 | 已下載到隔離環境 `/home/claude/wct2env`（torch 2.5.1 CPU）。**執行被自動模式擋下**：需執行第三方程式並以 `torch.load` 載入 pickle 權重。等待使用者同意；未取得同意前不執行、不納入結果 |

## 4. 產品整合注意

- 本輪建議可能進產品的部分（Scene 2.2 強度與材質保護、同場景配對、雜訊指紋）全為自寫程式與既有 Apache／MIT 模型，沒有新增第三方權重。
- 任何深度模型若要進產品，需另走 Model Center 流程：授權、權重 SHA、來源、輸入輸出合約、記憶體上限、CPU 回退。
