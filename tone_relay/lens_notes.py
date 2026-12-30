"""What the window says about the lens correction of a photo (編輯 › 細節 › 鏡頭校正)."""


# The line under 鏡頭校正, by what is corrected and what the camera had switched off (v: vignetting, d: distortion).
LENS_DONE = {('vd', ''): '{lens}：已校正暗角與變形。', ('v', ''): '{lens}：已校正暗角。', ('d', ''): '{lens}：已校正變形。',
             ('', 'vd'): '{lens}：相機關閉了暗角與變形校正，要套用請選「內嵌資料（含相機關閉的）」。',
             ('', 'v'): '{lens}：相機關閉了暗角校正，要套用請選「內嵌資料（含相機關閉的）」。',
             ('', 'd'): '{lens}：相機關閉了變形校正，要套用請選「內嵌資料（含相機關閉的）」。',
             ('v', 'd'): '{lens}：已校正暗角。相機關閉了變形校正，要套用請選「內嵌資料（含相機關閉的）」。',
             ('d', 'v'): '{lens}：已校正變形。相機關閉了暗角校正，要套用請選「內嵌資料（含相機關閉的）」。'}
LENS_LEFT = {'vd': '{lens}：檔案有暗角與變形的資料，沒有套用。', 'v': '{lens}：檔案有暗角的資料，沒有套用。',
             'd': '{lens}：檔案有變形的資料，沒有套用。'}
# 3.2: numbers nobody has laid beside the camera's JPEG for this lens (`lens_checked`).
LENS_UNCHECKED = '{lens}：有這支鏡頭的資料，還沒有驗證過，沒有套用。可以自己打開：選「內嵌資料（含相機關閉的）」。'


def sentence(info, mode, kept):
    """What stands under 鏡頭校正 for a camera's RAW: the lens, and what is corrected with this mode. `info`: what
    the file says (`lens_makers.info`); `kept`: the photo was edited before the lens of its file was corrected."""
    has = '' if info is None else 'v' * bool(info.vignetting) + 'd' * bool(info.distortion)
    if not has:
        return '這張照片沒有可以讀取的鏡頭資料。'
    if kept:
        return ('這張照片在 3.2 之前編輯過，維持原來的畫面，沒有校正鏡頭。' if info.maker in ('Canon', 'Olympus') else
                '這張照片在 3.1 之前編輯過，維持原來的畫面，沒有校正鏡頭。')
    wanted = {'embedded': 'vd', 'always': 'vd', 'vignetting': 'v'}.get(mode, '')
    if mode == 'embedded' and all(part in info.unchecked for part, name in (('distortion', 'd'), ('vignetting', 'v')) if name in has):
        return LENS_UNCHECKED.format(lens=info.lens or '鏡頭')
    off = ''.join(part for part, name in (('v', 'vignetting'), ('d', 'distortion'))
                  if mode == 'embedded' and part in has and name in info.off)
    done = ''.join(part for part in has if part in wanted and part not in off)
    text = LENS_DONE[done, off] if done or off else LENS_LEFT[has]
    return text.format(lens=info.lens or '鏡頭')
