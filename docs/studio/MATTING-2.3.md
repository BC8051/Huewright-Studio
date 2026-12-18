# Portrait alpha and depth qualification · 2.3

**Experimental, optional, CPU only.** Use the model library to install or activate MODNet FP32. For manual installation select a folder containing the unmodified `model.onnx` from the [pinned export](https://huggingface.co/Xenova/modnet/tree/fa2fa546052fba4c08921230a26cc69a333fca12/onnx). Choose MODNet in the background tool when the main subject is a person. Check hair, props, fingers and clothing against contrasting backgrounds. Switch back to the regular subject selector to undo the choice. The optional model can be removed separately. Quality profiles and the default subject model remain independent.

**繁體中文**　模型庫 → 安裝並啟用 MODNet FP32 → 背景工具中選擇 MODNet。這是選用的實驗性人像透明度模型，安裝後可離線執行，目前使用 CPU。請放大檢查髮絲、衣物和配件邊緣。手動匯入時選擇含原始 `model.onnx` 的資料夾。可隨時切回一般主體選取，並從模型庫移除。

**简体中文**　模型库 → 安装并启用 MODNet FP32 → 在背景工具中选择 MODNet。这是可选的实验性人像透明度模型，安装后可离线运行，目前使用 CPU。请放大检查发丝、衣物和配件边缘。手动导入时选择含原始 `model.onnx` 的文件夹。可随时切回常规主体选择，并从模型库移除。

## Scope and provenance

- [MODNet paper](https://arxiv.org/abs/2011.11961), [official source](https://github.com/ZHKKKe/MODNet/tree/28165a451e4610c9d77cfdf925a94610bb2810fb), [Xenova ONNX conversion](https://huggingface.co/Xenova/modnet/blob/fa2fa546052fba4c08921230a26cc69a333fca12/README.md). Both the upstream project, including its models, and the conversion declare Apache-2.0. The original [license](../../tone_relay/assets/LICENSE-MODNet.txt) is included verbatim. No upstream NOTICE file was found at that revision. No GIFs or training data are used. Evaluation relies on the publisher's provenance and license declarations. Training data rights and exact equivalence to the pre-conversion checkpoint have not been independently audited.
- Optional family `portrait_alpha`, version `modnet-fp32-fa2fa546`, 25,888,640 bytes. SHA-256 `07c308cf0fc7e6e8b2065a12ed7fc07e1de8febb7dc7839d7b7f15dd66584df9`. Source weights stay external. The [adapter](../../tone_relay/portrait_matte.py) opens only verified local weights. It never calls an online inference service or downloads code.
- RGB, FP32 NCHW, channels mapped from [0,1] to [−1,1]. Resize to a 512 px short side with a 1024 px long-side cap and round down to multiples of 32. Reject tiny images and aspect ratios beyond 8:1. The network produces floating-point foreground opacity. Preserve fractional values through bilinear reprojection and validate shape, range and finiteness. No binary threshold or post-blur. The network resolution limits subpixel hair recovery. This model does not remove flyaways or decontaminate foreground colors.
- One inference at a time. Release the ONNX session after every call. A missing, inactive or corrupt model disables this route. The existing regular subject selector remains available. The 1 GiB model planning allowance does not include full-resolution photo buffers. A 61 MP FP32 output alpha alone adds roughly 233 MiB.

## Real photo review and timing

[Raw CPU results](../../benchmarks/results/matting-23-linux.json) include the input file digests. Sources were the bundled NASA astronaut demo (512 × 512, [NASA imagery in scikit-image](https://scikit-image.org/docs/stable/api/skimage.data.html#skimage.data.astronaut)) and the [public MediaPipe pose fixture](https://storage.googleapis.com/mediapipe-assets/pose.jpg) (1000 × 667). Used for local evaluation only. The photos and derived alpha maps are excluded from the report. No ground-truth alpha was available. Differences below measure disagreement between models on identical photos, without assigning correctness.

| Local CPU path | Completed calls | Seconds per call, range | Process peak MiB | Decision |
|---|---:|---:|---:|---|
| BiRefNet Lite 2.2 | 4 | 6.159–8.849 | 2109.91 | Existing baseline |
| MODNet FP32 | 12 | 0.328–0.711 | 337.82 | Experimental user choice |
| MODNet FP16 export | 4 | 0.448–0.634 | 320.11 | No demonstrated benefit on CPU |
| MODNet quantized export | 4 | 0.302–0.736 | 388.11 | Rejected visually |
| ViTMatte Small FP32 | 4 | 1.108–2.873 | 900.86 | Research only |
| ViTMatte Small quantized | 4 | 0.843–2.536 | 1074.86 | Research only |
| BiRefNet HR-Matting FP16 | 0 | First call failed after 22.222 s | 2114.18 | Excluded |

Linux x86-64, ONNX Runtime 1.23.2 CPU, one fresh process per model. Timings include preprocessing and session startup, excluding image decode. The baseline reuses its session after the first call. ViTMatte timings exclude computing its required baseline trimap source. RSS is process-wide peak resident memory. Shared CPU load varied. Every completed trial returned finite nonconstant alpha and repeated exactly for each input on this host. Neither GPU speed nor final package performance was measured here.

On a contrasting green background, MODNet FP32 retained most of the astronaut's helmet while the baseline excluded it. The lower sleeve, suit fittings and bottom edge of the helmet showed some unwanted transparency. On the beach photo MODNet preserved the outstretched arms but included a patch of mat near the foot. The baseline was cleaner there. MODNet's quantized export cut a large hole in the suit, differing by 0.154 mean absolute opacity from FP32 on that image. FP16 disagreement on that image was 0.000189. ViTMatte stayed close to the supplied foreground selection and could not recover the omitted helmet. White wigs, veils, strong backlighting, crowded photos, complex headwear and long-running native GPU validation remain open.

## Research records

The [research pins](../../benchmarks/matting23-pins.json) record repository, exact revision, filename, size, SHA-256 and declared license. Only the six ONNX candidates in the timing table and the 2.2 baseline were downloaded and hashed locally. Other hashes are publisher LFS metadata. This list is separate from the installable model registry.

- [BiRefNet](https://github.com/ZhengPeng7/BiRefNet/tree/7982911c8eaf343995f73bf7d73f48a9a0e4fef6) general and HR checkpoints address foreground detection. HR-Matting and Dynamic-Matting specifically target opacity. All four pinned cards declare MIT. The [PinkPixel HR-Matting export](https://huggingface.co/PinkPixel/birefnet-hr-matting-onnx/tree/792518b9d4dfe9793891712677de25e554f948c6) uses ImageNet-normalized FP32 RGB 1×3×2048×2048 and returns activated alpha 1×1×2048×2048. Its FP16 file passed hashing and loaded, but the first attention projection failed at `/model/bb/layers.0/blocks.0/attn/qkv/Add` with `std::bad_alloc` under a Linux 3 GiB virtual address-space cap. A separate initial probe also failed there. No second inference or quality claim. Revisit in an isolated process with a larger memory budget. The dynamic checkpoint needs a separately audited dynamic-shape adapter.
- [ViTMatte](https://github.com/hustvl/ViTMatte/tree/8cd7ef068380977c3962c4cb733cb1fe7f2241a5) uses MIT code. The [Small Composition-1K checkpoint](https://huggingface.co/hustvl/vitmatte-small-composition-1k) declares Apache-2.0. The [ONNX conversion](https://huggingface.co/Xenova/vitmatte-small-composition-1k/tree/6bc1297f6140f055a227b6d2cfe8c093281f35d2) has no explicit license in its metadata. Distribution is withheld. Test input was normalized RGB with a fourth trimap channel. Foreground above 0.9 and background below 0.1 were eroded separately by eight pixels. Unknown values use 128/255. Pad right and bottom to multiples of 32, then crop the returned alpha and protect known regions.
- [Depth Anything 3](https://github.com/ByteDance-Seed/Depth-Anything-3/tree/3d835ec1a5802d64a8b8b15f817a1ab54809bfe4) labels [Base](https://huggingface.co/depth-anything/DA3-BASE), [Mono Large](https://huggingface.co/depth-anything/DA3MONO-LARGE) and [Metric Large](https://huggingface.co/depth-anything/DA3METRIC-LARGE) Apache-2.0. Ordinary DA3 Large and Giant have different, noncommercial terms. Base takes one or more RGB views and can estimate camera geometry with depth. Mono predicts relative depth, increasing with distance. Metric uses depth in meters equal to the raw network output times the focal length in pixels divided by 300. The editor's Depth Anything V2 Small path uses high values for near regions. Convert direct depth to a near-first map before any occlusion operation and check foreground/sky ordering on physical fixtures. These checkpoints have no qualified ONNX adapter here. No DA3 inference, lighting comparison or metric accuracy is claimed. V2 Small remains in use.

## Reproduce

From the project root use the pinned application environment. Set `OPENBLAS_NUM_THREADS=1` and `OMP_NUM_THREADS=1`. Use a fresh private cache for each run. Execute the [benchmark](../../benchmarks/matting23.py) in the listed order to reuse the baseline maps. The cache contains derived private image data and should stay outside the repository.

```sh
python -m unittest tests.test_portrait_matte23 tests.test_model_library_22
python -m benchmarks.matting23 subject "$LITE" "$CACHE" "$ASTRONAUT" "$POSE"
python -m benchmarks.matting23 mod "$MOD" "$CACHE" "$ASTRONAUT" "$POSE" --repeats 6
python -m benchmarks.matting23 mod_fp16 "$HALF" "$CACHE" "$ASTRONAUT" "$POSE"
python -m benchmarks.matting23 mod_quantized "$QUANT" "$CACHE" "$ASTRONAUT" "$POSE"
python -m benchmarks.matting23 vit "$VIT" "$CACHE" "$ASTRONAUT" "$POSE"
python -m benchmarks.matting23 vit8 "$VIT8" "$CACHE" "$ASTRONAUT" "$POSE"
python -m benchmarks.matting23 hr "$HR" "$CACHE" "$ASTRONAUT" "$POSE"
```

The final command is the isolated Linux-only memory probe and returns a failure exit code on allocation failure. The five new adapter tests and six existing model-library tests passed on the source branch. Native installation, GUI and cross-platform qualification belong to the integrated build.
