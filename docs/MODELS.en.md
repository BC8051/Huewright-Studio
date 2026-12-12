# ToneRelay 1.8.1 model guide

[繁體中文](MODELS.md) · [简体中文](MODELS.zh-CN.md) · **English**

The full installer ZIP includes the native environment, presets, and ten ONNX models. Keep the extracted package together to use the original models offline.

| Platform | Model directory inside the package |
| --- | --- |
| macOS | ToneRelay.app/Contents/Resources/tone_relay/assets/ |
| Windows x64 | ToneRelay/resources/tone_relay/assets/ |
| Source checkout | tone_relay/assets/ |

1. Start from a separate 1.8.1 source checkout. Run scripts/restore_assets.py on the original ZIP to restore and verify the bundled assets.
2. Store the new ONNX and any external tensor files in the development asset directory. Record its revision, SHA-256, license, and expected backend.
3. Version 1.8.1 resolves models by code-defined paths and interfaces. Adjust the [inpainting](../tone_relay/lama.py), [denoising](../tone_relay/denoise.py), [masking](../tone_relay/ai_masks.py), or [portrait](../tone_relay/portrait_segments.py) loader. Check input names, dimensions, types, channels, normalization, and output ranges.
4. Verify inference, preview, export, and offline use on both operating systems. Put the verified model in each package’s asset directory, then repackage and sign. Keep the original binaries and assets for rollback.

### macOS

~~~sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/restore_assets.py "/path/to/ToneRelay_1.8.1_Mac_AppleSilicon.zip"
.venv/bin/python ToneRelay.py
~~~

Validate CPU and Core ML where applicable. The bundled LaMa uses CPU. Use an independent checkout to preserve the original app signature.

### Windows x64

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\restore_assets.py "C:\path\ToneRelay_1.8.1_Windows_x64.zip"
.\.venv\Scripts\python.exe ToneRelay.py
~~~

Validate the actual CPU and DirectML providers. For in-app installation of supported additional models, see the [later Studio Model Center registry](https://github.com/BC8051/ToneRelay-Studio/blob/studio/phase-1/MODEL_REGISTRY.json). See [the original model inventory](MODELS.md) and [third-party notices](../第三方來源.txt).
