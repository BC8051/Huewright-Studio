# Huewright Studio 3.0.1 · Build 30001

[繁體中文](RELEASE-3.0.1.md) · **简体中文** · [English](RELEASE-3.0.1.en.md)

这一版只修 RAW：新相机的颜色、黑边，以及被误判为损坏的文件。功能与操作和 3.0.0 相同。3.0 的新界面、新功能与教程见 [3.0.0 版本说明](https://github.com/BC8051/Huewright-Studio/blob/v3.0.0/docs/studio/RELEASE-3.0.0.zh-CN.md)。

> **从 2.4.0 或更早的版本升级**：RAW 照片的默认样子、部分快捷键和导出行为和以前不同，请先看 [3.0.0 的“改动”](https://github.com/BC8051/Huewright-Studio/blob/v3.0.0/docs/studio/RELEASE-3.0.0.zh-CN.md#改动)。
>
> **从 3.0.0 升级**：下列相机的照片，颜色会和 3.0.0 不同。原本就正确的机型（例如 X-T5、70D、a7R V）颜色完全不变。另外，天空有细白点的照片修正后，亮度会有小幅变化，新旧机型都可能遇到。

## 修正

- **新相机偏色**：X-E5、GFX100RF、X-T30 III、Nikon Z50 II、Z5 II、OM-3、Panasonic S1R II、S1 IIE、Sony A7 V、RX1R III，现在使用各自的专用色彩。以前会偏色，而且没有提示。
- **Canon R6 Mark III、PowerShot V1 整张洋红**：黑位读错，已修正。
- **照片右边和下面的黑边（或绿边）**：A7 V、A1 II、RX1R III 的无损文件，以及 X-T30 III、X-M5。
- **Sony 的 Compressed、Compressed HQ，Nikon 的高效率 HE、HE★ 打不开**：3.0.0 误判为“不完整、已损坏”，现在可以正常打开和编辑。用 A7 V、Z8、Z9、Z f、Z6 III、Z5 II、Z50 II 的文件实测过。每次打开比无损文件多约半秒。
- **Panasonic S1、S1H、S1R、S5、G9、LX3、FZ28、FX150 和 Leica D-LUX 4 的 RAW 打不开**：3.0.0 误判为“不完整、已损坏”，文件其实没有问题，现在可以正常打开。
- **Canon 开启“HDR PQ”拍的 CR3 打不开**：文件内的预览是 HEVC，不是 JPEG。现在可以正常打开。
- **天空的细白点**：用默认的 Legacy 引擎和“标准”显影风格时，部分照片的大片天空或平整墙面会出现细白点，已修正。程序逐张判断，只处理看得出问题的照片，亮度也会更接近相机的 JPEG。

## 改动

- **不认得的相机**：暂用同品牌各机型的平均色彩，并在“编辑 › 细节”说明。以前会直接显示偏色的画面。
- **色彩更新**：R50 V、S1 II、A1 II、OM-5 II、OM-1 II、Panasonic FZ80／FZ82／FZ83／FZ85 也换成较新的专用色彩，差别很小，多数照片看不出来。
- **解不开的 RAW**：显示相机的 JPEG 并说明原因，不再一律说文件损坏。

## 旧的编辑

- 裁掉黑边的机型，蒙版、笔刷、修复、打光和裁剪会自动换算到新的范围，仍在照片上原来的位置。
- 自定义过色温的照片会换算成新的数字，画面的冷暖几乎不变；接近 2500 K 这类极端数字可能差一些。
- 用偏色的照片做过的“追色”，请重新分析一次。

## 已知限制

- Sony Compressed 和 Nikon HE 目前只用上面列出的机型实测过，其他相机的同类文件不一定能打开。Native F 解不开这两种压缩，请用 FP32 或 Legacy。
- 解不开的文件，可以先用 Adobe DNG Converter 转成 DNG（我们没有实测），或在相机改用无损压缩。
- 有纹理的表面（例如壁纸、水泥）仍可能出现小块泛白，改用 FP32 会比较平顺。噪点很高的天空也可能留有白点。
- Canon“HDR PQ”的文件没有可以参考的 JPEG 预览，用 Legacy 打开时可能偏暗，请调高曝光或改用 FP32。

## 没有用实拍文件验证的机型

- X-T6、Canon C50、Nikon ZR、Sony A7R VI、RX10 V、OM System PEN、Panasonic L10／ZS300、Hasselblad X2D II。色彩用的是公开的专用数值，但手上没有这些相机的文件，“编辑 › 细节”会注明。

## 安装与回退
1. 关闭旧版，备份照片目录（catalog）与 XMP。
2. 把 ZIP 解压到**新的文件夹**，打开 `Huewright.app` 或 `Huewright.exe`。旧的编辑会自动沿用。
3. 退回 3.0.0 时，在 3.0.1 编辑过的 A7 V、A1 II、RX1R III、X-T30 III、X-M5 照片，蒙版位置会偏移；请用第 1 步的备份还原。
