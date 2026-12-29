"""Where the eyes are in a photo (3.1, culling part A), from the camera's own JPEG: docs/studio/CULLING-3.1.md.

Nothing here says whether an eye is sharp: it says where to look, and gives the picture to look at.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Eye:
    """The centre of an eye and half its width, as fractions: `x`, `y` of the picture's width and height as it is seen
    (turned), `radius` of its short side."""
    x: float
    y: float
    radius: float


@dataclass(frozen=True)
class Face:
    """`box`: (left, top, right, bottom) in fractions; `eyes`: none, one or two `Eye`; `score`: 0 to 1."""
    box: tuple
    eyes: tuple = ()
    score: float = 1.


@dataclass(frozen=True)
class Found:
    """`source`: how the place was found: 'user' (put there by hand), 'camera' (the camera wrote it down), 'faces' (our own
    search), 'focus' (no face: the camera's focus point), 'none' (nothing: the middle of the picture). `point`: the place to
    look at, the nearer eye of the main face; `span`: how much around it belongs to it (both eyes), as a fraction of the
    short side; `faces`: all faces, the main one first; `focus`: the camera's focus point or None; `size`: (width, height)
    in pixels of the picture `crop` cuts from, as it is seen."""
    source: str
    point: tuple
    span: float
    faces: tuple = ()
    focus: tuple | None = None
    size: tuple = (0, 0)


def find(path, cancelled=None):
    """`Found` for the photo at `path`, or None when it has no picture that can be read quickly. For a worker thread (some
    tenths of a second); `cancelled`: asked between the steps, a true answer ends it with None."""
    return None


def find_in(image, hint=None):
    """`Found` in a picture that is there already (uint8 or uint16 RGB): the developed photo, whose frame can differ a
    little from the camera's JPEG (lens correction). `hint`: the `Found` of the JPEG, whose main face is taken again."""
    return None


def crop(path, point, width, height, scale=1.):
    """uint8 sRGB (height, width, 3) of the camera's JPEG around `point`, `scale` screen pixels per pixel of that JPEG
    (1 = 100 %), black where it lies outside the picture; or None when there is no such picture. For a worker thread."""
    return None


class EyeStore:
    """What was found, kept between sessions by the photo's path and `edit_state.file_signature` (never in the catalog of
    the edits)."""

    def __init__(self, folder):
        self.folder = folder

    def get(self, path, signature):
        """The `Found` that is kept, or None."""
        return None

    def put(self, path, signature, found):
        """Keep it. A place the user chose is not replaced by a found one."""

    def choose(self, path, signature, point, found=None):
        """The user says where the eye is: the `Found` that holds from now on (source 'user')."""
        return Found('user', tuple(point), .25)

    def forget(self, path):
        """Take the user's place back; the photo is searched again."""
