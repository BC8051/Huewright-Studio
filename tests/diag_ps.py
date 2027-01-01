"""diag (throwaway): which step of the stand-in for Photoshop is refused on Windows, who holds the file, for how long.
  diag_ps.py program N   the two trips of test_photoshop32, N times each, with an editor that waits and writes down what was refused
  diag_ps.py control N   the same saving with no window of ours
  diag_ps.py plain N     the trip as the test has it, N times; the error of the editor is shown"""
import ctypes, json, os, subprocess, sys, tempfile, time, unittest
from ctypes import wintypes
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

HOLD = r'''
import ctypes as _c, json as _j, os as _o, time as _t
def _who(path):
    try:
        from ctypes import wintypes as w
        class U(_c.Structure): _fields_ = [('pid', w.DWORD), ('start', w.FILETIME)]
        class P(_c.Structure): _fields_ = [('u', U), ('name', w.WCHAR * 256), ('service', w.WCHAR * 64), ('kind', _c.c_int), ('status', w.ULONG), ('session', w.DWORD), ('re', w.BOOL)]
        rm = _c.WinDLL('rstrtmgr'); s = w.DWORD(); key = _c.create_unicode_buffer(64)
        if rm.RmStartSession(_c.byref(s), 0, key): return 'no session'
        try:
            rm.RmRegisterResources(s, 1, (w.LPCWSTR * 1)(path), 0, None, 0, None)
            need, n, why, got = w.UINT(), w.UINT(16), w.DWORD(), (P * 16)()
            r = rm.RmGetList(s, _c.byref(need), _c.byref(n), got, _c.byref(why))
            return [(got[i].u.pid, got[i].name) for i in range(n.value)] if not r else f'list {r}'
        finally: rm.RmEndSession(s)
    except Exception as e: return repr(e)
def _patient(name, call):
    def go(*a):
        t = _t.perf_counter(); seen = None
        while True:
            try: call(*a); break
            except OSError as e:
                if seen is None: seen = dict(step=name, error=repr(e)[:200], winerror=getattr(e, 'winerror', None), who={_o.path.basename(x): _who(x) for x in a if _o.path.exists(x)})
                if _t.perf_counter() - t > 8: seen['ms'] = 'never'; break
                _t.sleep(.002)
        if seen is not None:
            seen.setdefault('ms', round(1000 * (_t.perf_counter() - t)))
            with open(_o.environ['DIAG_LOG'], 'a', encoding='utf-8') as f: f.write(_j.dumps(seen, ensure_ascii=False) + '\n')
    return go
'''

def program(n, plain):
    import test_photoshop32 as t
    if not plain:
        t.EDITOR = HOLD + t.EDITOR.replace('os.replace(', "_patient('replace', os.replace)(").replace('os.unlink(', "_patient('unlink', os.unlink)(")
    popen = subprocess.Popen
    def with_errors(arguments, **more):
        if len(arguments) > 1 and str(arguments[1]).endswith('editor.py'): more['stderr'] = open(os.environ['DIAG_LOG'] + '.err', 'ab')
        return popen(arguments, **more)
    t.subprocess = type('S', (), {**{k: getattr(subprocess, k) for k in dir(subprocess) if not k.startswith('__')}, 'Popen': staticmethod(with_errors)})
    bad = 0
    names = ('test_it_is_explained_once',) if plain else ('test_it_is_explained_once', 'test_there_and_back')
    for _ in range(n):
        for name in names:
            result = unittest.TestResult()
            unittest.TestSuite([t.Trip(name)]).run(result) if not hasattr(t.Trip, 'setUpClass') else unittest.defaultTestLoader.loadTestsFromName(f'Trip.{name}', t).run(result)
            for _, text in result.failures + result.errors: bad += 1; print(name, text[-900:], flush=True)
    print('program' if not plain else 'plain', 'runs', n * len(names), 'failed', bad, flush=True)

def control(n):
    import numpy as np, tifffile
    space = {}; exec(HOLD, space)
    replace = space['_patient']('replace', os.replace); unlink = space['_patient']('unlink', os.unlink)
    rng = np.random.default_rng(1); picture = rng.integers(0, 65535, (700, 1000, 3), np.uint16)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        for i in range(n):
            file, beside = os.path.join(folder, f'IMG_{i}-編輯.tif'), os.path.join(folder, 'ps0001.tmp')
            tifffile.imwrite(file, picture, photometric='rgb')
            tifffile.imwrite(beside, picture, photometric='rgb', compression='lzw', predictor=True)
            (replace if i % 2 else lambda a, b: unlink(a))(beside, file)
            if i % 20 == 19:
                for name in os.listdir(folder): os.unlink(os.path.join(folder, name))
    print('control saves', n, flush=True)

FIND = r"""
import ctypes, os, sys, time
from ctypes import wintypes
k = ctypes.WinDLL('kernel32', use_last_error=True)
k.FindFirstFileW.argtypes = wintypes.LPCWSTR, ctypes.POINTER(wintypes.WIN32_FIND_DATAW); k.FindFirstFileW.restype = wintypes.HANDLE
k.FindClose.argtypes = wintypes.HANDLE,
def find(path):
    data = wintypes.WIN32_FIND_DATAW(); h = k.FindFirstFileW(path, ctypes.byref(data))
    if h in (None, wintypes.HANDLE(-1).value): return None
    k.FindClose(h); return (data.nFileSizeHigh << 32) + data.nFileSizeLow, (data.ftLastWriteTime.dwHighDateTime << 32) + data.ftLastWriteTime.dwLowDateTime
def stat(path):
    try: f = os.stat(path)
    except OSError: return None
    return f.st_size, f.st_mtime_ns
look = {'stat': stat, 'find': find}[sys.argv[1]]
pause = float(sys.argv[3]); n = 0; seen = set(); t = time.perf_counter()
while not os.path.exists(sys.argv[2] + '.stop'):
    seen.add(look(sys.argv[2])); n += 1
    if pause: time.sleep(pause)
print('looks', n, 'of', sys.argv[1], 'states seen', len(seen), 'us each', round(1e6 * (time.perf_counter() - t) / max(n, 1)), flush=True)
"""

def watched(how, n, pause):
    """The file is replaced n times by this process while another one only asks for its state."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        file, beside, script = os.path.join(folder, 'IMG_0-編輯.tif'), os.path.join(folder, 'ps0001.tmp'), os.path.join(folder, 'look.py')
        Path(script).write_text(FIND, encoding='utf-8'); Path(file).write_bytes(b'x')
        other = subprocess.Popen([sys.executable, script, how, file, str(pause)]); time.sleep(1.5)
        refused, kinds = 0, {}
        for i in range(n):
            Path(beside).write_bytes(bytes(1000 + i))
            try: os.replace(beside, file)
            except OSError as e: refused += 1; kinds[e.winerror] = kinds.get(e.winerror, 0) + 1
            time.sleep(.001)
        Path(file + '.stop').write_bytes(b''); other.wait(30)
    print(f'{how}, pause {pause}: replaced {n}, refused {refused} {kinds}', flush=True)

kind, n = sys.argv[1], int(sys.argv[2])
if kind == 'watched':
    for pause in (0, .05):
        for how in ('stat', 'find'): watched(how, n if not pause else 5 * n, pause)
    os._exit(0)
control(n) if kind == 'control' else program(n, kind == 'plain')
sys.stdout.flush(); os._exit(0)
