# ToneRelay Studio · 鏡頭模糊 / Lens Blur

Development branch [feature/231-lens-blur](https://github.com/BC8051/ToneRelay-Studio/tree/feature/231-lens-blur) · [Draft PR #13](https://github.com/BC8051/ToneRelay-Studio/pull/13) · [Test evidence](LENS-BLUR-TEST-REPORT.md) · [Model and reference screen](LENS-BLUR-RESEARCH.md) · [Checkpoint history](LENS-BLUR-HANDOFF.md)

The base is Studio 2.3.1, Build 20301, efdd39fc59dd14e0837b0224196430b6296f400e. This feature has no release number. Only the integration owner may merge or choose a release.

## Native workflow

1. 在「搜尋工具」輸入「鏡頭模糊」、簡體「镜头模糊」或 Lens Blur，也可以直接切換到「鏡頭模糊」分頁。開啟模型庫，確認深度及主體模型可用。模型載入失敗時先修復對應版本，再按重試。更換既有照片的模型前請保留原設定。
2. 勾選「啟用鏡頭模糊」。模糊量為零時不加入離焦。五種光圈依序為圓形、泡泡、五葉、圓環、橢圓。貓眼改變畫面周邊光圈的形狀，亮點增強只作用於既有的局部離焦亮點。九個預設均可再調整。
3. 焦段圖由左至右為近至遠。拖動端點、輸入數字或平移中間區間。方向鍵平移焦段，雙擊焦段圖恢復主體對焦。點選或拉出矩形也能指定深度。落在同一焦段的其他物件一樣會保留。顯示的是相對逆深度，沒有公尺或鏡頭光圈單位。
4. 勾選深度視覺化。綠色為焦內，暖色為近景，冷色為遠景。對有髮絲的人像可另開 MODNet 人像透明度。使用清晰或模糊筆刷，調整大小、羽化、流量和修正量。自動遮罩以落筆點的顏色限制筆畫，跨色時請分筆畫。擦除回到原判斷。Esc 離開筆刷。清晰僅撤銷本工具所加的模糊。
5. 雙擊一般滑桿還原預設。使用原圖、比較與效果檢視或復原／重做。同步預設只複製風格與模糊量，目標重新主體對焦。勾選相對焦段可同步數值，套用上一張的焦段需來源已指定手動焦段。跨圖不複製來源筆畫或裝置深度。目標已有的修正保留。
6. 預覽可停止及重試。取消單張顯影匯出會在階段或區塊邊界停止，已完成的獨立 RAW 檔案群組會保留。批次停止沿用現有流程，等待正在處理的相片。深度視覺化不會寫進輸出。匯出已顯影 TIFF、PNG、JPEG、WebP、PSD 或線性 DNG 以保留像素效果。純 LUT 或傳給其他軟體的 RAW 設定無法重現這種空間效果。

## Isolated review

Use the same locked Python 3.12 dependencies, assets from [the source manifest](../../SOURCE_ASSETS.json) and platform prerequisites as the [Studio baseline](DEVELOPMENT-2.3.1.md). No new runtime package or model is required by this change. Work in a separate checkout and use a test OS profile or a disposable catalog. A second worktree alone does not isolate the desktop's per-user settings.

```sh
git fetch origin studio/2.3.1 feature/231-lens-blur
git worktree add --detach ../ToneRelay-Lens-QA origin/feature/231-lens-blur
cd ../ToneRelay-Lens-QA
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
export PYTHONPATH=.
python scripts/fetch_ci_subject.py
python ToneRelay.py
```

On Windows activate `.venv\Scripts\Activate.ps1` and set `$env:PYTHONPATH = "."`. On Intel macOS build the pinned rawpy wheel first as shown in [the verification workflow](../../.github/workflows/lens-blur.yml). Use Model Library for installation. For reproducible isolated test weights the following command uses the same pinned registry. It downloads into a separate test root. The full portrait and LaMa regressions additionally need the existing source manifest assets.

```sh
python -c "from pathlib import Path; from tone_relay.model_store import ModelStore,DEPTH_FP32,MODNET; m=ModelStore(Path('../models')); m.install(DEPTH_FP32); m.install(MODNET)"
python -m unittest discover -s tests -p 'test_lens_blur.py'
python -m unittest discover -s tests -p 'test_lens*.py'
python benchmarks/lens_blur_photos.py ../fixtures ../proof ../models
python benchmarks/lens_blur_refine.py ../proof ../models
python tests/lens_blur_smoke.py ../fixtures ../models
python tests/lens_blur_combined.py ../proof ../models
python scripts/fetch_raw_qa.py ../fixtures
python benchmarks/lens_blur.py ../fixtures/X-T5.RAF ../models ../out-xt5 --raw
python harness/tools/verify.py --project . --output ../qa-new --raw ../fixtures/X-T5.RAF
```

Use a fresh output directory for each RAW export. The two network fixture steps fail on digest changes. Offline runs can use the already verified local inputs. Keep originals, weights, personal catalogs and generated photos outside Git.

## Rendering contract

* `lens_blur.render_lens(rgb16, relative_disparity, LensBlur(enabled=True))` is the independent CPU entry point. It consumes an oriented RGB16 or float sRGB working image and a finite H×W normalized plane, 0 far to 1 near. Disable or zero is an identity. A full interval is an identity unless a correction explicitly adds defocus.
* `lens_analysis` resolves pinned depth, subject and optional portrait opacity. Preview keeps at most three recent source/geometry entries per renderer. Live mode rejects mismatched planes. Tile RGB stays at target resolution. Model input uses the registered inference sizes and a common capped proxy. No full-resolution AI detail is implied by the output size.
* `depth_refinement` guides depth and alpha from local image luminance. Where supported it estimates foreground and background radiance separately. Nearby opaque cores can inform fine strands. Missing layers beneath occluders use bounded local extension. Completely hidden detail is unknowable.
* `bokeh_renderer` interpolates across signed CoC radii with far-to-near premultiplied layers. The full-frame radius scale at unit disparity is 2.3% of the long side times amount. Large pupils use progressively reduced convolution grids anchored to the frame. Cat Eye interpolates displaced pupil intersections. Boost gates compact linear-light peaks. SDR RGB16 output can clip bright highlights. No unbounded scene-linear HDR output or GPU optics claim.
* Only embedded GDepth XMP with supported range encoding, optical-axis convention, orientation, aspect and pixel format is accepted. GDepth selection is validated in the worker. Unlabelled HEIF auxiliary depth, extended XMP chunks and edited geometry lack reliable registration. Turn off device depth and use AI if validation fails.
* Model installation and revision metadata live in [model_store.py](../../tone_relay/model_store.py). Standard and Q4 Depth Anything V2 Small, U²-Net-P, optional BiRefNet Lite and portrait MODNet are the covered paths. Depth and subject follow the existing provider policy. MODNet and aperture integration use CPU. Read the actual provider indicators separately from the editor's color accelerator.

## Integration, migration and rollback

Review `git diff origin/studio/2.3.1...origin/feature/231-lens-blur`, check the base tip, and repeat validation on the exact candidate. Pay particular attention to shared Optics, edit state, preview cancellation, translated strings, page navigation, model choices and export order. Preserve the integration owner's ledger and all other agents' records. Confirm the source pack includes new modules. No changes to version, signing, packaging, tags, licensing or existing release assets are part of this PR.

There is no database migration. Old edits without `optics.lens` open disabled. The additive record includes renderer 1, pinned version IDs, focus mode, normalized selection, style and correction strokes. Generated AI maps and diagnostic mode stay out of the catalog. Unknown renderer IDs are rejected. Older builds can drop unknown fields when resaving. Close the app, back up the complete per-user data directory, settings and any sidecars before review. For immediate visual rollback disable Lens Blur. To abandon this branch, close the QA instance and reopen the untouched original catalog with the original build. If later merged, the integration owner can revert the merge on a review branch with `git revert -m 1 <merge-sha>` or revert the squash commit with `git revert <squash-sha>`. Restore copies of pre-upgrade data before opening with an older build.

## Remaining acceptance

Use the exact TIFF inputs as the starting point in Lightroom Classic. Record its actual build, range, amount, pupil, Cat Eye, Boost, brushes, view scale and output profile. Match visible plane and spot diameter before comparison. Review highlights, cutouts, multi-person separation, transparent fabric, clear lenses, small accessories, background crossings, sloping floors and architectural edges at 100%. Add camera-specific valid depth samples, real high-resolution matte tests, maximum-amount Cat Eye and repeated batch memory stress. Run the complete native UI and installed archive checks on both Mac architectures and Windows, including physical M4 and RTX 3080. Hosted checks and CPU measurements leave these gates open.
