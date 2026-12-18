# 2.2 參考追色驗證

## 實作範圍

跨場景追色把已顯影的 RGB 縮小取樣，使用 6×6 區塊估計共同的近中性色與相近色相。面積重採樣降低條紋相位對色彩統計的影響。對多張參考，先按使用者權重找各區間的加權中位數，再依偏離程度降低個別參考的影響。保留的權重用於估計依據強度。色相相近但彩度差異過大的區間會減少色彩轉移。

亮度曲線通過黑白端點，斜率限制在 0.72 至 1.28，讓相近亮度維持順序。重新追色以來源照片擬合並替換該張照片的追色設定。沿用已儲存的 `SceneStyle` 欄位與渲染，舊追色設定與既有「同構圖」和「色彩分佈」模式沿用各自的處理路徑。現有膚色權重繼續降低指定色相範圍的變化。

依據分數反映共享中性色、相近色相與亮度分布的支持度。色彩適應在 RGB 三刺激值中運算，色彩研究與產品校正需用有照明條件及量測資料的色卡驗證。

## 研究與校正方向

- Finlayson、Drew 與 Funt 以限制條件分析基底轉換後的對角適應。2.2 保留既有 Bradford 適應，把改動集中在估計可靠性與轉移範圍。[JOSA A 研究原文](https://doi.org/10.1364/JOSAA.11.003011)
- Pitié、Kokaram 與 Dahyot 提出色彩分布轉移，並記錄來源和目標的色彩動態差距可增加顆粒。跨場景模式優先維持各物件原有色相，將分布當作亮度轉移的合適性證據。[CVIU 研究原文](https://doi.org/10.1016/j.cviu.2006.11.011)
- RAW 相機描述檔的後續驗證需採集 X-T5、a7R V、70D 的雙光源色卡，記錄照明與曝光並保留獨立色塊驗證。DNG 的色彩矩陣及 ICC PCS 為互通參照。[Adobe DNG 規格](https://helpx.adobe.com/camera-raw/digital-negative.html) · [ICC.1:2022](https://www.color.org/specification/ICC.1-2022-05.pdf)

## 2.1 同圖比較

Linux x86-64、AMD EPYC 9V74、Python 3.12.16、NumPy 2.3.5、OpenCV 4.13.0、RawPy 0.28.0。Legacy 顯影長邊 960 px，以 33³ LUT 比較。每個案例由同一張真實 RAW 的顯影結果產生兩張帶已知 Bradford 色偏的參考裁圖，並加入一張相反色偏的參考。三張參考權重相同。誤差用 CIELAB ΔE76 與已知調整後的完整影像比較，處理時間為五次分析的中位數，範圍包括三張參考的統計、合併與擬合。

| RAW | 原圖對已知調整的中位 ΔE76 | 2.1 中位 ΔE76 | 2.2 中位 ΔE76 | 2.1／2.2 分析中位數 |
| --- | ---: | ---: | ---: | ---: |
| Fujifilm X-T5 RAF | 4.425 | 1.834 | 1.420 | 75.6／93.1 ms |
| Sony a7R V Lossless L ARW | 5.357 | 4.548 | 1.652 | 58.3／72.2 ms |
| Canon 70D CR2 | 5.454 | 3.508 | 1.499 | 77.7／94.8 ms |

以 a7R V 草地及 70D 雪地作不同場景的真實參考時，X-T5 建築照片相對原圖的中位 ΔE76 從 2.1 的 5.286 降為 2.2 的 1.976。此組缺少目標調整真值，數值表示保留原場景色彩的程度。縮圖目視比較時，2.2 的屋頂與天空青綠偏移較少。三個 RAW 的 SHA-256 在測試前後一致。[量測原始資料](../../benchmarks/color22_results.json)

此測試檢查指定色偏的轉移與衝突參考處理。跨相機 DCP／ICC 色準、受控照明下的實拍膚色、AI 語意區域對應與真實光譜量測仍待獨立驗證。

## 重跑驗證

```sh
PYTHONPATH=. python -m unittest discover -s tests -p test_color22.py -v
QT_QPA_PLATFORM=offscreen PYTHONPATH=. python tests/color22_smoke.py
git show v2.1:tone_relay/scene_match.py > /tmp/tonerelay_scene_match_21.py
PYTHONPATH=. python benchmarks/color22.py \
  --baseline-scene /tmp/tonerelay_scene_match_21.py \
  --output color22_results.json --repeats 5 XT5.RAF a7RV-lossless-large.ARW 70D-full.CR2
```
