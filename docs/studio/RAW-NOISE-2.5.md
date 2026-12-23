# 2.5: what the camera-RAW develop does about noise

Branch `feature/raw-colour-noise-2.5`, from `fix/2.5-grid-open-raw` @ `b89f9d5`. Owner's decision of 2026-12-22
23:45: add a colour noise reduction that is on by default, remove hot pixels, and deal with the three smaller
findings of the same evening (no hot-pixel removal, a noisier half-size preview, a slight magenta in the deepest
blacks). **Default pixels change on this branch.**

Code: `tone_relay/raw_clean.py`, called from `raw_develop.develop_camera_raw` (the Legacy develop: preview and full
size). The FP32 and Native F engines and linear DNG are not touched.

## What was wrong

Owner, on the M4 with X-T5 files: coloured speckle in dark areas that Lightroom does not show, single bright dots.

1. **Colour noise.** The develop had no colour noise reduction (the only noise control is the opt-in FFDNet
   slider). On a Fuji X-Trans file LibRaw's Markesteijn interpolation passes the photosites' noise on as colour
   noise; bilinear and VNG leave the same blotches (see `GRID-AND-XTRANS-PREVIEW-2.5.md`, "Colour noise, source").
   Adobe's X-Trans interpolation does not: with **Lightroom's colour noise reduction at 0** (checked in the
   sidecars) the same X-T5 file has 0.25-0.62 of fine colour noise against our 0.96-1.37, and 0.29-0.57 of
   blotches against 0.47-0.84. On a Sony Bayer file the two are alike (Lightroom 0.60-1.77 and 0.34-0.90, ours
   0.78-1.11 and 0.55-0.78). So for Fuji the difference is in the interpolation, not only in Lightroom's default
   of 25. (The first reading of that evening, "the interpolation is not at fault", compared LibRaw's own
   algorithms only and was wrong as a statement about the product.)
2. **Hot photosites** are interpolated into coloured dots. Three positions of the owner's sensor are flagged in
   two to four of nine photos.
3. **Black level.** LibRaw cuts values below black to zero before it interpolates; near black that removes the
   lower half of the noise, more of it in red and blue after the white balance, and the deepest blacks lean to
   magenta (a* +0.41 at L < 4 on the ISO 1250 file).
4. **Preview.** LibRaw's half-size develop carries 2.2-2.3 times the fine colour noise of the full-size frame
   reduced by two.

## What the develop does now

1. `repair_outliers(raw, strength)`, before LibRaw copies the mosaic. A hot photosite takes the value of its
   brightest same-colour neighbour. Rewritten on 2026-12-23 (owner: keep the default careful, add a strength like
   Capture One's Single Pixel; the first rule, a fixed "four times its surroundings", left the weak hot sites of a
   high-ISO night frame in place as pale and coloured specks). Two rules, both demanding that the eight neighbours
   do **not** stand out from their own colours (light that came through the lens also raises the neighbours; a
   faulty site leaves them alone):
   - anywhere: the site is four times (black level taken off, plus 1/256 of the range) above the brightest of its
     eight neighbours, the brightest same-colour site within two pixels and the darkest of the four sites six
     away in its row and column (one colour on Bayer and on X-Trans; without it every site of an area of one
     strong colour is a candidate);
   - in a dark area (surroundings within 1/64 of the range of black), **only on a frame where warm sites are to be
     expected: ISO 800 and up, or 1/4 s and longer** (what the file says; Capture One sets its control by ISO and
     time too): the site is 8 standard deviations above its own colour, the noise measured in its own 5 x 5 window.
     On the owner's eight low-ISO daylight photos this rule (run at strength 50) finds 1 to 153 sites a photo, of
     which 0 to 4 are at a position another photo also has (seven positions repeat in all): apart from those few
     stuck sites the finds are glints and dark texture, not faults, so the default leaves such frames alone.
   - `RawOptions.hot_pixels` (0 to 1, default 0.25; 細節 › 熱點去除, a develop setting like the noise amounts): 0
     repairs nothing; above the default the factors fall (4 -> 3 at 50 -> 2.5 at 100; 8 -> 6.5 -> 5 standard
     deviations) and the dark-area rule also applies to low-ISO frames. Raised, it does take dark texture and tiny
     points of light on such frames (tens to a few hundred sites of 40 million): that is what the slider's
     tooltip says.
   - A hot site inside a bright area cannot be told from detail and is left alone. Not handled: clusters, dead
     (dark) sites. The owner dropped the per-camera list of fixed bad sites (01:21: "這不用做").
