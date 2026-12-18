# Lens Blur GPU · 2.4.1 round — diagnosis and pre-registered gates

Branch `feature/lens-blur-gpu-2.4` from `release/2.4.0` @ `e8a00b9` (2.4.0 Build 20410 = beta.3 content). Owner: Claude (Lens Blur GPU). The 2.4.0 release itself is handled elsewhere and is not touched here.

## 1. Diagnosis (2026-12-18, before any code change)

Evidence: `benchmarks/lens_backend_probe.py`, raw results in `benchmarks/results/lens-gpu-241/diag-*.json`. Input: public X-T5 RAF (raw.pixls.us, CC0, `scripts/fetch_raw_qa.py`), pinned DA V2 Small FP32 + U²-Net-P. Machine: Linux x86-64, 2 vCPU AVX2, no GPU (wgpu sees only llvmpipe/OpenGL; ONNX Runtime 1.23.2 has CPU only). These timings are this machine's, not an M4 or RTX 3080.

### Call chain and the backend each stage really uses (code at `e8a00b9`)

| Stage | Code | Backend in 2.4.0 |
|---|---|---|
| Drag preview (~520 px) | `preview.PreviewRenderer(live=True)` → `imaging.render_color(use_gpu=False)` → `LensMaps.render(live=True)` | lens: CPU; colour LUT: **CPU** (`use_gpu=not self.live`) |
| Still preview (~1560 px) | `PreviewRenderer(live=False)` → `render_color(use_gpu=True)` | lens: CPU; LUT: wgpu GPU if the colour accelerator started |
| Export / batch (full RGB16) | `exports.py` → `lens_analysis.analyze(gpu=accelerator.enabled)` → `render_color` | lens: CPU; LUT: wgpu GPU if started |
| Depth (DA V2 Small) | `depth.depth_map` → `compute.inference_providers` | Mac: Core ML → CPU; Windows: DirectML → CPU. CUDA EP is never present (Windows ships `onnxruntime-directml`). Silent fallback, logged only. The confidence view always uses CPU (`gpu=False`). |
| Subject (U²-Net-P, default) | `ai_masks._u2net` | **CPU only** (hard-coded) |
| Subject (BiRefNet Lite, optional) | `ai_masks._birefnet` | Core ML / DirectML → CPU |
| Portrait alpha (MODNet, optional) | `portrait_matte.portrait_alpha` | **CPU only** (hard-coded) |
| Aperture correlation + node composite | `bokeh_renderer.composite` → `lens_native.correlate / node_*` | **CPU only**: native C core (AVX2/NEON) or OpenCV `filter2D`. No GPU code exists in the product. |
| Edge refinement, radiance, sRGB↔linear | `depth_refinement`, `bokeh_renderer._radiance`, `color.*` | CPU (OpenCV / NumPy) |

Confirmed: the F7 WGSL kernel (`research/lens-blur-f7` @ `ac734a5`, `tone_relay/lens_conv_gpu.py`, `native/lens_conv.wgsl`) never entered Studio; the panel itself prints `… / Bokeh CPU`.

### Where the time goes (X-T5, Amount .65, subject focus)

| Size | Core | p50 | correlation | resample | native node passes | everything else |
|---|---|---:|---:|---:|---:|---:|
| 520 live | OpenCV (`TONERELAY_LENS_NATIVE=0`) | 0.154 s | **70 %** | 0 % | – | 30 % |
| 1560 still | OpenCV | 3.21 s | **79 %** | 1 % | – | 20 % |
| 520 live | native (2.4 default) | 0.052 s | 27 % | 0 % | 13 % | 60 % |
| 1560 still | native | 0.648 s | 40 % | 3 % | 11 % | 47 % |
| 40 MP export render | native | 21.2 s | 19 % | 12 % | 9 % | 60 % |

The "78–80 % in convolution" figure is the OpenCV path. With the native core that 2.4 ships by default, correlation is 19–40 %; edge refinement (`depth_refinement.guided/refine`), `_radiance`, sRGB↔linear, box filters and tile orchestration dominate. Consequence: a GPU correlation alone can cut the still preview by at most 1/(1−0.40) = 1.7× and the 40 MP render by at most 1.2×, before transfer costs. Real gains need the whole per-tile composite on the device, or CPU work on the "everything else" share.

## 2. Pre-registered gates (written before any GPU measurement; not to be changed afterwards)

Baseline = the CPU path that 2.4.0 ships (native core when active, else OpenCV), same machine, same input, same analysis planes (models run once and are reused, so model nondeterminism is excluded).

