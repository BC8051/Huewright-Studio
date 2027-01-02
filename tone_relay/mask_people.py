"""3.3: what the mask page needs to know of the persons of a photo — the ONE place it asks.

    frame_of(window, shot)                  the frame the preview finds its AI selections on, and that preview's cache
    persons(image, analysis, known)         the persons, each with a picture and the parts that were found of him
    matte(image, analysis, person, parts, known)    what 整個人, or those parts, cover: the red tint of the person's page
    outline(image)                          how fine the outline is, and why not finer ('fine', 'coarse', 'plain')
    mask_for(person, parts)                 the mask 建立 makes;  part_for: the same as a component (加入 / 減去 / 相交)
    everybody(persons)                      所有人: one mask, each person a component of it

All of it is answered by `people_select.py` (3.3): the scene model tells the persons apart, the fine subject network
draws the edge. Without the fine network the outline is the scene model's, drawn to the photo's edges; without the scene
model the persons are told apart as 3.2 did for the retouching. `outline` says which, so that the page can say it.

`persons`, `matte` and `outline` run off the interface thread (models, and the model library's files)."""
from dataclasses import replace

from . import people_select as _select

# (name, what the page calls it), in the order of the page
PARTS = (('face_skin', '臉部皮膚'), ('body_skin', '身體皮膚'), ('brows', '眉毛'), ('sclera', '眼白'), ('iris', '虹膜與瞳孔'),
         ('lips', '嘴唇'), ('teeth', '牙齒'), ('hair', '頭髮'), ('clothes', '衣服'))
PICTURE = 96            # px of a person's picture
_SHARED = ('_scene_key', '_scene', '_scene_people', '_people')
# What the page says under a person whose outline is not the fine one.
COARSE = ('目前沒有使用精細主體模型（BiRefNet Lite），人物的輪廓比較粗略。到「模型庫」安裝並選用它，'
          '就能得到貼著髮絲與手指的精細邊緣（電腦需要 6 GB 以上的記憶體）。')
PLAIN = ('這台電腦沒有場景模型（EoMT Small），人物改用較簡單的方法分辨，輪廓比較粗略，也可能分錯人。'
         '到「模型庫」安裝場景模型與精細主體模型（BiRefNet Lite），就能得到精細的邊緣。')


def frame_of(window, shot):
    """(frame, cache): the picture the settled preview finds the AI selections of `shot` on, and the cache it keeps them
    in — what is found here is then not found again for the mask, and the tint of the page is the mask's own matte.
    Before the first preview of a photo: the developed frame, without a cache. On the interface thread (it reads
    nothing)."""
    renderer = window.preview_renderer
    image = shot.photo.image
    if renderer.source is not image or renderer.adjusted is None:
        return image, None
    late = renderer.late_ai
    if late is not None and renderer.denoised is late[0]:       # (a photo whose selections are found after the noise reduction)
        return late
    return renderer.adjusted, renderer.ai_cache


def _cache(image, known):
    """The cache the page's own thread works in: this module's for the frame (`people_select._cache_of`), which the
    preview is handed when it asks for the same frame (`people_select.adopt`), with what the preview already knows of the
    photo. (Not the preview's own dict: that one is written by the thread of the preview.)"""
    own = _select._cache_of(image)
    if known is not None and known is not own:
        if '_scene_key' in known and own.get('_scene_key', known['_scene_key']) == known['_scene_key']:
            for name in _SHARED:
                if name not in own and (name == '_scene_key' or known.get(name) is not None):
                    own[name] = known.get(name)
    return own


def persons(image, analysis=None, known=None):
    """(the analysis, the persons of the photo from left to right). `known`: the preview's cache of this frame."""
    return analysis, tuple(_select.persons(image, analysis, _cache(image, known)))


def matte(image, analysis, person, parts=(), known=None):
    """How far each pixel is this person's, or these parts of him (0 to 1), as the mask will have it. The first call for a
    photo runs the fine network (15 to 40 s on a slow computer); where that cannot run, the coarser outline is the answer
    (as the preview does it: `ai_masks._person_one`)."""
    from . import ai_masks
    own = _cache(image, known)
    own.setdefault('_coarse', set())
    kind = _select.kind_of(person.place, tuple(parts) or ('whole',))
    return ai_masks._person_one(image, kind, own, None, True, False)


def outline(image=None):
    """'fine': the fine network draws the edge; 'coarse': the scene model alone does (the fine network is not installed,
    not chosen, does not fit in memory or could not run); 'plain': no scene model either. With a frame whose persons
    have their mattes it says how those were made, before that how they will be."""
    from . import ai_masks, scene
    if scene.model_file() is None:
        return 'plain'
    if ai_masks._cutout(True) is None:
        return 'coarse'
    people = _select._cache_of(image).get('_people') if image is not None else None
    if people is not None and people.wholes is not None and not people.fine:
        return 'coarse'
    return 'fine'


def mask_for(person, parts=()):
    """The mask of this person, or of these parts of him."""
    return _select.mask_for(person, tuple(parts))


def part_for(person, parts=(), mode='add'):
    """The same as a component of a mask."""
    return _select.part_for(person, tuple(parts), mode)


def everybody(people):
    """所有人 as ONE mask: the first person is its own selection and every other one an added component, so that one of
    them can be taken out afterwards. None where there is nobody."""
    if not people:
        return None
    return replace(_select.mask_for(people[0]), parts=tuple(_select.part_for(person) for person in people[1:]))
