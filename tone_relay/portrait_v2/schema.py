"""Portrait V2 analysis records shared by every portrait feature (reshape, retouch, masks, lens blur, lighting)."""
from dataclasses import dataclass, field

import numpy as np

from . import ENGINE_VERSION, SCHEMA_VERSION
from .parsing import INDEX, RIGID, SKIN, SOFT_CLOTH


@dataclass(eq=False)
class Person:
    id: int
    box: np.ndarray                      # x0, y0, x1, y1. All Person geometry and rasters are in ANALYSIS px:
                                         # the photo reduced to the quality's long-side limit (Photo.scale maps to oriented px)
    score: float
    window: tuple                        # (x0, y0, x1, y1): the crop every raster below lives in
    mask: np.ndarray | None              # float32 0..1 instance probability on `window`
    keypoints: np.ndarray | None         # 133x2 (COCO-WholeBody order)
    keypoint_scores: np.ndarray | None
    face: object | None = None           # facemesh.Face
    parsing: np.ndarray | None = None    # uint8 labels on `window` (parsing.LABELS)
    parsing_confidence: np.ndarray | None = None
    parts: np.ndarray | None = None      # uint8 body-part ownership on `window` (surface.PARTS)
    others: np.ndarray | None = None     # bool: pixels of `window` that belong to another detected person
    objects: np.ndarray | None = None    # bool: pixels of `window` covered by a detected object (bag, umbrella, chair ...)
    object_names: list = field(default_factory=list)
    orientation: dict = field(default_factory=dict)
    regions: dict = field(default_factory=dict)        # name -> surface.Region
    legs: dict = field(default_factory=dict)
    corrections: dict = field(default_factory=dict)    # key -> {'xy': [x, y], 'locked': bool}; see keys()
    detected: dict = field(default_factory=dict)       # original model output for every corrected key
    reshape: dict = field(default_factory=dict)        # face_reshape parameters (control -> value or [left, right])
    protect: dict = field(default_factory=dict)        # user overrides: {'glasses': bool, 'hand': bool}; absent = automatic
    body: dict = field(default_factory=dict)           # body_reshape parameters
    retouch: dict = field(default_factory=dict)        # skin parameters: {'smooth': 0..1, 'even': 0..1}
    source: str = 'body'                 # 'body' or 'face_only'
    background: bool = False             # small bystander analysed lazily (pose + mask only)
    frame: tuple | None = None           # (width, height) of the photo
    notes: list = field(default_factory=list)

    # ---- rasters derived from parsing ---------------------------------------------------------------
    def layer(self, names):
        if self.parsing is None:
            return None
        out = np.isin(self.parsing, [INDEX[n] for n in names])
        return out & (self.mask >= .5) if self.mask is not None else out

    @property
    def clothing(self):
        return self.layer(SOFT_CLOTH)

    @property
    def rigid_accessories(self):
        return self.layer(RIGID)

    @property
    def hair(self):
        return self.layer(('hair',))

    @property
    def skin(self):
        return self.layer(SKIN)

    @property
    def silhouette(self):
        return None if self.mask is None else self.mask >= .5

    def full_mask(self, shape, raster=None):
        """Paste a window raster into a full-size array (for consumers that want image-sized masks)."""
        raster = self.mask if raster is None else raster
        out = np.zeros(shape, raster.dtype)
        x0, y0, x1, y1 = self.window
        out[y0:y1, x0:x1] = raster
        return out

    @property
    def confidence(self):
        parts = [self.score]
        if self.keypoint_scores is not None:
            parts.append(float(np.mean(self.keypoint_scores[5:17])))
        return float(np.mean(parts))

    def summary(self):
        """Editable / protected regions with the reason whenever a tool has to be disabled."""
        editable, blocked = [], {}
        for name, region in self.regions.items():
            if region.editable:
                editable.append(name)
            else:
                blocked[name] = list(region.reasons) or ['not measurable']
        if self.face is not None:
            for side, vis in self.face.visibility.items():
                if vis < .35:
                    blocked[f'{side}_face_features'] = ['hidden side of a turned face']
        for reason in self.legs.get('reasons', ()):
            blocked.setdefault('leg_length', []).append(reason)
        return {'editable': sorted(editable), 'blocked': blocked}


@dataclass(eq=False)
class Photo:
    size: tuple                           # (width, height) of the photo in oriented px
    people: list
    quality: str
    models: dict                          # key -> sha256 of every model used
    timings: dict = field(default_factory=dict)
    backend: str = 'CPUExecutionProvider'
    image_sha256: str = ''
    schema: int = SCHEMA_VERSION
    engine: str = ENGINE_VERSION
    notes: list = field(default_factory=list)
    scale: float = 1.                     # oriented px per analysis px
    work_size: tuple | None = None        # (width, height) of the analysis frame
    objects: list = field(default_factory=list)      # [{'name', 'score', 'box'}] non-person things the detector outlined

    def to_oriented(self, points):
        """Analysis px -> full-resolution oriented px (pixel-centre preserving)."""
        return (np.asarray(points, np.float64) + .5) * self.scale - .5

    def to_analysis(self, points):
        return (np.asarray(points, np.float64) + .5) / self.scale - .5

    def person(self, pid):
        return next((p for p in self.people if p.id == pid), None)

    def at(self, x, y):
        """The person under an analysis-pixel point: by instance mask, not by nearest box."""
        best, depth = None, 0.
        for p in self.people:
            x0, y0, x1, y1 = p.window
            if p.mask is not None and x0 <= x < x1 and y0 <= y < y1:
                value = float(p.mask[int(y) - y0, int(x) - x0])
                if value > max(depth, .5):
                    best, depth = p, value
        if best is None:
            for p in self.people:
                if p.face is not None and p.face.box[0] <= x <= p.face.box[2] and p.face.box[1] <= y <= p.face.box[3]:
                    return p
        return best


# Correction keys:  body/<0..132>   face/<0..477>   region/<name>   box
def body_key(index):
    return f'body/{int(index)}'


def face_key(index):
    return f'face/{int(index)}'
