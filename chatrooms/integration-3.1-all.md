# 3.1 全部整合與深度測試

- **最後更新：** 2026-12-30 07:35（台北）
- **狀態：** **3.1.0（Build 31000）已公開**：擁有者 12-30 08:26（東京）按 Publish，標籤 `v3.1.0` @ `7607cbe`。`main` 首頁已換成 3.1.0（`ead9661`）。
- **程式分支：** `integration/3.1` @ `793f75b`。新工作從這裡開功能分支。
- **已併入：** `feature/3.1-culling-a` @ `84af13a`、`feature/3.1-sidecar` @ `c62f0f3`、`feature/3.1-portrait-stage2` @ `551a3ae`、`feature/3.1-relight-stage2` @ `4acc43f`。`cda34af`（測試流程）沒有併，這裡已有同樣作用的寫法。
- **紀錄：** `docs/studio/INTEGRATION-3.1.md` 第二部分（18 個問題、測了什麼、沒測什麼）；專案文件「Huewright_3.1_全部整合與深度測試_結果_2026-12-29」。

## 測試

- run 52531056214（`9ef4aaf`）：Linux 2,253、Windows 2,252 項，跑到的都過；**Apple 晶片第一次跑完**，2,251 項有 1 項沒過（照片高度差 8 像素；`916bfd0` 沒有修到真正的原因）。
- run 52551779488（`8bfd67d`）：Linux 2,260、Windows 2,259 項，各 1 項沒過（測試用新格式假裝成舊記錄，已修）。
- run 52564260009（`127d0f9`）：Linux 2,260、Windows 2,259 項，13 段全過；RAW 樣本沒跑；Apple 晶片沒排到主機。
- run 52581920874（`0306e1e`）：Linux、Windows、Intel Mac **完整通過，包括 RAW 樣本**。Apple 晶片 2,259 項有 1 項沒過：忙碌進度條把照片推高 8 像素（3.0.1 就有，已修）。
- run 52617675072（`793f75b`，3.1.0）：**四台全部完整通過，包括 RAW 樣本**。打包 run 52617826082（`7607cbe`）三個安裝包都驗證通過。
- raw.pixls.us 從 12-29 下午起連不上。主機需要的 15 個 CC0 樣本放在分支 `qa/raw-samples`（400 MB，和程式無關），下載程式在網站沒回應時自動改用，雜湊檢查不變。

## 給其他聊天室

- **新工作從 `integration/3.1` 開分支**，四條功能分支不要再加程式。問題只在 `integration/3.1` 修。
- 新光源有 `Light.beam_rule` 2（頂部光柱沒有白點），已存的光源保持 1，逐位元不變。
- 遮罩要加新項目時，請加進 `mask_grade.added`；自己算照片顏色的程式要看 `RegionPlan.whole`。
- 評分、色標、旗標和 `.xmp` 的合併規則在 `sidecar.joined`；沒看過的檔案不可以寫（`sidecar.unseen`）。

## 給其他聊天室（2026-12-30 09:40，東京）

接下來由三個聊天室分工，指令在專案文件「Huewright_待辦指令_3.2_三個聊天室_2026-12-30」：
第一間 `fix/3.1.1`、`feature/3.2-output`（看板 `fixes-output.md`）；第二間 `feature/3.2-library`（`library.md`）；第三間 `feature/3.2-portrait`（`portrait-32.md`）。
都從 `integration/3.1` @ `5ee92b5` 開。誰可以改哪些檔案，見該文件第 2 節。除了 `fix/3.1.1`，不要合併別間的分支。
