# Rules for photos that are opened for the first time (開檔自動套用規則, 3.2)

Owner's list 3.2, item 4-9. Branch `wip/3.2-catalog`. Not released.

## What the user gets

- 照片 › 開檔自動套用規則… (also in the search for tools): a list of rules, each with a tick, an order, and what it is for: files (RAW, others, all), camera, lens, ISO from
  and to, focal length from and to. And what it sets: a preset with its strength, AI 降噪, AI RAW 降噪, 亮度雜訊減少, 顏色雜訊減少, 鏡頭校正. 「ISO 3200 以上：AI 降噪 40」 is what a new rule
  begins with. Under the form stands how many photos of the open list the rule fits, and how many of those would get it.
- **There is no rule by default.** Without one nothing is asked, read or kept.
- The rules go from top to bottom. Two rules can fit a photo and set different things. Where they set the same, the lower one counts: general rules first, special ones under them.
- A photo gets them once, when it is first opened. It does not count as edited then: no badge, 未編輯 in the filter, nothing written to its `.xmp`. The line at the bottom says which rule it was.
- A rule that is changed, switched off or deleted later changes no photo that was opened before. A tick in the box asks the opened and unedited photos of the list anew.

## Decided

**Opened** means that the settings of the photo are needed for the first time: it is shown in the single view (or read ahead there, as the next one is), shown side by side, exported alone or in a
batch, matched in a batch, pasted onto, copied from. Being listed in a folder is not opening: a folder of 2,500 photos gives no work, and a rule that is made while a folder is open is for its photos.

**Where it is asked.** `beside._settings_brought` is the one function that gives a photo without settings of its own any: those its file brings along. The preview, the full size, the
comparison, the paste and the batch all come through it. When the file brings nothing it asks `_opened_with`. No line in `batch.py`, `exports.py` or any other room's file was needed.

**What a photo got is kept**, as a table of its own (`opened_photos`), also when it is nothing. It is the settings themselves, not the names of rules: tomorrow, after the rule is gone, after the
preset's file is gone, on an export without opening, the photo looks the same. The settings are stored once for all photos that have the same (`opened_states`): 254 bytes a photo.

**Which photos.** None with a record of edits in the catalog, also one that says "plain" (還原原始設定) or belongs to an earlier state of the file. None that bring settings: an `.xmp` of Huewright or
Adobe beside it, XMP inside a DNG, TIFF or JPEG. For a camera RAW `HasSettings="True"` in Adobe's file is enough, though this program may not be able to show those settings. No virtual copy: it begins
with what its photo looks like. *A rating, a flag or a label keeps no rule away*, in the catalog or in an `.xmp`: photos are culled before they are edited, and this program writes the stars
into an `.xmp` itself.

**The first edit** stores all of it, what the rules gave and what the user did, in the catalog and in the `.xmp`: 3.1.0, another computer and Lightroom see the same then. Undo goes back to what the
rules gave, and the photo is "not edited" again.

**還原原始設定** goes back to nothing, not to the rules: the words promise that, and for a DNG that brought settings it is the same. The photo stays plain; no rule is asked again.

**Photos that were looked at before there was a rule** and were never edited get it when they are shown next. Nothing says of them that they were opened (without a rule nothing is kept), and tomorrow they
would get it anyway: so they do at once, the photo on screen too, and one sees what the rule does.

**Few effects.** Those that depend on the camera, the lens and the ISO, and that fit any picture. Exposure, white balance or a crop are of the single photo; everything else can be in a preset. A preset is
applied as the fixed look the panel applies (`Film.for_preset`), with its strength.

**AI RAW 降噪** can be chosen when its model is there. A photo that asks for it without the model cannot be exported (as when it is set by hand), and a rule would do that to a folder.

## In the grid

A photo that was never opened shows the camera's picture there, as every photo always did. One that was opened shows what the rules gave it: its thumbnail is drawn in the background like that of an edited
photo (`Edit.drawn`), without the two AI noise reductions, which a picture of 168 pixels cannot show. Listing a folder starts no noise reduction.

## Renamed photos, other versions

`opened_photos` follows its photo like snapshots and albums (`followers.py`), without a question. A photo that was opened at its new name before the program knew it again is put back to what it got first.
A file another program has written into is the same photo when it was taken at the same moment; else it is asked about anew.

**3.1.0 and 3.0.1 know nothing of the rules**: they show such a photo plain, until it is edited here. They leave the tables alone. Said in the box.

## Tested, measured

- `tests/test_open_rules32.py` (38 tests). A batch export of photos on screen and never opened is compared pixel by pixel with the same settings made by hand. The same with a camera RAW (X-T5) at full size: RAW
  settings, lens correction and preset, exported from the screen, never opened, and set by hand gave one SHA-256.
- 30 protections were taken out one at a time in a copy of the tree. Eleven went unnoticed the first time: the tests were completed for six of them, two were code that was not needed and is gone, and three change nothing one can
  see (a file asked once more, a check that stands in two places).
- Exports without rules are those of 3.1.0, bit for bit (three edited photos, one of them a RAF, as TIFF and JPEG).
- 2,500 photos, two processors (`python benchmarks/catalog32/measure_rules.py`):

| | no rule | two rules |
| --- | --- | --- |
| folder opens, first time | 0.43 s | 0.58 s |
| folder opens, all photos opened before | | 0.53 s |
| a batch asks for the settings of a photo that was never opened | 0.10 ms | 0.28 ms |

- 3.1.0 and 3.0.1 on a catalog with a rule and photos it was applied to: `benchmarks/catalog32/earlier_versions.py`.

## Limits

- The batch asks for the settings on the interface thread, as it always did: 2,500 photos that were never opened hold the window for 0.7 s with rules, 0.25 s without.
- An Adobe program's settings inside a DNG, TIFF or JPEG that this program cannot show at all (a crop alone) do not keep a rule away.
- Not run with the AI RAW model (it is not on this machine): the rule sets the same field as the slider, which is tested.
- Another computer sees nothing of the rules until the photo is edited.
- Not run on Windows or macOS by hand; the hosted run comes with the batch.

Rollback: revert the commit. The tables stay in the catalog, photos that were opened under a rule and never edited are plain again.
