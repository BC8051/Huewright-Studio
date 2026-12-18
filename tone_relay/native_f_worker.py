"""One Native F render per isolated interpreter with a verified stack.

Never import the editor / Qt / rawpy / cv2 here. The arm64 decoder's entry
frame alone is ~751 KiB. A normal macOS Qt worker may only have 512 KiB.
Protocol: bounded JSON records, followed by raw, tightly packed RGB16 and flags.
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import struct
import sys


def send(**fields):
    packet = json.dumps(fields, separators=(',', ':'), allow_nan=False).encode('ascii')
    if not 0 < len(packet) <= 4096:
        raise ValueError('bad response size')
    sys.stdout.buffer.write(struct.pack('!4sI', b'TRF2', len(packet)) + packet)
    sys.stdout.buffer.flush()


def stack_size():
    if sys.platform == 'darwin':
        import ctypes as ct
        libc = ct.CDLL(None)
        libc.pthread_self.restype = ct.c_void_p
        libc.pthread_get_stacksize_np.argtypes = [ct.c_void_p]
        libc.pthread_get_stacksize_np.restype = ct.c_size_t
        if libc.pthread_main_np() != 1:
            raise RuntimeError('expected Darwin main thread')
        return libc.pthread_get_stacksize_np(libc.pthread_self())
    if sys.platform == 'win32':
        # A Windows Python executable may reserve less than 2 MiB. The
        # decoder state is heap-owned, and we still require a bounded stack.
        import ctypes as ct
        from ctypes import wintypes as wt

        class MemoryInfo(ct.Structure):
            _fields_ = [('BaseAddress', ct.c_void_p), ('AllocationBase', ct.c_void_p),
                        ('AllocationProtect', wt.DWORD), ('PartitionId', wt.WORD),
                        ('RegionSize', ct.c_size_t), ('State', wt.DWORD),
                        ('Protect', wt.DWORD), ('Type', wt.DWORD)]

        kernel = ct.WinDLL('kernel32', use_last_error=True)
        limits = kernel.GetCurrentThreadStackLimits
        limits.argtypes = [ct.POINTER(ct.c_size_t), ct.POINTER(ct.c_size_t)]
        limits.restype = None
        query = kernel.VirtualQuery
        query.argtypes = [ct.c_void_p, ct.POINTER(MemoryInfo), ct.c_size_t]
        query.restype = ct.c_size_t
        low, high = ct.c_size_t(), ct.c_size_t()
        limits(ct.byref(low), ct.byref(high))
        # StackLimit may describe only committed pages. Check the reserved
        # allocation backing the current thread, including its guard pages.
        info = MemoryInfo()
        if (not low.value < high.value
                or query(high.value - 1, ct.byref(info), ct.sizeof(info)) != ct.sizeof(info)
                or not info.AllocationBase or info.AllocationBase > low.value):
            raise RuntimeError('cannot confirm Windows thread stack')
        return high.value - info.AllocationBase
    import resource
    return resource.getrlimit(resource.RLIMIT_STACK)[0]


def main():
    stack = stack_size()
    send(phase='boot', stack=stack)
    if stack != -1 and stack < 2 * 1024 * 1024:
        raise RuntimeError('unsafe decoder stack')
    import numpy as np
    request = json.loads(sys.stdin.buffer.read(65537))
    spec = importlib.util.spec_from_file_location('_tonerelay_raw', sys.argv[1])
    native = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(native)
    if not native.studio_highlight_available() or not hasattr(native, 'CancelToken'):
        raise RuntimeError('incomplete F binding')
    if any(name in sys.modules for name in ('cv2', 'rawpy', 'PySide6')):
        raise RuntimeError('unexpected editor dependency in native worker')
    native.set_studio_filter_threads(1)
    send(phase='decode')
    session = native.RawSession(Path(request['path']))
    meta = session.metadata()
    if (meta['cfa'] != request['cfa'] or list(meta['active_size']) != request['active']
            or meta['flip'] != request['orientation']):
        raise ValueError('incompatible sensor geometry')
    send(phase='develop')
    scene = session.develop(method=request['method'], recovery=request['recovery'],
                            wb=request['wb'], threads=4)
    del session
    if (scene.width, scene.height) != tuple(meta['size']):
        raise ValueError('orientation mismatch')
    side = request['side']
    send(phase='render')
    rgb = scene.render(ev=None, shadows=request['shadows'], preview_side=side)
    flags = None
    observed = None
    if side:
        send(phase='diagnostics')
        diag = scene.diagnostics(preview_side=768)
        flags = diag['flags']
        observed = int(diag['counts']['observed'])
    del scene
    if rgb.dtype != np.dtype('<u2') or not rgb.flags.c_contiguous:
        raise ValueError('invalid F RGB layout')
    if flags is not None and (flags.dtype != np.uint8 or not flags.flags.c_contiguous):
        raise ValueError('invalid F flags')
    send(phase='pixels', shape=rgb.shape, flags=flags.shape if flags is not None else None,
         observed=observed, black=meta['black'], white=meta['white'])
    # BufferedWriter handles short writes. No .tobytes(), temporary image, or converter.
    sys.stdout.buffer.write(memoryview(rgb).cast('B'))
    if flags is not None:
        sys.stdout.buffer.write(memoryview(flags).cast('B'))
    sys.stdout.buffer.flush()


if __name__ == '__main__':
    try:
        if sys.platform == 'win32':
            import threading
            from concurrent.futures import ThreadPoolExecutor
            threading.stack_size(8 * 1024 * 1024)
            # Only the portable VC++ DLLs are needed; do not import Qt.
            from contextlib import ExitStack
            with ExitStack() as dirs:
                adjacent = Path(sys.argv[1]).resolve().parent
                crt = Path(sys.executable).resolve().parent / 'Lib/site-packages/PySide6'
                dirs.enter_context(os.add_dll_directory(str(adjacent)))
                if crt.is_dir():
                    dirs.enter_context(os.add_dll_directory(str(crt)))
                with ThreadPoolExecutor(max_workers=1) as worker:
                    worker.submit(main).result()
        else:
            main()
    except BrokenPipeError:
        sys.exit(2)
    except Exception as error:
        # The file path and user data must not leak through an exception message.
        print('native F worker:', type(error).__name__, file=sys.stderr, flush=True)
        sys.exit(3)
