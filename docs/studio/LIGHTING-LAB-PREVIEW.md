# ToneRelay Studio 2.3 · Lighting Lab Preview

This is a test channel, not a replacement for the published 2.3 app. Unzip into a new folder and confirm the window says **Lighting Lab Preview**. On macOS this app uses a separate bundle ID and data directory `~/Library/Application Support/ToneRelay-Lighting-Lab`. It does not migrate the production library or automatically check for updates. Use copies of the same photos to compare versions.

## Scope and reference behavior

- [Digital Film Tools Rays manual](https://cdn.borisfx.com/borisfx/store/dft-film-tools/1-2-1-1/DFT-UserGuide-VideoFilm.pdf#page=162): scene highlights can drive rays, with adjustable origin, threshold, length and blur. Use public behavior as reference; do not copy proprietary code/assets or infer identical rendering.
- [Clipdrop Image Relight](https://clipdrop.co/blog/image-relight-launch): movable lights, color and intensity, and ambient light; the ToneRelay preview works locally, not through the service.
- [IC-Light repository](https://github.com/lllyasviel/IC-Light) documents foreground/background-conditioned image relighting. Repository code is Apache-2.0, but model/base checkpoint licensing and packaging/runtime are separate. It is not bundled. This preview keeps non-destructive geometry/lighting adjustments and uses existing registered models when selected.

## Verification

Remain on published 2.3 for production work. Before claiming release-quality results, compare forest canopies, window edges, backlit subjects and simple portraits on a physical Mac. Hosted Apple Silicon smoke checks do not establish Photoshop or Clipdrop output parity, physical GPU performance or notarization.
