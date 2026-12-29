"""What a fitted reference match does to the photo it was fitted for, said in a sentence (2.8, 2026-12-25).

Owner: "the effect of 追色 seems not very noticeable". The window said 已套用參考色調 whatever the match did: the
cross-scene mode (the default) is conservative on purpose and often moves a photo by less than the eye can see, the
strength sliders start below 100 %, and the soft style suggestion takes a quarter more away. Nothing told the user
which of these held the match back or which control makes it stronger.

`effect` measures the match layer alone on the photo's own pixels: the mean OKLab distance x100 between the pixels
and the same pixels after the match at the given strengths. About 2 is where a change of the whole picture becomes
easy to see; 1 is hard to see without the split view. `note` turns the number and the state into the text under
the 分析並追色 button. Nothing here changes a pixel.
"""
import numpy as np

from .color import as_float, build_cube, apply_cube, rgb_to_lab

SAMPLES = 6000
HARDLY, SLIGHT = 1., 2.5        # below: 幾乎看不出變化; below: 變化輕微; from there on the match is plainly visible
GAIN = 1.15                     # full strength is offered as the remedy when it gives at least this much more

APPLIED = '已套用參考色調（變化量 {now}）。可拖曳分割線比較。'
# with the soft suggestion the protected regions take more away than the global strength: an upper bound
APPLIED_SOFT = '已套用參考色調（「柔和風格建議」開啟中，變化量約 {now} 以下）。關閉「柔和風格建議」可加強。'
LEVELS = '幾乎看不出變化', '變化輕微'
HEAD = '已套用參考色調，但{level}（變化量 {now}，約 2 以上才容易看出）。'
ADVICE = {
    'scene': '「跨場景」只做保守的白平衡與色調微調；要更像參考照，請改選「整體色盤」再按「分析並追色」。',
    # ... with what the other mode gives for this photo and this reference (fitted beside the match)
    'scene_more': '「跨場景」只做保守的白平衡與色調微調；改選「整體色盤」再按「分析並追色」，這張照片約可到 {other}。',
    'group': '多張參考照只用「跨場景」的保守調整；要更強的效果，請只選一張參考照並改用「整體色盤」。',
    'guard': '「柔和風格建議」開啟中，會減弱追色；關閉它或調高「全局追色強度」可加強。',
    'strength': '把「亮度匹配」和「色彩匹配」調到 100%、「保護膚色」調低，可加強到約 {full}。',
    'close': '參考照與這張照片的色調原本就接近，或兩張照片的內容差太多而對應不到。',
    # cross-scene, and the two photos share few neutral colours (SceneStyle.confidence below .22)
    'scene_low': '兩張照片共通的中性色很少，「跨場景」已再降低色偏和亮度轉移；要更像參考照，請改選「整體色盤」再按「分析並追色」。',
}
WEAK = {cause: HEAD + advice for cause, advice in ADVICE.items()}
OFF = '「亮度匹配」和「色彩匹配」都是 0%，追色目前沒有作用。調高這兩個滑桿才看得到效果。'


def _sample(image):
    stride = max(1, int(np.ceil(np.sqrt(image.shape[0] * image.shape[1] / SAMPLES))))
    return np.ascontiguousarray(image[::stride, ::stride, :3])


def effect(match, image, tone, chroma, protect):
    """Mean OKLab distance x100 the match layer moves this photo's pixels at these strengths (0 for no match)."""
    if match is None or image is None or not (tone or chroma):
        return 0.
    pixels = _sample(np.asarray(image))
    moved = apply_cube(pixels, build_cube(match, tone, chroma, protect, size=17))
    before = rgb_to_lab(as_float(pixels).reshape(-1, 3))
    after = rgb_to_lab(np.clip(as_float(np.asarray(moved)), 0, 1).reshape(-1, 3))
    return float(np.linalg.norm(after - before, axis=1).mean() * 100)


def alternative(source, reference):
    """The 整體色盤 fit of the same photo and reference, made beside a cross-scene fit so that `note` can say what
    the other mode would give; None when it cannot be fitted. For a worker thread (about 0.1 s)."""
    from .color import fit_match
    try:
        return fit_match(source, reference, 'distribution')
    except Exception:
        return None