**G1 correctness (RGB16, per render).** GPU vs CPU baseline: max |Δ| ≤ 2 codes, mean ≤ 0.02 codes, ≥ 99.99 % of values ≤ 1 code. This is the F7 exact gate, not relaxed (native vs original observed max 1). Start-up kernel self-test: max relative error ≤ 1×10⁻⁵ or the GPU is refused. Test set: F3 nine real scenes (1560 still and 520 live), X-T5 40 MP full, a7R V 61 MP (public `a7RV-lossless-large.ARW`); settings circle / five / cat-eye .6 / boost .2 and .8, Amount .3 / .65 / .9. Hosted or software adapters (llvmpipe, WARP, VMs) count only as correctness evidence.

**G2 speed (same machine, physical GPU only).** A platform backend (Metal, D3D12, Vulkan) may become the default only if all hold: drag p50 ≤ CPU p50 and ≤ 100 ms; drag p95 ≤ CPU p95; still preview ≤ 0.85 × CPU; 40 MP and 61 MP export ≤ 0.85 × CPU; peak process RAM ≤ CPU + 10 %; VRAM peak recorded. Long-standing targets (still GPU ≤ 0.3 s) are reported, not used to decide the default.

**G3 stability.** No adapter, adapter refusal, shader/self-test failure, out-of-memory, device loss mid-render, cancellation, and rapid photo switching must each end in a CPU result (or a clean cancel) with the reason visible in the backend status, never a crash, frozen slider, failed export, growing memory over 50 renders, or pixels from another photo.

**Default rule.** GPU stays off (opt-in) on every platform until G1–G3 pass on that physical platform with a returned `results-*.zip`. Without such a file the platform is "未驗證", not "passed".

**ONNX inference (depth/subject).** A GPU execution provider stays default only where it is faster than CPU on that machine and its depth agrees with CPU (Spearman ≥ 0.999, max |Δ| ≤ .01 on the relative map); otherwise CPU. Measured by the same acceptance kit.

## 3. Choice of GPU technology

wgpu/WGSL (already a pinned dependency, `wgpu==0.33.0`, BSD-2; used by the colour LUT since 2.3.2) covers Metal on Apple Silicon and Intel Macs and D3D12/Vulkan on Windows (including NVIDIA) from one shader. A native CUDA path would add the CUDA toolkit/runtime (licence, ~GB size) for one vendor; it is not written unless the RTX 3080 numbers show wgpu D3D12/Vulkan is insufficient. DirectML/Core ML apply to ONNX inference only.

## 4. Implementation (commit 2 onward; gates above unchanged)

