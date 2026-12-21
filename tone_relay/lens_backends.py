"""What each Lens Blur stage actually ran on, for the panel's 「後端狀態」 (2.4.1).

No Qt here, so it is testable. `rows(maps)` returns (stage, backend, note) tuples; `text()` and
`tooltip()` format them. Every entry reports what ran, not what was requested: a GPU request that
fell back says so together with the reason.
"""
from . import compute, lens_gpu, lens_native


def _bokeh():
    gpu = lens_gpu.status()
    native = lens_native.status()
    features = native['features'] or ()
    simd = 'AVX2' if 'built-AVX2' in features else 'NEON' if 'NEON' in features else 'SSE2'
    cpu = f"原生 CPU · {simd} · {native['threads']} 執行緒" if native['active'] else 'CPU · OpenCV'
    if not gpu['enabled']:
        return cpu, ''
    if gpu['active']:
        label = f"GPU · {gpu['backend']} · {gpu['adapter']}"
        if gpu['adapter_type'] in ('CPU', 'Unknown'):
            label += '（軟體轉譯，僅供測試）'
        note = '小核心與小區塊仍用 CPU' + (f"；上次回退：{gpu['last_fallback']}" if gpu['last_fallback'] else '')
        return label, note
    reason = gpu['error'] or gpu['last_fallback'] or '尚未啟動（第一次渲染時偵測）'
    return cpu, f'GPU 未使用 · {reason}'


def _model(label, stage):
    if not label:
        return None
    failed = compute.fallbacks().get(stage)
    if failed and label == compute.LABELS[compute.CPU]:
        return label, f'{failed[0]} 失敗，回退 CPU · {failed[1]}'
    return label, ''


def rows(maps=None):
    out = []
    if maps is not None:
        backends = tuple(maps.backends) + (None,) * 3
        for name, label, stage in (('深度', backends[0], 'depth'), ('主體', backends[1], 'subject'),
                                   ('透明度', backends[2], 'alpha')):
            entry = _model(label, stage)
            if entry:
                out.append((name, *entry))
    out.append(('光圈卷積', *_bokeh()))
    from . import lens_blur
    from .memory_budget import recent_bytes
    last = lens_blur.LAST_TILES
    free = recent_bytes()        # status text on the interface thread: never start a process here
    memory = f'可用記憶體 {free / 2**30:.1f} GB' if free else '可用記憶體未知'
    if not lens_blur.PARALLEL_TILES[0]:
        out.append(('分塊處理', '一次一塊', '平行處理已關閉（選單「運算」）'))
    elif last:
        note = memory + (f"；{last['retried']} 塊記憶體不足，已單獨重算" if last.get('retried') else '')
        out.append(('分塊處理', f"上次 {last['workers']} 塊同時（共 {last['tiles']} 塊）", note))
    else:
        out.append(('分塊處理', '依可用記憶體自動調整', memory))
    native = lens_native.status()
    out.append(('分層合成', '原生 CPU' if native['active'] else 'CPU · NumPy',
                '' if native['active'] else (native['error'] or '原生核心已關閉')))
    try:
        from .color_gpu import accelerator
        out.append(('調色', f'拖曳 CPU · 靜止／匯出 {accelerator.label()}', accelerator.detail[:200]))
    except Exception:          # noqa: BLE001 - status line only
        pass
    return out


def text(maps=None):
    return '\n'.join(f'{name}：{backend}' for name, backend, _ in rows(maps))


def tooltip(maps=None):
    return '\n'.join(f'{name}：{backend}' + (f'\n    {note}' if note else '') for name, backend, note in rows(maps))
