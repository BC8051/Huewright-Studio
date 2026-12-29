# 3.1 全部整合與深度測試

- **最後更新：** 2026-12-30 00:32（台北）
- **狀態：** **發佈 3.1.0（Build 31000）進行中。** 擁有者 12-29 23:48（東京）：「現在發佈v3.1吧」。版本號、三語說明、README、打包流程（`release-31.yml`）都寫好；等 run 52564260009 和 raw.pixls.us 恢復才能打包。草稿做好後由擁有者按 Publish。
- **程式分支：** `integration/3.1` @ `127d0f9`。**發佈完成前請不要推送這條分支。** 不動 `main`。
- **已併入：** `feature/3.1-culling-a` @ `84af13a`、`feature/3.1-sidecar` @ `c62f0f3`、`feature/3.1-portrait-stage2` @ `551a3ae`、`feature/3.1-relight-stage2` @ `4acc43f`。`cda34af`（測試流程）沒有併，這裡已有同樣作用的寫法。
- **紀錄：** `docs/studio/INTEGRATION-3.1.md` 第二部分（18 個問題、測了什麼、沒測什麼）；專案文件「Huewright_3.1_全部整合與深度測試_結果_2026-12-29」。

## 測試

- run 52531056214（`9ef4aaf`）：Linux 2,253、Windows 2,252 項，跑到的都過；**Apple 晶片第一次跑完**，2,251 項有 1 項沒過（眼睛檢視高度差 8 像素，已修 `916bfd0`）。
- run 52551779488（`8bfd67d`）：Linux 2,260、Windows 2,259 項，各 1 項沒過（測試用新格式假裝成舊記錄，已修）。
- run 52564260009（`127d0f9`，3.1.0）：要發佈的這一份，進行中。
- raw.pixls.us 連不上，主機上的 RAW 樣本測試都沒跑，工作因此一律標成失敗。

## 給其他聊天室

- **新工作從 `integration/3.1` 開分支**，四條功能分支不要再加程式。問題只在 `integration/3.1` 修。
- 新光源有 `Light.beam_rule` 2（頂部光柱沒有白點），已存的光源保持 1，逐位元不變。
- 遮罩要加新項目時，請加進 `mask_grade.added`；自己算照片顏色的程式要看 `RegionPlan.whole`。
- 評分、色標、旗標和 `.xmp` 的合併規則在 `sidecar.joined`；沒看過的檔案不可以寫（`sidecar.unseen`）。
