# Export quality and watermark research

## Implementation

ToneRelay converts encoded sRGB to linear light before area averaging for reduced exports. It then encodes the result back to sRGB, retaining 16-bit values for its TIFF, PNG and PSD paths. JPEG continues to use the original 4:4:4 subsampling and quality setting. Output sizing only reduces dimensions. The setting defaults to source size.

The watermark is applied after sizing, with premultiplied linear RGB plus alpha resampling and the source-over operator. The image is untouched outside the covered patch. Logo ICC data is mapped to sRGB where present, and transparent logos keep their alpha. This treats the watermark as a finished-pixel overlay, so it is applied to flattened formats after the original/Linear DNG path.

## Sources and test design

- Don P. Mitchell and Arun N. Netravali, *Reconstruction Filters in Computer Graphics*, SIGGRAPH 1988. The paper compares interpolation/reconstruction tradeoffs, including aliasing and ringing. The present implementation uses OpenCV area reduction for its bounded averaging. Mitchell-Netravali and other windowed filters are future A/B candidates. [Paper](https://doi.org/10.1145/54852.378514)
- Thomas Porter and Tom Duff, *Compositing Digital Images*, SIGGRAPH 1984. Premultiplied “over” provides an explicit model for the edge matte. [Paper](https://dl.acm.org/doi/10.1145/800031.808606)
- Conceived from standard sRGB versus linear-light transfer functions and established image sizing semantics. A reduced black/white checkerboard gives encoded sRGB 0.735 after the correct average linear value of 0.5. [W3C CSS Color 4](https://www.w3.org/TR/css-color-4/#predefined-sRGB-linear) · [OpenCV resizing](https://docs.opencv.org/4.x/da/d54/group__imgproc__transform.html)
- Adobe documents separate sizing, output sharpening, and text or graphic watermarks. ToneRelay uses its existing native layout and shared rendering path. [Lightroom Classic export](https://helpx.adobe.com/lightroom-classic/desktop/export-photos/export-files-disk-or-cd.html)

Compare reduced RAW renders with fine foliage, high-contrast slanted lines, dark-to-bright transitions and CFA moiré, then inspect TIFF, PNG and JPEG at 100%. Preset output sharpening and print-specific soft-proofed comparisons are still open.
