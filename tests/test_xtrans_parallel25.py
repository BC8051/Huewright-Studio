"""Studio 2.5, option A (owner decision 2026-12-21): Fuji X-Trans demosaic on every core, with the same pixels.

LibRaw 0.22's parallel X-Trans loop races (RAW Lab K1), so 2.4 limited X-Trans files to one OpenMP thread, and the
macOS RawPy wheels from PyPI have no OpenMP at all. The macOS packages now carry a LibRaw built with K1's wavefront
schedule (scripts/patches/libraw-0.22.2-xtrans-wavefront.patch) that marks itself; with that build the one-thread
limit steps aside. Everywhere else it stays.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import numpy as np

from tone_relay import libraw_threads as L

ROOT = Path(__file__).resolve().parents[1]
QA = Path(os.environ.get('TR_RAW_QA', '/nonexistent'))
PATCH = ROOT / 'scripts/patches/libraw-0.22.2-xtrans-wavefront.patch'


class Fake:
    def __init__(self, n):
        self.raw_pattern = np.zeros((n, n), np.uint8)


class Runtime:
    def __init__(self):
        self.threads, self.calls = 4, []

    def omp_get_max_threads(self):
        return self.threads

    def omp_set_num_threads(self, n):
        self.calls.append(n)
        self.threads = n


class Limit(unittest.TestCase):
    def test_a_marked_build_keeps_every_thread_for_x_trans(self):
        runtime = Runtime()
        with patch.object(L, 'omp_runtime', return_value=runtime), patch.object(L, 'wavefront', return_value=True):
            with L.deterministic(Fake(6)) as limited:
                self.assertFalse(limited)
        self.assertEqual(runtime.calls, [])

    def test_half_size_stays_on_one_thread_even_with_the_mark(self):
        runtime = Runtime()
        with patch.object(L, 'omp_runtime', return_value=runtime), patch.object(L, 'wavefront', return_value=True):
            with L.deterministic(Fake(6), half_size=True) as limited:
                self.assertTrue(limited)
                self.assertEqual(runtime.threads, 1)
        self.assertEqual(runtime.calls, [1, 4])

    def test_without_the_mark_x_trans_runs_on_one_thread(self):
        runtime = Runtime()
        with patch.object(L, 'omp_runtime', return_value=runtime), patch.object(L, 'wavefront', return_value=False):
            with L.deterministic(Fake(6)) as limited:
                self.assertTrue(limited)
                self.assertEqual(runtime.threads, 1)
        self.assertEqual(runtime.calls, [1, 4])

    def test_the_mark_is_read_from_the_loaded_library_and_can_be_turned_off(self):
        class Library:
            def __init__(self, value):
                self.tonerelay_xtrans_wavefront = lambda: value

        def check(value, environment):
            with patch.object(L, '_WAVEFRONT', None), patch.object(L, '_libraw_libraries', return_value=['x']), \
                    patch.object(L.ctypes, 'CDLL', return_value=Library(value)), \
                    patch.dict(os.environ, environment):
                return L.wavefront()
        self.assertTrue(check(1, {}))
        self.assertFalse(check(0, {}))                                      # no OpenMP in that build: serial anyway
        self.assertFalse(check(1, {'TONERELAY_XTRANS_PARALLEL': '0'}))

    def test_a_marked_build_has_openmp(self):
        import rawpy
        if L.wavefront():
            self.assertTrue((rawpy.flags or {}).get('OPENMP'))              # the source build of 2.5 (macOS)
        else:
            self.assertFalse(L.wavefront())                                 # PyPI wheels: the 2.4 rule applies

    def test_the_patch_is_the_locked_one_and_changes_only_the_x_trans_loop(self):
        lock = json.loads((ROOT / 'scripts/runtime-lock.json').read_text(encoding='utf-8'))
        digest = hashlib.sha256(PATCH.read_bytes()).hexdigest()
        for target in ('Mac_AppleSilicon', 'Mac_Intel'):
            self.assertEqual(lock[target]['rawpy_source']['patch'], {'filename': PATCH.name, 'sha256': digest})
        text = PATCH.read_text(encoding='utf-8')
        self.assertEqual([line for line in text.splitlines() if line.startswith('+++')],
                         ['+++ b/src/demosaic/xtrans_demosaic.cpp'])
        self.assertIn('tonerelay_xtrans_wavefront', text)


WORKER = r'''
import hashlib, json, sys, time
import rawpy
from tone_relay import libraw_threads as L
threads, half = int(sys.argv[2]), sys.argv[3] == 'half'
runtime = L.omp_runtime()
if runtime is not None:
    runtime.omp_set_num_threads(threads)
with rawpy.imread(sys.argv[1]) as raw:
    with L.deterministic(raw, half_size=half) as limited:
        began = time.perf_counter()
        rgb = raw.postprocess(no_auto_bright=True, use_camera_wb=True, output_bps=16, gamma=(1., 1.), half_size=half,
                              highlight_mode=rawpy.HighlightMode.Blend, output_color=rawpy.ColorSpace.ProPhoto)
        seconds = time.perf_counter() - began
print(json.dumps({'sha': hashlib.sha256(rgb.tobytes()).hexdigest(), 'seconds': round(seconds, 2),
                  'limited': limited, 'threads': runtime.omp_get_max_threads() if runtime else None}))
'''


@unittest.skipUnless((QA / 'X-T5.RAF').is_file(), 'needs TR_RAW_QA/X-T5.RAF (scripts/fetch_raw_qa.py)')
class Pixels(unittest.TestCase):
    def develop(self, threads, size='full'):
        out = subprocess.run([sys.executable, '-c', WORKER, str(QA / 'X-T5.RAF'), str(threads), size], cwd=ROOT,
                             env={**os.environ, 'PYTHONPATH': os.pathsep.join(filter(None, (os.environ.get('PYTHONPATH'), str(ROOT))))}, capture_output=True, text=True,
                             timeout=900)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        return json.loads(out.stdout.strip().splitlines()[-1])

    def test_x_trans_on_every_core_equals_one_core(self):
        """Fresh processes, as the K1 receipts: one thread, then all threads twice. Equal in every case; with the
        marked build the parallel runs really use the threads."""
        cores = max(2, os.cpu_count() or 1)
        serial = self.develop(1)
        runs = [self.develop(cores) for _ in range(2)]
        for run in runs:
            self.assertEqual(run['sha'], serial['sha'])
        if L.wavefront():
            self.assertFalse(any(run['limited'] for run in runs))
        elif L.omp_runtime() is not None:
            self.assertTrue(all(run['limited'] for run in runs))           # the 2.4 guard still holds
        # Half size (the preview decode) repeats exactly, on one thread with every build.
        halves = [self.develop(cores, 'half') for _ in range(3)]
        self.assertEqual(len({run['sha'] for run in halves}), 1)
        self.assertTrue(all(run['limited'] for run in halves) or L.omp_runtime() is None)
        print(f"x-trans timing: X-T5 LibRaw develop, 1 thread {serial['seconds']:.1f} s, {cores} threads "
              f"{min(run['seconds'] for run in runs):.1f} s (deterministic schedule: {L.wavefront()})", flush=True)


if __name__ == '__main__':
    unittest.main()
