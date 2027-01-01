# 安装、升级与回退

[繁體中文](INSTALL.zh-TW.md) · **简体中文** · [English](INSTALL.en.md)

## Huewright Studio 3.2.0 · Build 32000（原名 ToneRelay）

新功能与改动见 [3.2.0 版本说明](RELEASE-3.2.0.zh-CN.md)；3.1 的见 [3.1.0 版本说明](RELEASE-3.1.0.zh-CN.md)；3.0 的新界面、新功能与教程见 [3.0.0 版本说明](RELEASE-3.0.0.zh-CN.md)。

### 下载与打开

到 [Releases](https://github.com/BC8051/Huewright-Studio/releases/latest) 下载与电脑相符的 ZIP。每个 ZIP 都是完整程序，解压后即可离线使用。

| 电脑 | 下载文件 | 打开方式 |
| --- | --- | --- |
| Mac（M 系列 Apple 芯片，macOS 13 以上） | `Huewright_3.2.0_Mac_AppleSilicon.zip` | 解压后打开 `Huewright.app` |
| Mac（Intel，macOS 14 以上） | `Huewright_3.2.0_Mac_Intel.zip` | 解压后打开 `Huewright.app` |
| Windows 10／11（64 位） | `Huewright_3.2.0_Windows_x64.zip` | 整个文件夹解压后打开 `Huewright.exe` |

- **Mac 第一次打开被拦下**：Mac 版采用 ad-hoc 签名，没有经过 Apple 公证。请到“系统设置 › 隐私与安全性”，确认名称是 Huewright 后点“仍要打开”。
- **Windows 第一次打开被拦下**：Windows 版没有代码签名。若出现“Windows 已保护你的电脑”，点“更多信息”，再点“仍要运行”。

### 从 3.0 或 3.1 升级

1. 关闭 Huewright，备份文件夹（位置见下表）和照片旁边的 XMP。
2. 把 ZIP 解压到新的文件夹，打开新版。3.0、3.1 和 3.2 用同一个文件夹，编辑会直接出现。
3. 3.1 会把编辑、评分、旗标和标签存到照片旁边的 `.xmp`；以前编辑过的照片，在打开它的文件夹时补上。原始照片不会被改写。不想要的话，到“偏好设置”（Ctrl+,）关闭“编辑时自动把设置存到照片旁边（XMP）”。

### 从 2.4.0 或更早的版本升级

1. 关闭旧版，备份旧版的文件夹（位置见下表）和照片旁边的 XMP。
2. 把 ZIP 解压到新的文件夹，不要覆盖旧的 `ToneRelay.app` 或文件夹。
3. 打开 Huewright。第一次打开时，它会把旧版的编辑、设置、预设与模型复制到自己的文件夹；旧文件夹保留不动。磁盘空间不够而无法复制时，这次会先用旧文件夹，下次打开再试。
4. 之后请只用新版。复制只做一次，在旧版做的编辑不会出现在新版。

改名前的旧版收不到这次的更新通知，需要手动下载。

### 数据放在哪里

| 电脑 | 3.0、3.1、3.2 的文件夹 | 2.4 以前的文件夹 |
| --- | --- | --- |
| Mac | `~/Library/Application Support/Huewright/Data` | `~/Library/Application Support/ToneRelay/拾色 RAW · ToneRelay` |
| Windows | `%LOCALAPPDATA%\Huewright\Data` | `%LOCALAPPDATA%\ToneRelay\拾色 RAW · ToneRelay` |

- `photo-edits.sqlite3`：编辑目录，也就是每张照片的编辑、评分、旗标与标签。
- `catalog-backups`：编辑目录的每日备份，保留最近 5 份，文件名有日期。
- `xmp-history.sqlite3`：较早的 XMP 版本。
- `models`：下载的模型。

原始照片不在这里，程序也不会改写它们。

### 用备份还原编辑目录

目录损坏时，程序会自动用备份补回来，不用动手。想自己回到某一天，请这样做：

1. 关闭 Huewright。
2. 把 `Data` 里的 `photo-edits.sqlite3` 移到别的地方。有名称开头相同的文件（例如 `photo-edits.sqlite3-journal`）也一起移走。
3. 从 `catalog-backups` 复制那一天的文件到 `Data`，改名为 `photo-edits.sqlite3`。
4. 打开 Huewright。那一天之后的编辑不会在里面。

### 回到旧版

- **退回 3.1**：关闭 3.2，打开 3.1。编辑都还在，但 3.2 的新功能不会起作用；虚拟副本、快照、相册和规则在 3.1 看不到，回到 3.2 时还在。在 3.1 继续编辑某张照片，那张照片 3.2 才有的设置会消失。
- **退回 3.0**：关闭 3.1，打开 3.0。编辑都还在，但 3.1 的新功能不会起作用，用过这些功能的照片样子会不同。照片旁边的 `.xmp` 可以留着。
- **退回 2.4 或更早的版本**：关闭新版，打开原本的旧版。升级前的编辑还在它自己的文件夹里；被新版改写过的 XMP，请用升级前的备份还原。新版的数据留在自己的文件夹，之后还能再用。

以下是各旧版当时的说明，文件名与做法只适用于该版本。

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
