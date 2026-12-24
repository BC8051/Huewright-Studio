# Studio 测试版安装与回滚

[繁體中文](INSTALL.zh-TW.md) · **简体中文** · [English](INSTALL.en.md)

## Huewright Studio 2.8.0 · Build 20810（原名 ToneRelay）

到 [Releases](https://github.com/BC8051/Huewright-Studio/releases/latest) 下载与电脑相符的 ZIP：`Huewright_2.8.0_Mac_AppleSilicon.zip`、`Huewright_2.8.0_Mac_Intel.zip` 或 `Huewright_2.8.0_Windows_x64.zip`。关闭旧版并备份照片目录、设置、预设、XMP 与模型，再把 ZIP 解压到新文件夹，打开 `Huewright.app` 或 `Huewright.exe`。不要覆盖旧的 `ToneRelay.app` 或文件夹；两者共用同一份编辑目录与设置，请一次只开一个。

Mac 版采用 ad-hoc 签名，未经 Apple 公证；第一次打开若被拦下，请到「系统设置 › 隐私与安全性」点「仍要打开」。改名前的旧版收不到这次的更新通知。要回退时，关闭 2.8、打开旧版并还原升级前的备份。新增、修复与改动见 [2.8.0 版本说明](RELEASE-2.8.0.zh-CN.md)。下方旧版段落保留当时的文件名。

## ToneRelay Studio 2.3.1 · Build 20301

从 [2.3.1 版本说明](RELEASE-2.3.1.md) 选择对应平台的完整程序。2.3 用户这次需要手动下载，升级前请退出旧版并备份本地目录、设置、预设、XMP 与模型。将完整 ZIP 解压到新文件夹，再从中启动 ToneRelay.app 或 ToneRelay.exe。回滚时使用 2.3 安装包和升级前的备份。

## ToneRelay Studio 2.3 RC 1 · Build 20300

从 [2.3 发布页](https://github.com/BC8051/Huewright-Studio/releases/tag/v2.3.0-rc.1) 下载对应平台 ZIP，解压至新文件夹后打开 ToneRelay.app 或 ToneRelay.exe。保留完整解压目录。Mac 包使用临时签名，尚待公证。升级前关闭旧版并备份照片目录、XMP 与模型。回滚时使用旧安装及升级前的备份。新版修复区域请在 2.3 编辑。

帮助菜单的更新中心支持关闭自动检查和离线模式。[版本功能](RELEASE-2.3.md) · [验收与已知限制](STATUS-2.3.md)

## ToneRelay Studio 2.2 RC 1 · Build 20200

从 [GitHub 发布页](https://github.com/BC8051/Huewright-Studio/releases/tag/v2.2.0-rc.1) 下载 Apple Silicon、Intel Mac 或 Windows x64 的完整 ZIP。Mac 解压后打开 ToneRelay.app，Windows 保留所有解压文件夹后打开 ToneRelay.exe。应用与 14 个受支持模型可以离线运行。Mac 版采用 ad-hoc 签名。

请先关闭 2.1 备份本地照片目录数据库、设置和自定义模型，保留 2.1 的程序副本。回滚时关闭 2.2，恢复升级前的备份后打开 2.1。旧版重存含新版功能的编辑会省略该功能参数。

在“光影工作室”可使用多光源、体积光和光学扩散。[模型指南](MODELS.zh-CN.md)和[验收指南](VALIDATION-2.2.md)提供操作步骤。


## Build 20010

- **Mac Apple Silicon**。完整解压累计更新 ZIP，双击 `Install_ToneRelay_All.command`。选择包含兼容 `ToneRelay.app` 的文件夹或原始 1.8.1 Apple Silicon ZIP。新版存放在“下载”文件夹。这是 ad-hoc 签名的测试版，尚未经过 Apple 公证。
- **Windows x64**。完整解压累计更新 ZIP，双击 `Install_ToneRelay_All.cmd`，选择包含 `ToneRelay.exe`、`runtime` 和 `resources` 的原程序文件夹，再运行新创建的 Build 20010 副本。
- Mac Intel 沿用旧版发布渠道。这轮仅验证 Build 20010 的 Apple Silicon 和 Windows x64 包结构，目标机和 GPU 状态见开发分支测试报告。

在“语言”菜单中切换繁體中文、简体中文或 English。单张或批量导出支持输出长边限制和水印。可选文字或图档，调整位置、尺寸、不透明度和边距。水印适用于 JPEG、PNG、TIFF、WebP 和 PSD。DNG 单独保留完整尺寸。

在“运算”→“本机 AI 模型中心”下载 LaMa FP32。安装后离线使用，也可切回内置 LaMa。光影工作室目前支持多尺度辉光及柔化范围。

## 回滚

升级前备份照片编辑库和设置，保留旧程序。关闭 Build 20010 后打开 Build 20009。新旧版本共用本机编辑库，旧版重新保存时可能移除新版专属字段。完整恢复前先关闭两个版本，再使用升级前备份。
