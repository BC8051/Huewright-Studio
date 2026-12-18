"""Local hardware inventory and memory snapshots for validation reports."""
import csv
import json
import os
import platform
import shutil
import subprocess


def _command(command):
    try:
        return subprocess.run(command, capture_output=True, text=True, encoding='utf-8',
                              errors='replace', check=True, timeout=15).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def _json_command(command):
    value = _command(command)
    try:
        return json.loads(value) if value else {}
    except ValueError:
        return {}


def _memory_bytes():
    if platform.system() == 'Darwin':
        size = _command(['/usr/sbin/sysctl', '-n', 'hw.memsize'])
        return int(size) if size.isdigit() else None
    try:
        return os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES')
    except (AttributeError, OSError, ValueError):
        return None


def nvidia_snapshot():
    executable = shutil.which('nvidia-smi')
    if executable is None:
        return []
    fields = ('index', 'name', 'driver_version', 'memory.total', 'memory.used')
    result = _command([executable, f'--query-gpu={",".join(fields)}', '--format=csv,noheader,nounits'])
    return [dict(zip(('index', 'name', 'driver', 'vram_total_mib', 'vram_used_mib'),
                     (cell.strip() for cell in row)))
            for row in csv.reader(result.splitlines()) if len(row) == len(fields)]


def hardware():
    system = platform.system()
    info = {
        'system': system,
        'os_release': platform.release(),
        'machine': platform.machine(),
        'cpu': platform.processor() or platform.machine(),
        'logical_cpus': os.cpu_count(),
        'memory_bytes': _memory_bytes(),
        'nvidia': nvidia_snapshot(),
        'display_adapters': [],
    }
    if system == 'Darwin':
        info['cpu'] = _command(['/usr/sbin/sysctl', '-n', 'machdep.cpu.brand_string']) or info['cpu']
        info['mac_model'] = _command(['/usr/sbin/sysctl', '-n', 'hw.model'])
        adapters = _json_command(['/usr/sbin/system_profiler', 'SPDisplaysDataType', '-json'])
        info['display_adapters'] = [
            {'name': adapter.get('sppci_model'), 'metal_support': adapter.get('spdisplays_metal'),
             'dedicated_memory': adapter.get('spdisplays_vram')}
            for adapter in adapters.get('SPDisplaysDataType', [])
        ]
    elif system == 'Windows':
        details = _json_command([
            'powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
            '$m = Get-CimInstance Win32_ComputerSystem; '
            '$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1; '
            '@{cpu=$cpu.Name; ram=$m.TotalPhysicalMemory; video=@(Get-CimInstance Win32_VideoController | '
            'Select-Object Name,DriverVersion)} | ConvertTo-Json -Compress -Depth 4',
        ])
        if details:
            info['cpu'] = details.get('cpu') or info['cpu']
            info['memory_bytes'] = details.get('ram')
            info['display_adapters'] = [{'name': item.get('Name'), 'driver': item.get('DriverVersion')}
                                        for item in details.get('video', [])]
    return info


def _windows_memory():
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('faults', wintypes.DWORD),
                    ('peak', ctypes.c_size_t), ('working', ctypes.c_size_t),
                    ('quota_peak_paged', ctypes.c_size_t), ('quota_paged', ctypes.c_size_t),
                    ('quota_peak_nonpaged', ctypes.c_size_t), ('quota_nonpaged', ctypes.c_size_t),
                    ('pagefile', ctypes.c_size_t), ('peak_pagefile', ctypes.c_size_t)]

    process = ctypes.windll.kernel32.GetCurrentProcess
    process.restype = wintypes.HANDLE
    read = ctypes.windll.psapi.GetProcessMemoryInfo
    read.argtypes = (wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD)
    read.restype = wintypes.BOOL
    counters = Counters()
    counters.size = ctypes.sizeof(counters)
    if read(process(), ctypes.byref(counters), counters.size):
        return {'rss_bytes': counters.working, 'peak_rss_bytes': counters.peak}
    return {'rss_bytes': None, 'peak_rss_bytes': None}


def process_memory():
    """Working set and OS high-water mark. This excludes device VRAM."""
    system = platform.system()
    if system == 'Windows':
        return _windows_memory()
    if system == 'Linux':
        try:
            with open('/proc/self/status', encoding='utf-8') as status:
                values = {key: int(value.split()[0]) * 1024
                          for key, value in (line.partition(':')[::2] for line in status)
                          if key in ('VmRSS', 'VmHWM')}
            return {'rss_bytes': values.get('VmRSS'), 'peak_rss_bytes': values.get('VmHWM')}
        except (OSError, ValueError):
            pass
    import resource
    value = _command(['/bin/ps', '-o', 'rss=', '-p', str(os.getpid())])
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {'rss_bytes': int(value) * 1024 if value.isdigit() else None,
            'peak_rss_bytes': peak if system == 'Darwin' else peak * 1024}
