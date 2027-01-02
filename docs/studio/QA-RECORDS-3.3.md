# 3.3 深度測試：算出來的與存下來的（records）— sub-agent "qa-records"

Branch `qa/3.3-records`, from `integration/3.3` @ 1091ab8 (all of 3.3). Written 2027-01-02. The baseline is the source of the
released 3.2.0 (its bundled models; its digest equals the release's), read only, on the work machine outside the repository.
Tools: `benchmarks/integration33/` (they reuse `benchmarks/integration32/`). Tests of the repairs: `tests/test_qa33_records.py`.

## 給使用者的摘要（繁體中文）

- **用 3.2.0 做的照片，在 3.3 裡每一個像素都一樣。** 用 3.2.0 的原始碼做了 54 組編輯（每一種遮罩、舊的「聯集／交集／扣除」、
  組成、顏色分級、紋理與清晰度、AI 遮罩、換天空、場景效果、單人修飾、裁切與幾何、底片、RAW 的自適應色彩加底片設定檔），
  兩個版本在同一台機器上各畫一次：預覽、100% 檢視、局部、匯出（16 位元 TIFF、JPEG）、批次匯出，結果見下方表格。
  3.2.0 寫的紀錄與 XMP，3.3 讀進來再寫出去，位元組完全相同（320 組 × 8 種檔案）。
- **3.3 的新東西拿回 3.2.0 開，不會出錯。** 其他設定都在；畫面會不一樣的（隱藏、總量、白色、黑色、色相、整體反轉、
  人物／顏色／物件遮罩）3.2.0 會照以前的方式提示「這是較新版本的編輯」。只有名稱或編號時不提示（畫面相同）。
  **如果在 3.2.0 再存檔**，這些新東西會從紀錄消失（人物／顏色／物件遮罩整個不見，其餘遮罩回到沒有新設定的樣子）。
- **找到並修好 4 個問題**（每個都有測試）：
  1. 「隱藏全部效果」開著時，沒有遮罩效果的畫面被存成照片的縮圖（下次開啟還在），換到下一張照片也一樣。
  2. 「隱藏全部效果」開著時，「AI 移除」頁的「另存 PNG」寫出的檔案沒有遮罩效果。
  3. 「隱藏全部效果」開著時，「存成範本」量到的是沒有遮罩效果的顏色。現在會請你先顯示效果再存。
  4. 紀錄損壞、遮罩的種類變成不是文字時，整張照片的編輯都讀不出來（3.2.0 只會略過那個遮罩）。
- **沒有修、需要你決定的**：見最後「給擁有者的問題」。

## Faults, by severity

| # | severity | what | reproduction | cause | state |
|---|---|---|---|---|---|
| 1 | wrong result (kept on disk) | With 「隱藏全部效果」 on, the settled preview (without the masks' work) became the photo's thumbnail and was stored in the thumbnail cache under the name of the photo's real settings; the switch stays on for the next photo, whose thumbnail was replaced too | two photos with a gradient mask, switch on, show the other photo: `_thumbnail_from_preview` is called with the frame without the mask | `desktop._own_look` knew a tried film and the depth view, not the new switch | fixed b387069, `HideAllEffectsIsOnlyAWayOfLooking.test_the_thumbnail_…` |
| 2 | wrong result (a file) | 另存 PNG of the removal page written without the masks' work while the switch is on | switch on, `removal._export(False)`: the PNG equals the photo without masks | it renders `_render_snapshot`, which is what is looked at | fixed b387069 (`_render_snapshot(seen=False)`), `…test_the_png_of_the_removal_page_…` |
| 3 | wrong result (kept) | 存成範本 measured the colours of the frame without the masks while the switch is on | switch on, `_save_template()` | it measures `preview_pixels` | fixed c55e572: it refuses with one sentence (three languages), `…test_a_template_is_not_measured_…` |
| 4 | robustness (a whole photo unread) | A damaged record whose mask `kind` (or a component's) is a list or a table: the whole photo's edit is not read (kept as unread, said). 3.2.0 left that mask out and read the rest | `damaged33.py records`: 57 of 1,200 | `dict.__contains__` of the labels with a value that cannot be hashed (`edit_state._mask_kind`) | fixed c3dba09, `AKindThatIsNoText` |
| 5 | wrong result, small — NOT fixed: owner's decision, changes what an existing photo looks like | Hiding and showing again the only AI mask of a photo with AI 降噪 whose selections are found after the noise reduction (an edit of 3.1.0): the photo then has the order of 3.2 (selections before it), a few pixels at the edges of the selection differ from before, for good | `denoise_order.settled`: a hidden mask is not `active`, so the photo no longer "mixes" and the order is 1; shown again it is a new mix: 2 | rule 2 of `denoise_order.py` met by the new eye | reported |
| 6 | wrong result — NOT fixed: how 顏色範圍 is defined | A 顏色範圍 mask of a RAW selects by the colours of the developed frame: after a change of the RAW white balance it selects something else (generated RAW: 43 % of the frame as made, 75 % at 3200 K, 0 % at 9000 K; 自適應色彩 98 % of it kept) | `colour_range.matte` on the frame developed with other `wb_kelvin` | the kind stores a colour of the frame it was picked on | reported |
| 7 | nuisance — not fixed | Of two masks with exactly the same content (a fresh 複製 that was not changed), the numbers can change hands when one of them is deleted or the original is copied again (遮罩 2 deleted, and the copy that was 遮罩 4 is now called 遮罩 2) | fuzz of `mask_numbers.settled`, 3,000 runs: only with identical masks; 0 in 3,000 runs when a copy differs from its original | `settled` tells masks apart by their content | reported |
| 8 | nuisance — not fixed | A mask with 總量 ≠ 100 % (or 白色／黑色／色相 at 0 but hidden etc.) that adjusts nothing still makes 3.2.0 say "newer edit" although it draws the same | `feature_levels`: `amount != 1` without `active` | by reading | reported |

RESULTS
