"""AI noise reduction of the camera-RAW develop that keeps fine texture (2.5, owner 2026-12-24).

RawNIND UtNet2, the linear-RGB variant darktable 5.6 uses for X-Trans files: a small convolutional network trained on
photographs of the same scenes at low and high ISO. It sees the interpolated frame in linear Rec. 2020 before any
other noise step (`raw_clean`), which is where it does best, and works for every sensor LibRaw interpolates.

The weights are GPL-3.0 and are not part of Huewright: the user downloads them from darktable's release page after
reading the terms (`model_store.RAWNIND`, `raw_denoise_ui`). Without them the develop says so and carries on in the
preview; a full-size frame (an export) is refused rather than written without the noise reduction that was asked for.

* The network's output has an arbitrary gain. It is matched once per frame, on tiles spread over it.
* What it leaves behind is mostly soft colour mottling. The develop's own colour and luminance steps take that out
  afterwards, going by a share of the noise measured before the network: measured on its answer, the large quiet
  areas of a night photo hide what is left on skin and cloth.
* Areas wider than about 50 pixels keep the develop's own light and colour: only the difference at finer scales is
  taken from the network, which would otherwise shift colours slightly (0.3 to 0.7 Lab on the test frames).
* One pass over a 40-megapixel frame is 13 trillion multiply-adds. The result at full strength is therefore kept on
  disk, and the slider only sets how much of it replaces the frame before the develop's other steps go on.

Measurements: docs/studio/AI-RAW-DENOISE-2.5.md.
"""
from concurrent.futures import CancelledError
from dataclasses import dataclass
from hashlib import sha256
import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event, Lock, local
from time import perf_counter, time

import cv2
import numpy as np

from .compute import CPU, LABELS, clear_fallback, inference_providers, inference_session, note_fallback
from .model_store import RAWNIND, store
from .raw_clean import finish, noise_curves

SIDE, HALO = 512, 64            # the exported graph takes exactly 512 px; neighbours overlap by twice the halo
STEP = SIDE - 2 * HALO
PROBES = 16                     # tiles that settle the gain before anything is written
ANCHOR = 24.                    # px: the network decides below this scale, the develop above it
COARSE = 8                      # the anchor works on a frame reduced this much
LEFT_COLOUR, LEFT_LIGHT = .2, .1    # the share of the input's noise (variance) the steps after the network expect
AFTER_COLOUR, AFTER_LIGHT = .25, .35    # their amounts (`raw_clean.finish`)
RECIPE = 1                      # part of the cache key: raise it when the arithmetic below changes
CACHE_BYTES = 3 * 2**30         # about a dozen 40-megapixel frames
SPARE_BYTES = 4 * 2**30         # leave at least this much of the disk free
MISSING = 'AI RAW 降噪需要先下載模型（細節 › AI RAW 降噪）。'

# Linear ProPhoto (D50, what the develop works in) to linear sRGB is raw_develop's; Rec. 2020 follows from sRGB.
_SRGB_TO_REC2020 = np.array([[.627404, .329283, .043313], [.069097, .919540, .011362], [.016391, .088013, .895595]])
_LOG = logging.getLogger(__name__)
_LOCK = Lock()                  # one tile at a time: the preview and the background full-size develop share the model
_SESSION = {}                   # provider -> session, for the file in _LOADED
_LOADED = None
_REFUSED = set()                # providers that failed or returned nonsense in this run of the program
_CACHE = None
_STOP = Event()
_NOTE = local()                 # per thread: whether the develop that just ran here left the step out


class ModelMissing(ValueError):
    """The photo asks for the AI noise reduction and the model is not installed."""


def configure_cache(folder):
    global _CACHE
    _CACHE = Path(folder) if folder is not None else None
    _STOP.clear()


def stop():
    """The window is closing: end the passes under way at their next tile instead of holding it open."""
    _STOP.set()


def resume():
    """The window stays open after all."""
    _STOP.clear()


def model_path():
    manager = store()
    folder = manager.location(RAWNIND) if manager is not None else None
    return folder / RAWNIND.files[0].name if folder is not None else None


def available():
    return model_path() is not None


def note_skipped():
    """The develop on this thread was asked for the noise reduction and went on without it (no model, a preview)."""
    _NOTE.skipped = True


def take_skipped():
    """Whether a develop on this thread left the step out since the last call (`imaging.load_photo` asks before
    and after a photo, so that what it returns says whether the picture has what its settings ask for)."""
    skipped = getattr(_NOTE, 'skipped', False)
    _NOTE.skipped = False
    return skipped


