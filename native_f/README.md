# Studio 2.3.2 • optional RAW Lab CPU engine

This release includes the ToneRelay CPU compatibility renderer, not the separate
RAW Lab application. It uses a short-lived, isolated Python 3.12 process per
render. The editor, catalog, TIFF export and previews remain Studio's. No GPU
kernels, quality research work, personal images, additional models or model
downloads are included in this component.

In RAW Develop choose **RAW Lab · Native C++ CPU**, then preview and compare.
Legacy remains the default. FP32 stays selectable. Native uses four CPU workers
and supports automatic/edge and linear Bayer or X-Trans reconstruction, camera
or manual white balance, highlight recovery and shadows. AHD/Markesteijn,
LMMSE, CFA noise reduction, DNG and film inversion use their existing Studio
paths, not this engine. A fallback preview is identified; full output refuses
to silently substitute a different engine. Switch to Legacy or FP32 to export
an unsupported file. The CPU option requires macOS 14+ or 64-bit Windows.
These are deployment constraints, not a claim about every OS or RAW mode.

## Reproduction

Use the release source checkout and CPython 3.12 on the actual target machine.
Install Git, CMake and the corresponding native C++20 toolchain (Visual Studio
2022 with x64 C++ tools or Xcode with Ninja and pkg-config). Run:

    python scripts/build_native_f.py Mac_AppleSilicon seeds

Use Mac_Intel or Windows_x64 for the other targets. Then follow the matching
desktop release recipe. The build uses the pinned vcpkg baseline and LibRaw
override in vcpkg.json, release-only dynamic triplets, and a hash-locked
pybind11 wheel. Build products and third-party source archives belong in the
staging area, not Git. The package contains the worker in native_f_runtime and
this notice in Native-F-Notices, both inside Studio resources. The manifest's
binary digests are recorded **before** final application signing.

Run tests/native_f_package_smoke.py with the extracted app's interpreter, its
resources as the working directory, and the pinned RAW fixture directory as
the argument. It compares actual Studio TIFF pixel bytes to direct binding
calls on that same host; it does not certify cross-host visual quality or GPU
performance. No test photograph needs to be distributed in the application.

## Native component notices

The accompanying vcpkg directory includes the actual dependency copyright and
license text. pybind11 and LibRaw-cmake notices are included separately.
The build uses only OpenCV core and imgproc (Apache 2.0 plus included notices),
Little CMS 2 (MIT), libjpeg-turbo (IJG/BSD/zlib components), zlib, JasPer and
LibRaw. No external GPL demosaicing pack, RawSpeed, OpenCV nonfree feature or
optional Little CMS plugin is enabled. This software is based in part on the
work of the Independent JPEG Group.

LibRaw is Copyright (C) 2008–2025 LibRaw LLC. For this separately linked
LibRaw 0.22.2 component we use the Common Development and Distribution
License 1.0 (CDDL), not the alternative LGPL. Its license and copyright text
are in vcpkg/libraw.txt. The complete corresponding source is provided at
no additional charge in **LibRaw-0.22.2.tar.gz** in this same directory.
The upstream decoder sources are unmodified. The separate CMake build files
are in LibRaw-cmake-eb98e432.tar.gz. The Microsoft vcpkg port (0.22.2#1),
including build-system patches and the DLL selection for the installed
header, is in LibRaw-vcpkg-port.zip. These are the exact inputs to the build.
The porter’s license is in vcpkg/vcpkg.txt. Original source notices, including
the DCB/FBDD and X3F BSD notices, are retained. No ToneRelay terms curtail
a recipient's rights in the CDDL-covered source.

Source locations: https://github.com/LibRaw/LibRaw/tree/0.22.2 ,
https://github.com/LibRaw/LibRaw-cmake/tree/eb98e4325aef2ce85d2eb031c2ff18640ca616d3 ,
https://github.com/microsoft/vcpkg/tree/d07e37a8b507a250a09696253b41e1a82df0240e .
