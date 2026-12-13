# Lens Blur Apple Silicon preview verification

- Source: `d67c9631249e28abc1c9cb35b0bdb175b872de06` on `integration/231-lens-blur-mac-test`. Lens Blur source: `411ae27c76771ba9171b75a2253ca4937aa966f3`; base: `efdd39fc59dd14e0837b0224196430b6296f400e`.
- [Run 49060278086](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49060278086) succeeded on 2026-12-13. [Test package](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49060278086/artifacts/16654165973) and [evidence](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49060278086/artifacts/16653333817) expire January 12, 2027.
- Inner ZIP SHA-256: `9de2a8bfbca4cd0192b67d19c06fc1c8bf7f042202894736562ac11d6d1f422b`.
- Verified on hosted macOS 15.8.3 arm64: clean extracted launch and shutdown, 14 bundled model variants, real X-T5/a7R V/70D RAW, Lens Blur inference with bundled depth and subject CPU backends, Ring and amount editing, undo/redo, catalog persistence, full-size ICC RGB16 TIFF, preserved RAW hash, and 26 Lens Blur tests. Linux source ran 164 unit tests and separate Qt/color smoke checks.
- Open: Billy’s interactive and Lightroom Classic comparison, physical M4/RTX 3080, notarization, and approval to merge. Keep PR #13 unmerged and 2.3.1 Draft unchanged. The preview stores settings and catalog under `~/Library/Application Support/ToneRelay-Lens-Blur-Preview`.
