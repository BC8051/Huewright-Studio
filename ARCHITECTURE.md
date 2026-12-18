# ToneRelay Studio Architecture

The repository preserves the established `tone_relay/` package and reused the 1.8.1 platform runtimes. The Build 20009 overlay is recorded independently in `BASELINE.json`.

| Boundary | Current implementation | Near-term work |
| --- | --- | --- |
| RAW decoding | `raw_develop`, `raw_engine`, `imaging`, `buffers`. LibRaw/rawpy metadata and unpacking, CPU FP32 alternatives and Legacy fallback. | Camera calibration, isolated worker and sensor-specific regression fixtures. |
| Color and rendering | `color`, `color_gpu`, `preview`, `imaging`. Shared tile-based output, asynchronous proxy and settled previews, independent original view. | Fine-grained Render Graph caching and GPU memory limits. |
| Light Studio | `bloom` and `Optics`. Multiscale RGB diffusion in linearized rendered RGB. | Linear scene HDR work, remaining optical effects and measured GPU execution. |
| Local AI | `model_store`, `model_dialog`, `lama`, `background`, `flyaways` and `flyaway_repair`. Verify selected model hash and preserve fallback. | Higher-resolution alpha matting and inpainting qualification, native provider validation, memory budgets and isolation. |
| Export | `exports`, `batch`, `output_finish`. Common non-destructive render and format-specific output finishing. | Resampling comparison on real photographs, profile soft proof, output sharpening. |
| UI and data | Native Qt, `i18n`, `EditStore`, XMP. Language selection does not change settings or image identity. | Close remaining diagnostic translation gaps and automate native no-crash QA. |
| Release | `scripts/build_desktop.py`, `build_cumulative.py`, `runtime-lock.json`, `SOURCE_ASSETS.json`. | Signed manifest, verified notarization and Windows signatures, dedicated physical GPU runners. |

Large assets remain content-addressed. Pure computation modules avoid direct Qt dependencies where possible. The base Native UI, scaling and ABI should be changed in measured increments.
