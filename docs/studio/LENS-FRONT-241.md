# Lens Blur · objects in front of the subject, railings (2026-12-20, unattended)

Items 3 and 4 of the owner's follow-up list. Owner notes:
- DSCF0425: 「前景跟角色被當作同一面」 (the owner separated them by hand).
- DSCF0047: 「欄杆看起來景深有問題」.
- DSCF0349: the transition looked noisy; at 100 % this is a sharp, high-ISO railing in front of the subject, see LENS-GRAIN-241.md.
- DSC08767: the current default ate the railing detail.

## Measurement (candidate 2 selection, analysis resolution, already-seen photos)

| photo | mask regions ≥ .05 % of frame (area %, median depth − focal plane) | mask pixels nearer than plane + .10 |
|---|---|---|
| DSCF0425 | one region (19.1 %, −.017) | 21.6 % of the mask |
| DSCF0349 | 22.4 % (+.094), 0.99 % (+.213), 0.62 % (+.191), 0.16 % (+.091) | 52.1 % |
| DSCF0047 | one region (14.1 %, +.031) | 31.2 % |
| DSC08767 | 12.2 % (+.028), 2.1 % (+.100) | 13.2 % |
| DSCF0393 | one region (12.2 %, +.111) | 52.7 % |

## Finding

- Props and railings in front of the subject are, in almost every case, **joined to the subject** in the BiRefNet mask; they are not separate regions.
- A large part of real bodies is also clearly nearer than the face: 0393's legs and shoes are about half the mask.
- So neither rule can separate a railing or prop from the person:
  - dropping separate nearer regions (it misses almost everything);
  - dropping mask pixels nearer than the face (it would blur legs and shoes, the "shoes blurred" complaint of blind test 2).
- **No automatic change is made.**

## What exists, and what is proposed

- Existing tools already handle it by hand: 「點選或框選」 focus, and 「清晰／模糊」 brushes with 「自動遮罩」.
- Proposal for a later round, with the owner: a "click an object" selector.
  - One click selects the whole railing or prop, then 「模糊／清晰」 is applied to it.
  - It needs a promptable segmentation model. Its licence, size and speed on M4 / RTX 3080 must be checked, and the owner must judge the result. That is not possible unattended.
