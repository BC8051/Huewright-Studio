"""3.3 (owner 2027-01-02): a mask keeps the number it was made with, as in Lightroom — 遮罩 1, 遮罩 2 …; a copy gets the
next free number; deleting one does not renumber the others.

Until now a mask without a name was 「遮罩 N」 by its place in the list. That stays the meaning of a mask that says nothing
else: `LightMask.number` is 0 for "my place", and only a mask whose number is NOT its place carries it (and only then is
it written into a record, as every field of 3.3 is left out at its default). So

  * a record of 3.2.0 or earlier shows its masks numbered by place, as before;
  * a photo whose masks were made one after the other and none but the last deleted has nothing new in its record: the
    same bytes as without this;
  * `number` appears in the record of a mask once a mask above it was deleted, or when it is a copy that stands above
    others (複製 puts the copy under its original), and for the masks that such a copy pushed down.

3.2.0 reads such a record (it ignores the field) and numbers by place.

`settled` is applied to every change of the photo that is open (`desktop._change_photo`), so no place that makes or
removes a mask has to think of it."""
from dataclasses import replace


def number_of(mask, row):
    """The number mask `row` (from 0) is shown with."""
    return getattr(mask, 'number', 0) or row + 1


def numbered(masks, numbers):
    """`masks` with these numbers, each left out (0) where it is the mask's place."""
    return tuple(mask if mask.number == (0 if number == row + 1 else number) else
                 replace(mask, number=0 if number == row + 1 else number)
                 for row, (mask, number) in enumerate(zip(masks, numbers)))


def settled(masks, before):
    """`masks`, the masks of a photo after a change, with the numbers they are to have: `before` were its masks. A mask
    that stayed (also one that was edited) keeps its number wherever it stands now; a new one gets the next free number."""
    masks, before = tuple(masks), tuple(before)
    had = [number_of(mask, row) for row, mask in enumerate(before)]
    if not masks or (len(masks) == len(before) and all(mask.number == old.number for mask, old in zip(masks, before))):
        return masks                    # (an adjustment, a component, a name: the most frequent change by far)
    head = 0
    while head < min(len(masks), len(before)) and _same(masks[head], before[head]):
        head += 1
    tail = 0
    while tail < min(len(masks), len(before)) - head and _same(masks[-1 - tail], before[-1 - tail]):
        tail += 1
    middle = len(masks) - head - tail                       # the masks that are new or were changed
    was = had[head:len(before) - tail]                      # the numbers of those they take the place of
    numbers = had[:head] + was[:middle]
    kept = numbers + (had[len(before) - tail:] if tail else [])
    free = max(kept, default=0)
    for _ in range(middle - len(was)):
        free += 1
        numbers.append(free)
    numbers += had[len(before) - tail:] if tail else []
    return numbered(masks, numbers)


def _same(mask, other):
    return mask is other or replace(mask, number=0) == replace(other, number=0)
