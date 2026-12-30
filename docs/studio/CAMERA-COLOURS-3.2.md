# Colours for new cameras from a downloaded data file (3.2)

A camera newer than the program gets the mean colours of its maker, or another camera's, until the next release (`cameras.py`,
NEW-CAMERAS-3.0.1.md). This is the reading end for a small file that brings its own colours earlier. **No such file has been published**;
that waits for the owner. Until then the update center says that the built-in colours are in use, and nothing else happens.

## What happens

- The update center reads the public list of releases as before (every 12 hours, or when asked). A release `camera-colours-<version>` in it
  that has `camera-colours.json` is shown as 「有新的相機色彩」 with its size. That is no further request.
- **Nothing is downloaded or used unasked**, and nothing is ever sent. The photographer presses 下載並使用. The file has to be as long as the list
  says and have the SHA-256 that GitHub publishes for it, is read whole and checked, and only then kept.
- 「使用下載的相機色彩」 switches it off and on. 「退回上一份」 goes back to the file before it, and from the first one to the built-in colours.
- It is kept in `camera-colours/` in the program's data folder: `current.json`, `former.json`, and `state.json` with their SHA-256. A file
  that is not what was installed is not used.
- Offline mode switches all of it off but what is there already.

## What a file can do

Numbers only: a colour matrix (nine integers, XYZ to camera), and a black level for a camera whose own LibRaw reads wrongly (used only
under the conditions of `cameras._black`). At most 256 KB and 500 cameras. Left out, camera by camera:

- `known`: LibRaw knows the camera, or the maker is not one of the program's;
- `verified`: the program's own colours for it were tried on its files;
- `far`: further from the colours it has now than `FURTHEST` (.4, the largest entry of one to the other, less 1). The 26 matrices of
  cameras.json are at most .32 from their maker's mean and from the mean of all; no matrix at all is above .5;
- `unusable`: a matrix that cannot be one.

So one entry changes one camera, and none that was right before.

## Edited photos

**An edited photo keeps its colours, to the pixel**: with a file that comes later, one that is switched off, taken back or not there on
another computer. `RawOptions.camera_colours` has the numbers the photo was developed with (the matrix, the black level, the file's
version). A photo without them that was edited has the program's own colours. An unedited one gets what is in use. They are no setting: they do
not count as an edit and are not pasted. 3.1.0 reads such a record, says that a newer version made it (`features: {camera_colours: 1}`)
and develops it with the colours it has. All other records are what they were.

Native F has a LibRaw of its own and gives way to FP32 for such a camera, as it does for those of cameras.json.

## Publishing one (the owner's decision)

1. `python scripts/make_camera_colours.py entries.json --version 2027.01.15` writes `camera-colours.json`. It refuses a camera this version
   would leave out, and uploads nothing.
2. A release with the tag `camera-colours-2027.01.15` and that one file. It has to be marked as a pre-release and not as the latest, so
   that the page of the latest release stays the program's. 3.1 and earlier pass over it: their tags begin with `v`.
3. A later file replaces the earlier one whole: it has to have the earlier one's cameras too.

Not done: the fingerprint of the first layer (the most alike known camera by the white balance presets in the file). It needs the presets of the known
cameras as a table, which is not in this repository.

Tests: `tests/test_camera_updates32.py`, with a server on this computer that hands the file on as GitHub does. GitHub itself was not tried,
because there is no such release.
