# Development status · Build 20200

Build 20200 is the 2.2 release candidate. See the [development and verification record](docs/studio/DEVELOPMENT-2.2.md) for integrated changes, benchmarks, open items and device acceptance.

## Development status · Build 20100

- Model Library is available from the main toolbar in all three UI languages. It shows 13 packaged variants and supports verified install, switching and rollback for managed variants.
- Local depth-based point lighting is integrated with the shared renderer and persisted edit settings. Generative relighting and physical GPU measurements are still open.
- The full release workflow packages the recorded 1.8.1 runtimes with Studio source and verified weights. Platform-specific evidence is attached to the release.

## Development status · Build 20010

| Scope | Status | Evidence or remaining work |
| --- | --- | --- |
| Build 20009 baseline | Source reconstructed and verified | 26 identical shared Python modules in both cumulative updates, full source archive verified, original platforms and assets locked. |
| Three UI languages | Implemented | Live switching and settings persistence exercised in Qt. Some inherited diagnostic/error text and system dialogs follow their original locale or OS. |
| Three-language repository docs | Implemented | README and install/rollback in Traditional Chinese, Simplified Chinese, and English. |
| Watermark and export sizing | Implemented | Single and batch work through one renderer. DNG and LUT remain faithful to their own data contracts. |
| Light Studio | First feature implemented | Linear-light multi-scale bloom, editable controls, undo, preview and export. Volumetric light, flare and other optical effects are open. |
| Larger restoration | Optional LaMa FP32 implemented | Real CPU inference, both background repair and existing stray-hair inpainting paths. Two synthetic tests show similar fidelity to the bundled mode. Native GPU support and high-resolution alpha matting remain open. |
| Native stability | Baseline fixes preserved | Linux offscreen verifies key flows. macOS/Windows click-through, M4 and RTX 3080 hardware and long-duration stress remain open. |
| RAW 3.0, color 3.0, render graph, layers and SDK | Open | Plan dependency-first work following the research database, fixture coverage and native crash gates. |

Developer updates retain the existing runtime contract and use copies. Keep the previous release and a catalog backup while testing.
