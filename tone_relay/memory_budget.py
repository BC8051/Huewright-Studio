"""Available physical memory, for choosing how many Lens Blur tiles to render at once (2.4.1).

Returns None when the platform does not say; callers then stay sequential.
"""
import ctypes
import os
import subprocess
import sys


def available_bytes():
    try:
        if sys.platform.startswith('linux'):
            with open('/proc/meminfo', encoding='ascii') as stream:
                for line in stream:
                    if line.startswith('MemAvailable:'):
                        return int(line.split()[1]) * 1024
            return None
        if sys.platform == 'win32':
            class Status(ctypes.Structure):
                _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong),
                            ('ullTotalPhys', ctypes.c_ulonglong), ('ullAvailPhys', ctypes.c_ulonglong),
                            ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
                            ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong),
                            ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]
            status = Status()
            status.dwLength = ctypes.sizeof(Status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return int(status.ullAvailPhys)
            return None
        if sys.platform == 'darwin':
            # Free + inactive + speculative + purgeable pages: what macOS can hand out without swapping.
            text = subprocess.run(['/usr/bin/vm_stat'], capture_output=True, text=True, timeout=2).stdout
            page = int(text.split('page size of ')[1].split()[0]) if 'page size of ' in text else os.sysconf('SC_PAGE_SIZE')
            pages = 0
            for line in text.splitlines():
                key, _, value = line.partition(':')
                if key.strip() in ('Pages free', 'Pages inactive', 'Pages speculative', 'Pages purgeable'):
                    pages += int(value.strip().rstrip('.'))
            return pages * page if pages else None
    except Exception:          # noqa: BLE001 - unknown means "do not parallelise"
        return None
    return None


def is_memory_error(error):
    """MemoryError, or OpenCV's allocation failure."""
    if isinstance(error, MemoryError):
        return True
    text = str(error).lower()
    return type(error).__name__ == 'error' and ('insufficient memory' in text or 'failed to allocate' in text)