2. `lift_darks(raw, ...)`: the values near black are raised by a small margin in the decoder's buffer (1.25 times
   how far the lowest 0.05 % of the sites reach below black; nothing when no site does). Sites up to two margins
   above black get all of it, the raise runs out linearly up to 34 margins (an eighth of the range at most), and
   everything brighter is untouched, so LibRaw's highlight blending and white level see exactly the data they saw
   before. `finish` takes the margin off in camera channels (the frame through the inverse of LibRaw's output
   matrix, white balance and scale).
   - Tried first and dropped: lowering LibRaw's black level for the whole frame (`user_black`, `user_sat`). The
     constant it adds comes off exactly in the linear range, but LibRaw's highlight blend is not linear: pixels
     with a channel above the blend threshold came back up to 430 of 65535 off (green up, red down).
   - Known inexactness: a pixel LibRaw interpolates from a site near black and a bright one comes back up to half a
     margin too bright (at most about 1.5 % of its value with this run-out). In the half-size develop that is the
     one pixel in nine whose red and blue are the mean of its neighbours'.
3. `finish(image, floor, amount, luma=...)`: colour noise, after the interpolation and before the tone curve.
   - Colour is handled as (R - Y) / (Y + 256) and (B - Y) / (Y + 256), Y the luminance the tone curve works on.
     The frame is rebuilt from the unchanged Y, so **luminance is the same before and after**, pixel for pixel.
   - Five scales (1, 2, 4, 8, 16 px; four for the half-size frame). At each, a colour difference below 3 to 3.8
     standard deviations of the noise is removed, one above 1.6 times that is kept whole.
   - The noise is measured on the frame itself: the finest scale's spread in 16 brightness ranges, in the half of
     each range with the least luminance activity, and a line through the **quiet** ranges (lower quartile); the
     coarser scales take the finest one's line times the lower quartile of their ratio to it. A low-ISO frame is
     hardly touched, a high-ISO one more; no table per camera.
   - Two mistakes made and corrected during the work, both found by measuring the owner's photos and kept as tests:
     the line was first fitted through all ranges, and a photo that is mostly coloured texture (an orange fabric)
     raised it until real colour variation was cut into patches; and colour was first handled as R - Y, where the
     shading of a saturated surface is a "colour difference" (blue stays put while luminance moves), so smoothing
     it left the colour following the brightness.
   - `RawOptions.colour_noise` (0 to 1, default 0.25). 0 removes nothing. The digest of stored same-scene
     matches leaves the noise fields out while they have their defaults, so existing matches are not switched off.
   - **Luminance noise** (owner, 01:14: "colour and luminance noise reduction like Lightroom"):
     `RawOptions.luma_noise`, 0 by default as in Lightroom. The same scales and the same measured noise; luminance
     detail below 3 standard deviations (less at the coarse scales: 1.6 at 16 px) is removed, detail twice that
     high is kept whole, and the amount sets how much of the cleaned luminance replaces the original
     (1 - (1 - amount)^2.2). The colour of a pixel then follows its new luminance.
   - Both are sliders in the edit panel, 細節 › 雜色減少: 亮度雜訊減少 (0) and 顏色雜訊減少 (25), enabled for
     camera RAW on the Legacy engine. They are develop settings: the photo is developed again when a slider is
     let go or a value entered, not while it moves; canvas, zoom and analysis stay (as for the RAW white balance,
     `desktop._same_frame`). Undo, the category's reset and the panel's reset put them back. The develop dialog
     no longer has its own control and carries the two amounts through unchanged.
4. `TONERELAY_RAW_CLEAN=0` turns all three off (the develop of 2.5.0-dev.1), for comparisons.

## Measured

Linux x86-64, 2 vCPU, RawPy 0.28.0 with both project patches; the owner's files (private, not in Git); finished
frame, 8 bit, CIELAB; flat 64 px blocks by lightness; "fine" is colour noise below about 1.5 px, "blotch" 1.5 to
8 px (`benchmarks/raw_noise/before_after.py`).

| | fine, before | fine, after | blotch, before | blotch, after | luminance noise |
|---|---|---|---|---|---|
| X-T5, ISO 1250, night (L 4-75) | 3.2-4.1 | 0.86-1.02 | 2.0-2.5 | 0.24-0.28 | 1.20-1.66, unchanged |
| X-T5, ISO 125-250, eight photos | 1.2-2.1 | 0.36-0.74 | 0.75-1.5 | 0.08-0.86 | unchanged |
| the same eight, Lightroom (colour NR 25) | | 0.17-0.89 | | 0.18-0.94 | |

