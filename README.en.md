# ToneRelay 1.8.1 source code

[繁體中文](README.md) · [简体中文](README.zh-CN.md) · **English**

[Add models on macOS or Windows](docs/MODELS.en.md)

- [ToneRelay.py](ToneRelay.py) is the application entry point. The [tone_relay/](tone_relay/) package contains the desktop UI, RAW development, color tools, and export code.
- The original macOS Apple Silicon and Windows x64 1.8.1 archives contain byte-identical copies of all 30 Python files, the dependency list, and the WGSL shader. [SOURCE_MANIFEST.json](SOURCE_MANIFEST.json) records archive and source SHA-256 hashes.

Install the dependencies in requirements.txt with Python 3.12. Pass the original platform ZIP to scripts/restore_assets.py to restore bundled model weights, film presets, and related assets, then run python ToneRelay.py. The original installers provide the native launchers and embedded runtime.

See the original [quick start](快速使用.txt) and [third-party notices](第三方來源.txt).
