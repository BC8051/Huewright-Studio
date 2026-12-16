# Lens Blur · 研究分支的試用與整合

目前建議只供內部試用，維持 Renderer 1 預設，不合併或重新發布。桌面候選程式為 [b6c0084](https://github.com/BC8051/ToneRelay-Studio/commit/b6c008431863bc78fbe7d1b432c78c6587a08d5f)。[F 系列操作與回退](followup/REPORT.md)。E3 程式為 [1e35ab0](https://github.com/BC8051/ToneRelay-Studio/commit/1e35ab0dd1f03ba2fcdc39ebdf36f280cb3af46b)。其後的工具、數據和說明在相同分支持續更新。啟動器位於 [benchmarks/lens_blur_studio.py](../../../benchmarks/lens_blur_studio.py)。

## 獨立圖庫

請使用乾淨的研究工作樹，先完成[原有 Python 環境與模型準備](../HANDOFF.md)。使用 Python 3.12、鎖版依賴和本地模型目錄。執行位置為原始碼根目錄。實際操作時使用系統原生 Qt 顯示，關閉測試時設定的 QT_QPA_PLATFORM=offscreen。

```bash
python -m benchmarks.lens_blur_studio ../lens-test-catalog --models ../offline-models --check
python -m benchmarks.lens_blur_studio ../lens-test-catalog
```

- 這是從原始碼啟動的 Studio，沿用既有 Qt 介面。第一行會建立獨立圖庫、寫入識別檔，核對並複製本機已登錄的 V2 FP32、U²-Net-P、MODNet，在顯示後自動關閉。缺少本機權重時省略 --models，啟動後在測試圖庫的模型庫準備既有模型。未加入 DA3。
- 第二行會在同一測試目錄留存偏好設定、模型、圖庫，使用時選取測試圖片副本。啟動器不接受原始碼內部路徑及未帶識別檔的非空目錄。舊版 Studio 無法讀取 renderer=2 的照片設定。不要用一般啟動方式開啟日常圖庫測試。
- 選擇「鏡頭模糊」和「啟用鏡頭模糊」，再勾「進階景深（研究版）」。用主體對焦或點選，調近景、遠景端點。選單可看深度、焦內、近景、主體和透明度。對只有單一平面的圖，可從遠到近畫一條線，拖曳結束後選「恢復深度圖」可移除畫線、全幅延伸與雙層設定。開啟 MODNet 後可試「分離主體與背景平面」，僅在單一主體與背景層次明確時使用。舊版研究圖庫不認識 planes 與 full_plane。匯入舊版前先移除幾何覆寫並以測試副本驗證。
- 以白假髮測試時先固定焦段，查看手杖和背景，另在模型庫選 BiRefNet Lite 並按「改用目前模型」。MODNet 與 AI 深度同開才能測細件保護。切換後可能需重新計算。記錄模型版本與參數，傾斜平面手修和自動結果分開。

Linux offscreen 已測試首次建立、載入三個本地權重、關閉與重開。已用既有非空測試目錄確認拒絕寫入與原內容不變。Qt 有離屏平台和缺少完整成品圖示的警告，未測開啟簽署後的程式包。

## 回退

1. 保留獨立圖庫和原圖。取消「進階景深（研究版）」可在研究版查看 R1。僅關閉模糊仍可能保存版本 2。保留原有圖庫備份，不要直接將新版編輯紀錄交給舊程式。
2. 關閉測試視窗，正常使用既有正式程式和原圖庫即可。需重建原始碼時，在另外的空白位置檢出 v2.3.2 的 f05168e82cf0f208415b1396915064cb8e2d7af5。請勿重設目前有修改的工作樹或移動標籤。

## 合併前的審查順序

1. 確認產品分支最新 HEAD。研究分支源於 studio/2.3.2，與預設 main 不同。以當時有效的產品開發線另建整合分支，按檔案核對 runtime 差異。此輪新增 lens_surface、lens_detail、lens_pupil、lens_layers，修改 lens_analysis、lens_blur、bokeh_renderer、lens_blur_panel、desktop、preview 和 ui_strings。研究基準與 DA3 推論不進產品執行路徑。
2. 依序檢查舊圖庫重播、預設 R1 像素一致性、跨照片貼上、手動焦段、預覽和批次輸出。進階模式保持明確選用。正式圖庫遷移和舊版回讀策略需另行審查。避免整支研究分支直接進產品。以 PR 審查差異。
3. 優先補足舊斜面方向、透明鏡框、白色角尖及前後景交疊反例。依[配準流程](../LENS_BLUR_LR_COMPARISON.md)取得實際 Lightroom 和實拍光圈對，開發資料與封存 30 景分開。沒有真人資料前不能主張視覺等效。
4. 高解析靜態合成仍慢。優先量測分塊重疊與多餘支援區，再評估硬體加速。需要真實 Apple M4、RTX 3080、平台完整安裝包、啟動退出、匯入編輯輸出、下載雜湊和授權審查。這些都尚未作為發行驗收完成。