- Mean colour of the blocks: within 0.6 CIELAB of before in every range of every photo.
- Against Lightroom's exports of the eight photos (dE2000, block means): 5.85 -> 5.92, 3.81 -> 3.84, 3.56 -> 3.52,
  4.00 -> 3.98, 3.54 -> 3.56, 2.65 -> 2.64, 5.05 -> 5.08, 2.86 -> 2.84. The colour difference to Lightroom is
  another matter (profile work) and is not changed by this.
- Colour edges of 16 CIELAB a pixel and more keep 0.987-0.997 of their gradient at ISO 125-250, 0.94 at ISO 1250.
- Deepest blacks of the ISO 1250 file (L < 4): a* +0.41 -> +0.10.
- Photosites repaired by the first rule: 6, 2, 0, 0, 0, 2, 6, 2, 3 in the nine photos. By the present one at the
  default: 403 in the ISO 1250 night frame (median 83 units above black of 15361, the weakest 54; 531 visible
  spots change in the finished frame, the middle one by 18 of 255), and 2, 0, 0, 0, 2, 7, 2, 2 in the eight low-ISO
  ones; the three positions that repeat between photos are found in 2, 4 and 3 of them. At 50 / 100: 862 / 1878 in
  the night frame, 1 to 153 / 1 to 347 in the others.
- Are the 403 faults? A copy of that frame with its own smooth levels and noise (Poisson light at the measured
  0.26 electrons a unit plus 2.7 units of read noise) and no faulty site gives 2 to 4 finds at the default, 16 to
  18 at 50, 138 to 166 at 100. The 403 have the sensor's colour shares (red 0.21, green 0.56, blue 0.23 against
  0.22 / 0.56 / 0.22) and their eight neighbours are not raised (mean -5.8 units; a point of light would raise
  them). Their excess crowds just above the threshold (quartiles 62 to 82 units): a falling tail of warm sites,
  of which a higher strength takes more.
- Files without a site below black (the public X-T5 sample, a daylight X-T5 file, a Sony file): the mosaic is not
  changed and LibRaw's frame is the same bytes as before.
- Lightroom with its colour noise reduction at 0 against the develop, same RAW and blocks (four studio chart files
  the owner exported, private): X-T5 fine 0.25-0.62 and blotch 0.29-0.57 from Lightroom, 0.96-1.37 and 0.47-0.84
  from the develop before, 0.28-0.43 and 0.06-0.10 now; Sony a7R V 0.60-1.77 and 0.33-1.03 from Lightroom,
  0.58-1.11 and 0.42-0.78 before, 0.22-0.39 and 0.06-0.10 now. Luminance noise the same before and now.
- Luminance noise on the ISO 1250 file (amount 25 / 50 / 100): fine luminance noise 1.00-1.63 -> 0.56-0.92 /
  0.30-0.47 / 0.17-0.25; luminance edges of 12 CIELAB a pixel and more keep 0.95 / 0.91 / 0.88 of their gradient,
  those of 6-12 keep 0.93 / 0.88 / 0.85; mean lightness +0.04 / +0.06 / +0.08. No extra time worth naming.
- The existing FFDNet "AI 降噪" on a 1.6 MP crop of the same frame (pinned model staged from the 2.3.3 source
  archive, CPU): amount 25 / 50 / 100 leave 0.08 / 0.04 / 0.04 of 1.07 fine luminance noise and 0.37 / 0.13 / 0.10
  of the gradient of the strongest 1 % of luminance edges; 7-9 s per megapixel on two cores. It flattens texture
  from 25 up and the upper three quarters of its slider hardly differ: a tool for extreme cases, not this slider.
- Seconds for the hot sites with the present rule (2 vCPU, one run each): 0.18 to 0.24 on the low-ISO frames and
  0.43 on the ISO 1250 one at the default; up to 0.77 at 50 and 100.
- Seconds on this machine with the first rule (2 vCPU; ISO 1250 file, median of three): hot sites 0.16, raising the darks 0.14, colour
  noise 0.66 for the half-size frame and 2.13 for the full-size one; LibRaw itself 0.49 and 14.8. So the preview's
  develop goes from about 0.5 to 1.5 s here and the full-size one from 14.8 to 17.3 s. The steps use up to four
  threads; **not measured on the M4**.

## Tests

