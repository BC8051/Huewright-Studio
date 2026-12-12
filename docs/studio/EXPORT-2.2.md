# Rendered export in Studio 2.2

The shared single-photo and batch export controls offer screen, matte paper and glossy paper sharpening. They also offer JPEG quality and chroma subsampling, WebP lossless or lossy compression, reversible TIFF compression, and PNG compression level. Sharpening and source metadata transfer are opt-in. Existing settings continue to use JPEG quality 96 at 4:4:4, lossless WebP, Deflate TIFF, and PNG compression level 4.

## Image processing

1. Develop the original at full size with the usual render and adjustment settings.
2. Apply the requested output-size limit with the existing linear-light area resampler.
3. For the selected medium, sharpen linear sRGB luminance using a Gaussian residual. Attenuate small residuals and strong edges, constrain luminance to its immediate neighborhood, and cap the positive RGB gain at available channel headroom. Process each band with its surrounding rows so boundaries between bands stay continuous.
4. Composite the watermark after sharpening. Convert to 8-bit only for the JPEG and WebP encoders. TIFF, PNG, and flat PSD retain 16-bit samples and embedded sRGB ICC.

The media presets use different output-pixel radii and gains. The preview applies the same finishing steps at thumbnail scale. Print-media presets require validation on a printer and paper combination for a specific print job. The original sensor-data DNG and its profile continue through the existing converter and sample verification. Editable and rendered Linear DNG retain their full-size linear data contracts.

## Metadata

The **Keep capture and copyright metadata** option transfers selected camera, lens, and exposure fields plus title, caption, creator, keywords and copyright when the source has them. Recognized IPTC IIM descriptive fields are mapped to IPTC Core properties in XMP. Explicit EXIF is included in JPEG, WebP and PNG; TIFF carries supported native camera tags plus XMP, and flat PSD carries the selected fields in XMP. Pixel orientation and dimensions describe the rendered file. The selected field list excludes GPS, equipment serial numbers, and maker notes. RAW metadata transfer can use the embedded preview JPEG, so availability depends on the source camera and container.

## Validation

The eight tests in `tests/test_export22.py` exercise the three media profiles, hard-edge and highlight clipping bounds, band seams, watermark order, sample-exact 16-bit TIFF and PNG readback, both JPEG and WebP encoding modes, selected EXIF/IPTC, batch parity, and full-size Linear DNG independence. All eight and the four inherited `test_studio.py` regression tests passed on Linux x86-64 using the pinned application dependencies. A separate Qt offscreen exercise verified finishing preview and settings persistence.

Use `tests/bench_export22.py` for actual TIFF exports with a supplied RAW fixture. Point PYTHONPATH at the checked-out app revision and use `--mode baseline` or `--mode default` for same-settings comparisons, then run `--mode sharpen` for the matte profile at 60 percent. The helper uses CPU and one OpenCV thread. It records output dimensions, peak process RSS, wall-clock time, TIFF pixel SHA-256, white samples, and original SHA-256 integrity. Pixel identity checks compare actual TIFF strips in the same order. Repeat trials on an idle machine for latency comparisons.

## References

- Adobe describes media-specific output sharpening applied after editing. ToneRelay's implementation uses an independent linear-light Gaussian residual and bounded gain. [Lightroom Classic export guide](https://helpx.adobe.com/lightroom-classic/desktop/export-photos/export-files-disk-or-cd.html)
- Durand's computational photography text describes the unsharp mask, halo formation and nonlinear controls. [Neighborhood operations and convolution](https://people.csail.mit.edu/fredo/comp-photo-book/03-basic-image-processing-and-isp-06-neighborhood-operations-and-convolution.html)
- JPEG and WebP encode options use Pillow's documented parameters. [Pillow image file formats](https://pillow.readthedocs.io/en/stable/handbook/image-file-formats.html)
- [W3C PNG third edition](https://www.w3.org/TR/png-3/) · [IPTC Photo Metadata Standard](https://iptc.org/std/photometadata/specification/IPTC-PhotoMetadata) · [Adobe DNG specification](https://helpx.adobe.com/camera-raw/desktop/dng-and-file-formats/digital-negative.html)
