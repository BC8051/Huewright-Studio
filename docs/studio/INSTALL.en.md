# Studio preview installation and rollback

[繁體中文](INSTALL.zh-TW.md) · [简体中文](INSTALL.zh-CN.md) · **English**

## Build 20010

- **Mac Apple Silicon.** Fully extract the cumulative ZIP and open `Install_ToneRelay_All.command`. Select the folder containing a compatible `ToneRelay.app` or the original 1.8.1 Apple Silicon ZIP. The updater creates an app in Downloads. This preview is ad-hoc signed and pending notarization.
- **Windows x64.** Fully extract the cumulative ZIP and run `Install_ToneRelay_All.cmd`. Select the original extracted folder containing `ToneRelay.exe`, `runtime`, and `resources`, then open the new Build 20010 copy.
- The legacy Intel Mac channel remains available. See the development branch test report for package checks and outstanding native and GPU validation.

Use the Language menu to switch among Traditional Chinese, Simplified Chinese, and English. In single or batch export, set the long-edge limit or enable a text or graphic watermark. Size, opacity, inset, and position are adjustable for JPEG, PNG, TIFF, WebP, and PSD. DNG keeps the separate full-resolution output.

Use Compute → Local AI Model Center to install LaMa FP32 on demand. It runs offline after installation, and you can switch back to the bundled LaMa. Light Studio offers multi-scale bloom with a soft-knee control.

## Rollback

Back up the local edit database and settings before updating, and retain the previous app. Close Build 20010 and open Build 20009 to roll back the application. Both versions share the local edit database. Saving from an older build can remove newer fields. Close both versions before restoring the pre-upgrade backup.
