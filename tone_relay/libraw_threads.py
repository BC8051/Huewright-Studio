"""Deterministic LibRaw decoding of X-Trans files (Studio 2.4, from RAW Lab checkpoint K1).

K1 root cause: LibRaw 0.22's OpenMP Markesteijn (X-Trans) tile loop writes `image[]` in place while the
neighbouring tile reads its 16 px halo, a data race. With more than one OpenMP thread the same RAF gives
different pixels on every run (X-T5: up to thousands of codes). Bayer AHD is not affected.

K1's recommendation for the Legacy path is one OpenMP thread for X-Trans. OMP_NUM_THREADS cannot be
changed once the runtime is initialised, so this sets the calling thread's OpenMP team size through the
OpenMP runtime that rawpy loaded (omp_set_num_threads is per calling thread) and restores it afterwards.
Bayer files and builds without an OpenMP runtime are untouched.

2.5 (owner decision, "option A"): the macOS packages ship a LibRaw built with K1's deterministic parallel X-Trans
schedule (scripts/patches/libraw-0.22.2-xtrans-wavefront.patch). That build says so itself: it exports
`tonerelay_xtrans_wavefront()`. With it, X-Trans files keep every thread: the result is the serial one.

2.5 export speed (2026-12-22): `demosaic_options` can ask LibRaw for its one-pass X-Trans interpolation at full size
(`TONERELAY_XTRANS_PASSES=1`). The default stays three passes, so pixels do not change unless that is set.

2.8 (owner decision 2026-12-24): one pass is the default for every full-size X-Trans develop. Three passes remain
available (`TONERELAY_XTRANS_PASSES=3`, and the switch in the Compute menu and the preferences).
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
import glob
import logging
import os
import sys

_LOG = logging.getLogger(__name__)
_LIB = False


def _candidates():
    try:
        import rawpy
    except ImportError:
        return []
    base = os.path.dirname(rawpy.__file__)
    parent = os.path.dirname(base)
    found = []
    for folder in (base, os.path.join(parent, 'rawpy.libs'), os.path.join(base, '.dylibs'), parent):
        for pattern in ('*gomp*', '*libomp*', 'vcomp*.dll', 'libiomp*'):
            found += sorted(glob.glob(os.path.join(folder, pattern)))
    if sys.platform.startswith('linux'):
        try:
            with open('/proc/self/maps', encoding='utf-8') as maps:
                for line in maps:
                    path = line.split()[-1] if '/' in line else ''
                    if any(k in os.path.basename(path) for k in ('gomp', 'libomp', 'iomp')):
                        found.append(path)
        except OSError:
            pass
    if sys.platform == 'win32':
        found += ['vcomp140.dll', 'libgomp-1.dll']
    return list(dict.fromkeys(found))


def omp_runtime():
    """The OpenMP runtime rawpy uses, or None."""
    global _LIB
    if _LIB is False:
        _LIB = None
        for path in _candidates():
            try:
                lib = ctypes.CDLL(path)
                lib.omp_set_num_threads.argtypes = [ctypes.c_int]
                lib.omp_get_max_threads.restype = ctypes.c_int
                _LIB = lib
                break
            except (OSError, AttributeError):
                continue
    return _LIB


_WAVEFRONT = None


def _libraw_libraries():
    try:
        import rawpy
    except ImportError:
        return []
    base = os.path.dirname(rawpy.__file__)
    found = []
    for pattern in ('libraw_r*.dylib', 'libraw_r*.so*', 'raw_r.dll', 'libraw_r*.dll'):
        found += sorted(glob.glob(os.path.join(base, pattern)))
    found += sorted(glob.glob(os.path.join(os.path.dirname(base), 'rawpy.libs', 'libraw_r*')))
    return found


def wavefront():
    """Whether the LibRaw that RawPy loads has the deterministic parallel X-Trans schedule (2.5 macOS builds)."""
    global _WAVEFRONT
    if _WAVEFRONT is None:
        _WAVEFRONT = False
        if os.environ.get('TONERELAY_XTRANS_PARALLEL', '1') != '0':
            for path in _libraw_libraries():
                try:
                    marker = ctypes.CDLL(path).tonerelay_xtrans_wavefront
                except (OSError, AttributeError):
                    continue
                marker.restype = ctypes.c_int
                _WAVEFRONT = marker() == 1
                break
    return _WAVEFRONT


def is_xtrans(raw):
    try:
        pattern = raw.raw_pattern
        return pattern is not None and tuple(pattern.shape) == (6, 6)
    except Exception:       # noqa: BLE001 - non-CFA sources (linear DNG, Foveon)
        return False


@contextmanager
def deterministic(raw, *, half_size=False):
    """Run the enclosed LibRaw postprocess on one OpenMP thread when the sensor is X-Trans, unless the LibRaw build
    has the deterministic parallel schedule and the develop is full size (then every thread gives the same pixels).

    Half size stays on one thread with every build: the patched LibRaw's half-size X-Trans develop still differs
    from run to run on several threads (hosted macOS and Linux, 2026-12-21; a loop the K1 patch does not cover).
    It takes a fraction of a second anyway."""
    with _half_size_phase(raw, half_size):
        lib = omp_runtime() if is_xtrans(raw) and (half_size or not wavefront()) else None
        if lib is None:
            yield False
            return
        previous = lib.omp_get_max_threads()
        lib.omp_set_num_threads(1)
        try:
            yield True
        finally:
            lib.omp_set_num_threads(max(1, previous))


@contextmanager
def _half_size_phase(raw, half_size):
    """Keep LibRaw's half-size X-Trans develop from leaving a lattice of pixels without red and blue.

    At half size every pixel takes its colours from a 2 x 2 block of the mosaic. One block in nine of an X-Trans
    mosaic is all green; LibRaw fills red and blue there from the neighbours, and finds where that lattice starts by
    looking for the first pixel, among nine near the top-left corner, whose red and blue are both zero
    (`pre_interpolate`). In a dark corner a pixel that does have red and blue samples can read zero too (at or below
    the black level), the lattice then starts in the wrong place, and one pixel in nine keeps red = blue = 0 over the
    whole frame: the preview turns green and darker while the full-size develop of the same file is right
    (owner's night photo, 2026-12-22).

    For the duration of the develop this raises, by the least amount that survives the black subtraction, the red or
    blue sample LibRaw would read in those of the nine blocks that have one and read zero. At most eight samples in
    the first 6 x 8 of the mosaic change, and they are put back afterwards. A file whose corner is not that dark is
    not touched at all, so its half-size pixels are the same as before."""
    if not half_size or not is_xtrans(raw):
        yield
        return
    restore = []
    try:
        values, colours = raw.raw_image_visible, raw.raw_colors_visible
        floor = int(max(raw.black_level_per_channel))
        for row in range(3):
            for column in range(1, 4):
                kept = {}       # LibRaw keeps the last sample of each colour in the block (row-major copy)
                for y in (2 * row, 2 * row + 1):
                    for x in (2 * column, 2 * column + 1):
                        if int(colours[y, x]) in (0, 2):
                            kept[int(colours[y, x])] = (y, x)
                if kept and all(int(values[y, x]) <= floor for y, x in kept.values()):
                    y, x = max(kept.values())
                    restore.append((y, x, int(values[y, x])))
                    values[y, x] = floor + 4
    except (AttributeError, IndexError, TypeError, ValueError):
        pass        # no mosaic to look at (an exotic file): leave LibRaw to its own devices
    try:
        yield
    finally:
        for y, x, value in restore:
            values[y, x] = value


def xtrans_passes():
    """Markesteijn passes for a full-size X-Trans develop: 1 (ours since 2.8) or 3 (LibRaw's default).

    One pass is LibRaw's own faster variant of the same interpolation (about half the demosaic time; see
    docs/studio/RAW-EXPORT-SPEED-2.5.md for the measured difference: 50.6 to 63.9 dB against three passes on eight
    photos, the same sharpness, no pixel further than 2 px from an edge changed visibly). The owner accepted it as
    the default on 2026-12-24. `TONERELAY_XTRANS_PASSES=3` asks for three passes; any other value means 1."""
    return 3 if os.environ.get('TONERELAY_XTRANS_PASSES', '1').strip() == '3' else 1


def demosaic_options(raw, *, half_size=False, algorithm=None):
    """Extra `postprocess` arguments that select the demosaic for this file.

    Returns `algorithm` unchanged (or nothing) except for a full-size X-Trans develop with one pass requested: LibRaw
    runs `xtrans_interpolate(1)` for X-Trans when the quality is below 3, and RawPy's PPG value is 2. Bayer files and
    half-size develops are never touched."""
    if not half_size and xtrans_passes() == 1 and is_xtrans(raw):
        import rawpy
        return {'demosaic_algorithm': rawpy.DemosaicAlgorithm.PPG}
    return {} if algorithm is None else {'demosaic_algorithm': algorithm}