def note(match, image, tone, chroma, protect, *, mode='scene', group=False, guard=None, other=None):
    """The sentence for a photo that carries `match` (not a LUT, not a same-scene record), in Traditional Chinese.

    `mode` is the mode the match was fitted in, `group` whether several references were combined, `guard` the
    photo's ContentGuard or None. The soft suggestion mixes the match toward no match by its global strength.
    `other` is `alternative()` of a cross-scene match, when there is one."""
    if not (tone or chroma):
        return OFF
    share = guard.strength if guard is not None else 1.
    now = effect(match, image, tone, chroma, protect) * share
    if now >= SLIGHT:
        return (APPLIED if guard is None else APPLIED_SOFT).format(now=f'{now:.1f}')
    level = LEVELS[0] if now < HARDLY else LEVELS[1]
    full = effect(match, image, 1., 1., 0.) * share
    more = effect(other, image, tone, chroma, protect) * share if other is not None and mode == 'scene' else None
    if group:
        cause = 'group'
    elif more is not None:
        # the other mode was tried: say what it gives, or that it gives no more either (a reference like the photo)
        cause = 'scene_more' if more >= max(now * GAIN, now + .2) else 'close'
    elif mode == 'scene':
        cause = 'scene'
    elif full >= max(now * GAIN, now + .2) and (share >= 1 or full * share > now):
        cause = 'strength'          # the sliders hold back more than the soft suggestion does
    elif guard is not None and share < 1:
        cause = 'guard'
    else:
        cause = 'close'
    if cause == 'scene' and match.scene is not None and match.scene.confidence < .22:
        cause = 'scene_low'
    return WEAK[cause].format(level=level, now=f'{now:.1f}', full=f'{full:.1f}',
                              other=f'{more:.1f}' if more is not None else '')


# 3.3: the match on parts of the person only (match_region.py).
PARTS = {
    'plain': '已套用到{parts}（變化量 {now}）。可拖曳分割線比較。',
    'slight': '已套用到{parts}，但變化很小（變化量 {now}）。可調高「亮度匹配」和「色彩匹配」。',
    'borrowed': '已套用到{parts}（變化量 {now}）。參考照沒有{borrowed}，改用整張參考照的色調。',
    'absent': '已套用到{parts}（變化量 {now}）。這張照片沒有找到{absent}，那部分沒有改動。',
    'both': '已套用到{parts}（變化量 {now}）。參考照沒有{borrowed}，改用整張參考照的色調；這張照片沒有找到{absent}，沒有改動。',
    'whole': '已套用到{parts}（變化量 {now}），用的是整張照片的追色。載入參考照再按「分析並追色」，可改用同一部位的顏色。',
    'none': '這張照片沒有找到{absent}，照片沒有改動。',
}
PARTS_WAIT = '正在分析人物部位…'


def part_note(match, regions, found, tone, chroma, protect, *, guard=None):
    """The sentence for a photo whose match is on `regions` only. `found`: the parts of the photo (match_region.Parts),
    None while they are not known. The amount is that of the parts' own pixels."""
    from .match_region import listed, match_of
    if not (tone or chroma):
        return OFF
    if found is None:
        return PARTS_WAIT
    here = [part for part in regions if part in found.outlines]
    absent = listed(part for part in regions if part not in here)
    if not here:
        return PARTS['none'].format(absent=absent)
    moved = area = 0.
    for part in here:
        own = found.share(part) > .5
        pixels = found.picture[own][:, None]
        moved += effect(match_of(match, part), pixels, tone, chroma, protect if part == 'skin' else 0.) * len(pixels)
        area += len(pixels)
    now = moved / max(area, 1.) * (guard.strength if guard is not None else 1.)
    borrowed = listed(fit.part for fit in match.parts or () if not fit.shown and fit.part in here)
    kind = ('both' if borrowed and absent else 'borrowed' if borrowed else 'absent' if absent else
            'whole' if match.parts is None and match.lut is None else 'slight' if now < SLIGHT else 'plain')
    return PARTS[kind].format(parts=listed(here), now=f'{now:.1f}', borrowed=borrowed, absent=absent)
