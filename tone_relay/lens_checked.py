"""Which lens corrections were laid beside the camera's own JPEG and fit (3.2).

A correction moves the picture, so one that does not fit is worse than none. Those of 3.1 (Fujifilm, Sony, Nikon Z, Panasonic) were
checked maker by maker, on dozens of files (docs/studio/LENS-CORRECTION-3.1.md). Of the sources that came later there are few
files with a JPEG to compare: each line of `CHECKED` is one camera and one lens that passed, and only these are corrected without
being asked. For every other one the window says that there are numbers and that nobody has checked them, and the photographer
switches them on.

**Adding a line**: `python benchmarks/lens32/against_jpeg.py <RAW files>` measures and prints the line for those that pass. A line
changes the photos nobody has edited, and must not move the edited ones: `since` is the number `frame` of the records of the
version that has the line first (`frame_change.VERSION`, one higher than in the version before it), and a photo keeps what it knew
when it was edited (`RawOptions.lens_known`). `tests/test_lens_checked32.py` holds the two together."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Checked:
    """`source`: 'file:Olympus' and the like, or 'lensfun'; `camera`, `lens`: as the file names them; `parts`: of 'distortion' and
    'vignetting' those that fit; `since`: see above; `evidence`: what was measured."""
    source: str
    camera: str
    lens: str
    parts: tuple
    since: int
    evidence: str = ''


CHECKED = (
    Checked('file:Olympus', 'OM-3', 'OLYMPUS M.17mm F1.2', ('distortion',), 3,
            '13.96 -> 0.12 px of a frame 1200 wide, scale -0.01 % (OM-3.ORF, raw.pixls.us, CC0)'),
)
NOW = max(entry.since for entry in CHECKED)


def _plain(name):
    return ' '.join((name or '').upper().split())


def parts(source, camera, lens, known=NOW):
    """The corrections of this source that are known to fit this camera and lens, for a photo edited when `known` was `NOW`."""
    return tuple(part for part in ('distortion', 'vignetting')
                 if any(part in entry.parts and entry.since <= known and entry.source == source
                        and _plain(entry.camera) == _plain(camera) and _plain(entry.lens) == _plain(lens) for entry in CHECKED))
