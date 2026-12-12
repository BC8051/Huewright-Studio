# Removal & Restoration Studio • 2.3 development record

## Working with a photograph

| 繁體中文 | 简体中文 | English |
| --- | --- | --- |
| 路人移除 → 自動辨識人物。點編號切換，綠色保留、紅色待移除。先檢查邊緣再按「確認移除」。 | 路人移除 → 自动识别人物。点击编号切换，绿色保留、红色待移除。先检查边缘再按「确认移除」。 | People → Detect people. Click a numbered pin to switch. Green keeps, red removes. Review boundaries before confirming. |
| 物件與污點 → 點選物件或尋找灰塵。筆刷、套索和框選可加減範圍。仿製圖章需先按住 Option／Alt 點來源。 | 物体与污点 → 点选物体或查找灰尘。画笔、套索和框选可加减范围。仿制图章需先按住 Option／Alt 点击来源。 | Objects → AI select or Find dust. Add or subtract with the brush, lasso or rectangle. For Clone, Option/Alt-click a source first. |
| 去背 → 選取背景，手動修邊。模糊或純色會建立編輯紀錄。透明或自訂照片另存 PNG。 | 去背景 → 选择背景，手动修边。模糊或纯色会创建编辑记录。透明或自定义照片另存 PNG。 | Background → Select background, then brush to refine. Blur or solid color creates an edit. Transparency or a replacement photo saves a new PNG. |
| 已套用區域可調強度、刪除、重新修補或切回先前候選。比較原圖可拖拉分界線。 | 已应用区域可调整强度、删除、重新修补或切回之前的候选。对比原图可拖动分界线。 | Applied regions support strength changes, deletion, regeneration and candidate selection. Drag the divider in Compare. |

Detection suggestions are temporary until confirmation. A manual keep beats additions, mask growth and bulk selection. Clear selection to start over. Choose the edited view to paint. The subject model handles general background masks. Portrait matte is an optional experimental CPU model installed via the Model Library. It never downloads on selection.

## Verification boundaries

- Base tree b4abf23, feature branch feature/23-removal. Linux CPU and offscreen Qt. The editor integration also requires the shared desktop hooks and the people detector. Package and device runs are separate checks.
- Seven unit checks cover edit round trips, legacy strokes, candidate replay, invalid masks, protection, large tiled healing, dust filtering and 16-bit PNG integrity. The offscreen check uses a synthetic defect and can additionally use a real two-person fixture. The COCO 2017 validation image 000000000872 exercise detected two players, changed the selected area, left the excluded pixels intact, restored the original on undo and replayed the chosen variant. Visual inspection found residual helmet and overlap artifacts. This is a functional test. Crowd recall, cosplay, bright wigs, architectural continuity and removal quality remain open.
- [Linux RAW measurements](../../benchmarks/results/removal23-linux.json) use a fixed small ROI on real full-resolution X-T5 RAF and Sony a7R V ARW. Compact LaMa changed 13,276 and 20,001 pixels respectively. Zero changed outside either mask and both original hashes matched. The test measures source safety and raster support. It does not measure reconstruction accuracy, final package speed, GPU performance or quality versus another editor.
- Rerun from a configured source checkout with model files available. Set PYTHONPATH to the repository root. For headless Linux set QT_QPA_PLATFORM=offscreen.

```sh
python -m unittest discover -s tests -p test_removal23.py -v
python tests/removal23_smoke.py
python tests/removal23_smoke.py --people /path/to/000000000872.jpg --modnet /path/to/modnet-directory
python benchmarks/removal23.py /directory/containing/X-T5.RAF-and-a7RV-lossless-large.ARW
```

## Limits and rollback

- Approval creates a source-aligned region. Masks use a longest edge of up to 1,800 pixels, compressed into the edit with a combined 5 MB encoded-region limit. The 16-bit render uses nearest mask support, a local context crop and overlapping tiles for large regions. Wide holes may use the lower-resolution guide in the interior. Inspect hair, edges and repeated patterns at 100%. Shadows and reflections need manual selection.
- LaMa infers content. Changing the candidate changes local context and donor grain, with up to eight candidate seeds per region. The deterministic model can yield nearly identical alternatives. The CPU repair cache keeps selected RGB16 pixels locally under repairs-v1 beside the model folder. Cache keys cover pixels, mask, model and seed. Content is digest-checked. Missing or invalid entries require the pinned model to render again. Cache files may contain sensitive pixels. Keep them local. Removing this directory with the app closed reclaims space and requires recomputation. Automatic total disk-budget management is pending.
- Before using a development version, copy the existing catalog and sidecars. Switch back to 2.2 with the pre-upgrade copies. Older versions may ignore the new region records. The original photograph stays unchanged.

## Research decisions

The [Adobe people workflow](https://helpx.adobe.com/lightroom-classic/desktop/process-and-develop-photos/distraction-removal-people.html) informs confirmation and pin selection. Existing [LaMa](https://github.com/advimman/lama) remains the neural inpaint engine. Compact and FP32 have separate installed-weight checks. The dust detector proposes compact dark anomalies on smooth backgrounds and uses traditional healing. AI click selection isolates a salient connected component and may miss unusual or overlapping objects.

[ZITS](https://github.com/DQiaole/ZITS_inpainting) is relevant to structural continuation. [PowerPaint](https://github.com/open-mmlab/PowerPaint) and [BrushNet](https://github.com/TencentARC/BrushNet) require downstream diffusion checkpoint review. [MAT](https://github.com/fenglinglwb/MAT) restricts its release to research. [RORem](https://github.com/leeruiBin/RORem) could not be verified in this review. None of these alternatives has cleared the combined redistribution, device and same-photo quality gates. No new inpainting weights are shipped on this track.
