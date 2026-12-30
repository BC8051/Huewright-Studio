"""On which picture the AI selections and the protected regions are found when 細節 › AI 降噪 is on (3.2).

`Optics.denoise` cleans the finished frame before it is graded. Up to 3.1.0 the window and the file did not agree on what the
networks were shown:

                                                the window      the file
    AI selections (masks, lights on the subject)    before          after
    regions of 柔和風格建議 (content_guard.py)          after           before

The edges of a selection differ by a few pixels between the two pictures: up to 8 of 255 in the result. Before is right: the
networks see what the camera recorded, and a selection does not move, nor is made anew, when the slider of the noise reduction
is moved.

What is done now
----------------
Regions of the content guard: before, everywhere. That is what the file always did, so no file changes.

AI selections: `Optics.denoise_order` says it. 2: before, in the window and in the file. 1: as the file of 3.1.0 did it, which is
after, except with 鏡頭模糊, 創意光束 or a mask with 紋理, 清晰度 or 色彩分級 (`first`); a photo finished with an earlier version
keeps every pixel of its file. The window shows such a photo as its file is, too: it finds the selections on the cleaned frame
instead, once, no more often than before.

Which photo has which
---------------------
The number belongs to the noise reduction of a photo that also has something on it that needs a selection (`mixes`).

1. A photo without the two together has 1, which is not written into its record: the record, the name of its thumbnail and
   "not edited" are as before. The number has no effect there.
2. When the second of the two comes to a photo (a mask on one with noise reduction, noise reduction on one with a mask), that is
   a new edit: 2. The same when the noise reduction of such a photo is changed: its file changes everywhere then.
3. Everything else leaves the number alone: exposure, other masks, more masks. An edit of 3.1.0 stays 1. When one of the two is
   taken away the number is 1 again (rule 1), and undo brings back what was there with its number.
4. A drag is one edit, from where it began: a slider moved and brought back changes nothing.
5. Copied settings (`pasted`): with the noise reduction and what needs the selections both from the source, the photo gets the
   source's number and looks as the source does. Where the photo keeps its own noise reduction it keeps its number.
   Any other combination is new on this photo: 2.
6. Records name the number while it is 2, and `features: {selections: 2}` tells an older build, which then does what it always did.
"""
from dataclasses import replace

from . import mask_grade

VERSION = 2


def _users(optics):
    """What on the photo needs an AI selection: the masks and lights themselves, to be compared with another photo's."""
    from .imaging import render_mask_requests
    if not any(mask.is_ai for mask in render_mask_requests(optics)):
        return ()
    return (tuple(mask for mask in optics.masks if mask.active and mask.ai_kinds), optics.studio_lights, optics.light_shafts,
            optics.diffusion_scope if optics.diffusion_amount else '')


def mixes(optics):
    """Whether the picture depends on the order: noise reduction, and something that needs an AI selection."""
    return bool(optics.denoise) and bool(_users(optics))


def _noise(optics):
    return optics.denoise, optics.denoise_detail


def _with(optics, version):
    return optics if version == optics.denoise_order else replace(optics, denoise_order=version)


def settled(optics, before):
    """`optics` with the number that belongs to them after an edit (rules 1 to 4). `before`: the photo as the edit found it;
    for a drag, as the drag found it."""
    if not mixes(optics):
        return _with(optics, 1)
    return _with(optics, before.denoise_order if _noise(optics) == _noise(before) and mixes(before) else VERSION)


def pasted(source, target, optics, noise):
    """`optics` (what a photo has after a paste) with the number that belongs to them (rule 5). `source`, `target`: the optics
    of the two photos; `noise`: whether the noise reduction was pasted."""
    if not mixes(optics):
        version = 1
    elif noise and mixes(source) and _users(optics) == _users(source):
        version = source.denoise_order
    elif _noise(optics) == _noise(target) and mixes(target):
        version = target.denoise_order
    else:
        version = VERSION
    return _with(optics, version)


def first(optics):
    """Whether the file of a photo with noise reduction has its selections from before it."""
    return (optics.denoise_order >= VERSION or optics.lens.active or optics.rays.active
            or any(mask.active and mask_grade.added(mask) for mask in optics.masks))


def late(optics):
    """Whether the window has to find them after it, to show such a photo as its file is. (Not for a mask that is only looked at:
    it changes nothing yet, and will have the number 2 when it does.)"""
    return bool(_users(optics)) and not first(optics)
