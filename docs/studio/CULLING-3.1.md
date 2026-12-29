# Culling, part A: look at the eyes (3.1)

Branch `feature/3.1-culling-a`, from `integration/3.1` @ `4653e9e`. Owner, 2026-12-29 09:23 (Tokyo): go on with it, two
agents. His photos are mostly cosplay portraits; he wants to see quickly whether the eyes are in focus. Part B (the program
judges the focus) is set aside by him (2026-12-28 11:37): **nothing in this part says whether a photo is sharp.**

## What it does

1. The grid can show, in place of the whole photos, the eye of each photo at 100 % of the camera's JPEG, side by side.
2. In the single view one key goes straight to the eye at 100 %; going to the next photo stays on the eye there.
3. Where no eye is found, the camera's focus point is shown, else the middle; the user can say where the eye is.

## Rules

- Nothing changes a photo, an edit or a rating. No mark, no sorting, no sharpness word.
- The window never waits: finding and cutting run on worker threads, what is on the screen first, and stop when it is not
  needed any more. The normal grid, the thumbnails and the opening of photos do not become slower.
- What the camera's JPEG shows is called so: on some cameras it is smaller than the RAW (Fujifilm X-T5: 4416 x 2944 of
  7728 x 5152), and a slight blur can be invisible in it.
- No new model. No claim beyond what was measured.

## Who writes what

| part | files | agent |
| --- | --- | --- |
| finding, cutting, keeping | `eyes.py` (interface below, fixed), new `eyes_camera.py`, `tests/test_eyes31.py` | engine |
| grid, single view, keys, texts | `desktop.py`, `photo_grid.py`, `shortcuts.py`, new `eye_view.py`, `ui_strings.json`, `tests/test_eye_view31.py` | window |

The interface is the text of `tone_relay/eyes.py` at the first commit of this branch.
