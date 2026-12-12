# ToneRelay 1.8.1 模型指南

[繁體中文](MODELS.md) · **简体中文** · [English](MODELS.en.md)

完整 ZIP 自带 Python 运行环境、预设和 10 个 ONNX 模型。保留完整程序目录，内置模型即可离线使用。

| 平台 | 完整包内的模型目录 |
| --- | --- |
| macOS | ToneRelay.app/Contents/Resources/tone_relay/assets/ |
| Windows x64 | ToneRelay/resources/tone_relay/assets/ |
| 源代码副本 | tone_relay/assets/ |

1. 获取 1.8.1 源代码副本。用原版 ZIP 运行 scripts/restore_assets.py，验证 SHA-256 并还原资源。
2. 把新 ONNX 及外部张量放到开发副本的模型目录，记录来源、版本、SHA-256、许可证和运行后端。
3. 保留原版权重以便回滚，按用途修改 [补景](../tone_relay/lama.py)、[降噪](../tone_relay/denoise.py)、[遮罩](../tone_relay/ai_masks.py) 或 [人像](../tone_relay/portrait_segments.py) 的固定文件名及加载接口。核对输入名称、尺寸、数据类型、归一化及输出范围。
4. 在 macOS 和 Windows 分别验证推理、离线、预览和导出，再将权重放进平台包的资源目录，重新打包和签名。

### macOS

~~~sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/restore_assets.py "/path/to/ToneRelay_1.8.1_Mac_AppleSilicon.zip"
.venv/bin/python ToneRelay.py
~~~

验证 CPU 与 Core ML。原版 LaMa 使用 CPU。独立的开发副本可保留原应用的签名。

### Windows x64

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\restore_assets.py "C:\path\ToneRelay_1.8.1_Windows_x64.zip"
.\.venv\Scripts\python.exe ToneRelay.py
~~~

验证 CPU 和 DirectML 的实际后端。应用内安装已支持的额外模型，可使用后续 Studio 的 [本机 AI 模型中心](https://github.com/BC8051/ToneRelay-Studio/blob/studio/phase-1/MODEL_REGISTRY.json)。完整权重列表见[繁体中文指南](MODELS.md)及[第三方来源](../第三方來源.txt)。
