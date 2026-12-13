# ToneRelay RAW Engine Research Database

Source of continuity: the 2026-12-11 ToneRelay RAW Engine Research Database brief and the preserved [Engine 2.0 research](RESEARCH.md). Keep the container/codec, sensor sampling, and rendering stages independent in tests.

| Test family | Format and sample types | Evidence and next gate |
| --- | --- | --- |
| Fujifilm | RAF X-Trans, Bayer, Super CCD and EXR, HIF as a rendered HEIF input | X-T5 RAF fixture required for Legacy and FP32 compatibility. Invalid X-Trans decoding needs explicit fallback. Super CCD/EXR and high-bit-depth HIF need separate camera samples. |
| Sony | ARW, SR2, SRF, compressed/lossless/full/medium/small and composite Pixel Shift | a7R V 61 MP ARW variants are available for testing. SR2, SRF and composite alignment remain separate compatibility gates. |
| Canon | CRW, CR2, CR3, C-RAW and Dual Pixel | 70D full CR2 plus sRAW/mRAW fixtures; Dual Pixel and C-RAW require separate decoding/interpretation tests. |
| Nikon, Panasonic, OM, Pentax | NEF/NRW/HE/HE*, RW2, ORF, PEF/DNG/Pixel Shift | Audit codec versions and unpacker flags before claiming coverage. Set apart multi-frame processing. |
| Leica, Hasselblad, Phase One, Sigma | DNG/RWL/Monochrom, 3FR/FFF, IIQ/MOS, X3F/Foveon | Distinguish linear DNG, single-sample mono and stacked sensors from mosaic data. Fallback on unsupported layout with a precise message. |
| Other and mobile | DCR/KDC/MRW/SRW, ProRAW, Linear DNG, GPR and mobile RGBW/RYYB/Quad/Nona | Probe metadata and sensor layout independently. Add fixtures and per-codec diagnostic errors before exposing dedicated processing. |

- Record camera model, ISO, compression, mosaic, CFA phase, orientation, crop and sensor-level clipping. Preserve As Shot, calibrated Kelvin, Legacy A/B and original buffers.
- Benchmark AMaZE, RCD, AHD, X-Trans Markesteijn, LMMSE and AI candidates on the same valid source. Separate RAW-domain RGB noise, luminance clusters, aliasing, false colors and speed. Verify redistribution rights before incorporating upstream implementation.
- Separate underexposure lift, partially clipped reconstruction and fully clipped generation. Calibrate black/white levels and noise per camera before claiming a transfer. Keep camera-dependent color accuracy (ColorChecker and ΔE00) separate from subjective comparisons against other editors.
- Original research and references include [LibRaw](https://www.libraw.org/docs/API-datastruct.html), [RawSpeed](https://github.com/darktable-org/rawspeed), [RawTherapee demosaicing](https://rawpedia.rawtherapee.com/Demosaicing), [Adobe DNG SDK](https://helpx.adobe.com/camera-raw/desktop/dng-and-file-formats/digital-negative.html), [Samsung Unified Demosaicing](https://github.com/SamsungLabs/unified-demosaicing), [RawHDR](https://github.com/yunhao-zou/RawHDR), [SID](https://github.com/cchen156/Learning-to-See-in-the-Dark) and [ELD](https://github.com/Vandermode/ELD).

## Build 20200 · RAW Engine 2.2

- The FP32 route checks the complete 6 × 6 X-Trans geometry, including crops that start at different CFA phases. Quad Bayer and Nona Bayer require a valid Bayer arrangement in the coarser grid. Unrecognized, stacked and special sensor layouts follow their existing Legacy routes.
- X-Trans previews use native sensor positions through white balance, demosaicing and partial highlight estimation. The engine reduces the resulting linear RGB strips by area before display mapping. Bayer previews still use the existing reduced mosaic route.
- The new X-Trans green estimate uses opposing measured samples, with direction confidence inferred from adjacent green pairs. In areas without a reliable direction, the engine uses its existing isotropic estimate. The measured samples survive the demosaic pass unchanged.
- Sensor black and white levels come from LibRaw. Invalid or missing per-channel white levels fall back to the reported global white level. Highlight estimation consults unsaturated data only when the neighboring color ratios agree. The diagnostic distinguishes complete clipping from partial clipping and estimation. [LibRaw data structures](https://www.libraw.org/docs/API-datastruct.html)

The [RAW 2.2 verification](studio/RAW-2.2.md) identifies which formats and output paths were tested. Its preview comparison measures agreement with that version's own full-resolution development.

## RAW 3.0 · isolated P0

See [sample index](../RAW_COMPATIBILITY_MATRIX.json) and [audit and commands](../RESEARCH_PROGRESS.md). The 16 historical 512 px cases include 12 FP32 previews, three Legacy fallbacks and one unsupported GoPro unpack. File verification alone does not imply successful decoding. Preserve the earlier receipts, including the failure. New camera claims apply only to the precise tested sample.
