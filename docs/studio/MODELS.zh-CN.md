# Huewright Studio 模型库

[繁體中文](MODELS.zh-TW.md) · **简体中文** · [English](MODELS.en.md)

## ToneRelay Studio 2.3 RC 1 · Build 20300

2.3 RC 内置已有的 14 种模型，可按用途、授权与版本查找。试用 MODNet 时，在模型库选择「人像透明度蒙版」，下载或导入后打开「AI 移除与修复 → 去背景」，选择 MODNet 并选取背景。模型使用本机 CPU，原有背景蒙版仍可使用。

[MODNet · SHA-256](../../MODEL_REGISTRY.json)

## 质量配置

可选择 Lite、Balanced、Professional 或 Maximum Quality。Balanced 沿用 U²-Net-P。Professional 和 Maximum Quality 可使用 BiRefNet Lite，并按可用内存保留兼容的备用模型。可以手动切换并查看最近一次测试和实际推理后端。

在 [GitHub Releases](https://github.com/BC8051/ToneRelay-Studio/releases/tag/v2.2.0-rc.1) 下载适合系统的完整 ZIP。解压后启动软件，在主界面右上角点击“模型库”。完整包预载 14 个模型版本，并显示用途、来源、许可证和启用状态。内置和已安装的模型可离线推理。

## 切换或添加模型

1. 在“模型库”选择一项，例如 Depth Anything V2 Small FP32。
2. 如果尚未安装该版本，点击“下载／续传”。手动安装时，根据[模型清单](../../MODEL_REGISTRY.json)下载该版本的全部文件，再点击“从文件夹导入”。Depth Anything 的 .onnx 和 .onnx_data 必须位于同一文件夹。
3. Huewright 验证文件大小和 SHA-256 后启用模型。可以在同一家族“启用此版”、“回滚”或“恢复默认模型”。
4. “移除本机版”会清除下载或导入的副本。内置文件由安装包管理。兼容版本由软件的模型清单定义。

## AI 打光和修复

- **光影工作室 → AI 打光**。打开照片并提高“打光强度”，然后调整位置、距离、照射范围、暖度和阴影对比。模型从照片估计相对深度，再由点光源模拟照明。透明、反光或遮挡区域的深度估计可能有误差。
- **去杂毛和背景修复**。完整包默认使用 LaMa FP32，在本地 CPU 推理。也可以启用兼容的轻量权重。
- **开发自定义模型**。新增格式或 I/O 接口前，需要实现推理适配、固定版本和哈希，并审核代码与权重授权。

打光参数支持撤销、重做和编辑记录。16-bit TIFF、PNG、PSD、显影 DNG、JPEG 和 WebP 可包含打光效果。保留传感器数据的 DNG 和 3D LUT 按各自格式输出。
