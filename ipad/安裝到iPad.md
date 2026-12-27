# 把試驗版裝到自己的 iPad

這是實驗：整個桌面版 Huewright 3.0.1 原樣放進 iPad，介面還沒有為觸控重做。
需要：Mac、從 App Store 安裝的 Xcode、一條 USB-C 線、一個 Apple 帳號（免費的就可以）。

## 第一次安裝

1. 解壓縮，把整個 `Huewright_iPad` 資料夾放到「文件」之類的位置。
2. 用 USB-C 線把 iPad 接到 Mac，在 iPad 上按「信任」。
3. 雙擊 `Huewright.xcodeproj`，用 Xcode 打開。Xcode 若問要不要安裝 iOS 平台，按安裝。
4. 左邊點最上面的 **Huewright** → 中間的 **Signing & Capabilities**：
   - 勾選 **Automatically manage signing**。
   - **Team** 選自己的 Apple 帳號（沒有就按 Add an Account… 登入）。
   - 若出現名稱已被使用的錯誤，把 **Bundle Identifier** 最後面加幾個字。
5. 上方的裝置選單選你的 iPad，按 ▶。第一次要等它編譯。
6. iPad 第一次會擋下來，要做兩件事：
   - 「設定 › 隱私權與安全性 › 開發者模式」打開，iPad 會重新開機。
   - 「設定 › 一般 › VPN 與裝置管理」點你的 Apple 帳號，按「信任」。
7. 再按一次 ▶。

免費帳號裝的 App 7 天後會打不開，重新接上 Mac 按一次 ▶ 就好，照片和編輯會留著。

## 放照片

在 iPad 的「檔案」App：**瀏覽 › 我的 iPad › Huewright 試驗**，把 RAF 拷貝進去，再打開 Huewright。
匯出的 JPEG 會在同一個位置的「匯出」資料夾。**請放拷貝，不要放唯一的一份。**

## 請幫忙跑一次測試

資料夾裡放一張 RAF，打開 Huewright，選單 **iPad 試驗 › 執行測試並寫出報告**（約一到兩分鐘，中間畫面會停住）。
完成後把「測試報告」資料夾裡的 `report.json` 傳回來。裡面只有時間、記憶體和版本，沒有照片。

## 目前不能用的

- 所有 AI 功能：AI 遮罩、人像 V2、AI 修補、鏡頭模糊的自動主體、AI 降噪。
- HEIC／HIF 照片；Sony Compressed HQ 和 Nikon HE 的 RAW。
- 顯示卡加速。
- 觸控手勢：兩指縮放、在面板上直接滑動捲動。要拖捲軸，用 Apple Pencil 或觸控板會比較好點。
