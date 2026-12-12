# Studio 测试版安装与回滚

[繁體中文](INSTALL.zh-TW.md) · **简体中文** · [English](INSTALL.en.md)

## Build 20010

- **Mac Apple Silicon**。完整解压累计更新 ZIP，双击 `Install_ToneRelay_All.command`。选择包含兼容 `ToneRelay.app` 的文件夹或原始 1.8.1 Apple Silicon ZIP。新版存放在“下载”文件夹。这是 ad-hoc 签名的测试版，尚未经过 Apple 公证。
- **Windows x64**。完整解压累计更新 ZIP，双击 `Install_ToneRelay_All.cmd`，选择包含 `ToneRelay.exe`、`runtime` 和 `resources` 的原程序文件夹，再运行新创建的 Build 20010 副本。
- Mac Intel 沿用旧版发布渠道。这轮仅验证 Build 20010 的 Apple Silicon 和 Windows x64 包结构，目标机和 GPU 状态见开发分支测试报告。

在“语言”菜单中切换繁體中文、简体中文或 English。单张或批量导出支持输出长边限制和水印。可选文字或图档，调整位置、尺寸、不透明度和边距。水印适用于 JPEG、PNG、TIFF、WebP 和 PSD。DNG 单独保留完整尺寸。

在“运算”→“本机 AI 模型中心”下载 LaMa FP32。安装后离线使用，也可切回内置 LaMa。光影工作室目前支持多尺度辉光及柔化范围。

## 回滚

升级前备份照片编辑库和设置，保留旧程序。关闭 Build 20010 后打开 Build 20009。新旧版本共用本机编辑库，旧版重新保存时可能移除新版专属字段。完整恢复前先关闭两个版本，再使用升级前备份。
