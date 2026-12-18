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

The nine tests in `tests/test_export22.py` exercise the three media profiles, hard-edge and highlight clipping bounds, a known blurred reference, band seams, watermark order, sample-exact 16-bit TIFF and PNG readback, JPEG and WebP encoding, flat PSD, selected EXIF/IPTC, batch parity, and full-size Linear DNG independence. All nine and the four inherited `test_studio.py` regression tests passed on Linux x86-64 using the pinned application dependencies. A separate Qt offscreen exercise verified finishing preview and settings persistence.

### Same-input RAW comparison

Full-size Legacy CPU TIFF exports were exercised using X-T5 RAF, Sony a7R V ARW and Canon 70D CR2 fixtures. The v2.1 and 2.2 export-worktree runs matched on every decoded pixel when sharpening and metadata transfer were off. At matte 60 percent with metadata transfer enabled, each exported image changed and none gained clipped white samples. All fixture SHA-256 values were unchanged across runs.

| Camera | Output dimensions | v2.1 | 2.2 default | 2.2 matte 60% | Peak RSS during matte |
| --- | --- | ---: | ---: | ---: | ---: |
| Fujifilm X-T5 | 7752 × 5178 | 29.96 s | 29.05 s | 32.87 s | 913.2 MiB |
| Sony a7R V | 9566 × 6374 | 15.95 s | 16.19 s | 20.97 s | 1362.4 MiB |
| Canon 70D | 5496 × 3670 | 5.25 s | 5.23 s | 6.81 s | 492.6 MiB |

These are single runs under shared Linux host load with the v2.1 renderer common to both checkouts. They isolate the export work and do not measure GPU performance, native application packages, or the new RAW engine. [Raw measurements](benchmarks/export22-linux.json)

On a known sinusoidal linear-light reference blurred by a Gaussian with σ = 1.15 pixels, the matte preset at 60 percent raised cropped linear-light PSNR from 35.73 to 38.36 dB. The amplitude envelope stayed bounded. This is a processing regression fixture. See a calibrated print test for paper-specific evaluation.

Use `tests/bench_export22.py` for actual TIFF exports with a supplied RAW fixture. Point PYTHONPATH at the checked-out app revision and use `--mode baseline` or `--mode default` for same-settings comparisons, then run `--mode sharpen` for the matte profile at 60 percent. The helper uses CPU and one OpenCV thread. It records output dimensions, peak process RSS, wall-clock time, TIFF pixel SHA-256, white samples, and original SHA-256 integrity. Pixel identity checks compare actual TIFF strips in the same order. Repeat trials on an idle machine for latency comparisons.

## References

- Adobe describes media-specific output sharpening applied after editing. ToneRelay's implementation uses an independent linear-light Gaussian residual and bounded gain. [Lightroom Classic export guide](https://helpx.adobe.com/lightroom-classic/desktop/export-photos/export-files-disk-or-cd.html)
- Durand's computational photography text describes the unsharp mask, halo formation and nonlinear controls. [Neighborhood operations and convolution](https://people.csail.mit.edu/fredo/comp-photo-book/03-basic-image-processing-and-isp-06-neighborhood-operations-and-convolution.html)
- JPEG and WebP encode options use Pillow's documented parameters. [Pillow image file formats](https://pillow.readthedocs.io/en/stable/handbook/image-file-formats.html)
- [W3C PNG third edition](https://www.w3.org/TR/png-3/) · [IPTC Photo Metadata Standard](https://iptc.org/std/photometadata/specification/IPTC-PhotoMetadata) · [Adobe DNG specification](https://helpx.adobe.com/camera-raw/desktop/dng-and-file-formats/digital-negative.html)