def clear_sessions():
    global _LOADED
    with _LOCK:
        _SESSION.clear()
        _REFUSED.clear()
        _LOADED = None


def _threads():
    count = os.cpu_count() or 2
    return count if count <= 4 else min(8, count - 2)


def _gpu():
    from .color_gpu import accelerator
    return bool(accelerator.enabled)


def _infer(tile, path, gpu):
    """The network's answer for one 1 x 3 x 512 x 512 tile, and the provider that gave it."""
    global _LOADED
    import onnxruntime as ort
    with _LOCK:
        if _LOADED != path:
            _SESSION.clear()
            _LOADED = path
        for provider in inference_providers(ort, gpu):
            if provider in _REFUSED:
                continue
            try:
                if provider not in _SESSION:
                    _SESSION[provider] = inference_session(ort, path, provider, threads=_threads(), static_input=True,
                                                           allow_cpu_nodes=True, apart=True)
                answer = _SESSION[provider].run(None, {'input': tile})[0][0]
                if not np.isfinite(answer).all():
                    raise ArithmeticError('non-finite output')
            except Exception as error:
                if provider == CPU:
                    raise RuntimeError('AI RAW 降噪無法執行。') from error
                _LOG.warning('RawNIND %s unavailable, using the next one: %s', provider, error)
                note_fallback('raw-denoise', provider, error)
                _REFUSED.add(provider)
                _SESSION.pop(provider, None)
            else:
                return answer, provider


def _matrices():
    from .raw_develop import PROPHOTO_TO_SRGB
    forward = _SRGB_TO_REC2020 @ np.asarray(PROPHOTO_TO_SRGB, np.float64)
    return forward.T.astype(np.float32), np.linalg.inv(forward).T.astype(np.float32)


def _spread(count, wanted):
    """Every tile index once, `wanted` of them spread evenly over the frame first."""
    first = list(dict.fromkeys(np.linspace(0, count - 1, min(wanted, count)).round().astype(int).tolist()))
    chosen = set(first)
    return first, [index for index in range(count) if index not in chosen]


def run_model(image, infer, progress=None):
    """`image` (16-bit linear ProPhoto RGB) as the network sees it without noise: same size, same format.

    `infer(tile)`: 1 x 3 x 512 x 512 float32 linear Rec. 2020 in, 3 x 512 x 512 out."""
    height, width = image.shape[:2]
    forward, back = _matrices()
    corners = [(y, x) for y in range(0, height, STEP) for x in range(0, width, STEP)]
    result = np.empty_like(image)
    done = 0

    def tile(corner):
        """The network's answer inside the tile's own area, with the sums that settle the gain."""
        nonlocal done
        y, x = corner
        top, left = max(0, y - HALO), max(0, x - HALO)
        bottom, right = min(height, y + STEP + HALO), min(width, x + STEP + HALO)
        above, before = HALO - (y - top), HALO - (x - left)
        patch = cv2.copyMakeBorder(image[top:bottom, left:right], above, SIDE - above - (bottom - top),
                                   before, SIDE - before - (right - left), cv2.BORDER_REFLECT_101)
        linear = (patch.reshape(-1, 3).astype(np.float32) * np.float32(1 / 65535)) @ forward
        answer = infer(np.ascontiguousarray(linear.reshape(SIDE, SIDE, 3).transpose(2, 0, 1)[None]))
        rows, cols = min(STEP, height - y), min(STEP, width - x)
        area = np.s_[HALO:HALO + rows, HALO:HALO + cols]
        inner = np.ascontiguousarray(answer[(slice(None), *area)].transpose(1, 2, 0))
        done += 1
        if progress is not None:
            progress(done, len(corners))
        return inner, float(linear.reshape(SIDE, SIDE, 3)[area].sum()), float(inner.sum())

    def write(corner, inner, gain):
        y, x = corner
        rows, cols = inner.shape[:2]
        rgb = (inner.reshape(-1, 3) * np.float32(gain * 65535)) @ back
        np.clip(rgb, 0, 65535, out=rgb)
        result[y:y + rows, x:x + cols] = (rgb + .5).astype(np.uint16).reshape(rows, cols, 3)

    if progress is not None:
        progress(0, len(corners))
    first, rest = _spread(len(corners), PROBES)
    held = [(corners[index], *tile(corners[index])) for index in first]
    seen, given = sum(row[2] for row in held), sum(row[3] for row in held)
    gain = seen / given if abs(given) > 1e-9 else 1.        # as at the network's training: the means agree
    for corner, inner, _, _ in held:
        write(corner, inner, gain)
    del held
    for index in rest:
        write(corners[index], tile(corners[index])[0], gain)
    _anchor(result, image)
    return result


