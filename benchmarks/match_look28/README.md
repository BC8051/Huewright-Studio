# mb-match — how much of a reference's look does 追色 (AI colour match) carry over?

Owner of this folder: M3 (measurement and review). M1 / M2: run it on your worktree before you commit; do not edit
the files here (references and ideal results must stay the same for every branch). Ask in `QA_RESULTS/M3.md` instead.

```sh
. /home/claude/venv/bin/activate
cd /home/claude/mb-match
export HOME=/tmp/$USER-mbmatch QT_QPA_PLATFORM=offscreen
timeout 900 /home/claude/slot.sh -x python run.py /home/claude/qa-match-engine --quick  # 6 photos
timeout 2400 /home/claude/slot.sh -x python run.py /home/claude/qa-match-engine         # 16 photos (the numbers M3 reports)
python report.py results/baseline-e8dd25a.json results/qa-match-engine-<commit>.json    # before -> after
```

Other switches: `--photos barn,portrait2`, `--looks warm_teal,black_white`, `--modes scene,distribution`,
`--no-drift`, `--no-precise` (skips the same-photo checkbox route: half of the time), `--name NAME`,
`--render own` (the cube the program built is applied by the benchmark's own trilinear lookup instead of
`imaging.render_color`: numbers only, no window and no render; M3's baseline was made this way because the slots
were full for more than an hour). Results go to `results/NAME.json` (default name: worktree + commit, `-dirty` when
there are uncommitted changes). The baseline of commit e8dd25a is `results/baseline-e8dd25a.json`
(quick set: `results/baseline-e8dd25a-quick.json`).

## What is measured

A look with a KNOWN colour transform T (a 65³ table in `looks/`) is applied to make the reference. The ideal
result for the photo S is therefore known exactly: T(S). The program gets S and the reference, never T.

| case | reference | ideal result |
|---|---|---|
| `same`  | T(S): the same photo with the look (an earlier edit, a re-grade) | T(S) |
| `crop`  | T(another crop of S): 42 % of the frame, off centre, enlarged 1.25× | T(S) |
| `other` | T(R): a different scene R with the same look (the usual "make mine look like this one") | T(S) |

Looks: `film_portra400`, `film_velvia50`, `film_vision500t`, `film_trix400_bw` (the program's own film looks at
e8dd25a, 100 %), `warm_teal` (teal shadows, warm highlights), `faded_matte` (lifted blacks, lower white, −20 %
saturation), `high_contrast` (S curve), `desaturated` (40 % saturation), `strong_cast` (strong orange cast, same
luminance), `black_white`, and `identity` (no look: the program must not change the photo).

Photos (`photos/`, 16-bit PNG, long edge ≤ 768): six Kodak-type photos, two fixtures (COCO 872 JPEG, cat.hif),
three small public scenes (garden, flower stall, library), five portraits with a person matte (P3M).
`set.json` lists them and the fixed "other scene" of each. `build.py` made all of it once from e8dd25a; it is not
run again.

Every mode of `MATCH_MODES` (read from the worktree's `desktop.py`) is run through the program's own batch match
(`batch.process_batch` → `color.build_cube` → `imaging.render_color`), plus the "同場景精準追色" checkbox
(`precise`, cases same and crop). Strengths: `default` (the defaults of `EditSettings` in that worktree),
`full` (both sliders at their maximum read from `desktop.py`, skin protection 0), on portraits also
`full+skin100`. A new mode in `MATCH_MODES` is picked up by itself; new sliders or switches are not — tell M3.

## Columns

All colour differences are CIELAB / CIEDE2000 computed here (`common.py`), not with the program's code.

- **share %** = 100 · Σ(out−S)·(T(S)−S) / Σ|T(S)−S|², in CIELAB over the pixels of a region: the part of the
  known move that arrived. 0 = nothing, 100 = all, more than 100 = overshoot, negative = the wrong way.
  Regions are taken from the ORIGINAL: shadows L* < 33, midtones 33–66, highlights ≥ 66, neutrals C* < 8,
  saturated C* > 30 (also per hue: red, yellow, green, cyan, blue, magenta). A region where the look moves the
  photo by less than 1.5 ΔE00 is left out (nothing to arrive).
- **closed %** = 100 · (1 − mean ΔE00(out, ideal) / mean ΔE00(original, ideal)): how much of the visible distance
  to the ideal is gone. Unlike the share it punishes movement in a wrong direction; it can be negative (worse
  than not matching at all).
- **dE00->ideal** mean ΔE00 between result and ideal; in brackets the same number for the untouched photo.
- **<50%** part of the runs in which less than half of the look arrived.
- **[3] identity**: ΔE00 by which the program moved a photo whose reference has no look. `same` and `crop` must be
  about 0 (below 0.5); `other` is information: how far an unedited different photo pulls the picture.
- **[4] twice** (looks identity, warm_teal, faded_matte, film_portra400, black_white only): the first result is used as the original and matched to the same reference again. Drift = mean
  ΔE00 between second and first result. A converged match has drift near 0; a weak one keeps moving.
- **[5] skin**: skin-coloured pixels inside the person matte of the five portraits: how far the look should move
  skin, how far the program moved it, what is left to the ideal; last column: skin moved by an unedited
  different photo as reference (should be small).
- **[8] time**: wall time of one analysis on this machine (shared, 2 cores) — compare branches only run at a
  quiet moment.

## How to read it (M3's yardstick, see QA_RESULTS/M3.md)

- below 25 % of a look: most people see no change without flipping before/after;
- 25–50 %: visible in a side-by-side, "weak";
- 50–80 %: clearly visible, reads as the reference's look (Lightroom-class reference matching sits here or above);
- above 80 % with closed ≥ 60 %: a match.
- A higher share bought with a higher identity change, skin shift, drift or a negative "closed" is not an
  improvement. Do not tune constants on these 16 photos and 10 looks: M3 keeps a second, unpublished set of
  photos and looks and reruns the final branches on it.
