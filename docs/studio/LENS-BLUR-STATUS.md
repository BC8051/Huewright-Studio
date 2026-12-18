# 鏡頭模糊（Lens Blur）現況 — 2026-12-18

**狀態：實驗性（experimental）。**

在 Studio 2.4.0-beta.1 試用後，使用者回報：創意光束、人像、追色等功能效果都可以，**只有鏡頭模糊不理想**。因此正式記錄：

- 鏡頭模糊仍是實驗性功能，效果沒有大家想像的那麼好。
- 目前**尚未達到 Adobe Lightroom 鏡頭模糊的水準**。常見問題：人物髮絲與身體邊緣被誤模糊、深度邊界不自然、焦外過渡不夠柔順。
- 使用時請謹慎：放大檢查邊緣再匯出，必要時用清晰／模糊筆刷或「標示低可信度深度」協助修正。
- App 內的「鏡頭模糊（實驗性）」頁面會顯示同樣的提醒；文件與發布說明不得宣稱已達 Lightroom 品質。

## 下一步

之後每一輪開發都會繼續加強鏡頭模糊，目標是盡可能追上 Lightroom 的水準，優先順序：
1. 人物／髮絲邊界：F9 研究線（主體保護、alpha refinement）的正面證據納入 Studio。
2. 深度品質：更好的深度模型與邊界對齊，減少前後景錯置。
3. 焦外過渡與散景形狀：更自然的 CoC 漸變、遮擋處理與高光散景。
4. 以 Lightroom 輸出作為對照基準做盲測比較，用量測與實拍樣張證明改善，再決定是否移除「實驗性」標示。

在上述證據到位前，鏡頭模糊一律維持「實驗性」標示。

## 2026-12-18 · 2.4.1 鏡頭模糊 GPU 與自動對焦（進行中）

- GPU：診斷結果與門檻見 [LENS-GPU-241.md](LENS-GPU-241.md)。GPU 卷積是可選功能，預設關閉；實機驗收前標示「未驗證」。
- 自動主體與景深範圍：現況量測與預登記門檻見 [LENS-AUTOFOCUS-A.md](LENS-AUTOFOCUS-A.md)。
- 「實驗性」標示不變。

## 2026-12-18 · 附加任務 B：與 Lightroom 對照（第一輪量測，擁有者私人照片 10 張，只記數字）

做法（`tools/lr_render.py`、`tools/lr_metrics.py`、`tools/lr_blind.py`；照片與輸出只在工作環境）：
- ToneRelay 從原檔重算四種：2.4.0 自動、自動對焦 v2、擁有者手動、v2 加上「等效模糊量」。等效模糊量依背景模糊強度對齊 Lightroom（模糊 65、主體自動），上限 1.0。
- 全部縮到長邊 2048 px，亮度先做增益／偏移對齊。
- 各區域量細節保留（DoG 能量比）、等效高斯 σ、邊緣外側的主體色洩漏，以及依深度的過渡曲線。
- 區域來自 ToneRelay 自己的分析（U²-Net-P、YuNet、DA V2）。

中位數結果：

| | 主體 | 臉 | 邊緣內側 | 光暈（洩漏） |
|---|---:|---:|---:|---:|
| Lightroom | 1.00 | 1.00 | 1.03 | .069 |
| TR 2.4.0 自動（Amount .5） | .97 | 1.00 | .80 | .170 |
| TR v2 等效強度 | 1.00 | 1.00 | .97 | .053 |

主要差距：
1. **焦內到焦外的過渡**：主體後方的細節保留，依「相對主體深度」排列：

   | 相對主體深度 | −.05 | −.10 | −.15 | −.20 | −.25 | −.30 | −.35 | −.40 |
   |---|---:|---:|---:|---:|---:|---:|---:|---:|
   | Lightroom | .96 | .86 | .80 | .67 | .60 | .71 | .79 | .68 |
   | TR | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | .95 | .85 | .77 |

   Lightroom 從主體後方就開始逐漸模糊；ToneRelay 留一大段完全清晰的平台，之後才突然變糊。這就是「過渡不夠柔順」。
2. **主體邊緣**：v2 中位數 .97，但 0349 只有 .83、0376 .81、01498 .86。目視可見髮絲外圍有亮色光暈，Lightroom 沒有。洩漏在 0376 是 .199 對 .096，01498 是 .053 對 .024。
3. **最大模糊強度**：在 01498、噴泉、0018、0376 四張，ToneRelay 開到 Amount 1.0 仍比 Lightroom 弱（σ 2.7 對 5.9、1.1 對 2.6、0.3 對 0.6、2.1 對 3.8）。原因是 v2 為保護主體把焦點範圍放寬。

限制：
- Lightroom 匯出可能帶輸出銳化（邊緣值 > 1）。
- 部分「原檔」本身是 Lightroom 匯出的 JPEG。
- 色調只做亮度對齊。
- LR 深度截圖尚未反解。
- 盲測頁已交給擁有者（離線 HTML，50 組），結果待回傳。「實驗性」標示不變。

### Owner's blind A/B result (2026-12-18 21:06; 50 pairs, Lightroom vs ToneRelay v2 at matched strength)

Overall: Lightroom better 19, ToneRelay better 12, no difference 19.

| Location | Lightroom | ToneRelay | Tie |
|---|---:|---:|---:|
| Subject edge (hair / contour) | **6** | 2 | 2 |
| Background next to the subject (transition) | **6** | 4 | 0 |
| Whole frame | 4 | 2 | 4 |
| Face | 1 | **3** | 6 |
| Far background (bokeh) | 2 | 1 | **7** |

Owner notes, summarised:
- ToneRelay's hair and contour transitions look odd or "eaten" (the top of the head, the lower-left hair, the hair ends).
- At one edge, ToneRelay is too soft where Lightroom is too hard; the owner suggests "something in between".
- One ToneRelay transition crop looks over-sharpened, "like a cheap dash-cam's interpolation". One Lightroom whole frame got the same comment.
- ToneRelay faces keep more hair detail.
- One Lightroom face shows colour banding.

**Conclusion:** faces and far bokeh are on par or better. The gap is the **subject edge**, then the **transition right behind the subject**, in agreement with the metrics (edge retention .97 vs 1.03; ToneRelay's sharp plateau then abrupt fall-off). Raw answers stay in the private working folder. The 「實驗性」 label stays.
