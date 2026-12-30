"""參考追色 on parts of the person, in the window as the file has it (3.2; the owner's yes on 2026-12-30).

Preview and file were .4 % of the pixels apart by more than 4 of 255 (median of eleven photos, 3.9 % at most): the colour table of
the match is laid on the photo after it was reduced for the preview, and before it is reduced in the file. In gold braid, lace and
small prints, a pixel or two wide, that is not the same (docs/studio/PEOPLE-3.2.md). The file is not changed. The window shows
the preview as always, as soon as a slider is let go; then, behind everything else, the photo is drawn once more on a frame of
twice the size, reduced, and put in the place of the preview. A thread of its own, given up at the next change. While the view
shows the sharp frame (100 %, or a screen of a high resolution) that one is the file's already and nothing is done here.
"""
import logging
import sys
from concurrent.futures import CancelledError
from threading import Event
from time import perf_counter

import cv2
import numpy as np
from PySide6.QtCore import QThreadPool, QTimer

from .imaging import load_photo
from .preview import PreviewRenderer

_LOG = logging.getLogger(__name__)
TIMES = 2           # so many times the preview's pixels a side the photo is drawn on
WORTH = 1.2         # times the preview's size a photo has to have
REST = 250          # ms the settled preview stands before the work begins


def larger_frame(photo, path, options, full=None):
    """The developed photo with exactly twice the preview's pixels a side, or as it is where it has fewer: from a frame that is
    there already, or else read again. (Exactly twice: only then is reducing it in two steps the same as in one. With 3120 px for
    the longer side whole rows of one photo lay a fraction of a pixel beside the file's, and it was worse than the preview.)"""
    height, width = photo.image.shape[:2]
    frame = full if full is not None else photo.wide
    if frame is None and photo.wide_shape is not None:      # (a RAW that gave its half-size frame back)
        frame = load_photo(path, max(height, width), raw_options=options[0], negative=options[1], keep_wide=True).wide
    if frame is None:
        frame = load_photo(path, raw_options=options[0], negative=options[1]).image
    if frame.shape[0] <= TIMES * height or frame.shape[1] <= TIMES * width:
        return frame
    return cv2.resize(frame, (TIMES * width, TIMES * height), interpolation=cv2.INTER_AREA)


def as_the_file(renderer, frame, shown, settings, frame_shape, path=None, progress=None):
    """The picture of `frame` with these settings (the arguments of `PreviewRenderer.render` after the frame), at the size of
    `shown`, the preview's frame of the same photo."""
    pixels = renderer.render(frame, *settings, frame_shape=frame_shape, progress=progress, lens_path=path, origin=shown)[0]
    return np.ascontiguousarray(cv2.resize(pixels, shown.shape[1::-1], interpolation=cv2.INTER_AREA))


class PartsAtFileQuality:
    """For `MainWindow`."""

    def _start_parts(self):
        self.parts_pool = QThreadPool(self)
        self.parts_pool.setMaxThreadCount(1)
        if sys.platform == 'darwin':
            self.parts_pool.setStackSize(8 * 1024 * 1024)
        self.parts_stop = None              # the Event of the picture that is being drawn
        self.parts_shown = None             # (photo, revision) whose preview has been replaced
        self.parts_kept = None              # (photo, develop options, its larger frame, the renderer): for the next change
        self.parts_timer = QTimer(self)
        self.parts_timer.setSingleShot(True)
        self.parts_timer.timeout.connect(self._draw_parts)

    def _parts_wanted(self):
        shot = self.current
        if self.parts_kept is not None and (shot is None or self.parts_kept[0] is not shot or not shot.match_regions):
            self.parts_kept = None          # (the frame of a photo that was left is not held)
        if (shot is None or shot.photo is None or shot.match is None or not shot.match_regions or not (shot.tone or shot.chroma)
                or self.closing or self.closed or self.gallery_open or self.preview_failed or self.preview_running
                or self.drag_edit is not None or self.last_preview != self.preview_revision
                or self.parts_shown == (shot, self.preview_revision)):
            return False
        return (max(shot.photo.size) >= WORTH * max(shot.photo.image.shape[:2]) and not self.canvas.needs_detail()
                and not self.lens_panel.view_mode() and self.display_ai_mattes.get('_match_parts') is not None
                and self.display_ai_mattes.get('_rays_waiting') is None)        # (the light first: rays_final.py)

    def _queue_parts(self):
        if self.parts_stop is None and self._parts_wanted():
            self.parts_timer.start(REST)

    def _draw_parts(self):
        if self.parts_stop is not None or not self._parts_wanted():
            return                          # (asked for again after the next settled preview)
        shot, revision, options = self.current, self.preview_revision, (self.current.raw, self.current.negative)
        shown, *settings = self._render_snapshot(shot)
        photo, frame_shape = shot.photo, shot.photo.size[::-1]
        kept = self.parts_kept if self.parts_kept is not None and self.parts_kept[1] == options else None
        full = self.full_frames.get((shot.path, options))
        full = full.pixels if full is not None else None
        stop = self.parts_stop = Event()
        began = perf_counter()

        def work(_):
            def going(_event=None):
                if stop.is_set() or self.close_stop.is_set():
                    raise CancelledError
            going()
            frame, renderer = kept[2:] if kept is not None else (
                larger_frame(photo, shot.path, options, full), PreviewRenderer(scopes=False, keep_going=True, rays_final=True))
            going()
            return frame, renderer, as_the_file(renderer, frame, shown, settings, frame_shape, shot.path, going)

        def done(output, error):
            self.parts_stop = None
            here = self.current is shot and shot.photo is photo and options == (shot.raw, shot.negative)
            if output is not None and not error:
                if here:
                    self.parts_kept = shot, options, *output[:2]
                if here and self._parts_wanted() and revision == self.preview_revision:
                    _LOG.info('Match on parts as in the file: %.2f s', perf_counter() - began)
                    self.parts_shown = shot, revision
                    self._show_parts(shot, output[2])
                    return
            elif not stop.is_set():
                _LOG.warning('Match on parts not drawn as in the file: %s', (error or '')[:200])
                self.parts_shown = shot, revision       # (it cannot be done here: the preview stays)
                return
            self._queue_parts()
        self._job(work, done, busy=False, pool=self.parts_pool)

    def _show_parts(self, shot, pixels):
        from .widgets import Histogram, photo_image
        self.preview_pixels = pixels
        self.canvas.live_after = None
        self.canvas.after = photo_image(pixels)
        self.canvas.update()
        self._show_histogram(shot, np.ascontiguousarray(pixels[::Histogram.STRIDE, ::Histogram.STRIDE]))