def _anchor(result, image):
    """Give `result` (in place) the light and colour of `image` at scales wider than ANCHOR pixels."""
    height, width = image.shape[:2]
    size = max(1, round(width / COARSE)), max(1, round(height / COARSE))
    shift = (cv2.resize(image, size, interpolation=cv2.INTER_AREA).astype(np.float32)
             - cv2.resize(result, size, interpolation=cv2.INTER_AREA).astype(np.float32))
    shift = cv2.GaussianBlur(shift, (0, 0), ANCHOR / COARSE)
    across = (np.arange(width, dtype=np.float32) + .5) * (size[0] / width) - .5
    for start in range(0, height, 256):
        stop = min(start + 256, height)
        down = (np.arange(start, stop, dtype=np.float32) + .5) * (size[1] / height) - .5
        part = cv2.remap(shift, np.broadcast_to(across, (stop - start, width)).copy(),
                         np.broadcast_to(down[:, None], (stop - start, width)).copy(),
                         cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        part += result[start:stop]
        np.clip(part, 0, 65535, out=part)
        result[start:stop] = (part + .5).astype(np.uint16)


def settle(result, image, *, luma, coarse):
    """Take out of the network's answer (in place) what it left of the noise of its input."""
    if min(image.shape[:2]) < 64:
        return result                                   # `finish` leaves frames this small alone too
    shares = LEFT_COLOUR, LEFT_COLOUR, LEFT_LIGHT
    curves = [tuple(None if curve is None else (curve[0] * share, curve[1] * share)
                    for curve, share in zip(level, shares))
              for level in noise_curves(image, luma=luma, coarse=coarse)]
    return finish(result, None, AFTER_COLOUR, luma=luma, coarse=coarse, luminance=AFTER_LIGHT, curves=curves)


def cache_key(path, **settings):
    """The name of a result up to 3.1.0: the file as it is on disk now and the settings the network's input depends on."""
    try:
        path = Path(path).resolve()
        stamp = path.stat()
    except (OSError, TypeError):
        return None
    text = repr((str(path), stamp.st_size, stamp.st_mtime_ns, RAWNIND.version, RECIPE, sorted(settings.items())))
    return sha256(text.encode('utf-8', 'surrogatepass')).hexdigest()[:40]


@dataclass(frozen=True)
class Names:
    """What a kept result is found under. `name` goes by what the sensor recorded, and by nothing of the file. `former` is the
    name up to 3.1.0, by path, size and time: two frames of a burst can have the same size and time (uncompressed files, the
    clock of a memory card), and when their names are exchanged it is the other photo's. `_former` says when it counts."""
    name: str
    former: str | None
    path: Path


def content(raw, path):
    """What tells a photo from every other, also from the next one of a burst: samples of its sensor, over the whole frame.
    Nothing is read for that, the file is unpacked. (Where they cannot be looked at: two parts of the file.)"""
    try:
        values = raw.raw_image_visible
        step = max(1, int(np.sqrt(values.size / 60000)))
        return sha256(repr(values.shape).encode() + np.ascontiguousarray(values[::step, ::step]).tobytes()).hexdigest()
    except Exception:       # noqa: BLE001 - a layered sensor, a decoder without a mosaic
        from .thumbnail_cache import content_of
        return content_of(path)


def names(path, raw, **settings):
    """The `Names` of the result for a photo that is open (`raw`, unpacked and not changed yet) and the settings the network's
    input depends on; None when the file is gone."""
    made_of = content(raw, path)
    if not made_of:
        return None
    text = repr(('content', made_of, RAWNIND.version, RECIPE, sorted(settings.items())))
    return Names(sha256(text.encode('utf-8', 'surrogatepass')).hexdigest()[:40], cache_key(path, **settings), Path(path))


_listed = [None, {}]            # (the folder looked at last and its time; the size and time of each file in it)


def _alone(path):
    """Whether no other file of its folder has the size and time of this one. The folder is listed once."""
    try:
        path = path.resolve()
        folder = str(path.parent), path.parent.stat().st_mtime_ns
        if _listed[0] != folder:
            with os.scandir(path.parent) as entries:
                found = {entry.name: (entry.stat().st_size, entry.stat().st_mtime_ns) for entry in entries if entry.is_file()}
            _listed[:] = folder, found
        found = _listed[1]
        return path.name in found and list(found.values()).count(found[path.name]) == 1
    except OSError:
        return False


def _shows(result, image):
    """Whether `result` was made of `image`: areas wider than ANCHOR keep the light and colour of the frame they were made from
    (`_anchor`), so that the two agree there. Of another photo they do not: something has moved, the camera or the light."""
    height, width = image.shape[:2]
    size = max(1, round(width / COARSE)), max(1, round(height / COARSE))
    mine, its = (cv2.resize(frame, size, interpolation=cv2.INTER_AREA).astype(np.float32) for frame in (image, result))
    apart = np.abs(cv2.GaussianBlur(mine - its, (0, 0), ANCHOR / COARSE))
    around = cv2.GaussianBlur(mine, (0, 0), ANCHOR / COARSE)
    return bool((apart <= 60 + .05 * around).all())


def _former(key, image):
    """The result an earlier version has kept, where it can only be this photo's; it gets its new name."""
    result = _recall(key.former, image.shape)
    if result is None or not _alone(key.path) or not _shows(result, image):
        return None
    try:
        os.replace(_CACHE / f'{key.former}.npy', _CACHE / f'{key.name}.npy')
    except OSError:
        pass                                            # (asked for under the old name again)
    return result


def _known(key, image):
    if not isinstance(key, Names):
        return _recall(key, image.shape)
    ready = _recall(key.name, image.shape)
    return _former(key, image) if ready is None else ready


def _recall(key, shape):
    if _CACHE is None or key is None:
        return None
    path = _CACHE / f'{key}.npy'
    try:
        image = np.load(path, allow_pickle=False)
        if image.shape != shape or image.dtype != np.uint16:
            raise ValueError('unexpected contents')
        os.utime(path)                                  # the least recently used one goes first
        return image
    except FileNotFoundError:
        return None
    except (OSError, ValueError, EOFError):
        path.unlink(missing_ok=True)
        return None


def _keep(key, image):
    """Store a result; a full or read-only disk only means that it is computed again next time."""
    if _CACHE is None or key is None:
        return
    temporary = None
    try:
        import shutil
        _CACHE.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(_CACHE).free < SPARE_BYTES + image.nbytes:
            return
        with NamedTemporaryFile(dir=_CACHE, suffix='.part', delete=False) as stream:
            temporary = Path(stream.name)
            np.save(stream, image, allow_pickle=False)
        temporary.replace(_CACHE / f'{key}.npy')
        temporary = None
        _trim()
    except OSError as error:
        _LOG.warning('AI RAW denoise result not kept: %s', error)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _trim(limit=None):
    limit = CACHE_BYTES if limit is None else limit
    for path in _CACHE.glob('*.part'):                  # left by a program that ended while it wrote (240 MB each)
        try:
            if time() - path.stat().st_mtime > 3600:
                path.unlink()
        except OSError:
            continue
    rows = []
    for path in _CACHE.glob('*.npy'):
        try:
            stamp = path.stat()
        except OSError:
            continue
        rows.append((stamp.st_mtime_ns, stamp.st_size, path))
    total = sum(row[1] for row in rows)
    for _, size, path in sorted(rows)[:-1]:             # the newest one always stays
        if total <= limit:
            break
        path.unlink(missing_ok=True)
        total -= size


def clean(image, *, luma, half_size=False, key=None, progress=None):
    """The frame without noise, from the cache or from the network. `image` is not changed. `luma`: the weights of
    the luminance the tone curve works on, for the steps after the network.

    `progress(message, done, total)`; it may raise to stop the work (nothing is kept then)."""
    ready = _known(key, image)
    if ready is not None:
        return ready
    path = model_path()
    if path is None:
        raise ModelMissing(MISSING)
    gpu, used, began = _gpu(), {}, perf_counter()

    def infer(tile):
        if _STOP.is_set():
            raise CancelledError('AI RAW 降噪')
        answer, provider = _infer(tile, path, gpu)
        used[provider] = used.get(provider, 0) + 1
        return answer

    result = run_model(image, infer, None if progress is None else
                       lambda done, total: progress('AI RAW 降噪', done, total))
    settle(result, image, luma=luma, coarse=3 if half_size else 4)
    if CPU not in used:
        clear_fallback('raw-denoise')
    _LOG.info('AI RAW denoise: %dx%d, %s, %.2f s', image.shape[1], image.shape[0],
              ', '.join(f'{LABELS.get(name, name)} x{count}' for name, count in used.items()), perf_counter() - began)
    _keep(key.name if isinstance(key, Names) else key, result)
    return result


def mix(image, cleaned, amount):
    """Replace `amount` (0 to 1) of `image` (in place) with `cleaned`."""
    amount = float(min(max(amount, 0.), 1.))
    for start in range(0, len(image), 256):
        rows = np.s_[start:start + 256]
        cv2.addWeighted(cleaned[rows], amount, image[rows], 1. - amount, 0., dst=image[rows])
    return image
