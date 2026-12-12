# ToneRelay 1.8.1 源代码

[繁體中文](README.md) · **简体中文** · [English](README.en.md)

[添加与管理模型 · Mac／Windows](docs/MODELS.zh-CN.md)

- 应用从 [ToneRelay.py](ToneRelay.py) 启动。[tone_relay/](tone_relay/) 包含桌面界面、RAW 显影、调色和导出代码。
- 代码来自原版 macOS Apple Silicon 和 Windows x64 的 1.8.1 安装包。30 个 Python 文件、依赖清单和 WGSL 代码逐一核对，内容完全一致。[SOURCE_MANIFEST.json](SOURCE_MANIFEST.json) 记录安装包与源文件的 SHA-256。

使用 Python 3.12 安装 requirements.txt 中的依赖。将适用平台的原版安装 ZIP 传给 scripts/restore_assets.py，以恢复模型权重、胶片预设及其他应用资源，再运行 python ToneRelay.py。原生启动器和嵌入式运行环境随原安装包提供。

原版文档见 [快速使用](快速使用.txt) 和 [第三方来源](第三方來源.txt)。
