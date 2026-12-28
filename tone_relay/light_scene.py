"""What relighting version 2 knows of a photo (`relight2.LightScene`): one depth and one subject matte per edit.

3.0.1 and before estimated the depth twice, once from the preview and once from the full-size frame of the export, so
the same lamp fell a little differently in the file than on the screen.
"""
import logging

from .depth import relative_depth
from .relight2 import active, needs_depth, needs_subject, prepare, wants_subject

_LOG = logging.getLogger(__name__)


def resolve(image, optics, cache=None, *, gpu=True, progress=None):
    """The scene of `image` for the lamps of `optics`, or None when version 2 has nothing to do."""
    if not active(optics):
        return None
    relative = subject = None
    if needs_depth(optics):
        if progress:
            progress('估計場景深度 · Depth Anything V2 Small')
        relative = relative_depth(image, gpu=gpu, cache=cache)
    if needs_subject(optics) or wants_subject(optics):
        from .imaging import LightMask, resolve_ai_mattes
        request = (LightMask('subject', (0., 0.), (1., 1.), exposure=0.),)
        try:
            mattes = resolve_ai_mattes(image, request, cache, gpu=gpu)
            subject = mattes.get('subject')
            if subject is None:
                raise ValueError(mattes.get('_failed', {}).get('subject', '主體選取失敗'))
        except Exception as error:
            if needs_subject(optics):
                raise
            _LOG.warning('Subject matte for the relief of the lamps unavailable: %s', error)
    return prepare(relative, subject, image)
