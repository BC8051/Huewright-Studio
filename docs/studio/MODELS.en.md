# ToneRelay 2.1 Model Library

[繁體中文](MODELS.zh-TW.md) · [简体中文](MODELS.zh-CN.md) · **English**

Get the full ZIP for your platform from [GitHub Releases](https://github.com/BC8051/ToneRelay-Studio/releases/tag/v2.1). Extract it, launch the app, and open **Model Library** from the main toolbar. The full release includes 13 model variants. Each row shows its use and availability. Model details identify its source and license. Included and installed models run offline.

## Switch or add models

1. Select a model, such as Depth Anything V2 Small FP32.
2. Select **Download / Resume** if the selected version is missing. For a manual install, download every file for that version from the [registry](../../MODEL_REGISTRY.json), then choose **Import from Folder**. Keep the depth model's .onnx and .onnx_data files in the same folder.
3. ToneRelay checks size and SHA-256 before activation. Use **Activate**, **Rollback**, or **Use Default Model** to switch between compatible versions.
4. **Remove Local Copy** removes files downloaded or imported into the model store. The installer manages embedded files. Supported model contracts are defined in the app registry.

## Relight and restoration

- **Light Studio → AI Relight**. Open a photo, raise **Light Strength**, and adjust position, distance, spread, warmth, and shadow contrast. The depth model estimates relative scene structure for approximate point-light shading. Reflective, transparent, and occluded surfaces can have depth estimation errors.
- **Stray hair removal and background inpainting**. The full release selects LaMa FP32 by default and runs it on the local CPU. The compatible compact weights remain available in Model Library.
- **Developing a custom model**. New formats or input/output contracts require an inference adapter, pinned files and digests, and a code and weight license review.

Relight adjustments are saved as reversible ToneRelay edits. Rendered TIFF, PNG, PSD, DNG, JPEG, and WebP can include the result. Sensor-preserving DNG and 3D LUT exports follow their existing format contracts.
