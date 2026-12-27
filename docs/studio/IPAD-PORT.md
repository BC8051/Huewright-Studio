# The desktop program inside an iPad app (experiment, 2026-12-28)

Owner, 2026-12-28 00:55: "see first whether the whole thing can simply be moved over". It can. Branch
`experiment/ipad-port`, from tag `v3.0.1` (`2335b7a`). Not merged, not released. `tone_relay/` is unchanged.

## What runs

Python 3.15.0 (python.org's iOS framework), Qt for Python 6.12.1 (Qt's own iOS wheels), NumPy 2.6.0rc1 and Pillow
13.0.0 (iOS wheels from PyPI), OpenCV 4.13.0 and RawPy 0.28.0 / LibRaw 0.22.2 with the X-Trans patch (built here,
`scripts/ipad_native.py`), the C cores `color_core` and `lens_core`.

`ipad/main.py` starts the window as it is, `scripts/ipad_app.py` makes the Xcode project, `.github/workflows/ipad*.yml`
build and test it. A project folder can be copied to another Mac: `ipad-verify.yml` downloads it and builds it.

## Measured (iPad simulator on hosted Macs; no iPad yet)

X-T5 lossless RAF, 40 MP, `b2a067e7…` from raw.pixls.us. Apple-silicon host (virtual, 3 cores), run 52171967418:

| step | seconds | highest memory (footprint) |
|---|---|---|
| window | 2.5 | 229 MB |
| open RAW | 12.3 | 705 MB |
| one step of the exposure slider, median of 15 | 0.22 | 705 MB |
| full-size develop | 26.3 | 1688 MB |
| export JPEG, twice | 25.3, 21.1 | 1688 MB, back to 330 MB |

The Intel host's simulator (run 52173330313) reached 2834 MB and came back to 565 MB. The exported JPEG against the
same program on Linux, the middle 700 x 700 pixels: 87.4% of the values equal, 98.4% within one of 256 levels, 4 at
most. One photo, one place.

## The one real fault found: nothing was given back

At first every export kept 3.5 GB. Qt for iOS runs `main()` on a half of the main thread's 1 MB stack that it sets
aside, and lowers the process's stack limit to it (`qtentrypoint_ios.mm`). Python 3.14+ derives its stack bounds from
that limit; interface events are handled below them, so `_Py_Dealloc` takes the stack for full and puts every container
on the "later" list. `PyUnstable_ThreadState_SetStackProtection` with the true range ends it (`whole_stack()` in
`ipad/main.py`). `ipad/leaks.py` is the probe that showed it: a plain Python local was not freed on the main thread and
was on any other. Not reported to Qt or Python.

## Missing

ONNX Runtime (all AI functions), wgpu, imagecodecs, pillow-heif, OpenMP in LibRaw (X-Trans on one core), LittleCMS,
JasPer and libjpeg in LibRaw, child processes (LaMa worker, Native F, raw_unpack: Sony Compressed HQ, Nikon HE),
touch gestures, an app icon. Files outside the app's own folder are not reached. iOS gives the folder a new address with
each installation: whether earlier edits are found again after a reinstallation has not been tried.

## Not verified

An iPad: signing, memory limit, speed, Apple Pencil, touch. Xcode 27 / iPadOS 27 (built with 26.2). Other cameras.
