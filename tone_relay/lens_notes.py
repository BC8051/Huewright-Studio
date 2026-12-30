"""What the window says about the lens correction of a photo (編輯 › 細節 › 鏡頭校正)."""


# The line under 鏡頭校正, by what is corrected and what the camera had switched off (v: vignetting, d: distortion).
LENS_DONE = {('vd', ''): '{lens}：已校正暗角與變形。', ('v', ''): '{lens}：已校正暗角。', ('d', ''): '{lens}：已校正變形。',
             ('', 'vd'): '{lens}：相機關閉了暗角與變形校正，要套用請選「全部套用（含相機關閉的）」。',
             ('', 'v'): '{lens}：相機關閉了暗角校正，要套用請選「全部套用（含相機關閉的）」。',
             ('', 'd'): '{lens}：相機關閉了變形校正，要套用請選「全部套用（含相機關閉的）」。',
             ('v', 'd'): '{lens}：已校正暗角。相機關閉了變形校正，要套用請選「全部套用（含相機關閉的）」。',
             ('d', 'v'): '{lens}：已校正變形。相機關閉了暗角校正，要套用請選「全部套用（含相機關閉的）」。'}
LENS_LEFT = {'vd': '{lens}：檔案有暗角與變形的資料，沒有套用。', 'v': '{lens}：檔案有暗角的資料，沒有套用。',
             'd': '{lens}：檔案有變形的資料，沒有套用。'}
# 3.2: the same of numbers that are not the file's.
LENS_THERE = {'vd': '{lens}：有暗角與變形的資料，沒有套用。', 'v': '{lens}：有暗角的資料，沒有套用。', 'd': '{lens}：有變形的資料，沒有套用。'}
# Numbers nobody has laid beside the camera's JPEG for this lens (`lens_checked`).
LENS_UNCHECKED = '{lens}：有這支鏡頭的資料，還沒有驗證過，沒有套用。可以自己打開：選「全部套用（含相機關閉的）」。'


# Numbers from elsewhere than the file (`lens_sources`).
LENS_GONE = '找不到這張照片用的鏡頭設定檔，沒有校正鏡頭。'
LENS_NOTHING = '這個設定檔沒有這張照片可以用的數值，沒有校正鏡頭。'


def source(info):
    """Where the numbers come from, for the line below, or '' for the file's own."""
    if info is None or info.profile in ('', 'file') or not info.numbers:
        return ''
    if info.profile.lstrip('~').startswith('lensfun:'):
        return 'Lensfun 資料庫（CC BY-SA 3.0）：{name}。'.format(name=info.title or info.profile.split('|')[-1])
    return '數值來自你的設定檔「{name}」。'.format(name=info.title) if info.title else '數值存在這張照片的編輯裡。'


def sentence(info, mode, kept):
    """What stands under 鏡頭校正 for a camera's RAW: the lens, and what is corrected with this mode. `info`: what
    the file says (`lens_makers.info`); `kept`: the photo was edited before the lens of its file was corrected."""
    has = '' if info is None else 'v' * bool(info.vignetting) + 'd' * bool(info.distortion)
    if info is not None and info.profile not in ('', 'file') and not has:
        return LENS_NOTHING if info.title else LENS_GONE
    if not has:
        return '這張照片沒有可以讀取的鏡頭資料。'
    if kept:
        return ('這張照片在 3.2 之前編輯過，維持原來的畫面，沒有校正鏡頭。' if info.maker in ('Canon', 'Olympus') else
                '這張照片在 3.1 之前編輯過，維持原來的畫面，沒有校正鏡頭。')
    if mode == 'embedded' and not info.chosen and all(part in info.unchecked for part, name in (('distortion', 'd'), ('vignetting', 'v')) if name in has):
        return LENS_UNCHECKED.format(lens=info.lens or '鏡頭')
    if not info.applied and mode != 'off' and info.profile not in ('', 'file') and not info.off:
        mode = 'off'                    # (an edited photo: there is something for its lens, and it keeps its picture)
    wanted = {'embedded': 'vd', 'always': 'vd', 'vignetting': 'v'}.get(mode, '')
    off = ''.join(part for part, name in (('v', 'vignetting'), ('d', 'distortion'))
                  if mode == 'embedded' and not info.chosen and part in has and name in info.off)
    done = ''.join(part for part in has if part in wanted and part not in off)
    left = LENS_LEFT if info.profile in ('', 'file') else LENS_THERE
    return (LENS_DONE[done, off] if done or off else left[has]).format(lens=info.lens or '鏡頭')
