"""創意光束 in the window at the quality of the file (3.2).

The light field was solved on a frame of 1024 px with 14 samples for the preview and on one of 1600 px with 18 for the file,
so that the two were up to 2.4 of 255 apart on average (forest, smoke). The file is not changed. The window shows its own
quality first, as soon as a slider is let go, and then works the light out as the file has it, behind everything else: a
thread of its own, one step at a time, given up at the next change. When it is there the settled preview is drawn once more.
The light is kept with the frame: exposure, colours and the strength of the light, which need no new field, are at the file's
quality at once from then on. The 100 % view takes a moment anyway and has the file's quality from the start
(`PreviewRenderer.rays_final`)."""
import logging
import sys
from threading import Event
from time import perf_counter

from PySide6.QtCore import QThreadPool, QTimer

from . import creative_rays

_LOG = logging.getLogger(__name__)
REST = 250          # ms the settled preview stands before the work begins


class RaysAtFileQuality:
    """For `MainWindow`. `display_ai_mattes['_rays_waiting']` (frame, edit, (depth, subject)): the settled preview has the light
    at the preview's quality only."""

    def _start_rays(self):
        self.rays_pool = QThreadPool(self)
        self.rays_pool.setMaxThreadCount(1)
        if sys.platform == 'darwin':
            self.rays_pool.setStackSize(8 * 1024 * 1024)
        self.rays_stop = None               # the Event of the light that is being worked out
        self.rays_timer = QTimer(self)
        self.rays_timer.setSingleShot(True)
        self.rays_timer.timeout.connect(self._work_out_rays)

    def _queue_rays(self):
        if self.display_ai_mattes.get('_rays_waiting') is not None and self.rays_stop is None and not self.closing:
            self.rays_timer.start(REST)

    def _work_out_rays(self):
        shot, revision = self.current, self.preview_revision
        waiting = self.display_ai_mattes.get('_rays_waiting')
        if (waiting is None or self.rays_stop is not None or self.closing or self.closed or self.gallery_open or shot is None
                or shot.photo is None or self.drag_edit is not None or self.preview_running or self.preview_failed
                or self.last_preview != revision):
            return                          # (asked for again after the next settled preview)
        frame, edit, inputs = waiting
        stop = self.rays_stop = Event()
        began = perf_counter()

        def work(_):
            creative_rays.prepare(frame, edit, *inputs, lambda: stop.is_set() or self.close_stop.is_set())
            return creative_rays.prepared(frame, edit, *inputs)

        def done(ready, error):
            self.rays_stop = None
            if not ready and not stop.is_set():     # (it cannot be worked out here: the preview's stays, once and for all)
                _LOG.warning('Creative Rays not at the file quality: %s', (error or 'nothing came of it')[:200])
                if self.display_ai_mattes.get('_rays_waiting') is waiting:
                    del self.display_ai_mattes['_rays_waiting']
                return
            if (not error and self.current is shot and revision == self.preview_revision == self.last_preview
                    and not self.preview_running and self.drag_edit is None and not self.gallery_open):
                _LOG.info('Creative Rays at the file quality: %.2f s', perf_counter() - began)
                self.last_preview = revision - 1        # the settled preview once more, now with that light
                self.preview_timer.start(0)
            else:
                self._queue_rays()
        self._job(work, done, busy=False, pool=self.rays_pool)