- `tone_relay/lens_gpu.py`, `tone_relay/native/lens_conv.wgsl`: F7 kernel made product-safe. Same dot2 arithmetic in two entry points (`correlate`, and `correlate_tiled`, which stages 16 × 16 output tiles in workgroup memory for kernels up to 33 × 33 — every kernel the renderer produces after its power-of-two reduction); they agree bit for bit. Persistent pipeline and grow-only buffers; inputs larger than the buffer budget (default 256 MB, capped at the adapter's storage-binding limit) run as row bands with a kh−1 halo, which gives exactly the unbanded values, so 40 MP / 61 MP never need one huge buffer. Allocation failure halves the budget down to 16 MB, then CPU. Validation errors, device loss or non-finite output switch the GPU off for the session; the reason is kept. Kernels under 11 × 11 and calls under 64 k values stay on the CPU (transfer would cost more). Cancellation is checked before each band.
- `bokeh_renderer._integrate`: GPU first when enabled, else the unchanged CPU path (native core / OpenCV), which remains the reference.
- Opt-in only: menu 運算 › 鏡頭模糊 GPU 加速（實驗性） (setting `lens_gpu`, default off), or `TONERELAY_LENS_GPU=1/0`. Software adapters only with `TONERELAY_LENS_GPU_ALLOW_CPU=1` (tests).
- 後端狀態 in the Lens Blur panel (`tone_relay/lens_backends.py`): depth, subject, alpha, aperture correlation, layer compositing and colour, each with what actually ran and the reason for any fallback (ONNX provider failures are now recorded by `compute.note_fallback`).
- Not moved to the GPU in this round: the per-node compositing, resampling, edge refinement, radiance and sRGB↔linear. Per the diagnosis these are 60 % of the time with the native core, so the expected speed-up from this round alone is small; the acceptance kit measures it instead of assuming it.
- Metal note: Apple's shader compiler enables fast math by default; if wgpu does not disable it, the compensated sum could be simplified. The start-up self test and G1 render gate in the kit detect that on the M4.

## 5. Acceptance kit

`scripts/lens_gpu_acceptance.py`, launched by `Run_LensGPU_Acceptance_Mac.command` (beside ToneRelay.app) or `Run_LensGPU_Acceptance_Windows.cmd` (beside ToneRelay.exe), packaged by `scripts/build_desktop.py`. Uses only the public X-T5 (40 MP) and a7R V (61 MP) fixtures (downloaded and hash-checked, or from `validation-raw/`). Writes `results-lensgpu-<system>-<arch>-<utc>.zip` with: hardware, wgpu adapters, ONNX providers, Core ML / DirectML depth vs CPU (time and agreement), CPU vs GPU renders at 520 live / 1560 / 40 MP / 61 MP in separate processes (p50, p95, peak RAM, NVIDIA VRAM snapshot, Lens Blur GPU buffer peak), the G1 settings matrix, G3 stability (cancel, 16 MB forced banding, 50 alternating renders, simulated device loss) and the G1–G3 verdict. No physical GPU → every GPU row is "not-run". The build that carries the kit is identified as `2.4.1-gpu.1` Build 20411 (acceptance build, not a release).

## 6. Physical results

### Windows · RTX 3080 (owner, 2026-12-18 09:01–09:08 UTC, build 2.4.1-gpu.1 / `c3f0ac1`)

Raw: `benchmarks/results/lens-gpu-241/results-lensgpu-windows-amd64-20261218T090059Z.json`. Machine: Ryzen 9 7845HX (24 threads), 64 GB, GeForce RTX 3080 (driver 610.88, 20 GiB reported), Windows 11. The kit chose **D3D12 · RTX 3080** (discrete); self test 3.7 × 10⁻⁹. Native CPU core: AVX2, 8 threads.

| Render | CPU p50 | GPU p50 | GPU/CPU | G1 max / mean | Peak RAM CPU → GPU |
|---|---:|---:|---:|---|---|
| X-T5 520 live (35 renders) | 0.0475 s (p95 0.054) | 0.048 s (p95 0.060) | 1.01 | 1 / 0.0 | 282 → 368 MiB |
| X-T5 1560 still | 0.580 s | 0.621 s | 1.07 | 1 / 0.0 | 293 → 452 MiB |
| X-T5 40 MP | 19.0 s | 21.4 s | 1.13 | 1 / 0.0 | 717 → 981 MiB |
| a7R V 61 MP | 44.9 s | 50.5 s | 1.12 | 1 / 0.0 | 1010 → 1270 MiB |

- **G1 pass**: all four sizes and the 15-setting matrix, max 1 code.
- **G3 pass**: cancel; 16 MB forced banding identical over 822 bands; 50 alternating renders identical, 0 MiB RSS growth; simulated device loss gives an identical CPU result with the reason shown.
- **G2 fail**: GPU 1–13 % slower and +26–54 % peak RAM. Only "drag p50 ≤ 100 ms" passes, and the CPU passes it too. By the pre-registered rule **the GPU stays off on Windows**.
- **Why it is slower**: the GPU spent 6.9 s in 570 correlation calls at 40 MP (≈ 12 ms per call, including padding, upload, synchronous readback and copies) and 20.9 s in 1,142 calls at 61 MP. That is more than the AVX2 native core needs for the same work, and correlation is only about a fifth of the render. This confirms §1: per-call round trips cannot beat an 8-thread AVX2 core. A speed-up needs the whole per-tile composite resident on the GPU, or less CPU work in the other ~60 %.
- **ONNX depth**: DirectML is installed (`DmlExecutionProvider` listed), but `depth_map(gpu=True)` ran on the CPU. The DirectML session failed, and this kit version did not record why. The panel's 後端狀態 shows the reason. The kit now records it (`onnx_depth.gpu.fallback_reason`), and `lens_gpu.status()` now splits GPU time into pad / upload / run+readback / check.
- Still-preview target "GPU ≤ 0.3 s": not met (0.62 s).

### Apple M4

Pending (owner running the kit).

### Apple M4 (owner, 2026-12-18 09:16 UTC, build 2.4.1-gpu.1 / `c3f0ac1`)

Raw: `benchmarks/results/lens-gpu-241/results-lensgpu-mac-arm64-20261218T091553Z.json`. Machine: Mac16,1 (Apple M4, 10 cores, 24 GB), macOS 27.3; native core NEON, 8 threads.

- **GPU rows not-run**: wgpu could not start (`No module named 'rubicon'`). wgpu 0.33 imports Rubicon-ObjC on macOS, and the Mac runtime seed (1.8.1 archive, `scripts/runtime-lock.json`) never contained it, although 第三方來源.txt lists it. So in every packaged Mac build so far, **all wgpu use fell back to the CPU, the 2.3.2 colour LUT included**. The packaged smoke test missed it because it switches the accelerator off on hosted runners. G1–G3 on the M4 are therefore still 未驗證.
- **CPU baseline on the M4**: drag 0.035 s (p95 0.037), still 0.306 s, 40 MP 10.3 s, 61 MP 26.7 s; peak RAM 307 / 316 / 763 / 1,058 MiB. The CPU still preview is already at the 0.3 s GPU target.
- **ONNX on both machines**: the owner's 後端狀態 tooltip shows why the GPU depth session never started:
  - Core ML: *"Conflicting session configuration: explicitly added the CPU EP … but also disabled fallback to the CPU EP"*.
  - DirectML: *"This session contains graph nodes that are assigned to the default CPU EP, but fallback to CPU EP has been explicitly disabled"*.
  - Cause: `compute.inference_session` adds `session.disable_cpu_ep_fallback=1` for every GPU provider, and ONNX Runtime 1.23.2 / 1.24.4 refuses that combination for Depth Anything V2. So depth (and every other ONNX model using that helper) has always run on the CPU in practice.

### Fixes in build 2.4.1-gpu.2 (Build 20412)

1. The Mac runtime adds the pinned `rubicon_objc-0.6.0-py3-none-any.whl` (BSD-3-Clause, 64,366 bytes, SHA-256 `0b6f34a3…0c930422`, from files.pythonhosted.org). `tests/packaged_smoke.py` now imports `wgpu.backends.wgpu_native` in the packaged runtime.
2. `inference_session(..., allow_cpu_nodes=True)` lets ONNX Runtime place unsupported nodes on the CPU. Depth uses it **only while the experimental Lens Blur GPU switch is on**; everything else keeps the 2.3 rule. The kit measures CPU vs GPU (strict) vs GPU (relaxed): time, Spearman and max difference. The pre-registered ONNX rule still decides any default.
3. The kit records ONNX fallback reasons and GPU phase timings (pad / upload / run+readback / check).

Other features with ONNX GPU sessions (BiRefNet, LaMa, …) belong to other owners and are unchanged. The finding is recorded here for them.

### Apple M4, build 2.4.1-gpu.3 (owner, 2026-12-18 12:08 UTC)

Raw: `benchmarks/results/lens-gpu-241/results-lensgpu-mac-arm64-20261218T120816Z.json`. wgpu now starts: **Metal · Apple M4** (integrated), self test 1.9 × 10⁻⁷.

| Render | CPU (gpu.3) | GPU Metal | GPU/CPU | G1 |
|---|---:|---:|---:|---|
| 520 live | 0.032 s | 0.036 s | 1.13 | max 1 |
| 1560 still | 0.151 s | 0.235 s | 1.56 | max 1 |
| 40 MP | 3.83 s | 4.86 s | 1.27 | max 1 |
| 61 MP | 10.48 s | 14.29 s | 1.36 | max 1 |

- **G1 fail**, narrowly: 2 of 15 matrix settings (Amount .9) had a mean of 0.0237 codes against the 0.02 limit; max 1 everywhere.
- **G2 fail**: slower everywhere. Of 18.2 s GPU time at 61 MP, run + readback was 91 %.
- **G3 pass**.
- **ONNX**: Core ML still not used. With the strict rule, ONNX Runtime refuses the session; with the relaxed rule, the session starts but does not put Core ML first (`無法使用 CoreMLExecutionProvider`).

### Decision (owner, 2026-12-18 20:17): the GPU option is shelved

Both physical platforms are slower on the GPU than on the CPU. The 運算 menu item is removed. The app forces `lens_gpu` off at start-up, even if an earlier test build stored it on. The code, the kit and `TONERELAY_LENS_GPU=1` stay for development. A future GPU attempt would have to move the whole per-tile composite onto the device (§1), not just the convolution.

### CPU result on the owner's M4 (same machine: gpu.1 = 2.4.0 CPU code, gpu.3 = 2.4.1 CPU round)

| Render | 2.4.0 | 2.4.1 | Speed-up | Peak RAM |
|---|---:|---:|---:|---|
| Drag 520 | 0.035 s | 0.032 s | 1.1× | 307 → 307 MiB |
| Still 1560 | 0.306 s | 0.151 s | **2.0×** | 316 → 336 MiB |
| 40 MP | 10.30 s | 3.83 s | **2.7×** | 763 → 1,147 MiB |
| 61 MP | 26.67 s | 10.48 s | **2.5×** | 1,058 → 1,662 MiB |