`tests/test_noise_sliders25.py` (4): the three sliders (defaults, disabled without a camera RAW, nothing developed
while a slider is held, one preview develop when it is let go with the canvas kept, the comparison frame, undo,
an entered value, the hot-pixel strength reaching the develop, the category's reset, the develop dialog carrying
the amounts).
`tests/test_raw_clean25.py` (42, four of them for luminance noise): hot site repaired on X-Trans and Bayer, a point of light with lit neighbours and
a bright site in a bright area left alone, edges, a frame full of spikes, no mosaic; a weak hot site in the dark
repaired at ISO 1600 and at 2 s but not at ISO 200 or without exposure data, found there from strength 50 up,
nothing at 0, the demands falling with the strength, Poisson and read noise alone giving no find, a dim point of
light with raised neighbours and lens-blurred dark texture left alone, an area of one strong colour costing no
repair and still giving up a real one; the raise of the darks (which
values, order kept, nothing when nothing is below black, every guard, LibRaw's white-level rule, given white
balance); colour noise (luminance unchanged at three sizes, flat field cleaned and its colour kept, a strong colour
edge keeps height and place, the shaded saturated surface, amount 0 and more amount, small frame, same pixels with
one or several workers, an all-black frame); the lower-run fit; the option (default, range, saved edits old and
new, digest unchanged at the default, the develop's calls and the switch). With `TR_RAW_QA/X-T5.RAF`: its mosaic
replaced in memory by flat noisy bands, through LibRaw itself: above the raised range the frame is LibRaw's to 1
of 65535, inside it the values come back (mean within 0.5), the cut at black no longer tints the dark band (red to
green over 1.25 before, the three channels within 10 % after); the real file develops as before with the amount
at 0 and keeps its luminance with the default.

## Also found

- A second half-size develop of the same RawPy object gives other green values in 2-4 % of the pixels of an
  X-Trans file (stock and patched RawPy, one thread). The product opens the file for every develop; tests and
  tools must too.

## Hosted runs

- 51103581932 (`fix/2.5-grid-open-raw` @ `b89f9d5`, the base of this branch): the four test jobs passed (the
  Apple-silicon one on the third attempt; the first two were cancelled because no hosted macOS arm64 runner took
  the job). Packages built and verified from the download: Windows_x64 and Mac_Intel. The Mac_AppleSilicon package
  job was cancelled for the same reason and the run had used its two reruns: no Apple-silicon package from it.
- 51121075592 (`fe7e968`): Linux, Windows and Intel Mac tests passed, the Apple-silicon test job was cancelled
  (no runner), packages skipped. Not rerun: the commit was superseded twice.
- 51132009311 (`54ac46e`, this record's code), dispatched 2026-12-22 18:08 UTC. Attempt 1: Linux, Windows and
  Intel Mac tests passed (14, 23 and 26 minutes); the Apple-silicon test job was cancelled after 15 minutes
  without a runner ("not acquired by Runner of type hosted"; GitHub's notice: capacity constraints on macOS
  arm64), packages skipped. Attempt 2 (failed jobs only, 18:52 UTC): cancelled the same way at 19:07. Between
  16:00 and 19:08 UTC five of six Apple-silicon jobs of this repository were not taken. The last rerun was held for a quieter
  hour: attempt 3 at 21:18 UTC, cancelled the same way at 21:33. No reruns left; no second run was started for the
  same commit (to be asked of the owner). **No package of this code on any platform** (the package jobs need all
  four test jobs).

- 51198382025 (`0e9c2ea`: the code of `54ac46e` plus record files only), started 2026-12-22 23:31 UTC after the
  owner agreed to another run (07:31 Taipei). **All four test jobs passed** (Linux 14 min, Windows 20, Apple
  silicon 18 once a runner took it at 23:36, Intel Mac 28). Packages built and verified from the download:
  Windows_x64 (artifact 17609737203) and Mac_Intel (17609088690). The Mac_AppleSilicon package job waited from
  23:59 and was cancelled at 00:14 without a runner. Rerun of that job alone at 00:46 UTC: cancelled the
  same way at 01:01. Last rerun at 01:35 UTC: a runner took it at 01:40, the package was built
  (Huewright-2.5.0-dev.1-Mac_AppleSilicon, artifact 17616217350; Source 17616491385) and the readback checks
  (clean startup, RAW, Lens Blur, Creative Rays, upgrade and rollback) passed at 02:01. **Run concluded
  success on attempt 3: four test jobs and three verified packages for this code.**

## Not verified

- The M4: speed there, the look on the owner's screen, his night folder. Hosted runners and packages.
- Cameras other than the X-T5 and one Sony body; ISO above 1250; sensors with unequal black levels or a colour
  matrix in the file (there `lift_darks` does nothing and says so by returning None).

## Rollback

`TONERELAY_RAW_CLEAN=0`, or "顏色雜訊減少" at 0 for the colour step alone, "熱點去除" at 0 for the hot sites alone,
or revert the branch commits. Saved
edits written by this version open in 2.5.0-dev.1 (an unknown key in the RAW options is ignored there).
