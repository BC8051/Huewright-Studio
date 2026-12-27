# Huewright Studio 3.0.1 · Build 30001

**繁體中文** · [简体中文](RELEASE-3.0.1.zh-CN.md) · [English](RELEASE-3.0.1.en.md)

這一版只修 RAW：新相機的顏色、黑邊，以及被誤判為損壞的檔案。功能與操作和 3.0.0 相同。3.0 的新介面、新功能與教學見 [3.0.0 版本說明](https://github.com/BC8051/Huewright-Studio/blob/v3.0.0/docs/studio/RELEASE-3.0.0.md)。

> **從 2.4.0 或更早的版本升級**：RAW 照片的預設樣子、部分快捷鍵和匯出行為和以前不同，請先看 [3.0.0 的「改動」](https://github.com/BC8051/Huewright-Studio/blob/v3.0.0/docs/studio/RELEASE-3.0.0.md#改動)。
>
> **從 3.0.0 升級**：下列相機的照片，顏色會和 3.0.0 不同。原本就正確的機型（例如 X-T5、70D、a7R V）顏色完全不變。另外，天空有細白點的照片修正後，亮度會有小幅變化，新舊機型都可能遇到。

## 修正

- **新相機偏色**：X-E5、GFX100RF、X-T30 III、Nikon Z50 II、Z5 II、OM-3、Panasonic S1R II、S1 IIE、Sony A7 V、RX1R III，現在使用各自的專用色彩。以前會偏色，而且沒有提示。
- **Canon R6 Mark III、PowerShot V1 整張洋紅**：黑位讀錯，已修正。
- **照片右邊和下面的黑邊（或綠邊）**：A7 V、A1 II、RX1R III 的無失真檔，以及 X-T30 III、X-M5。
- **Sony 的 Compressed、Compressed HQ，Nikon 的高效率 HE、HE★ 打不開**：3.0.0 誤判為「不完整、已損壞」，現在可以正常開啟和編輯。用 A7 V、Z8、Z9、Z f、Z6 III、Z5 II、Z50 II 的檔案實測過。每次開啟比無失真檔多約半秒。
- **Panasonic S1、S1H、S1R、S5、G9、LX3、FZ28、FX150 和 Leica D-LUX 4 的 RAW 打不開**：3.0.0 誤判為「不完整、已損壞」，檔案其實沒有問題，現在可以正常開啟。
- **Canon 開啟「HDR PQ」拍的 CR3 打不開**：檔案內的預覽是 HEVC，不是 JPEG。現在可以正常開啟。
- **天空的細白點**：用預設的 Legacy 引擎和「標準」顯影風格時，部分照片的大片天空或平整牆面會出現細白點，已修正。程式逐張判斷，只處理看得出問題的照片，亮度也會更接近相機的 JPEG。

## 改動

- **不認得的相機**：暫用同廠牌各機型的平均色彩，並在「編輯 › 細節」說明。以前會直接顯示偏色的畫面。
- **色彩更新**：R50 V、S1 II、A1 II、OM-5 II、OM-1 II、Panasonic FZ80／FZ82／FZ83／FZ85 也換成較新的專用色彩，差別很小，多數照片看不出來。
- **解不開的 RAW**：顯示相機的 JPEG 並說明原因，不再一律說檔案損壞。

## 舊的編輯

- 裁掉黑邊的機型，遮罩、筆刷、修復、打光和裁切會自動換算到新的範圍，仍在照片上原來的位置。
- 自訂過色溫的照片會換算成新的數字，畫面的冷暖幾乎不變；接近 2500 K 這類極端數字可能差一些。
- 用偏色的照片做過的「追色」，請重新分析一次。

## 已知限制

- Sony Compressed 和 Nikon HE 目前只用上面列出的機型實測過，其他相機的同類檔案不一定能開。Native F 解不開這兩種壓縮，請用 FP32 或 Legacy。
- 解不開的檔案，可以先用 Adobe DNG Converter 轉成 DNG（我們沒有實測），或在相機改用無失真壓縮。
- 有紋理的表面（例如壁紙、水泥）仍可能出現小塊泛白，改用 FP32 會比較平順。雜訊很高的天空也可能留有白點。
- Canon「HDR PQ」的檔案沒有可以參考的 JPEG 預覽，用 Legacy 開啟時可能偏暗，請調高曝光或改用 FP32。

## 沒有用實拍檔驗證的機型

- X-T6、Canon C50、Nikon ZR、Sony A7R VI、RX10 V、OM System PEN、Panasonic L10／ZS300、Hasselblad X2D II。色彩用的是公開的專用數值，但手上沒有這些相機的檔案，「編輯 › 細節」會註明。

## 安裝與回復
1. 關閉舊版，備份照片目錄（catalog）與 XMP。
2. 把 ZIP 解壓到**新的資料夾**，開啟 `Huewright.app` 或 `Huewright.exe`。舊的編輯會自動沿用。
3. 退回 3.0.0 時，在 3.0.1 編輯過的 A7 V、A1 II、RX1R III、X-T30 III、X-M5 照片，遮罩位置會偏移；請用第 1 步的備份還原。
